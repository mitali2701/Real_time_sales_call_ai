"""Shared FastAPI dependency helpers for settings, DB sessions, and email transport."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import cast

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.email import ConsoleEmailSink, EmailSender, build_email_sender
from app.auth.security import PasswordService
from app.config import Settings, get_settings
from app.core.db import session_scope
from app.errors import ProblemError


def get_app_settings() -> Settings:
    """Provide runtime application settings."""
    return get_settings()


def get_request_id(request: Request) -> str:
    """Return the per-request correlation ID assigned by middleware."""
    return str(getattr(request.state, "request_id", "unknown"))


def get_email_sender(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> EmailSender:
    """Provide the configured EmailSender stored on app state or built from settings."""
    sender = getattr(request.app.state, "email_sender", None)
    if sender is not None:
        return cast(EmailSender, sender)
    built = build_email_sender(settings)
    if isinstance(built, ConsoleEmailSink):
        request.app.state.email_sender = built
    return built


def get_password_service(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> PasswordService:
    """Provide the configured Argon2id PasswordService."""
    svc = getattr(request.app.state, "password_service", None)
    if svc is not None:
        return cast(PasswordService, svc)
    created = PasswordService(
        time_cost=settings.argon2_time_cost,
        memory_cost=settings.argon2_memory_cost,
        parallelism=settings.argon2_parallelism,
    )
    request.app.state.password_service = created
    return created


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield a scoped AsyncSession if database connectivity is configured."""
    factory = getattr(request.app.state, "db_session_factory", None)
    if factory is None:
        raise ProblemError(
            status=503,
            title="Database unavailable",
            detail="Database connectivity is not configured.",
            problem_type="service-unavailable",
        )
    typed_factory = cast(async_sessionmaker[AsyncSession], factory)
    async with session_scope(typed_factory) as session:
        yield session
