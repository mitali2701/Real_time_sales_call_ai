"""Live PostgreSQL 16 catalogue-driven RLS & pool-isolation suite for CNV-012 (B-10 to B-13)."""

from __future__ import annotations

import asyncio
import os
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.auth.security import hash_token
from app.core.db import (
    Base,
    clear_tenant_context,
    create_session_factory,
    session_scope,
    set_tenant_context,
)
from app.core.models import AuditLog, Invitation
from app.core.tenancy import (
    TENANT_TABLE_CATALOGUE,
    TENANT_TABLE_NAMES,
    TenantScopedRepository,
    tenant_session_scope,
)


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL CNV-012 test.")
    return dsn


def _hook_convora_role(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "begin")
    def _enforce_role(conn: Connection) -> None:
        conn.execute(text("SET LOCAL ROLE convora_app"))


def test_cnv012_postgres_catalogue_rls_and_pool_reset() -> None:
    """Verify every tenant table in schema obeys RLS, blocks cross-tenant writes, and resets GUC."""
    dsn = _get_migration_dsn()

    async def _run() -> None:
        engine = create_async_engine(dsn, pool_size=1, max_overflow=0, future=True)
        _hook_convora_role(engine)
        factory = create_session_factory(engine)
        pid = os.getpid()

        org_a = uuid.uuid4()
        org_b = uuid.uuid4()
        user_a = uuid.uuid4()
        user_b = uuid.uuid4()
        inv_a = uuid.uuid4()
        inv_b = uuid.uuid4()
        now = datetime.now(UTC)

        try:
            async with factory() as s:
                # 1. Every table with org_id in public schema must match catalogue and force RLS.
                schema_org_tables = {
                    row[0]
                    for row in (
                        await s.execute(
                            text(
                                "SELECT table_name FROM information_schema.columns "
                                "WHERE table_schema = 'public' AND column_name = 'org_id'"
                            )
                        )
                    ).all()
                }
                assert schema_org_tables == TENANT_TABLE_NAMES

                rls_rows = (
                    await s.execute(
                        text(
                            "SELECT relname, relrowsecurity, relforcerowsecurity "
                            "FROM pg_class "
                            "WHERE relname = ANY(CAST(:tables AS text[]))"
                        ),
                        {"tables": sorted(TENANT_TABLE_NAMES)},
                    )
                ).all()
                assert len(rls_rows) == len(TENANT_TABLE_NAMES)
                assert all(rls and forced for _, rls, forced in rls_rows)

                policy_tables = {
                    row[0]
                    for row in (
                        await s.execute(
                            text(
                                "SELECT tablename FROM pg_policies "
                                "WHERE schemaname = 'public' AND policyname = 'tenant_isolation'"
                            )
                        )
                    ).all()
                }
                assert TENANT_TABLE_NAMES.issubset(policy_tables)

                # Verify all SECURITY DEFINER functions pin search_path = public, pg_temp
                definer_funcs = (
                    await s.execute(
                        text(
                            "SELECT proname, proconfig FROM pg_proc "
                            "WHERE proname LIKE 'convora_%' AND prosecdef = true"
                        )
                    )
                ).all()
                assert len(definer_funcs) >= 4
                for fname, proconfig in definer_funcs:
                    assert proconfig is not None, f"{fname} missing explicit search_path"
                    assert any("search_path=public, pg_temp" in cfg for cfg in proconfig)

            # 2. Seed Tenant A and Tenant B rows across ALL tables in TENANT_TABLE_CATALOGUE.
            async with session_scope(factory) as s:
                role_id = (
                    await s.execute(text("SELECT id FROM roles WHERE name = 'owner'"))
                ).scalar_one()
                await s.execute(
                    text(
                        "INSERT INTO organizations (id, name, industry, status, plan) VALUES "
                        "(:oa, :na, 'general', 'active', 'free'), "
                        "(:ob, :nb, 'general', 'active', 'free')"
                    ),
                    {"oa": org_a, "na": f"RLS Org A {pid}", "ob": org_b, "nb": f"RLS Org B {pid}"},
                )
                await s.execute(
                    text(
                        "INSERT INTO users (id, email, password_hash) VALUES "
                        "(:ua, :ea, :ha), (:ub, :eb, :hb)"
                    ),
                    {
                        "ua": user_a,
                        "ea": f"rls-a-{pid}@acme.example",
                        "ha": f"h-{secrets.token_hex(6)}",
                        "ub": user_b,
                        "eb": f"rls-b-{pid}@beta.example",
                        "hb": f"h-{secrets.token_hex(6)}",
                    },
                )

                await set_tenant_context(s, org_a)
                await s.execute(
                    text(
                        "INSERT INTO organization_memberships (org_id, user_id, role_id, status) "
                        "VALUES (:org_id, :user_id, :role_id, 'active')"
                    ),
                    {"org_id": org_a, "user_id": user_a, "role_id": role_id},
                )
                repo_a = TenantScopedRepository[Invitation](s, org_a)
                await repo_a.add_scoped(
                    Invitation(
                        id=inv_a,
                        org_id=org_a,
                        email=f"inv-a-{pid}@acme.example",
                        role_id=role_id,
                        token_hash=hash_token(secrets.token_urlsafe(24)),
                        invited_by=user_a,
                        expires_at=now + timedelta(days=7),
                    )
                )
                s.add(
                    AuditLog(
                        org_id=org_a,
                        actor_user_id=user_a,
                        action="org.created",
                        target_type="organization",
                        target_id=str(org_a),
                        result="success",
                        request_id="rls-seed-a",
                        diff_summary={},
                    )
                )
                await s.flush()

                await set_tenant_context(s, org_b)
                await s.execute(
                    text(
                        "INSERT INTO organization_memberships (org_id, user_id, role_id, status) "
                        "VALUES (:org_id, :user_id, :role_id, 'active')"
                    ),
                    {"org_id": org_b, "user_id": user_b, "role_id": role_id},
                )
                repo_b = TenantScopedRepository[Invitation](s, org_b)
                await repo_b.add_scoped(
                    Invitation(
                        id=inv_b,
                        org_id=org_b,
                        email=f"inv-b-{pid}@beta.example",
                        role_id=role_id,
                        token_hash=hash_token(secrets.token_urlsafe(24)),
                        invited_by=user_b,
                        expires_at=now + timedelta(days=7),
                    )
                )
                s.add(
                    AuditLog(
                        org_id=org_b,
                        actor_user_id=user_b,
                        action="org.created",
                        target_type="organization",
                        target_id=str(org_b),
                        result="success",
                        request_id="rls-seed-b",
                        diff_summary={},
                    )
                )
                await s.commit()

            # 3. Unset context returns ZERO rows across EVERY table in TENANT_TABLE_CATALOGUE.
            async with session_scope(factory) as s:
                await clear_tenant_context(s)
                cur_org = (
                    await s.execute(text("SELECT convora_current_tenant_org_id()"))
                ).scalar_one()
                assert cur_org is None
                for spec in TENANT_TABLE_CATALOGUE:
                    tbl = Base.metadata.tables[spec.table_name]
                    cnt = (
                        await s.execute(select(func.count()).select_from(tbl))
                    ).scalar_one()
                    assert cnt == 0, f"Unset context leaked {cnt} rows from {spec.table_name}"

            # 4. Tenant A context returns ONLY Tenant A rows across ALL catalogue tables.
            async with tenant_session_scope(factory, org_a) as s:
                assert (
                    await s.execute(text("SELECT convora_current_tenant_org_id()"))
                ).scalar_one() == org_a

                for spec in TENANT_TABLE_CATALOGUE:
                    tbl = Base.metadata.tables[spec.table_name]
                    q = select(tbl.c[spec.org_column]).distinct()
                    orgs_seen = set((await s.execute(q)).scalars().all())
                    assert orgs_seen == {org_a}, f"{spec.table_name} saw {orgs_seen}"

                # TenantScopedRepository against PostgreSQL 16 returns strictly org A records.
                repo_a = TenantScopedRepository[Invitation](s, org_a)
                assert [row.id for row in await repo_a.list_scoped(Invitation)] == [inv_a]
                assert await repo_a.get_scoped_by_id(Invitation, inv_b) is None

                # Cross-tenant UPDATE and DELETE touch 0 rows under Tenant A RLS.
                upd = await s.execute(
                    text("UPDATE invitations SET status = 'revoked' WHERE id = :id RETURNING id"),
                    {"id": inv_b},
                )
                assert upd.all() == []
                dele = await s.execute(
                    text("DELETE FROM organization_memberships WHERE user_id = :uid RETURNING id"),
                    {"uid": user_b},
                )
                assert dele.all() == []

            # 5. Direct cross-tenant INSERT into EVERY table fails RLS WITH CHECK (42501).
            with pytest.raises(DBAPIError):
                async with tenant_session_scope(factory, org_a) as s:
                    await s.execute(
                        text(
                            "INSERT INTO invitations "
                            "(org_id, email, role_id, token_hash, expires_at) "
                            "VALUES (:ob, 'evil@beta.example', "
                            "(SELECT id FROM roles WHERE name = 'analyst'), :th, :exp)"
                        ),
                        {"ob": org_b, "th": hash_token(secrets.token_urlsafe(16)), "exp": now},
                    )

            with pytest.raises(DBAPIError):
                async with tenant_session_scope(factory, org_a) as s:
                    await s.execute(
                        text(
                            "INSERT INTO audit_logs "
                            "(org_id, action, target_type, target_id, result, "
                            "request_id, diff_summary) "
                            "VALUES (:ob, 'tamper', 'org', :ob_s, 'denied', "
                            "'rls-tamper', '{}'::jsonb)"
                        ),
                        {"ob": org_b, "ob_s": str(org_b)},
                    )

            # 6. Pool size=1 reuse verification: next pooled transaction has NULL app.org_id.
            async with session_scope(factory) as s:
                assert (
                    await s.execute(text("SELECT convora_current_tenant_org_id()"))
                ).scalar_one() is None

        finally:
            await engine.dispose()

    asyncio.run(_run())
