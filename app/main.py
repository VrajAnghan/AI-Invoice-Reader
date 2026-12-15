"""FastAPI application entrypoint for AI Invoice Reader."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.database.database import init_db
from app.routes.export_routes import router as export_router
from app.routes.invoice_routes import router as invoice_router

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="AI-powered Invoice Extraction and Validation System using Gemini, Python, SQLite, and Excel.",
    lifespan=lifespan,
)

app.include_router(invoice_router)
app.include_router(export_router)


@app.get("/health", tags=["Health"])
def health_check() -> dict:
    return {
        "status": "healthy",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "gemini_configured": settings.is_api_key_configured(),
        "model": settings.GEMINI_MODEL,
    }
