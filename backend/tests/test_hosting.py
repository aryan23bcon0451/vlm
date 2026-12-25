import pytest
from fastapi.testclient import TestClient
from test_app import ME, api, png  # noqa: F401
from test_auth import ADMIN, ASHA, cloud, person, post  # noqa: F401

from seedground import auth, db, hosting, storage
from seedground.main import app


@pytest.fixture
def online(monkeypatch):
    monkeypatch.setattr(hosting, "ONLINE", True)


def test_never_starts_online_without_sign_in(online, monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DATA", tmp_path)
    with pytest.raises(RuntimeError, match="SEEDGROUND_STORAGE_KEY"), TestClient(app):
        pass
    hosting.check(True)
    monkeypatch.setattr(hosting, "ONLINE", False)
    hosting.check(False)


def test_online_cookie_headers_and_setup(api, cloud, monkeypatch):
    post(api, "/setup", **ADMIN)
    api.cookies.clear()
    monkeypatch.setattr(hosting, "ONLINE", True)
    r = person(api, "boss@farm.org", ADMIN["password"])
    assert "secure" in r.headers["set-cookie"].lower() and r.headers["x-frame-options"] == "DENY" and "strict-transport-security" in r.headers
    with db.connect() as con:
        con.finish([("DELETE FROM members", ())])
    api.cookies.clear()
    assert post(api, "/setup", email="evil@x.org", name="Evil", password="long enough").status_code == 403


def test_health_check_and_unknown_hosts(api):
    assert api.get("/healthz", headers={"Host": "10.1.2.3:10000"}).text == "ok"
    assert api.get("/api/datasets", headers={"Host": "evil.example"}).status_code == 400


def test_guessing_does_not_lock_out_the_owner(api, cloud, online, monkeypatch):
    monkeypatch.setattr(hosting, "ONLINE", False)
    post(api, "/setup", **ADMIN)
    monkeypatch.setattr(hosting, "ONLINE", True)

    def login(ip, password="guess", email="boss@farm.org"):
        api.cookies.clear()
        return api.post("/api/auth/login", json={"email": email, "password": password}, headers={**ME, "X-Forwarded-For": f"{ip}, 10.0.0.1"}).status_code
    assert [login("6.6.6.6") for _ in range(auth.TRIES + 1)][-2:] == [422, 429]
    assert login("7.7.7.7", ADMIN["password"]) == 200
    codes = [login(f"8.8.8.{n // 5}") for n in range(auth.TRIES_WIDE)]
    assert codes[-1] == 429  # many addresses together are stopped too
    assert [login("9.9.9.9", email=f"p{n}@x.org") for n in range(auth.TRIES_WIDE + 1)][-1] == 429  # one address, many accounts


def test_access_requests_are_limited_per_address(api, cloud):
    post(api, "/setup", **ADMIN)
    codes = [post(api, "/request", email=f"p{n}@x.org", name=f"P{n}", password="long enough").status_code for n in range(11)]
    assert codes == [200] * 10 + [429]


def test_photos_uploaded_elsewhere_are_fetched_before_use(api, monkeypatch):
    ds = api.post("/api/datasets", json={"name": "D"}, headers=ME).json()["id"]
    i = api.post(f"/api/datasets/{ds}/images", files=[("files", ("a.png", png()))], headers=ME).json()["added"][0]
    path = db.image_path({"id": i, "ext": ".png"})
    blob = path.read_bytes()
    fetched = []

    def restore(key, rows):
        fetched.append([r["id"] for r in rows])
        path.write_bytes(blob)
        return len(rows)
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "restore", restore)
    for call in (lambda: api.get(f"/api/images/{i}/file"), lambda: api.get(f"/api/datasets/{ds}/download"),
                 lambda: api.post(f"/api/datasets/{ds}/detect", json={"after": 0, "label": ""}, headers=ME)):
        path.unlink()
        assert call().status_code == 200
        assert path.exists()
    assert fetched == [[i]] * 3


@pytest.fixture
def free(api, monkeypatch):
    """A server without a disk, and an imitation of Supabase Storage."""
    from test_storage import Cloud
    fake, real = Cloud("sb_secret_x"), storage.httpx.Client
    monkeypatch.setattr(hosting, "TEMPORARY", True)
    monkeypatch.setattr(auth, "enabled", lambda: False)  # sign-in has its own tests
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "KEY", "sb_secret_x")
    monkeypatch.setattr(storage, "project", lambda: "abc")
    monkeypatch.setattr(storage, "missing", lambda: [r for r in db.read(storage.PHOTOS)[0] if storage.object_name(r) not in fake.files])
    monkeypatch.setattr(storage.httpx, "Client", lambda **k: real(transport=storage.httpx.MockTransport(fake), **k))
    return fake


def lose_files():
    for folder in ("images", "releases"):
        for f in (db.DATA / folder).iterdir():
            f.unlink()


def test_nothing_is_lost_when_a_free_server_restarts(api, free):
    ds = api.post("/api/sample", headers=ME).json()["id"]
    assert len(free.files) == 9
    r = api.post("/api/releases", json={"dataset_id": ds, "coords": "absolute"}, headers=ME).json()
    zipped = api.get(f"/api/releases/{r['id']}/download").content
    photo = api.get("/api/images/1/file").content
    lose_files()
    assert api.get("/api/images/1/file").content == photo
    assert api.get(f"/api/releases/{r['id']}/download").content == zipped
    lose_files()
    assert api.post("/api/releases", json={"dataset_id": ds, "coords": "absolute"}, headers=ME).status_code == 200
    assert api.post(f"/api/datasets/{ds}/delete", json={"name": "Sample wheat seeds"}, headers=ME).status_code == 200
    storage.empty_trash("sb_secret_x")
    assert free.files == {}


def test_failed_storage_undoes_the_import_and_export(api, free, monkeypatch):
    ds = api.post("/api/datasets", json={"name": "D"}, headers=ME).json()["id"]

    def broken(*a, **k):
        raise storage.StorageError("busy")
    good, good_export = storage.sync, storage.save_export
    monkeypatch.setattr(storage, "sync", broken)

    photo = png()

    def upload():
        return api.post(f"/api/datasets/{ds}/images", files=[("files", ("a.png", photo))], headers=ME)
    r = upload()
    assert r.status_code == 503 and "not added" in r.json()["detail"]
    assert api.get("/api/images").json() == [] and list((db.DATA / "images").iterdir()) == []
    monkeypatch.setattr(storage, "sync", good)
    assert len(upload().json()["added"]) == 1  # the same photo can be sent again
    assert upload().json()["added"] == []
    sample = api.post("/api/sample", headers=ME).json()["id"]
    monkeypatch.setattr(storage, "save_export", broken)
    body = {"dataset_id": sample, "coords": "absolute"}
    assert api.post("/api/releases", json=body, headers=ME).status_code == 503
    assert api.get("/api/releases").json() == []
    monkeypatch.setattr(storage, "save_export", good_export)
    assert api.post("/api/releases", json=body, headers=ME).status_code == 200
