"""In-memory data. reset() puts the seed data back (the tests call it before every test)."""
from copy import deepcopy

SEED = [
    {"id": 1, "title": "The Pragmatic Programmer", "author": "Andy Hunt", "copies": 2, "available": 2},
    {"id": 2, "title": "Clean Code", "author": "Robert Martin", "copies": 1, "available": 1},
    {"id": 3, "title": "Refactoring", "author": "Martin Fowler", "copies": 3, "available": 3},
]

books: list[dict] = []
_next_id = 0


def reset() -> None:
    global books, _next_id
    books = deepcopy(SEED)
    _next_id = len(SEED) + 1


def all_books(author: str | None = None) -> list[dict]:
    if author:
        return [b for b in books if b["author"].lower() == author.lower()]
    return books


def get_book(book_id: int) -> dict | None:
    return next((b for b in books if b["id"] == book_id), None)


def add_book(data: dict) -> dict:
    global _next_id
    book = {"id": _next_id, **data, "available": data["copies"]}
    _next_id += 1
    books.append(book)
    return book


reset()
