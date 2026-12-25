"""Asks for the Supabase database password, tests it once and saves it in .env. The password is never displayed."""
import re
import sys
from getpass import getpass
from pathlib import Path
from urllib.parse import quote

import psycopg

from .postgres import explain

ENV = Path(__file__).resolve().parents[2] / ".env"
KEY = "SEEDGROUND_DB_URL="


def main():
    lines = ENV.read_text(encoding="utf-8-sig").splitlines() if ENV.exists() else []
    current = next((x[len(KEY):].strip() for x in lines if x.startswith(KEY)), "")
    m = re.match(r"^(postgres(?:ql)?://[^:@/]+):.*@([^@]+)$", current)
    if not m:
        sys.exit(f"Put the connection string from Supabase after {KEY} in .env first.")
    print(f"Database: {m[2]}\nPaste your database password and press Enter. Nothing will appear as you type.")
    password = getpass("Password: ").strip()
    if not password:
        sys.exit("No password entered. Nothing was changed.")
    url = f"{m[1]}:{quote(password, safe='')}@{m[2]}"
    try:
        psycopg.connect(url, connect_timeout=15).close()
    except psycopg.Error as e:
        sys.exit(f"Not saved. {explain(e)}")
    ENV.write_text("\n".join(KEY + url if x.startswith(KEY) else x for x in lines) + "\n", encoding="utf-8")
    print("Connected. The password is saved in .env. You can start SeedGround now.")


if __name__ == "__main__":
    main()
