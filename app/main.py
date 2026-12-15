"""FastAPI application entrypoint for AI Invoice Reader."""

from fastapi import FastAPI

from app.config import get_settings
from app.routes.invoice_routes import router as invoice_router

settings = get_settings()

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="AI-powered Invoice Extraction and Validation System using Gemini, Python, SQLite, and Excel.",
)

app.include_router(invoice_router)


@app.get("/health", tags=["Health"])
def health_check() -> dict:
    return {
        "status": "healthy",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "gemini_configured": settings.is_api_key_configured(),
        "model": settings.GEMINI_MODEL,
    }
