"""Async SQLAlchemy 2.0 database engine, session helpers, and RLS context setters."""

from __future__ import annotations

import shlex
import ssl
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

_DISALLOWED_NON_LOCAL_SSLMODES = {"disable", "allow", "prefer"}
_UNSUPPORTED_ASYNCPG_PARAMS = ("channel_binding", "gssencmode", "target_session_attrs")


def _build_verified_ssl_context(*, verify_hostname: bool) -> ssl.SSLContext:
    """Create a strict TLS context using system CA certificates for asyncpg."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = verify_hostname
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def _parse_libpq_options(raw_options: str) -> dict[str, str]:
    """Translate libpq ``options`` query strings (e.g. Neon endpoint routing) to server_settings."""
    settings: dict[str, str] = {}
    tokens = shlex.split(raw_options)
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "-c" and idx + 1 < len(tokens):
            pair = tokens[idx + 1]
            idx += 2
        elif tok.startswith("-c") and len(tok) > 2:
            pair = tok[2:]
            idx += 1
        elif tok.startswith("--"):
            pair = tok[2:]
            idx += 1
        else:
            pair = tok
            idx += 1
        if "=" in pair:
            key, val = pair.split("=", 1)
            key = key.strip()
            if key:
                settings[key] = val.strip()
    return settings


class Base(DeclarativeBase):
    """Shared declarative base with deterministic constraint naming for Alembic."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def resolve_async_database_url(
    raw_url: str,
    *,
    app_env: str = "local",
) -> tuple[str, dict[str, Any]]:
    """Normalize a PostgreSQL DSN for asyncpg and enforce TLS outside local/test envs."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("Database URL must not be empty.")

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme in {"postgres", "postgresql", "postgresql+psycopg", "postgresql+psycopg2"}:
        scheme = "postgresql+asyncpg"
    elif scheme != "postgresql+asyncpg":
        raise ValueError(f"Unsupported database scheme '{parsed.scheme}'; PostgreSQL is required.")

    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    sslmode = query_params.pop("sslmode", "").strip().lower()
    ssl_flag = query_params.pop("ssl", "").strip().lower()
    raw_options = query_params.pop("options", "").strip()
    for unsupported in _UNSUPPORTED_ASYNCPG_PARAMS:
        query_params.pop(unsupported, None)
    is_local_or_test = app_env.strip().lower() in {"local", "test"}

    connect_args: dict[str, Any] = {}
    if raw_options:
        server_settings = _parse_libpq_options(raw_options)
        if server_settings:
            connect_args["server_settings"] = server_settings

    if not is_local_or_test:
        if sslmode in _DISALLOWED_NON_LOCAL_SSLMODES or ssl_flag in {"false", "0", "disable"}:
            raise ValueError(
                "Database TLS cannot be disabled or downgraded outside local/test environments."
            )
        if sslmode == "verify-full":
            connect_args["ssl"] = _build_verified_ssl_context(verify_hostname=True)
        elif sslmode == "verify-ca":
            connect_args["ssl"] = _build_verified_ssl_context(verify_hostname=False)
        else:
            connect_args["ssl"] = "require"
    elif sslmode == "verify-full":
        connect_args["ssl"] = _build_verified_ssl_context(verify_hostname=True)
    elif sslmode == "verify-ca":
        connect_args["ssl"] = _build_verified_ssl_context(verify_hostname=False)
    elif sslmode == "require" or ssl_flag in {"true", "1", "require"}:
        connect_args["ssl"] = "require"

    normalized_query = urlencode(query_params)
    normalized_url = urlunparse(parsed._replace(scheme=scheme, query=normalized_query))
    return normalized_url, connect_args


def create_async_db_engine(
    raw_url: str,
    *,
    app_env: str = "local",
    echo: bool = False,
) -> AsyncEngine:
    """Create a configured SQLAlchemy AsyncEngine with pre-ping and idle recycling enabled."""
    normalized_url, connect_args = resolve_async_database_url(raw_url, app_env=app_env)
    return create_async_engine(
        normalized_url,
        echo=echo,
        pool_pre_ping=True,
        pool_recycle=300,
        connect_args=connect_args,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory bound to an AsyncEngine."""
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def set_tenant_context(session: AsyncSession, org_id: uuid.UUID) -> None:
    """Set transaction-local app.org_id for PostgreSQL Row-Level Security policies."""
    await session.execute(
        text("SELECT set_config('app.org_id', :org_id, true)"),
        {"org_id": str(org_id)},
    )


async def clear_tenant_context(session: AsyncSession) -> None:
    """Reset transaction-local app.org_id inside the current transaction."""
    await session.execute(text("SELECT set_config('app.org_id', '', true)"))


async def check_database_health(engine: AsyncEngine) -> bool:
    """Verify database connectivity with a lightweight SELECT 1 probe."""
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT 1"))
        return result.scalar_one() == 1


@asynccontextmanager
async def session_scope(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Async context manager yielding a session with rollback on unhandled errors."""
    async with session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
