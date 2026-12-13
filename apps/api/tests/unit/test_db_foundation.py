"""Unit tests for CNV-007 database configuration, TLS enforcement, models, and offline DDL."""

from __future__ import annotations

import io
import ssl
import uuid
from pathlib import Path
from unittest import mock

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.config import Settings
from app.core.db import (
    Base,
    check_database_health,
    clear_tenant_context,
    create_async_db_engine,
    create_session_factory,
    resolve_async_database_url,
    session_scope,
    set_tenant_context,
)
from app.core.models import (
    SYSTEM_ROLES,
    AuditLog,
    Organization,
    OrganizationMembership,
    Role,
    Session,
    User,
)

API_ROOT = Path(__file__).resolve().parents[2]


def test_resolve_async_database_url_normalizes_postgres_and_enforces_tls() -> None:
    """TLS is enforced outside local/test environments and rejected if disabled."""
    local_url, local_args = resolve_async_database_url(
        "postgresql://user:pw@127.0.0.1:5432/convora",
        app_env="local",
    )
    assert local_url == "postgresql+asyncpg://user:pw@127.0.0.1:5432/convora"
    assert local_args == {}

    prod_url, prod_args = resolve_async_database_url(
        "postgresql+psycopg://user:pw@db.example:5432/convora",
        app_env="production",
    )
    assert prod_url == "postgresql+asyncpg://user:pw@db.example:5432/convora"
    assert prod_args == {"ssl": "require"}

    _, verify_args = resolve_async_database_url(
        "postgres://user:pw@db.example:5432/convora?sslmode=verify-full",
        app_env="staging",
    )
    assert isinstance(verify_args["ssl"], ssl.SSLContext)
    assert verify_args["ssl"].verify_mode == ssl.CERT_REQUIRED
    assert verify_args["ssl"].check_hostname is True

    _, verify_ca_args = resolve_async_database_url(
        "postgres://user:pw@db.example:5432/convora?sslmode=verify-ca",
        app_env="staging",
    )
    assert isinstance(verify_ca_args["ssl"], ssl.SSLContext)
    assert verify_ca_args["ssl"].verify_mode == ssl.CERT_REQUIRED
    assert verify_ca_args["ssl"].check_hostname is False

    neon_url, neon_args = resolve_async_database_url(
        "postgresql://convora_app:pw@ep-demo-123.us-east-2.aws.neon.tech/convora"
        "?sslmode=require&channel_binding=require&options=endpoint%3Dep-demo-123",
        app_env="production",
    )
    assert neon_url == "postgresql+asyncpg://convora_app:pw@ep-demo-123.us-east-2.aws.neon.tech/convora"
    assert "channel_binding" not in neon_url
    assert neon_args["ssl"] == "require"
    assert neon_args["server_settings"] == {"endpoint": "ep-demo-123"}

    _, local_tls_args = resolve_async_database_url(
        "postgresql://user:pw@db.example:5432/convora?ssl=true",
        app_env="test",
    )
    assert local_tls_args == {"ssl": "require"}

    with pytest.raises(ValueError, match="TLS cannot be disabled"):
        resolve_async_database_url(
            "postgresql://user:pw@db.example:5432/convora?sslmode=disable",
            app_env="production",
        )


def test_resolve_async_database_url_rejects_empty_or_non_postgres() -> None:
    """Empty or non-PostgreSQL DSNs fail closed."""
    with pytest.raises(ValueError, match="must not be empty"):
        resolve_async_database_url("   ")

    with pytest.raises(ValueError, match="PostgreSQL is required"):
        resolve_async_database_url("sqlite+aiosqlite:///./local.db")


def test_settings_environment_helper_and_engine_factory() -> None:
    """Settings.is_local_or_test and engine/session helpers construct cleanly."""
    assert Settings(app_env="local").is_local_or_test is True
    assert Settings(app_env="test").is_local_or_test is True
    assert Settings(app_env="production").is_local_or_test is False

    engine = create_async_db_engine(
        "postgresql://user:pw@127.0.0.1:5432/convora",
        app_env="test",
    )
    factory = create_session_factory(engine)
    assert str(engine.url).startswith("postgresql+asyncpg://")
    assert factory.kw["expire_on_commit"] is False


