import io
import json
import sqlite3
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from seedground import db, export
from seedground.detect import detect_seeds
from seedground.main import app
from seedground.quality import iou
from seedground.sample import scene

ME = {"X-Actor": "Asha"}
REVIEWER = {"X-Actor": "Ravi"}


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA", tmp_path)
    if db.URL:  # each test starts from an empty throwaway database
        with db.postgres.pool(db.URL).connection() as con:
            con.execute("DROP SCHEMA IF EXISTS seedground CASCADE")
    with TestClient(app) as c:
        yield c


def png(size=(600, 400), fmt="PNG", exif=None):
    img = Image.effect_noise(size, 80).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, fmt, **({"exif": exif} if exif else {}))
    return buf.getvalue()


def upload(api, *blobs, name="D"):
    ds = api.post("/api/datasets", json={"name": name}, headers=ME).json()["id"]
    files = [("files", (f"{i}.png", b)) for i, b in enumerate(blobs)]
    return ds, api.post(f"/api/datasets/{ds}/images", files=files, headers=ME).json()


def ann(**over):
    text = dict(id="t", kind="referring", text="the broken seed", region_ids=["a"])
    return {"regions": [dict(id="a", type="box", label="broken seed", coords=[60, 40, 300, 200])], "texts": [{**text, **over}]}


def save(api, i, a, rev):
    return api.put(f"/api/images/{i}/annotation", json={"revision": rev, "annotation": a}, headers=ME)


def act(api, i, action, rev, who=ME, **kw):
    return api.post(f"/api/images/{i}/action", json={"action": action, "revision": rev, **kw}, headers=who)


def test_import_rejects_bad_and_duplicate_files(api):
    a = png()
    _, r = upload(api, a, a, b"nope", a[:2000])
    assert len(r["added"]) == 1
    assert [s["reason"] for s in r["skipped"]] == ["already in this dataset", "not a JPEG, PNG or WebP image", "damaged or unreadable image"]


def test_exif_rotation_is_baked_in(api):
    exif = Image.Exif()
    exif[0x0112] = 6
    _, r = upload(api, png(fmt="JPEG", exif=exif))
    i = r["added"][0]
    d = api.get(f"/api/images/{i}").json()
    stored = Image.open(io.BytesIO(api.get(f"/api/images/{i}/file").content))
    assert (d["width"], d["height"]) == (400, 600) == stored.size
    assert stored.getexif().get(0x0112, 1) == 1


def test_full_flow_and_release(api):
    ds, r = upload(api, png())
    i = r["added"][0]
    assert act(api, i, "submit", 0).status_code == 422
    assert save(api, i, ann(), 0).json()["revision"] == 1
    assert save(api, i, ann(), 0).status_code == 409  # stale revision
    assert api.post("/api/releases", json={"dataset_id": ds, "coords": "absolute"}, headers=ME).status_code == 422
    assert act(api, i, "submit", 1).json()["status"] == "in_review"
    assert save(api, i, ann(), 2).status_code == 409  # locked
    assert act(api, i, "reject", 2, REVIEWER).status_code == 422  # reason needed
    assert act(api, i, "reject", 2, REVIEWER, reason="tighter").json()["status"] == "needs_fix"
    assert act(api, i, "submit", 3).status_code == 200
    d = act(api, i, "approve", 4, REVIEWER).json()
    assert d["status"] == "gold" and not d["provisional"]
    rel = api.post("/api/releases", json={"dataset_id": ds, "coords": "norm1000"}, headers=ME).json()
    z = zipfile.ZipFile(io.BytesIO(api.get(f"/api/releases/{rel['id']}/download").content))
    rec = json.loads(z.read("train.jsonl"))
    assert json.loads(rec["messages"][1]["content"][0]["text"]) == [{"label": "the broken seed", "bbox_2d": [100, 100, 500, 500]}]
    assert json.loads(z.read("coco_train.json"))["annotations"][0]["bbox"] == [60, 40, 240, 160]
    assert rec["image"] in z.namelist()


def test_self_approval_is_provisional(api):
    _, r = upload(api, png())
    i = r["added"][0]
    save(api, i, ann(), 0)
    act(api, i, "submit", 1)
    assert act(api, i, "approve", 2).json()["provisional"]


