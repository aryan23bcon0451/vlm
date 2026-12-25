import json
import threading

import httpx
import pytest

from seedground import db, storage


class Cloud:
    """Imitates Supabase Storage."""

    def __init__(self, key):
        self.key, self.files, self.buckets, self.fail, self.lock = key, {}, [], False, threading.Lock()

    def __call__(self, req):
        with self.lock:
            if req.headers.get("apikey") != self.key:
                return httpx.Response(400, json={"statusCode": "403", "error": "Unauthorized", "message": "Invalid Compact JWS"})
            path = req.url.path.removeprefix("/storage/v1")
            if path == "/bucket":
                body = json.loads(req.content)
                assert body["public"] is False
                if body["id"] in self.buckets:
                    return httpx.Response(400, json={"statusCode": "409", "message": "The resource already exists"})
                self.buckets.append(body["id"])
                return httpx.Response(200, json={})
            if req.method == "DELETE":
                for name in json.loads(req.content)["prefixes"]:
                    self.files.pop(name, None)
                return httpx.Response(200, json=[])
            if req.method == "GET":
                f = self.files.get(path.removeprefix("/object/seedground/"))
                return httpx.Response(200, content=f[0]) if f else httpx.Response(400, json={"statusCode": "404"})
            if self.fail and len(self.files) >= 2:
                return httpx.Response(503, text="busy")
            self.files[path.removeprefix("/object/seedground/")] = (req.content, req.headers["content-type"])
            return httpx.Response(200, json={})


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    fake = Cloud("sb_secret_x")
    (tmp_path / "images").mkdir()
    rows = [dict(id=i, ext=".jpg", filename=f"फोटो {i}.JPG.jpeg", dataset_id=2, dataset="My wheat/seeds") for i in range(1, 6)]
    for r in rows:
        (tmp_path / "images" / f"{r['id']}.jpg").write_bytes(b"photo %d" % r["id"])
    monkeypatch.setattr(db, "DATA", tmp_path)
    monkeypatch.setattr(db, "URL", "postgresql://postgres:a@db.abc.supabase.co:5432/postgres")
    monkeypatch.setattr(storage, "missing", lambda: [r for r in rows if storage.object_name(r) not in fake.files])
    monkeypatch.setattr(storage, "absent", lambda: [r for r in rows if not (tmp_path / "images" / f"{r['id']}.jpg").exists()])
    monkeypatch.setattr(storage, "empty_trash", lambda key: 0)
    real = httpx.Client
    monkeypatch.setattr(storage.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(fake), **k))
    return fake


def test_copies_only_what_is_missing(cloud):
    assert storage.sync("sb_secret_x") == 5
    assert cloud.files["My-wheat-seeds-2/3-3.JPG.jpg"] == (b"photo 3", "image/jpeg")
    assert storage.sync("sb_secret_x") == 0


def test_continues_after_a_failure(cloud):
    cloud.fail = True
    with pytest.raises(storage.StorageError, match="503"):
        storage.sync("sb_secret_x")
    assert len(cloud.files) == 2
    cloud.fail = False
    assert storage.sync("sb_secret_x") == 3


def test_wrong_key_is_explained(cloud):
    with pytest.raises(storage.StorageError, match="rejected the key"):
        storage.sync("sb_secret_wrong")
    assert not cloud.files


def test_background_copy_retries(cloud, monkeypatch):
    monkeypatch.setattr(storage, "KEY", "sb_secret_x")
    monkeypatch.setattr(storage, "RETRY_SECONDS", 0.05)
    cloud.fail = True
    storage.start()
    try:
        done = threading.Event()
        done.wait(0.3)
        assert len(cloud.files) == 2
        cloud.fail = False
        done.wait(0.5)
        assert len(cloud.files) == 5
    finally:
        storage.stop()


def test_project_comes_from_the_connection_string(monkeypatch):
    for url, ref in (("postgresql://postgres:p@db.abc.supabase.co:5432/postgres", "abc"),
                     ("postgresql://postgres.abc:p@aws-0-eu-west-1.pooler.supabase.com:5432/postgres", "abc"),
                     ("postgresql://postgres@127.0.0.1/postgres", ""), ("", "")):
        monkeypatch.setattr(db, "URL", url)
        assert storage.project() == ref
    assert not storage.enabled()


def test_missing_photos_are_restored(cloud):
    storage.sync("sb_secret_x")
    path = db.DATA / "images" / "2.jpg"
    path.unlink()
    assert storage.restore("sb_secret_x", storage.absent()) == 1
    assert path.read_bytes() == b"photo 2"
