"""Copies photos to a private Supabase Storage bucket in the background. The app itself keeps using the files in data/.
On a server without a disk this bucket is the only lasting place, so there the app waits for the copy.

Run from the backend folder to add or change the key:  python -m seedground.storage
"""
import os
import re
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from getpass import getpass
from urllib.parse import quote

import httpx

from . import db, hosting

BUCKET = "seedground"
KEY = os.environ.get("SEEDGROUND_STORAGE_KEY", "")
TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
RETRY_SECONDS = 60
MAX_EXPORT = 50 * 1000 * 1000  # largest file Supabase's free plan stores


class StorageError(Exception):
    """Carries a user-facing reason."""


def project():
    """The Supabase project id, taken from the connection string. Empty for any other database."""
    m = re.search(r"@db\.(\w+)\.supabase\.co", db.URL) or re.search(r"//postgres\.(\w+):.*@[^@]*\.supabase\.com", db.URL)
    return m[1] if m else ""


def has_key():
    return bool(KEY and project())


def enabled():
    return has_key()


def object_name(row):
    """Such as akbar-2/10-00000_A1.jpg. The ids keep names unique; Storage rejects many other characters."""
    def clean(s):
        return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-.")[:80]
    stem = clean(row["filename"].rsplit(".", 1)[0])
    return f"{clean(row['dataset']) or 'dataset'}-{row['dataset_id']}/{row['id']}{'-' + stem if stem else ''}{row['ext']}"


def client(key, service="storage"):
    # New keys are not tokens, so Supabase wants them in "apikey" only. Older service_role keys need both headers.
    headers = {"apikey": key} if key.startswith("sb_") else {"apikey": key, "Authorization": f"Bearer {key}"}
    return httpx.Client(base_url=f"https://{project()}.supabase.co/{service}/v1", headers=headers, timeout=60 if service == "storage" else 15)


def _check(res):
    if res.is_success:
        return
    text = res.text[:300]
    if "already exists" in text:
        return
    if res.status_code in (401, 403) or '"403"' in text or "Unauthorized" in text or "row-level security" in text:
        raise StorageError("Supabase rejected the key. It must be a secret key (sb_secret_...) of this project.")
    raise StorageError(f"Supabase Storage answered {res.status_code}: {text}")


def make_bucket(c):
    _check(c.post("/bucket", json={"id": BUCKET, "name": BUCKET, "public": False}))


PHOTOS = ("SELECT i.id, i.ext, i.filename, i.dataset_id, d.name AS dataset FROM images i JOIN datasets d ON d.id=i.dataset_id ORDER BY i.id", ())


def missing():
    """Photos that are not in the bucket yet."""
    rows, stored = db.read(PHOTOS, ("SELECT name FROM storage.objects WHERE bucket_id=?", (BUCKET,)))
    have = {r["name"] for r in stored}
    return [r for r in rows if object_name(r) not in have]


def sync(key, progress=lambda done, total: None, only=None):
    """Copies every missing photo, or only the given ids, and returns how many were copied."""
    rows = [r for r in missing() if (only is None or r["id"] in only) and db.image_path(r).exists()]
    if not rows:
        return 0
    with client(key) as c:
        make_bucket(c)

        def send(r):
            _check(c.post(f"/object/{BUCKET}/{quote(object_name(r))}", content=db.image_path(r).read_bytes(),
                          headers={"Content-Type": TYPES[r["ext"]]}))
        with ThreadPoolExecutor(4) as threads:
            jobs = [threads.submit(send, r) for r in rows]
            try:
                for n, job in enumerate(jobs, 1):
                    job.result()
                    progress(n, len(rows))
            except BaseException:
                threads.shutdown(cancel_futures=True)
                raise
    return len(rows)


def restore(key, rows):
    """Downloads photos that are missing on this computer, for example after moving to a new one."""
    def fetch(r):
        path = db.image_path(r)
        if path.exists():
            return 0
        res = c.get(f"/object/{BUCKET}/{quote(object_name(r))}")
        if not res.is_success:
            return 0
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.part")  # two requests may fetch the same photo
        tmp.write_bytes(res.content)
        tmp.replace(path)
        return 1
    with client(key) as c, ThreadPoolExecutor(4) as threads:
        return sum(threads.map(fetch, rows))


def absent():
    """Photos that have a record but no file on this computer."""
    [rows] = db.read(PHOTOS)
    return [r for r in rows if not db.image_path(r).exists()]


def ensure(rows):
    """Fetches the photos of these rows that were uploaded somewhere else, before their files are used."""
    lost = {r["id"] for r in rows if not db.image_path(r).exists()}
    if lost and enabled():
        [found] = db.read((PHOTOS[0].replace("ORDER", f"WHERE i.id IN ({','.join('?' * len(lost))}) ORDER"), tuple(lost)))
        restore(KEY, found)


