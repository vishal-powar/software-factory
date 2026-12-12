"""Storage. SQLite file by default (DATABASE_PATH), one connection per request. Tests use a temp file."""
import os
import sqlite3
from collections.abc import Iterator


def db_path() -> str:
    return os.environ.get("DATABASE_PATH", "data.db")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    return conn


def get_db() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection, sql: str) -> None:
    conn.executescript(sql)
