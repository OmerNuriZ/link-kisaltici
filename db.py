import os
import sqlite3
from pathlib import Path

_NEW_COLUMNS = {
    "links": {"password_hash": "TEXT", "max_clicks": "INTEGER"},
    "clicks": {"browser": "TEXT", "device": "TEXT", "referrer": "TEXT"},
}


def get_db_path() -> str:
    return os.environ.get("LINKS_DB") or str(Path(__file__).with_name("links.db"))


def connect() -> sqlite3.Connection:
    # Her istek kendi bağlantısını açar; FastAPI onu başka bir thread'de kullanabilir.
    conn = sqlite3.connect(get_db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    for table, columns in _NEW_COLUMNS.items():
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, column_type in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {column_type}")


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS links (
                code TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT,
                password_hash TEXT,
                max_clicks INTEGER
            );

            CREATE TABLE IF NOT EXISTS clicks (
                id INTEGER PRIMARY KEY,
                code TEXT NOT NULL REFERENCES links(code),
                clicked_at TEXT NOT NULL,
                browser TEXT,
                device TEXT,
                referrer TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_clicks_code ON clicks(code);
            """
        )
        _migrate(conn)
        conn.commit()
    finally:
        conn.close()
