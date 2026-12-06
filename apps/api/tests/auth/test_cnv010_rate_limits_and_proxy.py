"""CNV-010 tests for PostgreSQL rate limiting (B-04, S-05) and trusted proxy boundaries."""

from __future__ import annotations

import io
import logging
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from alembic.config import Config
from fastapi import APIRouter, Depends, Request
from sqlalchemy.exc import OperationalError

from app.auth.security import extract_client_ip
from app.config import Settings
from app.core.db import Base
from app.core.models import RateLimitBucket
from app.core.rate_limit import (
    RateLimitDecision,
    RateLimitPolicy,
    RateLimitUnavailableError,
    get_rate_limit_backend,
    rate_limit_dependency,
)
from tests.auth.conftest import AuthTestHarness


def _build_request(*, peer_ip: str | None, headers: dict[str, str] | None = None) -> Request:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "headers": raw_headers,
        "client": (peer_ip, 443) if peer_ip is not None else None,
    }
    return Request(scope)


def test_trusted_proxy_boundary_rejects_spoofed_headers() -> None:
    """X-Forwarded-For is honored strictly when peer belongs to configured trusted_proxies."""
    assert Settings(trusted_proxies="").trusted_proxy_networks == ()
    with pytest.raises(ValueError):
        _ = Settings(trusted_proxies="not-a-cidr").trusted_proxy_networks

    untrusted_req = _build_request(
        peer_ip="198.51.100.7",
        headers={"X-Forwarded-For": "203.0.113.9"},
    )
    assert extract_client_ip(untrusted_req, ()) == "198.51.100.7"

    trusted_nets = Settings(trusted_proxies="10.0.0.0/8, 172.16.0.1/32").trusted_proxy_networks
    # Untrusted peer cannot spoof even when trusted_proxies is populated.
    assert extract_client_ip(untrusted_req, trusted_nets) == "198.51.100.7"

    # Trusted proxy peels right-to-left skipping trusted hops, ignoring attacker-prepended IP.
    chained_req = _build_request(
        peer_ip="10.0.1.5",
        headers={"X-Forwarded-For": "9.9.9.9, 203.0.113.42, 172.16.0.1"},
    )
    assert extract_client_ip(chained_req, trusted_nets) == "203.0.113.42"

    # Malformed XFF hop fails safely to peer IP.
    malformed_req = _build_request(
        peer_ip="10.0.1.5",
        headers={"X-Forwarded-For": "evil-payload, 172.16.0.1"},
    )
    assert extract_client_ip(malformed_req, trusted_nets) == "10.0.1.5"


def test_b04_login_rate_limit_progressive_delay_and_non_enumeration(
    auth_harness: AuthTestHarness,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """B-04: 5 wrong logins trigger progressive delay then 429; succeeds after backoff expiry."""
    caplog.set_level(logging.DEBUG)
    pw = f"b04-valid-{secrets.token_hex(8)}"
    email = "b04-user@acme.example"

    assert (
        auth_harness.client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": pw, "organization_name": "B04 Org"},
        ).status_code
        == 202
    )
    verify_tok = parse_qs(urlparse(auth_harness.email_sink.outbox[0].verification_url).query)[
        "token"
    ][0]
    res = auth_harness.client.get("/api/v1/auth/verify", params={"token": verify_tok})
    assert res.status_code == 204

    # 5 wrong-password failures trigger progressive backoff delays & remaining countdown
    wrong_pw = f"wrong-{secrets.token_hex(8)}"
    remaining_vals: list[str] = []
    for _ in range(5):
        r = auth_harness.client.post(
            "/api/v1/auth/login", json={"email": email, "password": wrong_pw}
        )
        assert r.status_code == 401
        assert r.headers["X-RateLimit-Limit"] == "5"
        remaining_vals.append(r.headers["X-RateLimit-Remaining"])

    assert remaining_vals == ["4", "3", "2", "1", "0"]
    assert auth_harness.recorded_delays == [0.0, 0.25, 0.5, 1.0, 2.0]

    # 6th attempt within lockout fails 429 with Retry-After even with correct password
    blocked = auth_harness.client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert blocked.status_code == 429
    assert blocked.headers["content-type"].startswith("application/problem+json")
    assert blocked.headers["X-RateLimit-Remaining"] == "0"
    assert int(blocked.headers["Retry-After"]) >= 59
    assert int(blocked.headers["X-RateLimit-Reset"]) > int(auth_harness.clock.now().timestamp())

    # Unknown email behaves identically across 5 failures -> 429 (no account oracle)
    for _ in range(5):
        unk = auth_harness.client.post(
            "/api/v1/auth/login",
            json={"email": "unknown-b04@acme.example", "password": wrong_pw},
        )
        assert unk.status_code == 401
    unk_blocked = auth_harness.client.post(
        "/api/v1/auth/login",
        json={"email": "unknown-b04@acme.example", "password": wrong_pw},
    )
    assert unk_blocked.status_code == 429
    assert unk_blocked.json()["detail"] == blocked.json()["detail"]

    # After 61s lockout expiry, correct password succeeds from another client sharing backend
    auth_harness.clock.advance(61)
    second_instance = auth_harness.new_client()
    ok = second_instance.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert ok.status_code == 200
    assert "X-RateLimit-Limit" in ok.headers

    # Ensure no raw email/password entered PostgreSQL rate-limit bucket keys or server logs
    for key in auth_harness.rate_limits.buckets:
        assert email not in key
        assert "unknown-b04@acme.example" not in key
        assert "testclient" not in key
        assert len(key) == 64

    logs = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    assert pw not in logs
    assert email not in logs


