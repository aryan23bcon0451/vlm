import os

# Tests must never touch a real database from .env. Set SEEDGROUND_TEST_DB_URL to run them on a throwaway Postgres.
os.environ["SEEDGROUND_STORAGE_KEY"] = ""
os.environ["SEEDGROUND_BACKUPS"] = "off"
os.environ["SEEDGROUND_DB_URL"] = os.environ.get("SEEDGROUND_TEST_DB_URL", "")