@pytest.mark.anyio
async def test_tenant_context_health_and_session_scope_helpers() -> None:
    """Tenant context setters use transaction-local set_config and session_scope rolls back."""
    fake_session = mock.AsyncMock()
    org_id = uuid.uuid4()

    await set_tenant_context(fake_session, org_id)
    assert fake_session.execute.await_count == 1
    stmt, params = fake_session.execute.await_args.args
    assert "set_config('app.org_id', :org_id, true)" in str(stmt)
    assert params == {"org_id": str(org_id)}

    await clear_tenant_context(fake_session)
    assert fake_session.execute.await_count == 2
    assert "set_config('app.org_id', '', true)" in str(fake_session.execute.await_args.args[0])

    fake_result = mock.MagicMock()
    fake_result.scalar_one.return_value = 1
    fake_conn = mock.AsyncMock()
    fake_conn.execute.return_value = fake_result
    fake_ctx = mock.AsyncMock()
    fake_ctx.__aenter__.return_value = fake_conn
    fake_ctx.__aexit__.return_value = False
    fake_engine = mock.MagicMock()
    fake_engine.connect.return_value = fake_ctx

    assert await check_database_health(fake_engine) is True
    assert isinstance(fake_conn.execute.await_args.args[0], type(text("SELECT 1")))

    scoped_session = mock.AsyncMock()
    scoped_ctx = mock.AsyncMock()
    scoped_ctx.__aenter__.return_value = scoped_session
    scoped_ctx.__aexit__.return_value = False
    factory = mock.MagicMock(return_value=scoped_ctx)

    with pytest.raises(RuntimeError, match="boom"):
        async with session_scope(factory) as sess:
            assert sess is scoped_session
            raise RuntimeError("boom")
    scoped_session.rollback.assert_awaited_once()


def test_core_models_match_section_11_foundation_catalogue() -> None:
    """All six CNV-007 foundation tables and seven system roles are registered on Base."""
    expected_tables = {
        "organizations",
        "users",
        "roles",
        "organization_memberships",
        "sessions",
        "audit_logs",
    }
    assert expected_tables.issubset(Base.metadata.tables.keys())
    assert len(SYSTEM_ROLES) == 7
    assert {name for name, _ in SYSTEM_ROLES} == {
        "owner",
        "admin",
        "manager",
        "sales",
        "support",
        "analyst",
        "read_only",
    }
    assert Organization.__tablename__ == "organizations"
    assert User.__tablename__ == "users"
    assert Role.__tablename__ == "roles"
    assert OrganizationMembership.__tablename__ == "organization_memberships"
    assert Session.__tablename__ == "sessions"
    assert AuditLog.__tablename__ == "audit_logs"


def test_alembic_offline_sql_generation_includes_extensions_roles_and_rls() -> None:
    """Offline Alembic SQL generation emits pgvector, pgcrypto, convora_app, and RLS DDL."""
    buf = io.StringIO()
    alembic_cfg = Config(str(API_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    alembic_cfg.output_buffer = buf

    command.upgrade(alembic_cfg, "head", sql=True)
    ddl = buf.getvalue()

    for expected_fragment in (
        "CREATE EXTENSION IF NOT EXISTS vector",
        "CREATE EXTENSION IF NOT EXISTS pgcrypto",
        "CREATE TABLE organizations",
        "CREATE TABLE users",
        "CREATE TABLE roles",
        "CREATE TABLE organization_memberships",
        "CREATE TABLE sessions",
        "CREATE TABLE audit_logs",
        "CREATE ROLE convora_app WITH LOGIN",
        "NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION",
        "ALTER TABLE organization_memberships ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE organization_memberships FORCE ROW LEVEL SECURITY",
        "ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE audit_logs FORCE ROW LEVEL SECURITY",
    ):
        assert expected_fragment in ddl
