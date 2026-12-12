from fastapi import FastAPI

from app.errors import install_error_handlers
from app.routes import books

app = FastAPI(title="Library API")
install_error_handlers(app)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


app.include_router(books.router)
