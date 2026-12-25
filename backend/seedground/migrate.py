"""Copies the local SQLite database into an empty Postgres (Supabase) database. Photos stay in the data folder.

Run from the backend folder:  python -m seedground.migrate
"""
import sqlite3
import sys

from . import backup, db


def main():
    if not db.URL:
        sys.exit("Set SEEDGROUND_DB_URL in the .env file first.")
    local = db.DATA / "seedground.db"
    if not local.exists():
        sys.exit("There is no local database to copy.")
    url, db.URL = db.URL, ""
    db.init()  # bring an older local database up to date
    db.URL = url
    db.init()
    src = sqlite3.connect(local)
    src.row_factory = sqlite3.Row
    with db.connect() as con:
        if con.execute("SELECT 1 FROM datasets").fetchone():
            sys.exit("The online database already has data, so nothing was copied.")
        backup.insert(con, {t: src.execute(f"SELECT * FROM {t}").fetchall() for t in backup.TABLES})
    src.close()
    print("Done. The local database was not changed.")


if __name__ == "__main__":
    main()
