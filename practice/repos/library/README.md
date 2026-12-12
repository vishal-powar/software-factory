# Library (practice codebase)

A small library catalogue API used to rehearse the Software Factory on an **existing Python codebase**.
No client code or data: everything here is made up.

- FastAPI (Python 3.11+), tests with pytest. Data lives in memory (`app/store.py`).
- `pip install -r requirements.txt`, then `pytest` and `uvicorn app.main:app --port 8000`.

## API

| Method | Path | Notes |
|---|---|---|
| GET | /health | `{"status": "ok"}` |
| GET | /books | all books; `?author=` filters by author (case-insensitive, exact name) |
| GET | /books/{id} | one book; 404 `{"code": "not_found", "message": ...}` if missing |
| POST | /books | `{"title", "author", "copies"}`; 201 with the book; 422 `{"code": "validation_error", "message": ...}` on bad input |

A book: `{"id": int, "title": str, "author": str, "copies": int, "available": int}`. `copies` is the number the
library owns; `available` is how many are on the shelf now.

## Conventions

- Errors are JSON `{"code", "message"}` with the right HTTP status (see `app/errors.py`).
- Routes in `app/routes/`, one module per resource, each with an `APIRouter(prefix=...)` included in `app/main.py`.
- Request and response bodies are Pydantic models in `app/models.py`.
- Tests in `tests/`, using the `client` fixture from `tests/conftest.py` (the store is reset before every test).