@pytest.mark.parametrize("change,code", [
    (dict(region_ids=[]), "not_grounded"),
    (dict(region_ids=["gone"]), "missing_region"),
    (dict(kind="negative", text="The Broken Seeds.", region_ids=[]), "false_negative"),
    (dict(kind="qa"), "no_answer"),
    (dict(kind="qa", text="How many broken seeds are there?", answer="2"), "count_mismatch"),
    (dict(text="healthy seeds"), "wrong_class"),
    (dict(kind="caption", links=[dict(start=0, end=99, region_ids=["a"])]), "broken_link"),
])
def test_text_checks(api, change, code):
    _, r = upload(api, png())
    d = save(api, r["added"][0], ann(**change), 0).json()
    assert code in [c["code"] for c in d["checks"] if c["severity"] == "fail"]


def test_geometry_checks(api):
    _, r = upload(api, png())
    a = ann()
    a["regions"] += [dict(id="b", type="box", label="broken seed", coords=[61, 41, 300, 200]),
                     dict(id="c", type="box", label="stone", coords=[590, 10, 700, 12])]
    codes = {c["code"] for c in save(api, r["added"][0], a, 0).json()["checks"]}
    assert {"duplicate_region", "out_of_bounds", "tiny_region", "unknown_class", "incomplete"} <= codes


def test_malformed_annotation_and_missing_actor(api):
    _, r = upload(api, png())
    a = ann()
    a["regions"][0]["coords"] = [1, 2, 3]
    assert save(api, r["added"][0], a, 0).status_code == 422
    assert api.post("/api/datasets", json={"name": "x"}).status_code == 422


def test_near_duplicates_share_a_split():
    rows = [dict(id=i, lot="", sha256=str(i), phash=f"{((i // 2) * 0x1111111111111) ^ (i % 2):016x}") for i in range(40)]
    s = export.assign_splits(rows, 1)
    assert all(s[i] == s[i + 1] for i in range(0, 40, 2))
    assert set(s.values()) == {"train", "val", "test"}


def test_sample_data(api):
    ds = api.post("/api/sample", headers=ME).json()["id"]
    imgs = api.get(f"/api/images?dataset_id={ds}").json()
    assert len(imgs) == 9
    assert all(i["fails"] == 0 for i in imgs if i["status"] in ("gold", "in_review"))
    dup = [i["filename"] for i in imgs if any(c["code"] == "near_duplicate" for c in api.get(f"/api/images/{i['id']}").json()["checks"])]
    assert dup == []
    assert any(c["code"] == "blurry" for c in api.get(f"/api/images/{imgs[8]['id']}").json()["checks"])
    assert not any(c["code"] == "blurry" for c in api.get(f"/api/images/{imgs[0]['id']}").json()["checks"])
    ins = api.get("/api/insights").json()
    assert ins["labels"][0] == ["healthy seed", 66] and sum(ins["groups"].values()) == 6 * 18
    assert [c["code"] for c in api.get(f"/api/images/{imgs[5]['id']}").json()["checks"] if c["severity"] == "fail"] == ["incomplete"]
    assert api.post("/api/releases", json={"dataset_id": ds, "coords": "absolute"}, headers=ME).json()["counts"]["images"] == 3


def test_non_english_names(api):
    _, r = upload(api, png())
    d = api.put(f"/api/images/{r['added'][0]}/annotation", json={"revision": 0, "annotation": ann()},
                headers={"X-Actor": "%E0%A4%86%E0%A4%B6%E0%A4%BE"}).json()
    assert d["annotated_by"] == "\u0906\u0936\u093e"


def test_one_lot_never_crosses_splits():
    rows = [dict(id=i, lot=f"L{i % 10}", sha256=str(i), phash=f"{i * 0x123456789ABCDEF % 2**64:016x}") for i in range(50)]
    s = export.assign_splits(rows, 0)
    assert all(s[i] == s[i % 10] for i in range(50))
    assert set(s.values()) == {"train", "val", "test"}


def test_three_lots_fill_three_splits():
    rows = [dict(id=i, lot="ABC"[i % 3], sha256=str(i), phash=f"{i * 0x123456789ABCDEF % 2**64:016x}") for i in range(7)]
    s = export.assign_splits(rows, 0)
    assert set(s.values()) == {"train", "val", "test"} and s[0] == s[3] == s[6] == "train"


