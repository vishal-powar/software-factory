"""Todos feature (built by the factory)."""
import sqlite3

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.db import get_db, init_schema

router = APIRouter(prefix="/todos", tags=["todos"])

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS todos "
    "(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0)"
)


class TodoIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class TodoPatch(BaseModel):
    done: bool


class Todo(BaseModel):
    id: int
    title: str
    done: bool


def db(conn: sqlite3.Connection = Depends(get_db)) -> sqlite3.Connection:
    init_schema(conn, SCHEMA)
    return conn


def _row(r) -> Todo:
    return Todo(id=r["id"], title=r["title"], done=bool(r["done"]))


@router.post("", status_code=201, response_model=Todo)
def create_todo(body: TodoIn, conn: sqlite3.Connection = Depends(db)) -> Todo:
    cur = conn.execute("INSERT INTO todos (title) VALUES (?)", (body.title.strip(),))
    return Todo(id=cur.lastrowid, title=body.title.strip(), done=False)


@router.get("", response_model=list[Todo])
def list_todos(conn: sqlite3.Connection = Depends(db)) -> list[Todo]:
    return [_row(r) for r in conn.execute("SELECT id, title, done FROM todos ORDER BY id")]
