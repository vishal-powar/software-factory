"""EXAMPLE feature showing the house style: Pydantic models, a router, SQLite, standard errors.
New features follow the same pattern in their own module under app/routes/."""
import sqlite3

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.db import get_db, init_schema
from app.errors import AppError

router = APIRouter(prefix="/items", tags=["items"])

SCHEMA = "CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL)"


class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class Item(ItemIn):
    id: int


def db(conn: sqlite3.Connection = Depends(get_db)) -> sqlite3.Connection:
    init_schema(conn, SCHEMA)
    return conn


@router.post("", status_code=201, response_model=Item)
def create_item(body: ItemIn, conn: sqlite3.Connection = Depends(db)) -> Item:
    cur = conn.execute("INSERT INTO items (name) VALUES (?)", (body.name.strip(),))
    return Item(id=cur.lastrowid, name=body.name.strip())


@router.get("", response_model=list[Item])
def list_items(conn: sqlite3.Connection = Depends(db)) -> list[Item]:
    return [Item(**dict(r)) for r in conn.execute("SELECT id, name FROM items ORDER BY id")]


@router.get("/{item_id}", response_model=Item)
def get_item(item_id: int, conn: sqlite3.Connection = Depends(db)) -> Item:
    row = conn.execute("SELECT id, name FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise AppError(404, "not_found", f"item {item_id} not found")
    return Item(**dict(row))
