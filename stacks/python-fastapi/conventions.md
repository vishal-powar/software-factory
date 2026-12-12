- FastAPI app in app/; one router module per feature in app/routes/<feature>.py, registered in app/main.py
  with app.include_router(<feature>.router). Follow app/routes/items.py exactly.
- Request/response models are Pydantic classes in the same router module. Validate with Field(...) constraints.
- Storage: SQLite through app/db.py (get_db dependency, init_schema with CREATE TABLE IF NOT EXISTS).
- Errors: raise AppError(status, code, message) from app/errors.py; never return error dicts by hand.
  Validation errors are 422 with {"code": "validation_error", "message": ...}; not found is 404 "not_found".
- Create returns 201 with the created object; delete returns 204 with no body.
- Tests in tests/ use the `client` fixture from tests/conftest.py (a TestClient on a fresh database).
  Test through HTTP calls with `client`; do not import from app/ in tests.
- Register every new router in app/main.py.
