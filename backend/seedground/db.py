import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .classes import DEFAULT_CLASSES



def _load_env():
    """Reads KEY=value lines from .env in the project folder. Real environment variables win."""
    path = Path(__file__).resolve().parents[2] / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_env()
# Empty means the local SQLite file. A postgresql:// address means Supabase or another Postgres.
URL = os.environ.get("SEEDGROUND_DB_URL", "").replace(" ", "%20")  # a password may contain spaces
IntegrityError = (sqlite3.IntegrityError,)
Offline = ()  # errors that mean the database could not be reached
if URL:
    import psycopg

    from . import postgres
    IntegrityError += (psycopg.errors.IntegrityError,)
    Offline = (psycopg.OperationalError,)

DATA = Path(os.environ.get("SEEDGROUND_DATA", Path(__file__).resolve().parents[2] / "data"))

DEFAULT_SETTINGS = {
    "min_side": 640,          # px, shortest image side
    "min_blur": 60.0,         # variance of Laplacian; lower is blurrier
    "dup_distance": 5,        # max differing bits (of 64) to call two images near-duplicates
    "min_box_side": 12,       # px
    "dup_region_iou": 0.9,    # same-label boxes overlapping more than this are duplicates
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, created_at REAL NOT NULL,
  crop TEXT NOT NULL DEFAULT '', classes TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS images(
  id INTEGER PRIMARY KEY,
  dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
  filename TEXT NOT NULL, ext TEXT NOT NULL,
  width INTEGER NOT NULL, height INTEGER NOT NULL,
  sha256 TEXT NOT NULL, phash TEXT NOT NULL, blur REAL NOT NULL,
  source TEXT NOT NULL DEFAULT '', licence TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'todo',
  reject_reason TEXT NOT NULL DEFAULT '',
  annotation TEXT NOT NULL DEFAULT '{"regions":[],"texts":[]}',
  revision INTEGER NOT NULL DEFAULT 0,
  annotated_by TEXT NOT NULL DEFAULT '', reviewed_by TEXT NOT NULL DEFAULT '',
  updated_at REAL NOT NULL,
  lot TEXT NOT NULL DEFAULT '',
  UNIQUE(dataset_id, sha256));
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY,
  image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
  actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS releases(
  id INTEGER PRIMARY KEY,
  dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
  version INTEGER NOT NULL, coords TEXT NOT NULL, counts TEXT NOT NULL, created_at REAL NOT NULL,
  UNIQUE(dataset_id, version));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trash(name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS members(
  user_id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL UNIQUE,
  role TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS access_requests(
  user_id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL UNIQUE, created_at REAL NOT NULL,
  approved BOOLEAN NOT NULL DEFAULT FALSE);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES members(user_id) ON DELETE CASCADE,
  expires REAL NOT NULL);
"""


class _Local(sqlite3.Connection):
    """Same batching methods as postgres.Connection, so the app is written once."""

    def many(self, queries):
        return [self.execute(sql, params).fetchall() for sql, params in queries]

    finish = many


def read(*queries):
    """Runs read-only (sql, params) queries together and returns a list of rows for each."""
    if URL:
        return postgres.read(URL, queries)
    with connect() as con:
        return con.many(queries)


@contextmanager
def connect():
    """One transaction: commits on success, rolls back on any exception."""
    if URL:
        with postgres.transaction(URL) as con:
            yield con
        return
    con = sqlite3.connect(DATA / "seedground.db", timeout=10, isolation_level=None, factory=_Local)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        con.execute("BEGIN IMMEDIATE")
        yield con
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def init():
    (DATA / "images").mkdir(parents=True, exist_ok=True)
    (DATA / "releases").mkdir(parents=True, exist_ok=True)
    if URL:
        with postgres.pool(URL).connection() as raw, raw.transaction():
            raw.execute(f"CREATE SCHEMA IF NOT EXISTS {postgres.SCHEMA_NAME}")
            raw.execute(f"SET LOCAL search_path TO {postgres.SCHEMA_NAME}")
            raw.execute(postgres.schema_sql(SCHEMA))
            raw.execute("ALTER TABLE access_requests ADD COLUMN IF NOT EXISTS approved BOOLEAN NOT NULL DEFAULT FALSE")
        return
    con = sqlite3.connect(DATA / "seedground.db")
    con.executescript(SCHEMA)
    # Upgrade databases made before seed classes and lots existed.
    for table, column in (("datasets", "crop"), ("datasets", "classes"), ("images", "lot")):
        if column not in [r[1] for r in con.execute(f"PRAGMA table_info({table})")]:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
    con.execute("UPDATE datasets SET classes=? WHERE classes=''", (json.dumps(DEFAULT_CLASSES),))
    con.commit()
    con.close()


SETTINGS = ("SELECT * FROM settings", ())


def merge_settings(rows):
    return {**DEFAULT_SETTINGS, **{r["key"]: json.loads(r["value"]) for r in rows}}


def log(image_id, actor, action, detail=""):
    """Query that adds a history entry."""
    return ("INSERT INTO events(image_id,actor,action,detail,at) VALUES(?,?,?,?,?)", (image_id, actor, action, detail, time.time()))


def image_path(row) -> Path:
    return DATA / "images" / f"{row['id']}{row['ext']}"
