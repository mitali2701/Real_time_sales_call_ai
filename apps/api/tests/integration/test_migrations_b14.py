"""Integration tests (B-14) executed against live PostgreSQL + pgvector in CI."""

from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.core.db import (
    clear_tenant_context,
    create_async_db_engine,
    create_session_factory,
    set_tenant_context,
)

API_ROOT = Path(__file__).resolve().parents[2]


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL integration test.")
    return dsn


async def _verify_postgres_foundation(dsn: str) -> None:
    engine = create_async_db_engine(dsn, app_env="test")
    factory = create_session_factory(engine)

    try:
        async with factory() as session:
            ext_rows = await session.execute(
                text("SELECT extname FROM pg_extension WHERE extname IN ('vector', 'pgcrypto')")
            )
            assert {row[0] for row in ext_rows.all()} == {"vector", "pgcrypto"}

            role_rows = await session.execute(text("SELECT name FROM roles"))
            assert {row[0] for row in role_rows.all()} == {
                "owner",
                "admin",
                "manager",
                "sales",
                "support",
                "analyst",
                "read_only",
            }

            app_role = (
                await session.execute(
                    text(
                        "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole "
                        "FROM pg_roles WHERE rolname = 'convora_app'"
                    )
                )
            ).one()
            assert app_role == (False, False, False, False)

            owners = (
                await session.execute(
                    text(
                        "SELECT tablename, tableowner FROM pg_tables "
                        "WHERE schemaname = 'public' AND tablename IN ("
                        "'organizations', 'users', 'roles', 'organization_memberships', "
                        "'sessions', 'audit_logs')"
                    )
                )
            ).all()
            assert len(owners) == 6
            assert all(owner != "convora_app" for _, owner in owners)

            rls_flags = (
                await session.execute(
                    text(
                        "SELECT relname, relrowsecurity, relforcerowsecurity "
                        "FROM pg_class WHERE relname IN ('organization_memberships', 'audit_logs')"
                    )
                )
            ).all()
            assert sorted(rls_flags) == [
                ("audit_logs", True, True),
                ("organization_memberships", True, True),
            ]

            org_a = uuid.uuid4()
            org_b = uuid.uuid4()
            user_id = uuid.uuid4()
            role_id = (
                await session.execute(text("SELECT id FROM roles WHERE name = 'owner'"))
            ).scalar_one()

            await session.execute(
                text("INSERT INTO organizations (id, name) VALUES (:a, 'Org A'), (:b, 'Org B')"),
                {"a": org_a, "b": org_b},
            )
            await session.execute(
                text(
                    "INSERT INTO users (id, email, password_hash) "
                    "VALUES (:uid, :email, 'placeholder-hash')"
                ),
                {"uid": user_id, "email": f"b14-{user_id}@example.com"},
            )
            await set_tenant_context(session, org_a)
            await session.execute(
                text(
                    "INSERT INTO organization_memberships (id, org_id, user_id, role_id) "
                    "VALUES (:mid, :org_id, :uid, :rid)"
                ),
                {"mid": uuid.uuid4(), "org_id": org_a, "uid": user_id, "rid": role_id},
            )

            await session.execute(text("SET LOCAL ROLE convora_app"))
            await clear_tenant_context(session)
            unset_count = (
                await session.execute(text("SELECT count(*) FROM organization_memberships"))
            ).scalar_one()
            assert unset_count == 0

            await set_tenant_context(session, org_b)
            other_org_count = (
                await session.execute(text("SELECT count(*) FROM organization_memberships"))
            ).scalar_one()
            assert other_org_count == 0

            await set_tenant_context(session, org_a)
            own_org_count = (
                await session.execute(text("SELECT count(*) FROM organization_memberships"))
            ).scalar_one()
            assert own_org_count == 1

            await session.rollback()
    finally:
        await engine.dispose()


async def _verify_tables_dropped(dsn: str) -> None:
    engine = create_async_db_engine(dsn, app_env="test")
    try:
        async with engine.connect() as conn:
            remaining = (
                await conn.execute(
                    text(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                        "AND tablename IN ('organizations', 'users', 'roles', "
                        "'organization_memberships', 'invitations', 'sessions', "
                        "'email_tokens', 'rate_limit_buckets', 'audit_logs')"
                    )
                )
            ).all()
            assert remaining == []
    finally:
        await engine.dispose()


def test_b14_migrations_roles_extensions_and_rls_on_postgres() -> None:
    """Verify B-14 upgrade, reversibility, alembic check, extensions, roles, and RLS."""
    dsn = _get_migration_dsn()

    alembic_cfg = Config(str(API_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    command.upgrade(alembic_cfg, "head")
    command.check(alembic_cfg)

    command.downgrade(alembic_cfg, "base")
    asyncio.run(_verify_tables_dropped(dsn))

    command.upgrade(alembic_cfg, "head")
    command.check(alembic_cfg)

    asyncio.run(_verify_postgres_foundation(dsn))
