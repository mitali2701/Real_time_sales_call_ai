"""Shared FastAPI dependency helpers."""

from __future__ import annotations

from fastapi import Request

from app.config import Settings, get_settings


def get_app_settings() -> Settings:
    """Provide runtime application settings."""
    return get_settings()


def get_request_id(request: Request) -> str:
    """Return the per-request correlation ID assigned by middleware."""
    return str(getattr(request.state, "request_id", "unknown"))
