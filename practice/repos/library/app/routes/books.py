from fastapi import APIRouter

from app import store
from app.errors import AppError
from app.models import Book, BookIn

router = APIRouter(prefix="/books", tags=["books"])


@router.get("", response_model=list[Book])
def list_books(author: str | None = None) -> list[dict]:
    return store.all_books(author)


@router.get("/{book_id}", response_model=Book)
def get_book(book_id: int) -> dict:
    book = store.get_book(book_id)
    if book is None:
        raise AppError(404, "not_found", f"book {book_id} not found")
    return book


@router.post("", response_model=Book, status_code=201)
def create_book(body: BookIn) -> dict:
    return store.add_book(body.model_dump())
