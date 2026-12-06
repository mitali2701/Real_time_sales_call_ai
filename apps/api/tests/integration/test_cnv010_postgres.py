"""Live PostgreSQL 16 integration tests for CNV-010 (password reset, logout-all, rate limits)."""

from __future__ import annotations

import asyncio
import os
import secrets
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import cast
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.auth.email import ConsoleEmailSink
from app.auth.repository import SqlAuthRepository
from app.auth.security import PasswordService, hash_token
from app.config import Settings
from app.core.db import create_async_db_engine, create_session_factory, session_scope
from app.core.rate_limit import (
    PostgresRateLimitBackend,
    RateLimitPolicy,
    RateLimitUnavailableError,
)
from app.deps import get_db_session
from app.main import create_app
from tests.auth.conftest import StubClock


def _get_migration_dsn() -> str:
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping PostgreSQL CNV-010 test.")
    return dsn


def _hook_convora_role(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "begin")
    def _enforce_role(conn: Connection) -> None:
        conn.execute(text("SET LOCAL ROLE convora_app"))


def test_cnv010_postgres_password_reset_logout_all_and_rate_limits() -> None:
    """Exercise CNV-010 end-to-end against live PostgreSQL 16 + convora_app NOBYPASSRLS."""
    dsn = _get_migration_dsn()
    clock = StubClock()
    recorded_delays: list[float] = []

    async def _record_delay(sec: float) -> None:
        recorded_delays.append(sec)

    settings = Settings(
        app_env="test",
        app_base_url="https://testserver",
        allowed_origins="https://testserver",
        database_url=dsn,
        secret_key=secrets.token_hex(32),
        trusted_proxies="10.0.0.0/8",
    )
    app = create_app(settings)
    sink = ConsoleEmailSink()
    app.state.email_sender = sink
    app.state.password_service = PasswordService(time_cost=2, memory_cost=19456, parallelism=1)
    app.state.rate_limit_clock = clock.now
    app.state.rate_limit_delay_fn = _record_delay

    hooked: set[int] = set()

    async def _convora_db(request: Request) -> AsyncIterator[AsyncSession]:
        engine = cast(AsyncEngine, request.app.state.db_engine)
        if id(engine.sync_engine) not in hooked:
            hooked.add(id(engine.sync_engine))
            _hook_convora_role(engine)
        factory = cast(async_sessionmaker[AsyncSession], request.app.state.db_session_factory)
        async with session_scope(factory) as session:
            yield session

    app.dependency_overrides[get_db_session] = _convora_db

    email = f"cnv010-pg-{os.getpid()}@convora.example"
    old_pw = f"pg-old-{secrets.token_hex(10)}"
    new_pw = f"pg-new-{secrets.token_hex(10)}"

    with TestClient(app, base_url="https://testserver") as c1:
        # 1. Register + verify
        assert (
            c1.post(
                "/api/v1/auth/register",
                json={"email": email, "password": old_pw, "organization_name": "PG CNV-010"},
            ).status_code
            == 202
        )
        v_tok = parse_qs(urlparse(sink.outbox[-1].verification_url).query)["token"][0]
        assert c1.get("/api/v1/auth/verify", params={"token": v_tok}).status_code == 204

        # 2. Multi-session login + logout-all (share single TestClient event loop via cookies)
        r1 = c1.post("/api/v1/auth/login", json={"email": email, "password": old_pw})
        assert r1.status_code == 200
        sid1 = r1.cookies["__Host-convora_sid"]
        csrf1 = r1.json()["csrf_token"]

        c1.cookies.clear()
        r2 = c1.post("/api/v1/auth/login", json={"email": email, "password": old_pw})
        assert r2.status_code == 200
        sid2 = r2.cookies["__Host-convora_sid"]
        assert sid1 != sid2

        c1.cookies.clear()
        c1.cookies.set("__Host-convora_sid", sid1, domain="testserver")
        assert (
            c1.post(
                "/api/v1/auth/logout-all",
                headers={"X-CSRF-Token": csrf1, "Origin": "https://testserver"},
            ).status_code
            == 204
        )
        c1.cookies.set("__Host-convora_sid", sid1, domain="testserver")
        assert c1.get("/api/v1/me").status_code == 401
        c1.cookies.set("__Host-convora_sid", sid2, domain="testserver")
        assert c1.get("/api/v1/me").status_code == 401
        c1.cookies.clear()

        # 3. Login back-off & 429 persisted in Postgres rate_limit_buckets, cleared after 61s
        for _ in range(5):
            assert (
                c1.post(
                    "/api/v1/auth/login",
                    json={"email": email, "password": f"bad-{secrets.token_hex(6)}"},
                ).status_code
                == 401
            )
        locked = c1.post("/api/v1/auth/login", json={"email": email, "password": old_pw})
        assert locked.status_code == 429
        assert int(locked.headers["Retry-After"]) >= 59

        clock.advance(61)
        relogin = c1.post("/api/v1/auth/login", json={"email": email, "password": old_pw})
        assert relogin.status_code == 200

        # 4. Password reset request -> confirm -> all active sessions revoked + token single-use
        assert (
            c1.post("/api/v1/auth/password-reset/request", json={"email": email}).status_code == 202
        )
        r_tok = parse_qs(urlparse(sink.reset_outbox[-1].reset_url).query)["token"][0]
        assert (
            c1.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": r_tok, "new_password": new_pw},
            ).status_code
            == 204
        )
        # Replay rejected & pre-reset session cookie rejected
        assert (
            c1.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": r_tok, "new_password": old_pw},
            ).status_code
            == 400
        )
        assert c1.get("/api/v1/me").status_code == 401
        assert (
            c1.post("/api/v1/auth/login", json={"email": email, "password": old_pw}).status_code
            == 401
        )
        assert (
            c1.post("/api/v1/auth/login", json={"email": email, "password": new_pw}).status_code
            == 200
        )

    # 5. Concurrent PostgreSQL race checks + bucket privacy + expired purge + DB fail-closed check
    async def _verify_pg_concurrency_and_privacy() -> None:
        engine = create_async_db_engine(dsn, app_env="test")
        _hook_convora_role(engine)
        factory = create_session_factory(engine)
        try:
            # 5a. Concurrent quota hits (8 callers on limit=5): strictly 5 allowed, 3 denied.
            policy = RateLimitPolicy(name="pg_race_test", limit=5, window_seconds=60)
            race_key = hash_token(f"race-{secrets.token_hex(8)}")
            now = clock.now()

            async def _hit_quota() -> bool:
                async with session_scope(factory) as s:
                    backend = PostgresRateLimitBackend(s)
                    return (
                        await backend.consume_quota(bucket_key=race_key, policy=policy, now=now)
                    ).allowed

            results = await asyncio.gather(*(_hit_quota() for _ in range(8)))
            assert results.count(True) == 5
            assert results.count(False) == 3

            # 5b. Concurrent single-use password-reset claim across two Postgres connections.
            async with session_scope(factory) as s:
                repo = SqlAuthRepository(s)
                user = await repo.get_user_by_email(email)
                assert user is not None
                concurrent_tok = secrets.token_urlsafe(32)
                await repo.create_password_reset_token(
                    user_id=user.id,
                    token_hash=hash_token(concurrent_tok),
                    expires_at=now + timedelta(minutes=15),
                )
                await repo.commit()

            svc = PasswordService(time_cost=2, memory_cost=19456, parallelism=1)
            next_hash = svc.hash_password(f"race-pw-{secrets.token_hex(8)}")

            async def _claim_reset() -> bool:
                async with session_scope(factory) as s:
                    repo = SqlAuthRepository(s)
                    uid = await repo.claim_password_reset_token_and_update_password(
                        token_hash=hash_token(concurrent_tok),
                        new_password_hash=next_hash,
                        now=now,
                    )
                    await repo.commit()
                    return uid is not None

            claim_outcomes = await asyncio.gather(_claim_reset(), _claim_reset())
            assert claim_outcomes.count(True) == 1
            assert claim_outcomes.count(False) == 1

            # 5c. Inspect bucket keys contain no raw email/IP/token and purge works cleanly.
            async with session_scope(factory) as s:
                keys = (
                    await s.execute(text("SELECT bucket_key FROM rate_limit_buckets"))
                ).scalars().all()
                assert all(email not in k and len(k) == 64 for k in keys)

                backend = PostgresRateLimitBackend(s)
                purged = await backend.purge_expired(now=now + timedelta(hours=2))
                assert purged >= 1

            # 5d. DB error fails closed cleanly.
            bad_sess = mock.AsyncMock()
            bad_sess.execute.side_effect = OperationalError("INSERT", {}, Exception("pg down"))
            failing_backend = PostgresRateLimitBackend(bad_sess)
            with pytest.raises(RateLimitUnavailableError):
                await failing_backend.consume_quota(bucket_key=race_key, policy=policy, now=now)
            bad_sess.rollback.assert_awaited_once()
        finally:
            await engine.dispose()

    asyncio.run(_verify_pg_concurrency_and_privacy())
    # 5 sequential failed logins ([0.0, 0.25, 0.5, 1.0, 2.0]) + 1 post-reset old_pw attempt (0.0)
    assert recorded_delays == [0.0, 0.25, 0.5, 1.0, 2.0, 0.0]