def export_name(release_id):
    return f"exports/{release_id}.zip"


def save_export(release_id, path):
    """Returns False if the file is too large to be kept."""
    if path.stat().st_size > MAX_EXPORT:
        return False
    with client(KEY) as c:
        make_bucket(c)
        _check(c.post(f"/object/{BUCKET}/{export_name(release_id)}", content=path.read_bytes(),
                      headers={"Content-Type": "application/zip", "x-upsert": "true"}))
    return True


def fetch_export(release_id, path):
    with client(KEY) as c:
        res = c.get(f"/object/{BUCKET}/{export_name(release_id)}")
    if res.is_success:
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.part")
        tmp.write_bytes(res.content)
        tmp.replace(path)
    return res.is_success


def trash(rows, releases=()):
    """Queries that remember which copies to delete, so an interrupted connection cannot leave them behind."""
    names = [*map(object_name, rows), *(export_name(r["id"]) for r in releases)]
    return [("INSERT INTO trash(name) VALUES(?) ON CONFLICT(name) DO NOTHING", (n,)) for n in names] if enabled() else []


def empty_trash(key):
    [rows] = db.read(("SELECT name FROM trash", ()))
    names = [r["name"] for r in rows]
    if names:
        with client(key) as c:
            for i in range(0, len(names), 500):
                _check(c.request("DELETE", f"/object/{BUCKET}", json={"prefixes": names[i:i + 500]}))
        with db.connect() as con:
            con.finish([(f"DELETE FROM trash WHERE name IN ({','.join('?' * len(names))})", names)])
    return len(names)


_wake, _stop = threading.Event(), threading.Event()


def wake():
    """Call after photos were added or deleted."""
    _wake.set()


def _run():
    while not _stop.is_set():
        _wake.wait()
        _wake.clear()
        if _stop.is_set():
            return
        try:
            n = sync(KEY)
            if n:
                print(f"Copied {n} photo(s) to Supabase Storage.", flush=True)
            n = 0 if hosting.TEMPORARY else restore(KEY, absent())  # there, each photo is fetched when it is opened
            if n:
                print(f"Restored {n} photo(s) from Supabase Storage.", flush=True)
            n = empty_trash(KEY)  # after copying, so a photo deleted meanwhile is removed too
            if n:
                print(f"Deleted {n} photo(s) from Supabase Storage.", flush=True)
        except Exception as e:  # what is missing is looked up again on the next try, so nothing is lost
            print(f"Photos not copied to Supabase Storage yet, trying again in {RETRY_SECONDS} s: {e}", flush=True)
            _stop.wait(RETRY_SECONDS)
            _wake.set()


def start():
    if enabled():
        _stop.clear()
        _wake.set()  # also catches up on photos added while offline
        threading.Thread(target=_run, daemon=True, name="photo-copy").start()


def stop():
    _stop.set()
    _wake.set()


def main():
    from .setpassword import ENV
    if not project():
        sys.exit("Connect SeedGround to a Supabase database first.")
    [rows] = db.read(("SELECT d.name, COUNT(i.id) AS n FROM datasets d LEFT JOIN images i ON i.dataset_id=d.id GROUP BY d.id, d.name ORDER BY d.id", ()))
    print("These photos, and all future ones, will be copied to a private bucket in your Supabase project:")
    for r in rows:
        print(f"  {r['name']}: {r['n']}")
    print("\nPaste a Supabase secret key and press Enter, or press Enter alone to cancel. Nothing will appear as you type.")
    key = getpass("Secret key: ").strip()
    if not key:
        sys.exit("Cancelled. Nothing was changed.")
    if key.startswith("sb_publishable_"):
        sys.exit("That is the publishable key. Copy the secret key (sb_secret_...) instead. Nothing was changed.")
    try:
        with client(key) as c:
            make_bucket(c)
        name = "SEEDGROUND_STORAGE_KEY="
        lines = [x for x in ENV.read_text(encoding="utf-8-sig").splitlines() if not x.startswith(name)]
        ENV.write_text("\n".join([*lines, name + key]) + "\n", encoding="utf-8")
        print("The key works and is saved in .env.")
        n = sync(key, lambda done, total: print(f"\rCopied {done} of {total}", end="", flush=True))
        print(f"\nDone. {n} photo(s) copied. Restart SeedGround so new photos are copied too.")
    except (StorageError, httpx.HTTPError, UnicodeError) as e:
        sys.exit(f"\nStopped: {e}")
    finally:
        db.postgres.close_all()


if __name__ == "__main__":
    main()
