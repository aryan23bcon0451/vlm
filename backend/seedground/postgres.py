"""Postgres (Supabase) backend. Behaves like the small part of sqlite3 that the app uses."""
import threading
from contextlib import contextmanager

import psycopg
from psycopg_pool import ConnectionPool

SCHEMA_NAME = "seedground"  # not exposed by Supabase's web API, unlike "public"
TABLES = ("datasets", "images", "events", "releases", "settings", "trash", "members", "access_requests", "sessions")
_LOCK = 724017  # any constant: serialises writers, like SQLite's BEGIN IMMEDIATE


class Row:
    """Indexable by position or column name, like sqlite3.Row."""

    def __init__(self, names, values):
        self._names, self._values = names, values

    def __getitem__(self, key):
        return self._values[key if isinstance(key, int) else self._names[key]]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def keys(self):
        return list(self._names)


def _rows(cursor):
    names = {c.name: i for i, c in enumerate(cursor.description or ())}
    return lambda values: Row(names, tuple(values))


class Connection:
    """One transaction that sends as few messages as it can, because each trip to a distant server takes about 0.2 s.

    BEGIN travels with the first queries, and `finish` sends COMMIT with the last ones.
    """

    def __init__(self, source, read_only=False):
        self._pool, self._read_only = source, read_only
        self.raw, self._begun, self._committed = None, False, False

    def _send(self, queries, commit=False):
        with self.raw.pipeline():
            if not self._begun:
                self.raw.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY" if self._read_only else "BEGIN")
                self.raw.execute("SELECT set_config('search_path', %s, true)", (SCHEMA_NAME,))
                if not self._read_only:
                    self.raw.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
            # The app's SQL uses ? placeholders and contains no literal ? or %.
            cursors = [self.raw.execute(sql.replace("?", "%s"), params or None) for sql, params in queries]
            if commit:
                self.raw.execute("COMMIT")
        self._begun, self._committed = True, commit
        return cursors

    def _run(self, queries, commit=False):
        if self._begun:
            return self._send(queries, commit)
        # A pooled connection may have died while idle. Nothing has been sent on this transaction yet, so another can take over,
        # unless COMMIT was included: then a lost reply leaves it unknown whether the write happened.
        for attempt in range(6):
            self.raw = self._pool.getconn()
            try:
                return self._send(queries, commit)
            except psycopg.OperationalError:
                if not self.raw.broken or attempt == 5 or (commit and not self._read_only):
                    raise
                self.release()

    def execute(self, sql, params=()):
        return self._run([(sql, params)])[0]

    def many(self, queries):
        """Runs several (sql, params) in one trip and returns a list of rows for each."""
        return [c.fetchall() if c.description else [] for c in self._run(queries)]

    def finish(self, queries):
        """Like many, but also commits. Nothing may be run afterwards."""
        return [c.fetchall() if c.description else [] for c in self._run(queries, commit=True)]

    def end(self, ok):
        if self.raw and self._begun and ok and not self._committed:
            self.raw.execute("COMMIT")

    def release(self):
        if self.raw:
            if not self.raw.closed and self.raw.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                try:
                    self.raw.execute("ROLLBACK")
                except psycopg.Error:
                    self.raw.close()
            self._pool.putconn(self.raw)  # the pool replaces closed connections
            self.raw = None


def explain(error):
    text = str(error)
    if "password authentication failed" in text:
        return ("The database rejected the password. Correct SEEDGROUND_DB_URL in .env before trying again: "
                "Supabase blocks your address for a while after repeated wrong passwords.")
    if "timeout" in text or "timed out" in text:
        return ("The database did not answer. Check your internet connection. If a wrong password was used recently, Supabase may be "
                "blocking your address: see Network Bans in the project's Database settings, or wait about 30 minutes.")
    if "unreachable" in text or "assign requested address" in text or "translate host" in text or "resolve host" in text:
        return ("The database address cannot be reached from here. The direct Supabase address (db....supabase.co) needs IPv6, which many hosts "
                "do not have. Use the \"Session pooler\" address from Supabase's Connect page instead.")
    return f"Cannot connect to the database: {text}"


_pools = {}
_guard = threading.Lock()


def pool(url):
    with _guard:
        if url not in _pools:
            # Try once before starting the pool. Its automatic retries with a wrong password make Supabase block this address.
            try:
                psycopg.connect(url, connect_timeout=15).close()
            except psycopg.Error as e:
                raise RuntimeError(explain(e)) from None
            # prepare_threshold=None keeps Supabase's transaction pooler (port 6543) working.
            p = ConnectionPool(url, min_size=1, max_size=5, open=False, reconnect_timeout=10, timeout=8,
                               kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": _rows, "connect_timeout": 15,
                                       "keepalives_idle": 30, "keepalives_interval": 5, "keepalives_count": 3})
            try:
                p.open(wait=True, timeout=30)
            except Exception:
                p.close()
                raise
            _pools[url] = p
        return _pools[url]


def close_all():
    with _guard:
        while _pools:
            _pools.popitem()[1].close()


@contextmanager
def transaction(url):
    """Commits on success, rolls back on any exception. Writers wait for each other."""
    con = Connection(pool(url))
    try:
        yield con
        con.end(ok=True)
    finally:
        con.release()


def read(url, queries):
    """Runs read-only queries on one consistent snapshot in a single trip, without waiting for writers."""
    con = Connection(pool(url), read_only=True)
    try:
        return con.finish(queries)
    finally:
        con.release()


def schema_sql(sqlite_schema):
    s = (sqlite_schema.replace("id INTEGER PRIMARY KEY", "id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY")
         .replace(" REAL ", " DOUBLE PRECISION "))
    return s + "".join(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;\n" for t in TABLES)