def test_class_editing_protects_used_classes(api):
    ds, r = upload(api, png())
    save(api, r["added"][0], ann(), 0)

    def put(*names):
        return api.put(f"/api/datasets/{ds}/classes", json={"classes": [{"name": n, "group": "defect"} for n in names]}, headers=ME)
    assert put("healthy seed").status_code == 409
    assert put("broken seed", "Broken  seed").status_code == 422
    assert put("broken seed", "purple stain").status_code == 200
    assert [c["name"] for c in api.get(f"/api/images/{r['added'][0]}").json()["classes"]] == ["broken seed", "purple stain"]


@pytest.mark.skipif(bool(db.URL), reason="SQLite upgrade only")
def test_old_database_is_upgraded(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA", tmp_path)
    con = sqlite3.connect(tmp_path / "seedground.db")
    con.execute("CREATE TABLE datasets(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, created_at REAL NOT NULL)")
    con.execute("INSERT INTO datasets VALUES(1,'Old',0)")
    con.commit()
    con.close()
    with TestClient(app) as c:
        assert len(c.get("/api/datasets").json()[0]["classes"]) == 11


@pytest.mark.parametrize("seed", [1, 6])
def test_detection_finds_every_drawn_seed(seed):
    img, objects = scene(seed)
    found = detect_seeds(np.asarray(img), 12)
    assert len(found) == len(objects)
    assert all(max(iou(truth, f) for f in found) > 0.8 for _, truth in objects)


def test_detection_splits_touching_seeds():
    img = Image.new("RGB", (800, 600), (47, 92, 140))
    d = ImageDraw.Draw(img)
    for box in ([100, 100, 200, 150], [195, 100, 295, 150], [400, 300, 500, 350], [600, 100, 700, 150]):
        d.ellipse(box, fill=(214, 170, 104))
    assert len(detect_seeds(np.asarray(img), 12)) == 4


def test_detection_on_unsuitable_images():
    assert detect_seeds(np.full((300, 400, 3), 120, np.uint8), 12) == []
    rng = np.random.default_rng(0)
    blocks = np.kron(rng.integers(0, 255, (30, 40, 3), np.uint8), np.ones((20, 20, 1), np.uint8))
    with pytest.raises(ValueError):
        detect_seeds(blocks, 12)


def test_detect_endpoint(api):
    ds = api.post("/api/sample", headers=ME).json()["id"]
    imgs = api.get(f"/api/images?dataset_id={ds}").json()
    todo = next(i for i in imgs if i["status"] == "todo")
    assert len(api.post(f"/api/images/{todo['id']}/detect", headers=ME).json()["boxes"]) == 18
    assert api.get(f"/api/images/{todo['id']}").json()["revision"] == todo["revision"]
    assert api.post(f"/api/images/{imgs[0]['id']}/detect", headers=ME).status_code == 409


def test_download_whole_dataset(api, tmp_path):
    ds = api.post("/api/sample", headers=ME).json()["id"]
    r = api.get(f"/api/datasets/{ds}/download")
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert sum(n.startswith("photos/") for n in names) == 9
    assert sum(n.startswith("labelled/") for n in names) == 6  # three samples have no outlines yet
    labels = z.read("labels.csv").decode("utf-8-sig").splitlines()
    assert len(labels) == 1 + 6 * 18
    assert all(("Red" in x) == ("Defect" in x) and ("Blue" in x) == ("Foreign" in x) for x in labels[1:])
    assert "Red" in z.read("README.txt").decode("utf-8-sig")
    assert list((tmp_path / "downloads").iterdir()) == []


def test_download_handles_every_shape_and_same_names(api):
    ds = api.post("/api/datasets", json={"name": "\u0917\u0947\u0939\u0942\u0901"}, headers=ME).json()["id"]
    assert api.get(f"/api/datasets/{ds}/download").status_code == 422
    files = [("files", ("same.png", png())), ("files", ("same.png", png((90, 60)))), ("files", ("big.jpg", png((3000, 2000), "JPEG")))]
    ids = api.post(f"/api/datasets/{ds}/images", files=files, headers=ME).json()["added"]
    for i in ids:
        a = {"texts": [], "regions": [dict(id="a", type="box", label="", coords=[0, 0, 40, 40]), dict(id="b", type="point", label="weed seed", coords=[89, 59]),
                                      dict(id="c", type="polygon", label="broken seed", coords=[10, 10, 50, 10, 30, 50])]}
        assert save(api, i, a, 0).status_code == 200
    z = zipfile.ZipFile(io.BytesIO(api.get(f"/api/datasets/{ds}/download").content))
    assert len({n for n in z.namelist() if n.startswith("labelled/")}) == 3


def test_errors_leave_the_database_usable(api):
    assert api.post("/api/datasets", json={"name": "A"}, headers=ME).status_code == 200
    assert api.post("/api/datasets", json={"name": "A"}, headers=ME).status_code == 409
    assert api.post("/api/datasets/99/images", files=[("files", ("a.png", png()))], headers=ME).status_code == 404
    assert api.get("/api/images/99").status_code == 404
    assert [d["name"] for d in api.get("/api/datasets").json()] == ["A"]
    with pytest.raises(RuntimeError), db.connect() as con:
        con.many([("UPDATE datasets SET name='B'", ())])
        raise RuntimeError
    assert [d["name"] for d in api.get("/api/datasets").json()] == ["A"]


def test_autosave_does_not_flood_history(api):
    _, r = upload(api, png())
    i = r["added"][0]
    save(api, i, ann(), 0)
    d = save(api, i, ann(), 1).json()
    assert [e["action"] for e in d["events"]] == ["edited", "imported"]


@pytest.mark.skipif(not db.URL, reason="Postgres only")
def test_survives_dropped_connections_and_batches_trips(api, monkeypatch):
    api.post("/api/datasets", json={"name": "A"}, headers=ME)
    import psycopg
    with psycopg.connect(db.URL, autocommit=True) as admin:
        admin.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid<>pg_backend_pid() AND backend_type='client backend' AND datname=current_database()")
    assert api.get("/api/datasets").status_code == 200
    _, r = upload(api, png(), name="B")
    trips = []
    real = db.postgres.Connection._send
    monkeypatch.setattr(db.postgres.Connection, "_send", lambda self, *a, **k: (trips.append(1), real(self, *a, **k))[1])
    api.get(f"/api/images/{r['added'][0]}")
    assert len(trips) == 1
    save(api, r["added"][0], ann(), 0)
    assert len(trips) == 3


def test_mixed_batch_reports_each_file(api):
    a, b = png(), png((500, 500))
    ds, r = upload(api, a, b"not an image", a, b)
    assert len(r["added"]) == 2
    assert [(x["filename"], x["reason"]) for x in r["skipped"]] == [("1.png", "not a JPEG, PNG or WebP image"), ("2.png", "already in this dataset")]
    again = api.post(f"/api/datasets/{ds}/images", files=[("files", ("z.png", b))], headers=ME).json()
    assert again == {"added": [], "skipped": [{"filename": "z.png", "reason": "already in this dataset"}]}
    for i, blob in zip(r["added"], (a, b)):
        assert api.get(f"/api/images/{i}/file").content == blob
        assert [e["action"] for e in api.get(f"/api/images/{i}").json()["events"]] == ["imported"]


@pytest.mark.skipif(not db.URL, reason="Postgres only")
def test_upload_trips_do_not_grow_with_the_number_of_photos(api, monkeypatch):
    ds = api.post("/api/datasets", json={"name": "A"}, headers=ME).json()["id"]
    trips = []
    real = db.postgres.Connection._send
    monkeypatch.setattr(db.postgres.Connection, "_send", lambda self, *a, **k: (trips.append(1), real(self, *a, **k))[1])
    files = [("files", (f"{i}.png", png((64, 64)))) for i in range(20)]
    assert len(api.post(f"/api/datasets/{ds}/images", files=files, headers=ME).json()["added"]) == 20
    assert len(trips) == 2  # and one commit


def test_neighbours_stay_inside_the_dataset(api):
    _, a = upload(api, png(), png(), png(), name="A")
    _, b = upload(api, png(), name="B")
    x, y, z = a["added"]
    seen = [api.get(f"/api/images/{i}").json() for i in (x, y, z, b["added"][0])]
    assert [(d["previous"], d["next"], d["position"], d["total"]) for d in seen] == [(None, y, 1, 3), (x, z, 2, 3), (y, None, 3, 3), (None, None, 1, 1)]
