import os
import sqlite3
from pathlib import Path


def get_db_path() -> str:
    return os.environ.get("LINKS_DB") or str(Path(__file__).with_name("links.db"))


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS links (
                code TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT
            );

            CREATE TABLE IF NOT EXISTS clicks (
                id INTEGER PRIMARY KEY,
                code TEXT NOT NULL REFERENCES links(code),
                clicked_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_clicks_code ON clicks(code);
            """
        )
        conn.commit()
    finally:
        conn.close()
