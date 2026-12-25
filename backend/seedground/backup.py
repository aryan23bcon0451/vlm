"""Keeps a dated copy of all records in data/backups. Photos are not included: they are in data/images and Supabase Storage.

To restore into an empty database, from the backend folder:  python -m seedground.backup data-file.json.gz
"""
import gzip
import json
import os
import sys
import threading
import time

from . import db

TABLES = ("datasets", "images", "events", "releases", "settings", "members")  # parents first. Sessions are left out on purpose.
KEEP_DAYS = 14
EVERY_SECONDS = 6 * 3600


def folder():
    return db.DATA / "backups"


def save():
    """Writes today's file, replacing an earlier one from today. Returns its path, or None if there is nothing to keep."""
    results = db.read(*((f"SELECT * FROM {t}", ()) for t in TABLES))
    tables = {t: [dict(r) for r in rows] for t, rows in zip(TABLES, results)}
    if not tables["datasets"]:
        return None  # an emptied database must not replace a good copy
    folder().mkdir(parents=True, exist_ok=True)
    path = folder() / f"seedground-{time.strftime('%Y-%m-%d')}.json.gz"
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(tables, f, ensure_ascii=False)
    tmp.replace(path)
    for old in sorted(folder().glob("seedground-*.json.gz"))[:-KEEP_DAYS]:
        old.unlink(missing_ok=True)
    return path


def latest():
    files = sorted(folder().glob("seedground-*.json.gz"))
    return files[-1].stat().st_mtime if files else None


def insert(con, tables):
    """Copies rows into an empty database, keeping their ids."""
    for table, rows in tables.items():
        for i in range(0, len(rows), 200):
            con.many([(f"INSERT INTO {table}({','.join(r.keys())}) VALUES({','.join('?' * len(r.keys()))})", tuple(r[k] for k in r.keys()))
                      for r in rows[i:i + 200]])
        if db.URL and rows and "id" in rows[0].keys():  # new ids must continue after the copied ones
            con.execute(f"SELECT setval(pg_get_serial_sequence('{table}','id'), (SELECT MAX(id) FROM {table}))")
        print(f"{table}: {len(rows)} copied")


_stop = threading.Event()


def _run():
    while True:
        try:
            save()
        except Exception as e:
            print(f"Backup not written, trying again later: {e}", flush=True)
        if _stop.wait(EVERY_SECONDS):
            return


def start():
    if os.environ.get("SEEDGROUND_BACKUPS") != "off":
        _stop.clear()
        threading.Thread(target=_run, daemon=True, name="backup").start()


def stop():
    _stop.set()


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    with gzip.open(sys.argv[1], "rt", encoding="utf-8") as f:
        tables = json.load(f)
    db.init()
    with db.connect() as con:
        if con.execute("SELECT 1 FROM datasets").fetchone():
            sys.exit("The database already has data, so nothing was restored.")
        insert(con, {t: tables.get(t, []) for t in TABLES})
    print("Restored.")


if __name__ == "__main__":
    main()
