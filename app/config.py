"""Application configuration loaded from .env."""

from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"

load_dotenv(dotenv_path=ENV_FILE, override=False)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "AI Invoice Reader"
    APP_VERSION: str = "2.0.0"

    GEMINI_API_KEY: str = Field(default="")
    GEMINI_MODEL: str = Field(default="gemini-3.5-flash-lite")

    DATABASE_PATH: str = Field(default="invoices.db")
    UPLOAD_DIR: Path = Field(default=BASE_DIR / "uploads")
    MAX_FILE_SIZE_MB: int = Field(default=15, ge=1, le=50)
    ALLOWED_EXTENSIONS: tuple[str, ...] = (".pdf", ".jpg", ".jpeg", ".png")

    CONFIRMATION_TTL_SECONDS: int = Field(default=300, ge=30, le=3600)
    CHAT_HISTORY_LIMIT: int = Field(default=20, ge=4, le=100)

    @property
    def max_file_size_bytes(self) -> int:
        return self.MAX_FILE_SIZE_MB * 1024 * 1024

    @property
    def db_full_path(self) -> Path:
        p = Path(self.DATABASE_PATH)
        return p if p.is_absolute() else BASE_DIR / p

    def is_api_key_configured(self) -> bool:
        key = (self.GEMINI_API_KEY or "").strip()
        return bool(key) and key != "your_api_key_here"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
