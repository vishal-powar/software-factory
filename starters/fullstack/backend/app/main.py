"""Application entry point. Register every router here."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.errors import install_error_handlers
from app.routes import health, items

app = FastAPI(title="app")
install_error_handlers(app)
# the frontend (Vite dev server, another port) calls this API from the browser
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

app.include_router(health.router)
app.include_router(items.router)   # example feature; replace or extend it
