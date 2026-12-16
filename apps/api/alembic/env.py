"""Async Alembic environment configured for CONVORA AI PostgreSQL migrations."""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.config import get_settings
from app.core import models  # noqa: F401 - register ORM tables on Base.metadata
from app.core.db import Base, resolve_async_database_url

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _get_migration_url() -> tuple[str, dict[str, object]]:
    settings = get_settings()
    raw_url = (
        os.getenv("DATABASE_URL_MIGRATIONS")
        or settings.database_url_migrations.get_secret_value()
        or os.getenv("DATABASE_URL")
        or settings.database_url.get_secret_value()
        or config.get_main_option("sqlalchemy.url")
        or ""
    )
    return resolve_async_database_url(raw_url, app_env=settings.app_env)


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode emitting SQL DDL."""
    url = (
        os.getenv("DATABASE_URL_MIGRATIONS")
        or os.getenv("DATABASE_URL")
        or config.get_main_option("sqlalchemy.url")
        or "postgresql+asyncpg://postgres@127.0.0.1:5432/convora"
    )
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Execute migrations synchronously on a bound DBAPI connection."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an AsyncEngine with TLS rules and apply migrations."""
    normalized_url, connect_args = _get_migration_url()
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = normalized_url

    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
