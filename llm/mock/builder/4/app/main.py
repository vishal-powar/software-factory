"""Application entry point. Register every router here."""
from fastapi import FastAPI

from app.errors import install_error_handlers
from app.routes import health, items, todos

app = FastAPI(title="todo-api")
install_error_handlers(app)

app.include_router(health.router)
app.include_router(items.router)   # example feature; replace or extend it
app.include_router(todos.router)
