"""Todos feature (built by the factory)."""
import sqlite3

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.db import get_db, init_schema
from app.errors import AppError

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
def list_todos(done: bool | None = None, conn: sqlite3.Connection = Depends(db)) -> list[Todo]:
    rows = [_row(r) for r in conn.execute("SELECT id, title, done FROM todos ORDER BY id")]
    return rows if done is None else [t for t in rows if t.done == done]


@router.patch("/{todo_id}", response_model=Todo)
def mark_done(todo_id: int, body: TodoPatch, conn: sqlite3.Connection = Depends(db)) -> Todo:
    if not conn.execute("SELECT 1 FROM todos WHERE id = ?", (todo_id,)).fetchone():
        raise AppError(404, "not_found", f"todo {todo_id} not found")
    conn.execute("UPDATE todos SET done = ? WHERE id = ?", (int(body.done), todo_id))
    return _row(conn.execute("SELECT id, title, done FROM todos WHERE id = ?", (todo_id,)).fetchone())


@router.delete("/{todo_id}", status_code=204)
def delete_todo(todo_id: int, conn: sqlite3.Connection = Depends(db)) -> Response:
    if conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,)).rowcount == 0:
        raise AppError(404, "not_found", f"todo {todo_id} not found")
    return Response(status_code=204)
