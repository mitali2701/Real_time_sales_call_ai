"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings for the CONVORA AI backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CONVORA AI API"
    app_version: str = "0.1.0"
    app_env: str = Field(default="local")
    api_v1_prefix: str = "/api/v1"
    allowed_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    database_url: str = ""
    database_url_migrations: str = ""
    db_echo: bool = False

    @property
    def cors_origins(self) -> list[str]:
        """Return non-empty trimmed CORS origin URLs."""
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def is_local_or_test(self) -> bool:
        """Return True only for local development or automated test environments."""
        return self.app_env.strip().lower() in {"local", "test"}


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