def test_s05_reset_register_upload_and_ai_rate_limits_and_headers(
    auth_harness: AuthTestHarness,
) -> None:
    """S-05: enforce limits & headers on reset, register, and upload/AI dependencies + expiry."""
    # Mount sample upload and AI routes using the production reusable rate_limit_dependency hook
    sample_router = APIRouter(prefix="/api/v1")

    @sample_router.post("/_test-upload")
    async def sample_upload(
        _rl: RateLimitDecision = Depends(rate_limit_dependency("upload", scope="org_or_ip")),
    ) -> dict[str, str]:
        return {"status": "ok"}

    @sample_router.post("/_test-ai")
    async def sample_ai(
        _rl: RateLimitDecision = Depends(rate_limit_dependency("ai", scope="org_or_ip")),
    ) -> dict[str, str]:
        return {"status": "ok"}

    auth_harness.client.app.include_router(sample_router)  # type: ignore[union-attr]

    # 1. Password-reset request limit (default 3 / 900s) + spoofed XFF rejection
    for idx in range(3):
        res = auth_harness.client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "s05@acme.example"},
            headers={"X-Forwarded-For": f"203.0.113.{idx + 1}"},
        )
        assert res.status_code == 202
        assert res.headers["X-RateLimit-Remaining"] == str(2 - idx)

    blocked_reset = auth_harness.client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "s05@acme.example"},
        headers={"X-Forwarded-For": "198.51.100.99"},
    )
    assert blocked_reset.status_code == 429
    assert int(blocked_reset.headers["Retry-After"]) >= 1

    # Window reset after 901s restores quota
    auth_harness.clock.advance(901)
    assert (
        auth_harness.client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "s05@acme.example"},
        ).status_code
        == 202
    )

    # 2. Password-reset confirmation limit (default 5 / 900s)
    for idx in range(5):
        r_conf = auth_harness.client.post(
            "/api/v1/auth/password-reset/confirm",
            json={
                "token": f"token-{idx}",
                "new_password": f"reset-pw-{secrets.token_hex(8)}",
            },
        )
        assert r_conf.status_code == 400
    blocked_conf = auth_harness.client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": "token-6", "new_password": f"reset-pw-{secrets.token_hex(8)}"},
    )
    assert blocked_conf.status_code == 429

    # 3. Upload & AI policies enforce 429 + headers
    for _idx in range(auth_harness.settings.rate_limit_upload_limit):
        assert auth_harness.client.post("/api/v1/_test-upload").status_code == 200
    up_429 = auth_harness.client.post("/api/v1/_test-upload")
    assert up_429.status_code == 429
    assert int(up_429.headers["Retry-After"]) >= 1

    for _ in range(auth_harness.settings.rate_limit_ai_limit):
        assert auth_harness.client.post("/api/v1/_test-ai").status_code == 200
    ai_429 = auth_harness.client.post("/api/v1/_test-ai")
    assert ai_429.status_code == 429

    # 4. Expired buckets purge safely without deleting active future buckets
    import asyncio

    auth_harness.clock.advance(120)
    purged = asyncio.run(auth_harness.rate_limits.purge_expired(now=auth_harness.clock.now()))
    assert purged >= 2


def test_rate_limiter_fails_closed_on_database_error(auth_harness: AuthTestHarness) -> None:
    """Database errors in rate limiting fail closed with 503 problem+json and zero leaks."""

    class _FailingBackend:
        async def consume_quota(
            self, *, bucket_key: str, policy: RateLimitPolicy, now: object
        ) -> RateLimitDecision:
            raise RateLimitUnavailableError()

        async def inspect_lockout(
            self, *, bucket_key: str, policy: RateLimitPolicy, now: object
        ) -> None:
            raise RateLimitUnavailableError()

        async def record_failure(
            self, *, bucket_key: str, policy: RateLimitPolicy, now: object
        ) -> RateLimitDecision:
            raise OperationalError("SELECT 1", {}, Exception("db connection dropped"))

        async def reset_bucket(self, *, bucket_key: str) -> None:
            raise RateLimitUnavailableError()

        async def purge_expired(self, *, now: object, batch_limit: int = 500) -> int:
            raise RateLimitUnavailableError()

    auth_harness.client.app.dependency_overrides[get_rate_limit_backend] = lambda: _FailingBackend()  # type: ignore[union-attr]
    res = auth_harness.client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "owner@acme.example"},
    )
    assert res.status_code == 503
    assert res.headers["content-type"].startswith("application/problem+json")
    assert b"db connection dropped" not in res.content


def test_rate_limit_bucket_model_and_migration_0003_offline_ddl() -> None:
    """Verify RateLimitBucket metadata and Alembic offline DDL for 0003_auth_rate_limits."""
    assert "rate_limit_buckets" in Base.metadata.tables
    assert RateLimitBucket.__tablename__ == "rate_limit_buckets"

    api_root = Path(__file__).resolve().parents[2]
    buf_up = io.StringIO()
    cfg_up = Config(str(api_root / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(api_root / "alembic"))
    cfg_up.output_buffer = buf_up
    command.upgrade(cfg_up, "head", sql=True)
    ddl_up = buf_up.getvalue()

    for fragment in (
        "CREATE TABLE rate_limit_buckets",
        "ix_rate_limit_buckets_window_expires_at",
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE rate_limit_buckets TO convora_app",
    ):
        assert fragment in ddl_up

    buf_down = io.StringIO()
    cfg_down = Config(str(api_root / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(api_root / "alembic"))
    cfg_down.output_buffer = buf_down
    command.downgrade(cfg_down, "0003_auth_rate_limits:0002_auth_email_tokens", sql=True)
    ddl_down = buf_down.getvalue()
    assert "DROP TABLE rate_limit_buckets" in ddl_down
