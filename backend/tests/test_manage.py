import gzip
import json
import time

import httpx
import pytest
from test_app import ME, ann, api, png, save, upload  # noqa: F401
from test_storage import Cloud

from seedground import backup, db, storage
from seedground.export import assign_splits


def test_delete_images_and_dataset(api):
    ds, r = upload(api, png(), png(), png())
    a, b, c = r["added"]
    assert api.post("/api/images/delete", json={"ids": [a]}, headers=ME).json() == {"deleted": 1}
    assert api.get(f"/api/images/{a}").status_code == 404
    assert not (db.DATA / "images" / f"{a}.png").exists()
    assert (db.DATA / "images" / f"{b}.png").exists()
    assert api.post(f"/api/datasets/{ds}/delete", json={"name": "wrong"}, headers=ME).status_code == 422
    assert api.post("/api/images/delete", json={"ids": [b]}).status_code == 422  # a name is required, which also blocks other websites
    assert len(api.get("/api/images").json()) == 2
    assert api.post(f"/api/datasets/{ds}/delete", json={"name": "D"}, headers=ME).json() == {"deleted": 2}
    assert api.get("/api/datasets").json() == [] and not list((db.DATA / "images").iterdir())


def test_deleted_copies_are_removed_later(api, monkeypatch):
    _, r = upload(api, png(), png())
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "project", lambda: "abc")
    cloud, real = Cloud("sb_secret_x"), httpx.Client
    monkeypatch.setattr(storage.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(cloud), **k))
    keep, gone = [f"D-1/{i}-{n}.png" for n, i in enumerate(r["added"])][::-1]
    cloud.files = {keep: (b"", ""), gone: (b"", "")}
    api.post("/api/images/delete", json={"ids": r["added"][:1]}, headers=ME)
    with pytest.raises(storage.StorageError):
        storage.empty_trash("sb_secret_wrong")
    assert storage.empty_trash("sb_secret_x") == 1 and list(cloud.files) == [keep]
    assert storage.empty_trash("sb_secret_x") == 0


def test_lots_from_file_names(api):
    ds = api.post("/api/datasets", json={"name": "D"}, headers=ME).json()["id"]
    files = [("files", (f"{i:05}_A{i // 2}.png", png((64, 64)))) for i in range(20)]
    api.post(f"/api/datasets/{ds}/images", files=files, data={"lot": "today"}, headers=ME)
    before = api.get(f"/api/datasets/{ds}/splits").json()
    assert (before["train"], before["val"], before["test"], before["lots"], before["name_lots"]) == (20, 0, 0, 1, 10)
    assert api.post(f"/api/datasets/{ds}/lots", json={}, headers=ME).json() == {"changed": 20, "lots": 10}
    after = api.get(f"/api/datasets/{ds}/splits").json()
    assert after["val"] and after["test"] and after["train"] >= 14
    ids = [i["id"] for i in api.get("/api/images").json()][:3]
    api.post(f"/api/datasets/{ds}/lots", json={"ids": ids, "lot": " L9 "}, headers=ME)
    assert [i["lot"] for i in api.get("/api/images").json()].count("L9") == 3


def test_bulk_detection_leaves_started_images_alone(api):
    api.post("/api/sample", headers=ME)
    imgs = api.get("/api/images").json()
    ds, todo = imgs[0]["dataset_id"], [i["id"] for i in imgs if i["status"] == "todo"]
    save(api, todo[0], ann(), 0)
    assert api.post(f"/api/datasets/{ds}/detect", json={"label": "nonsense"}, headers=ME).status_code == 422
    r = api.post(f"/api/datasets/{ds}/detect", json={"label": "healthy seed"}, headers=ME).json()
    assert r["outlined"] + r["skipped"] == len(todo) - 1 and r["outlined"] and r["next"] is None
    assert len(api.get(f"/api/images/{todo[0]}").json()["annotation"]["regions"]) == 1
    assert {g["label"] for g in api.get(f"/api/images/{todo[1]}").json()["annotation"]["regions"]} == {"healthy seed"}
    assert api.post(f"/api/datasets/{ds}/detect", json={}, headers=ME).json()["outlined"] == 0
    same = {i["id"]: i for i in api.get("/api/images").json()}
    assert all(same[i["id"]]["revision"] == i["revision"] for i in imgs if i["status"] != "todo")


def test_next_unfinished_image_wraps_around(api):
    _, r = upload(api, png(), png(), png())
    a, b, c = r["added"]
    save(api, b, ann(), 0)
    api.post(f"/api/images/{b}/action", json={"action": "submit", "revision": 1}, headers=ME)
    assert api.get(f"/api/images/{a}").json()["next_open"] == c
    assert api.get(f"/api/images/{c}").json()["next_open"] == a


def test_backup_and_restore(api, tmp_path, monkeypatch):
    api.post("/api/sample", headers=ME)
    before = api.get("/api/images").json()
    path = backup.save()
    assert backup.latest()
    ds = before[0]["dataset_id"]
    api.post(f"/api/datasets/{ds}/delete", json={"name": "Sample wheat seeds"}, headers=ME)
    assert backup.save() is None and path.exists()  # an empty database keeps the good copy
    with gzip.open(path, "rt", encoding="utf-8") as f:
        tables = json.load(f)
    with db.connect() as con:
        backup.insert(con, tables)
    assert api.get("/api/images").json() == before
    assert api.post("/api/datasets", json={"name": "New"}, headers=ME).json()["id"] > ds


def test_health(api):
    assert api.get("/api/health").json()["photo_copies"] is False


@pytest.mark.skipif(not db.URL, reason="Postgres only")
def test_offline_database_answers_quickly(api, monkeypatch):
    def down(*a, **k):
        raise db.psycopg.OperationalError("no route")
    monkeypatch.setattr(db.postgres, "read", down)
    r = api.get("/api/datasets")
    assert r.status_code == 503 and "internet" in r.json()["detail"]


def test_splitting_many_images_is_fast():
    rows = [{"id": i, "lot": f"A{i // 3}", "phash": f"{i * 2654435761 * 40503 % 2**64:016x}", "sha256": str(i)} for i in range(3000)]
    t = time.time()
    split = assign_splits(rows, 0)
    assert time.time() - t < 5
    assert all(len({split[j] for j in range(i, i + 3)}) == 1 for i in range(0, 3000, 3))
    assert 2300 < list(split.values()).count("train") < 2500
