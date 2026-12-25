import hashlib
import io
import json
import tempfile
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import unquote

import numpy as np
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field, FiniteFloat, model_validator
from starlette.background import BackgroundTask
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import auth, backup, bundle, db, export, hosting, sample, storage
from .classes import DEFAULT_CLASSES
from .detect import detect_seeds
from .quality import bounds, image_metrics, norm, run_checks, score

FORMATS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
MAX_BYTES = 40 * 1024 * 1024
EDITABLE = ("todo", "needs_fix")


@asynccontextmanager
async def lifespan(_):
    try:
        hosting.check(auth.enabled())
        db.init()
    except RuntimeError as e:
        print(f"\nSeedGround could not start.\n{e}\n", flush=True)
        raise
    storage.start()
    if not hosting.TEMPORARY:
        backup.start()
    yield
    backup.stop()
    storage.stop()


app = FastAPI(title="SeedGround", lifespan=lifespan, dependencies=[Depends(auth.guard)], docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(auth.public)
app.include_router(auth.router)
# Only answer requests addressed to this computer, or to the web address it is hosted at.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver", *hosting.HOSTS])
app.add_middleware(hosting.Outer)

async def offline(_, e):
    print(f"Database not reachable: {e}", flush=True)
    return JSONResponse({"detail": "Cannot reach the database. Check your internet connection. This page tries again by itself when saving."}, 503)


for error in db.Offline:
    app.add_exception_handler(error, offline)


@app.exception_handler(Exception)
async def unexpected(_, e):
    return JSONResponse({"detail": "Something went wrong in SeedGround. The details are in its terminal window."}, 500)


# A custom header also stops other websites from posting to this API through the browser.
def get_actor(request: Request, x_actor: Annotated[str, Header(min_length=1, max_length=600)]) -> str:
    if request.state.user:  # signed in: the name cannot be chosen by the browser
        return request.state.user["name"]
    name = unquote(x_actor).strip()[:60]  # percent-encoded because headers cannot carry non-Latin text
    if not name:
        raise HTTPException(422, "Set your name in Settings first")
    return name


Actor = Annotated[str, Depends(get_actor)]


class Region(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    type: Literal["box", "polygon", "point"]
    label: str = Field(max_length=120)
    coords: list[FiniteFloat] = Field(max_length=2000)

    @model_validator(mode="after")
    def shape(self):
        n = len(self.coords)
        ok = {"box": n == 4, "point": n == 2, "polygon": n >= 6 and n % 2 == 0}[self.type]
        if not ok:
            raise ValueError(f"wrong number of coordinates for a {self.type}")
        if self.type == "box":
            x1, y1, x2, y2 = self.coords
            self.coords = [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]
        return self


class Link(BaseModel):
    start: int
    end: int
    region_ids: list[str]


class Text(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    kind: Literal["caption", "referring", "qa", "negative"]
    text: str = Field(max_length=4000)
    answer: str = Field("", max_length=4000)
    region_ids: list[str] = []
    links: list[Link] = []


class Annotation(BaseModel):
    regions: list[Region] = Field(max_length=2000)
    texts: list[Text] = Field(max_length=200)

    @model_validator(mode="after")
    def unique(self):
        for items in (self.regions, self.texts):
            if len({x.id for x in items}) != len(items):
                raise ValueError("duplicate ids")
        return self


class SaveBody(BaseModel):
    revision: int
    annotation: Annotation


class ActionBody(BaseModel):
    action: Literal["submit", "approve", "reject", "reopen"]
    revision: int
    reason: str = Field("", max_length=500)


class NameBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class SeedClass(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r"^\S(.*\S)?$")
    group: Literal["healthy", "defect", "foreign"]


class DatasetBody(NameBody):
    crop: str = Field("", max_length=60)


class ClassesBody(BaseModel):
    classes: list[SeedClass] = Field(min_length=1, max_length=60)

    @model_validator(mode="after")
    def unique(self):
        if len({norm(c.name) for c in self.classes}) != len(self.classes):
            raise ValueError("two classes have the same name")
        return self


class ReleaseBody(BaseModel):
    dataset_id: int
    coords: Literal["absolute", "norm1000"]


class SettingsBody(BaseModel):
    min_side: int = Field(ge=1, le=10000)
    min_blur: float = Field(ge=0, le=10000)
    dup_distance: int = Field(ge=0, le=20)
    min_box_side: int = Field(ge=1, le=1000)
    dup_region_iou: float = Field(ge=0.1, le=1)


CLASSES = ("SELECT id, classes FROM datasets", ())


def one_image(image_id):
    return ("SELECT * FROM images WHERE id=?", (image_id,))


def first(rows, what="Image"):
    if not rows:
        raise HTTPException(404, f"{what} not found")
    return rows[0]


def near_duplicates(peers, distance):
    """Returns a function giving the file names in the same dataset that look nearly identical to a row."""
    groups = {}
    for p in peers:
        groups.setdefault(p["dataset_id"], []).append(p)
    hashes = {d: np.array([int(p["phash"], 16) for p in ps], dtype=np.uint64) for d, ps in groups.items()}

    def near(row):
        d = row["dataset_id"]
        close = np.flatnonzero(np.bitwise_count(hashes[d] ^ np.uint64(int(row["phash"], 16))) <= distance)
        return [groups[d][i]["filename"] for i in close if groups[d][i]["id"] != row["id"]]
    return near


def class_lists(rows):
    return {d["id"]: json.loads(d["classes"]) for d in rows}


def assess(row, near, settings, classes):
    return run_checks(row, json.loads(row["annotation"]), settings, near(row),
                      [c["name"] for c in classes[row["dataset_id"]]])


def summary(row, checks):
    ann = json.loads(row["annotation"])
    keys = ("id", "dataset_id", "filename", "width", "height", "status", "reject_reason", "revision",
            "annotated_by", "reviewed_by", "updated_at", "source", "licence", "lot")
    return {**{k: row[k] for k in keys}, "regions": len(ann["regions"]), "texts": len(ann["texts"]),
            "fails": sum(c["severity"] == "fail" for c in checks), "warns": sum(c["severity"] == "warn" for c in checks),
            "score": score(checks) if ann["regions"] or ann["texts"] else None,
            "provisional": row["status"] == "gold" and row["annotated_by"] == row["reviewed_by"]}


def prepare_image(filename, blob, digest):
    """Returns what is stored about a photo. Raises ValueError with a user-facing reason if it cannot be imported."""
    try:
        img = Image.open(io.BytesIO(blob))
        fmt = img.format
        if fmt not in FORMATS:
            raise ValueError("not a JPEG, PNG or WebP image")
        rotated = img.getexif().get(0x0112, 1) != 1
        img.load()
    except UnidentifiedImageError:
        raise ValueError("not a JPEG, PNG or WebP image") from None
    except ValueError:
        raise
    except Exception:
        raise ValueError("damaged or unreadable image") from None
    if rotated:
        # Bake the camera rotation in, so stored pixels match what the annotator sees.
        img = ImageOps.exif_transpose(img)
        buf = io.BytesIO()
        img.save(buf, fmt, **({"quality": 95} if fmt != "PNG" else {}))
        blob = buf.getvalue()
    blur, phash = image_metrics(np.asarray(img.convert("RGB")))
    return {"filename": Path(filename or "image").name[:200], "ext": FORMATS[fmt], "width": img.width, "height": img.height,
            "sha256": digest, "phash": phash, "blur": blur, "blob": blob}


def store_images(con, dataset_id, photos, source, licence, actor):
    """Saves prepared photos in one trip. Returns their ids, with None for any already in the dataset."""
    queries = []
    for p in photos:
        queries += [
            ("INSERT INTO images(dataset_id,filename,ext,width,height,sha256,phash,blur,source,licence,lot,updated_at)"
             " VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(dataset_id,sha256) DO NOTHING RETURNING id",
             (dataset_id, p["filename"], p["ext"], p["width"], p["height"], p["sha256"], p["phash"], p["blur"], source, licence, p["lot"], time.time())),
            ("INSERT INTO events(image_id,actor,action,detail,at) SELECT id, ?, 'imported', '', ? FROM images WHERE dataset_id=? AND sha256=?"
             " AND NOT EXISTS (SELECT 1 FROM events WHERE image_id=images.id)", (actor, time.time(), dataset_id, p["sha256"]))]
    ids = [rows[0][0] if rows else None for rows in con.many(queries)[::2]]
    for i, p in zip(ids, photos):
        if i is not None:
            for ext in FORMATS.values():  # left behind if an earlier import was undone
                (db.DATA / "images" / f"{i}{ext}").unlink(missing_ok=True)
            (db.DATA / "images" / f"{i}{p['ext']}").write_bytes(p["blob"])
    return ids


def keep_photos(ids):
    """Copies new photos to Supabase: in the background, or before answering if the files here do not last."""
    if not hosting.TEMPORARY:
        return storage.wake()
    try:
        storage.sync(storage.KEY, only=set(ids))
    except Exception as e:
        print(f"Import undone, because the photos could not be stored: {e}", flush=True)
        rows = db.read((f"SELECT i.id, i.ext, i.filename, i.dataset_id, d.name AS dataset FROM images i JOIN datasets d ON d.id=i.dataset_id"
                        f" WHERE i.id IN ({marks(ids)})", ids))[0]
        with db.connect() as con:
            con.finish([*storage.trash(rows), (f"DELETE FROM images WHERE id IN ({marks(ids)})", ids)])
        forget_files(rows)
        raise HTTPException(503, "These photos could not be stored in Supabase, so they were not added. Try again.") from None


@app.get("/api/datasets")
def list_datasets():
    rows, tallies = db.read(("SELECT * FROM datasets ORDER BY created_at DESC, id DESC", ()),
                            ("SELECT dataset_id, status, COUNT(*) AS n, MIN(id) AS cover FROM images GROUP BY dataset_id, status", ()))
    out = []
    for d in rows:
        mine = [t for t in tallies if t["dataset_id"] == d["id"]]
        out.append({**dict(d), "classes": json.loads(d["classes"]), "counts": {t["status"]: t["n"] for t in mine},
                    "total": sum(t["n"] for t in mine), "cover": min((t["cover"] for t in mine), default=None)})
    return out


@app.post("/api/datasets")
def create_dataset(body: DatasetBody, actor: Actor):
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "Enter a name")
    with db.connect() as con:
        try:
            [[row]] = con.finish([("INSERT INTO datasets(name,crop,classes,created_at) VALUES(?,?,?,?) RETURNING id",
                                   (name, body.crop.strip(), json.dumps(DEFAULT_CLASSES), time.time()))])
        except db.IntegrityError:
            raise HTTPException(409, "A dataset with this name already exists") from None
        return {"id": row[0], "name": name}


@app.put("/api/datasets/{dataset_id}/classes")
def save_classes(dataset_id: int, body: ClassesBody, actor: Actor):
    names = {c.name for c in body.classes}
    with db.connect() as con:
        found, images = con.many([("SELECT classes FROM datasets WHERE id=?", (dataset_id,)),
                                  ("SELECT annotation FROM images WHERE dataset_id=?", (dataset_id,))])
        old = {c["name"] for c in json.loads(first(found, "Dataset")["classes"])}
        used = Counter(g["label"] for r in images
                       for g in json.loads(r["annotation"])["regions"] if g["label"])
        lost = [n for n in used if n in old and n not in names]
        if lost:
            raise HTTPException(409, f"“{lost[0]}” is used by {used[lost[0]]} region(s). Change those before removing or renaming it.")
        con.finish([("UPDATE datasets SET classes=? WHERE id=?", (json.dumps([c.model_dump() for c in body.classes]), dataset_id))])
    return {"ok": True}


@app.get("/api/datasets/{dataset_id}/download")
def download_dataset(dataset_id: int):
    found, rows = db.read(("SELECT * FROM datasets WHERE id=?", (dataset_id,)),
                          ("SELECT * FROM images WHERE dataset_id=? ORDER BY id", (dataset_id,)))
    ds = first(found, "Dataset")
    if not rows:
        raise HTTPException(422, "This dataset has no images yet")
    storage.ensure(rows)
    folder = db.DATA / "downloads"
    folder.mkdir(exist_ok=True)
    for old in folder.glob("*.zip"):  # left behind if a download was cancelled
        if time.time() - old.stat().st_mtime > 3600:
            old.unlink(missing_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".zip", delete=False) as f:
        path = Path(f.name)
    try:
        bundle.build(path, ds, rows)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return FileResponse(path, media_type="application/zip", filename=f"{ds['name']}.zip",
                        background=BackgroundTask(path.unlink, missing_ok=True))


@app.post("/api/datasets/{dataset_id}/images")
def upload(dataset_id: int, actor: Actor, files: list[UploadFile] = File(...),
           source: str = Form("", max_length=300), licence: str = Form("", max_length=120), lot: str = Form("", max_length=80)):
    def load(f):
        blob = f.file.read(MAX_BYTES + 1)
        return blob, hashlib.sha256(blob).hexdigest()

    def prepare(f, loaded):
        blob, digest = loaded
        if len(blob) > MAX_BYTES:
            return "larger than 40 MB"
        if digest in known:
            return "already in this dataset"
        try:
            return {**prepare_image(f.filename, blob, digest), "lot": lot.strip()}
        except ValueError as e:
            return str(e)

    with ThreadPoolExecutor(hosting.THREADS) as threads:
        loaded = list(threads.map(load, files))
        digests = [digest for _, digest in loaded]
        found, copies = db.read(("SELECT 1 FROM datasets WHERE id=?", (dataset_id,)),
                                (f"SELECT sha256 FROM images WHERE dataset_id=? AND sha256 IN ({','.join('?' * len(digests))})", (dataset_id, *digests)))
        first(found, "Dataset")
        known = {r["sha256"] for r in copies}
        results = list(threads.map(prepare, files, loaded))
    photos = [r for r in results if isinstance(r, dict)]
    ids = []
    if photos:
        with db.connect() as con:
            ids = store_images(con, dataset_id, photos, source.strip(), licence.strip(), actor)
        if any(i is not None for i in ids):
            keep_photos([i for i in ids if i is not None])
    left = iter(ids)
    reasons = [r if isinstance(r, str) else "already in this dataset" if next(left) is None else "" for r in results]
    return {"added": [i for i in ids if i is not None],
            "skipped": [{"filename": f.filename, "reason": why} for f, why in zip(files, reasons) if why]}


@app.post("/api/sample")
def load_sample(actor: Actor):
    with db.connect() as con:
        if con.execute("SELECT 1 FROM datasets WHERE name='Sample wheat seeds'").fetchone():
            raise HTTPException(409, "The sample dataset is already loaded")
        ds = con.execute("INSERT INTO datasets(name,crop,classes,created_at) VALUES('Sample wheat seeds','Wheat',?,?) RETURNING id",
                         (json.dumps(DEFAULT_CLASSES), time.time())).fetchone()[0]
        items = list(sample.samples())
        photos = [{**prepare_image(name, blob, hashlib.sha256(blob).hexdigest()), "lot": lot} for name, blob, lot, _, _ in items]
        queries = []
        for i, (_, _, _, ann, status) in zip(store_images(con, ds, photos, "Generated by SeedGround", "CC0", actor), items):
            if ann:
                queries += [
                    ("UPDATE images SET annotation=?, status=?, revision=1, annotated_by='Sample annotator', reviewed_by=?, reject_reason=? WHERE id=?",
                     (json.dumps(ann), status, "Sample reviewer" if status != "in_review" else "",
                      "One healthy seed is missing from “healthy seeds”" if status == "needs_fix" else "", i)),
                    db.log(i, "Sample data", f"loaded as {status}")]
        con.finish(queries)
    keep_photos([r["id"] for r in db.read(("SELECT id FROM images WHERE dataset_id=?", (ds,)))[0]])
    return {"id": ds}


@app.get("/api/images")
def list_images(dataset_id: int | None = None, status: str | None = None, q: str = ""):
    saved, rows, classes = db.read(db.SETTINGS, ("SELECT * FROM images ORDER BY id", ()), CLASSES)
    settings, classes = db.merge_settings(saved), class_lists(classes)
    near = near_duplicates(rows, settings["dup_distance"])
    out = []
    needle = q.strip().lower()
    for r in rows:
        if dataset_id is not None and r["dataset_id"] != dataset_id or status and r["status"] != status:
            continue
        if needle:
            ann = json.loads(r["annotation"])
            hay = [r["filename"], r["lot"], *(x["label"] for x in ann["regions"]), *(t["text"] for t in ann["texts"])]
            if not any(needle in h.lower() for h in hay):
                continue
        out.append(summary(r, assess(r, near, settings, classes)))
    return out


def detail_queries(image_id):
    return [one_image(image_id),
            ("SELECT id,dataset_id,filename,phash,status FROM images WHERE dataset_id=(SELECT dataset_id FROM images WHERE id=?)", (image_id,)),
            CLASSES, db.SETTINGS,
            ("SELECT actor,action,detail,at FROM events WHERE image_id=? ORDER BY id DESC LIMIT 30", (image_id,))]


def detail(results):
    rows, peers, classes, saved, events = results
    row, classes = first(rows), class_lists(classes)
    settings = db.merge_settings(saved)
    checks = assess(row, near_duplicates(peers, settings["dup_distance"]), settings, classes)
    ids = sorted(p["id"] for p in peers)  # the order of the dataset page
    at = ids.index(row["id"])
    unfinished = {p["id"] for p in peers if p["status"] in EDITABLE} - {row["id"]}
    return {**summary(row, checks), "annotation": json.loads(row["annotation"]), "checks": checks,
            "position": at + 1, "total": len(ids), "previous": ids[at - 1] if at else None, "next": ids[at + 1] if at + 1 < len(ids) else None,
            "next_open": next((i for i in ids[at + 1:] + ids[:at] if i in unfinished), None),
            "classes": classes[row["dataset_id"]], "events": [dict(e) for e in events]}


@app.get("/api/images/{image_id}")
def get_image(image_id: int):
    return detail(db.read(*detail_queries(image_id)))


@app.get("/api/images/{image_id}/file")
def image_file(image_id: int):
    # Found by file name: a page of thumbnails should not have to ask a distant database about each one.
    path = next((p for p in (db.DATA / "images" / f"{image_id}{ext}" for ext in FORMATS.values()) if p.exists()), None)
    if not path:
        if not storage.enabled():
            raise HTTPException(404, "Image file is missing from the data folder")
        storage.ensure(db.read(("SELECT id, ext FROM images WHERE id=?", (image_id,)))[0])
        # Looked up again, because the background copy may have fetched it meanwhile.
        path = next((p for p in (db.DATA / "images" / f"{image_id}{ext}" for ext in FORMATS.values()) if p.exists()), None)
        if not path:
            raise HTTPException(404, "Image file is missing here and from Supabase Storage")
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@app.post("/api/images/{image_id}/detect")
def detect(image_id: int, actor: Actor):
    """Suggests boxes only. Nothing is saved until the annotator's document is."""
    rows, saved = db.read(one_image(image_id), db.SETTINGS)
    row = first(rows)
    if row["status"] not in EDITABLE:
        raise HTTPException(409, "Reopen this sample before editing it")
    min_side, path = db.merge_settings(saved)["min_box_side"], db.image_path(row)
    storage.ensure([row])
    if not path.exists():
        raise HTTPException(404, "Image file is missing from the data folder")
    with Image.open(path) as img:
        rgb = np.asarray(img.convert("RGB"))
    try:
        boxes = detect_seeds(rgb, min_side)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    with db.connect() as con:
        con.finish([db.log(image_id, actor, "ran seed detection", f"{len(boxes)} found")])
    return {"boxes": boxes}


class IdsBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)


class LotsBody(BaseModel):
    ids: list[int] | None = Field(None, max_length=5000)  # none means the whole dataset
    lot: str | None = Field(None, max_length=80)  # none means the ending of each file name


class BulkDetectBody(BaseModel):
    after: int = 0
    label: str = ""


def marks(values):
    return ",".join("?" * len(values))


def forget_files(rows):
    for r in rows:
        db.image_path(r).unlink(missing_ok=True)
    storage.wake()


@app.post("/api/images/delete", dependencies=[Depends(auth.admin)])
def delete_images(body: IdsBody, actor: Actor):
    with db.connect() as con:
        [rows] = con.many([(f"SELECT i.id, i.ext, i.filename, i.dataset_id, d.name AS dataset FROM images i JOIN datasets d ON d.id=i.dataset_id"
                            f" WHERE i.id IN ({marks(body.ids)})", body.ids)])
        con.finish([*storage.trash(rows), (f"DELETE FROM images WHERE id IN ({marks(body.ids)})", body.ids)])
    forget_files(rows)
    print(f"{actor} deleted {len(rows)} image(s)", flush=True)
    return {"deleted": len(rows)}


@app.post("/api/datasets/{dataset_id}/delete", dependencies=[Depends(auth.admin)])
def delete_dataset(dataset_id: int, body: NameBody, actor: Actor):
    """The name must be repeated, so a wrong id cannot delete anything."""
    with db.connect() as con:
        found, rows, releases = con.many([
            ("SELECT name FROM datasets WHERE id=?", (dataset_id,)),
            ("SELECT i.id, i.ext, i.filename, i.dataset_id, d.name AS dataset FROM images i JOIN datasets d ON d.id=i.dataset_id WHERE d.id=?", (dataset_id,)),
            ("SELECT id FROM releases WHERE dataset_id=?", (dataset_id,))])
        if first(found, "Dataset")["name"] != body.name:
            raise HTTPException(422, "The name does not match")
        con.finish([*storage.trash(rows, releases), ("DELETE FROM datasets WHERE id=?", (dataset_id,))])
    forget_files(rows)
    for r in releases:
        (db.DATA / "releases" / f"{r['id']}.zip").unlink(missing_ok=True)
    print(f"{actor} deleted dataset {body.name} with {len(rows)} image(s)", flush=True)
    return {"deleted": len(rows)}


def name_ending(filename):
    """'A1' for 00000_A1.jpg: photos that share an ending usually show the same seed."""
    stem = Path(filename).stem
    return stem.rsplit("_", 1)[1].strip()[:80] if "_" in stem else ""


@app.post("/api/datasets/{dataset_id}/lots")
def set_lots(dataset_id: int, body: LotsBody, actor: Actor):
    with db.connect() as con:
        [rows] = con.many([("SELECT id, filename FROM images WHERE dataset_id=?", (dataset_id,))])
        wanted = rows if body.ids is None else [r for r in rows if r["id"] in set(body.ids)]
        lots = {}
        for r in wanted:
            lot = name_ending(r["filename"]) if body.lot is None else body.lot.strip()
            if lot or body.lot is not None:
                lots.setdefault(lot, []).append(r["id"])
        con.finish([(f"UPDATE images SET lot=? WHERE id IN ({marks(ids)})", (lot, *ids)) for lot, ids in lots.items()])
    return {"changed": sum(map(len, lots.values())), "lots": len(lots)}


@app.get("/api/datasets/{dataset_id}/splits")
def preview_splits(dataset_id: int, gold: bool = False):
    """How a release would divide this dataset, and whether file names suggest better lots."""
    rows, saved = db.read(("SELECT id, filename, lot, phash, sha256, status FROM images WHERE dataset_id=?", (dataset_id,)), db.SETTINGS)
    rows = [r for r in rows if r["status"] == "gold" or not gold]
    counts = Counter(export.assign_splits(rows, db.merge_settings(saved)["dup_distance"]).values())
    endings = Counter(name_ending(r["filename"]) for r in rows)
    named = endings.pop("", 0) == 0 and len(endings) >= 3 and max(endings.values()) > 1
    return {**{s: counts[s] for s in export.SPLITS}, "images": len(rows), "lots": len({r["lot"].lower() for r in rows if r["lot"]}),
            "name_lots": len(endings) if named else 0}


@app.post("/api/datasets/{dataset_id}/detect")
def detect_many(dataset_id: int, body: BulkDetectBody, actor: Actor):
    """Outlines seeds in the next images nobody has started. Call again with `next` until it is null."""
    found, rows, saved = db.read(
        ("SELECT classes FROM datasets WHERE id=?", (dataset_id,)),
        ("SELECT id, ext, revision, annotation FROM images WHERE dataset_id=? AND status='todo' AND id>? ORDER BY id LIMIT 24", (dataset_id, body.after)), db.SETTINGS)
    if body.label and body.label not in {c["name"] for c in json.loads(first(found, "Dataset")["classes"])}:
        raise HTTPException(422, "Choose a class from this dataset")
    first(found, "Dataset")
    min_side = db.merge_settings(saved)["min_box_side"]

    storage.ensure(rows)

    def run(r):
        ann = json.loads(r["annotation"])
        if ann["regions"] or ann["texts"]:
            return None
        try:
            with Image.open(db.image_path(r)) as img:
                return detect_seeds(np.asarray(img.convert("RGB")), min_side)
        except (ValueError, OSError):
            return []
    with ThreadPoolExecutor(hosting.THREADS) as threads:
        results = [(r, boxes) for r, boxes in zip(rows, threads.map(run, rows)) if boxes is not None]
    done = [(r, boxes) for r, boxes in results if boxes]
    queries = []
    for r, boxes in done:
        ann = {"regions": [{"id": uuid.uuid4().hex[:8], "type": "box", "label": body.label, "coords": b} for b in boxes], "texts": []}
        # The revision check leaves alone anything somebody started meanwhile.
        queries += [("UPDATE images SET annotation=?, revision=revision+1, annotated_by=?, updated_at=? WHERE id=? AND revision=? AND status='todo'",
                     (json.dumps(ann), actor, time.time(), r["id"], r["revision"])),
                    db.log(r["id"], actor, "ran seed detection", f"{len(boxes)} found")]
    if queries:
        with db.connect() as con:
            con.finish(queries)
    return {"outlined": len(done), "seeds": sum(len(b) for _, b in done), "skipped": len(results) - len(done),
            "next": rows[-1]["id"] if len(rows) == 24 else None}


@app.get("/api/health")
def health():
    db.read(("SELECT 1", ()))
    return {"database": "Supabase" if storage.project() else "Postgres" if db.URL else "This computer",
            "photo_copies": storage.enabled(), "photos_waiting": len(storage.missing()) if storage.enabled() else 0, "last_backup": backup.latest(), "backups": not hosting.TEMPORARY}


def check_revision(row, revision):
    if row["revision"] != revision:
        raise HTTPException(409, "This sample changed somewhere else. Reload it to continue.")


@app.put("/api/images/{image_id}/annotation")
def save_annotation(image_id: int, body: SaveBody, actor: Actor):
    with db.connect() as con:
        [rows] = con.many([one_image(image_id)])
        row = first(rows)
        if row["status"] not in EDITABLE:
            raise HTTPException(409, "Reopen this sample before editing it")
        check_revision(row, body.revision)
        return detail(con.finish([
            ("UPDATE images SET annotation=?, revision=revision+1, annotated_by=?, updated_at=? WHERE id=?",
             (body.annotation.model_dump_json(), actor, time.time(), image_id)),
            # Autosave would otherwise flood the history, so skip this when the latest entry says the same.
            ("INSERT INTO events(image_id,actor,action,detail,at) SELECT id, ?, 'edited', '', ? FROM images WHERE id=? AND NOT EXISTS ("
             "SELECT 1 FROM events WHERE id=(SELECT MAX(id) FROM events WHERE image_id=?) AND actor=? AND action='edited')",
             (actor, time.time(), image_id, image_id, actor)),
            *detail_queries(image_id)])[2:])


@app.post("/api/images/{image_id}/action")
def act(image_id: int, body: ActionBody, actor: Actor):
    with db.connect() as con:
        row = detail(con.many(detail_queries(image_id)))
        check_revision(row, body.revision)
        allowed = {"submit": EDITABLE, "approve": ("in_review",), "reject": ("in_review",), "reopen": ("in_review", "gold")}
        if row["status"] not in allowed[body.action]:
            raise HTTPException(409, f"Cannot {body.action} a sample with status {row['status']}")
        if body.action in ("submit", "approve"):
            fails = [c for c in row["checks"] if c["severity"] == "fail"]
            if fails:
                raise HTTPException(422, f"Fix {len(fails)} failed check(s) first: {fails[0]['message']}")
        reason = body.reason.strip()
        if body.action == "reject" and not reason:
            raise HTTPException(422, "Say what needs fixing")
        status = {"submit": "in_review", "approve": "gold", "reject": "needs_fix", "reopen": "todo"}[body.action]
        return detail(con.finish([
            ("UPDATE images SET status=?, reject_reason=?, reviewed_by=?, revision=revision+1, updated_at=? WHERE id=?",
             (status, reason if body.action == "reject" else "", actor if body.action in ("approve", "reject") else "", time.time(), image_id)),
            db.log(image_id, actor, {"submit": "submitted", "approve": "approved", "reject": "rejected", "reopen": "reopened"}[body.action], reason),
            *detail_queries(image_id)])[2:])


@app.get("/api/insights")
def insights(dataset_id: int | None = None):
    saved, rows, classes = db.read(
        db.SETTINGS, ("SELECT * FROM images" + (" WHERE dataset_id=?" if dataset_id else ""), (dataset_id,) if dataset_id else ()), CLASSES)
    settings, classes = db.merge_settings(saved), class_lists(classes)
    group_of = {(d, c["name"]): c["group"] for d, cs in classes.items() for c in cs}
    near = near_duplicates(rows, settings["dup_distance"])
    groups = Counter()
    labels, kinds, issues = Counter(), Counter(), Counter()
    sizes = [0] * 5
    heat = [[0] * 12 for _ in range(8)]
    for r in rows:
        ann = json.loads(r["annotation"])
        for t in ann["texts"]:
            kinds[t["kind"]] += 1
        for g in ann["regions"]:
            labels[g["label"] or "(no class)"] += 1
            groups[group_of.get((r["dataset_id"], g["label"]), "unclassified")] += 1
            x1, y1, x2, y2 = bounds(g)
            cx, cy = (x1 + x2) / 2 / r["width"], (y1 + y2) / 2 / r["height"]
            heat[min(7, max(0, int(cy * 8)))][min(11, max(0, int(cx * 12)))] += 1
            if g["type"] != "point":
                share = (x2 - x1) * (y2 - y1) / (r["width"] * r["height"])
                sizes[sum(share >= edge for edge in (0.001, 0.005, 0.01, 0.05))] += 1
        if ann["regions"] or ann["texts"]:  # untouched images would only report "nothing drawn yet"
            issues.update({c["code"] for c in assess(r, near, settings, classes)})
    return {"images": len(rows), "labels": labels.most_common(12), "label_count": len(labels), "kinds": dict(kinds), "groups": dict(groups),
            "sizes": sizes, "heat": heat, "issues": issues.most_common(8)}


@app.get("/api/releases")
def list_releases():
    [rows] = db.read(("SELECT r.*, d.name AS dataset FROM releases r JOIN datasets d ON d.id=r.dataset_id ORDER BY r.id DESC", ()))
    return [{**dict(r), "counts": json.loads(r["counts"])} for r in rows]


@app.post("/api/releases")
def create_release(body: ReleaseBody, actor: Actor, later: BackgroundTasks):
    # Before the transaction: fetching photos can take a while and reads the database itself.
    storage.ensure(db.read(("SELECT id, ext FROM images WHERE dataset_id=? AND status='gold'", (body.dataset_id,)))[0])
    with db.connect() as con:
        found, saved, peers, [[version]] = con.many([
            ("SELECT * FROM datasets WHERE id=?", (body.dataset_id,)), db.SETTINGS,
            ("SELECT * FROM images WHERE dataset_id=?", (body.dataset_id,)),
            ("SELECT COALESCE(MAX(version),0)+1 FROM releases WHERE dataset_id=?", (body.dataset_id,))])
        ds, settings = first(found, "Dataset"), db.merge_settings(saved)
        gold = [r for r in peers if r["status"] == "gold"]
        if not gold:
            raise HTTPException(422, "This dataset has no Gold samples yet")
        near = near_duplicates(peers, settings["dup_distance"])
        # Settings may have become stricter since approval.
        stale = [r["filename"] for r in gold if any(c["severity"] == "fail" for c in assess(r, near, settings, class_lists([ds])))]
        if stale:
            raise HTTPException(422, f"{len(stale)} Gold sample(s) fail the current checks: {', '.join(stale[:3])}. Reopen and fix them first.")
        rid = con.execute("INSERT INTO releases(dataset_id,version,coords,counts,created_at) VALUES(?,?,?,'{}',?) RETURNING id",
                          (ds["id"], version, body.coords, time.time())).fetchone()[0]
        path = db.DATA / "releases" / f"{rid}.zip"
        counts = export.build(path, ds, version, gold, body.coords, settings, time.strftime("%Y-%m-%d"))
        if hosting.TEMPORARY:
            keep_export(rid, path)  # an error here undoes the release
        con.finish([("UPDATE releases SET counts=? WHERE id=?", (json.dumps(counts), rid))])
        if storage.enabled() and not hosting.TEMPORARY:
            later.add_task(keep_export, rid, path)
        return {"id": rid, "version": version, "counts": counts}


def keep_export(release_id, path):
    try:
        if not storage.save_export(release_id, path):
            print("This export is too large to keep in Supabase Storage. Download it now.", flush=True)
    except Exception as e:
        print(f"Export not copied to Supabase Storage: {e}", flush=True)
        if hosting.TEMPORARY:
            raise HTTPException(503, "The export could not be stored in Supabase, so it was not created. Try again.") from None


@app.get("/api/releases/{release_id}/download")
def download(release_id: int):
    [rows] = db.read(("SELECT r.version, d.name FROM releases r JOIN datasets d ON d.id=r.dataset_id WHERE r.id=?", (release_id,)))
    r = first(rows, "Release")
    path = db.DATA / "releases" / f"{release_id}.zip"
    if not path.exists() and not (storage.enabled() and storage.fetch_export(release_id, path)):
        raise HTTPException(404, "This export file is no longer stored. Export the dataset again.")
    return FileResponse(path, media_type="application/zip", filename=f"{r['name']} v{r['version']}.zip")


@app.get("/api/settings")
def read_settings():
    return db.merge_settings(db.read(db.SETTINGS)[0])


@app.put("/api/settings", dependencies=[Depends(auth.admin)])
def write_settings(body: SettingsBody, actor: Actor):
    with db.connect() as con:
        return db.merge_settings(con.finish([
            *(("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, json.dumps(v)))
              for k, v in body.model_dump().items()), db.SETTINGS])[-1])


DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
