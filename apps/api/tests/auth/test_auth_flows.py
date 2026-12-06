"""End-to-end API, session, CSRF, audit, and security tests (B-01..B-05, B-09, S-03, S-06)."""

from __future__ import annotations

import logging
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from app.auth.security import hash_token
from tests.auth.conftest import AuthTestHarness


def _extract_verification_token(verification_url: str) -> str:
    parsed = urlparse(verification_url)
    return parse_qs(parsed.query)["token"][0]


def _server_log_text(caplog: pytest.LogCaptureFixture) -> str:
    """Collect server/app log output excluding client-side httpx URL debug traces."""
    return "\n".join(
        rec.getMessage() for rec in caplog.records if not rec.name.startswith("httpx")
    )


def test_b01_b02_register_verify_single_use_and_expiry(
    auth_harness: AuthTestHarness,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """B-01/B-02: Registration is atomic, non-enumerating, hashed, audited, single-use verified."""
    caplog.set_level(logging.DEBUG)
    passphrase = f"owner-pass-{secrets.token_hex(8)}"
    reg_payload = {
        "email": "Founder@Acme.Example ",
        "password": passphrase,
        "organization_name": "Acme Motors",
        "industry": "car_showroom",
    }

    res1 = auth_harness.client.post("/api/v1/auth/register", json=reg_payload)
    assert res1.status_code == 202
    assert len(auth_harness.repo.orgs) == 1
    assert len(auth_harness.repo.users) == 1
    user = next(iter(auth_harness.repo.users.values()))
    assert user.email == "founder@acme.example"
    assert user.email_verified_at is None
    assert user.password_hash.startswith("$argon2id$")
    assert user.password_hash != passphrase
    assert len(auth_harness.repo.memberships) == 1
    assert auth_harness.repo.memberships[0].role == "owner"
    assert len(auth_harness.email_sink.outbox) == 1
    assert any(
        a.action == "auth.register" and a.result == "success"
        for a in auth_harness.repo.audit_logs
    )

    outbound = auth_harness.email_sink.outbox[0]
    raw_verify_token = _extract_verification_token(outbound.verification_url)
    assert raw_verify_token not in auth_harness.repo.email_tokens
    assert hash_token(raw_verify_token) in auth_harness.repo.email_tokens

    # B-02: duplicate registration returns identical 202 and creates no second account/org
    res2 = auth_harness.client.post("/api/v1/auth/register", json=reg_payload)
    assert res2.status_code == 202
    assert res2.json() == res1.json()
    assert len(auth_harness.repo.orgs) == 1
    assert len(auth_harness.repo.users) == 1

    # Invalid token fails generically
    bad_verify = auth_harness.client.get("/api/v1/auth/verify", params={"token": "invalid-token"})
    assert bad_verify.status_code == 400
    assert bad_verify.headers["content-type"].startswith("application/problem+json")

    # Valid verification succeeds with 204 and marks email_verified_at
    ok_verify = auth_harness.client.get("/api/v1/auth/verify", params={"token": raw_verify_token})
    assert ok_verify.status_code == 204
    verified_user = next(iter(auth_harness.repo.users.values()))
    assert verified_user.email_verified_at is not None

    # Replay of single-use token is rejected
    replay_verify = auth_harness.client.get(
        "/api/v1/auth/verify", params={"token": raw_verify_token}
    )
    assert replay_verify.status_code == 400

    # Ensure no raw passwords or verification tokens entered server logs
    logs = _server_log_text(caplog)
    assert passphrase not in logs
    assert raw_verify_token not in logs


def test_expired_verification_token_is_rejected(auth_harness: AuthTestHarness) -> None:
    """Verification tokens older than 24h TTL are rejected cleanly."""
    res = auth_harness.client.post(
        "/api/v1/auth/register",
        json={
            "email": "expired@acme.example",
            "password": f"expired-pass-{secrets.token_hex(8)}",
            "organization_name": "Expired Org",
        },
    )
    assert res.status_code == 202
    raw_token = _extract_verification_token(auth_harness.email_sink.outbox[0].verification_url)
    auth_harness.repo.expire_all_email_tokens()

    verify_res = auth_harness.client.get("/api/v1/auth/verify", params={"token": raw_token})
    assert verify_res.status_code == 400
    assert verify_res.json()["status"] == 400


def test_b03_b04_b05_b07_b09_s03_s06_login_session_csrf_and_logout(
    auth_harness: AuthTestHarness,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify pre-verify refusal, generic errors, cookie flags, CSRF/S-03, fixation S-06, B-05."""
    caplog.set_level(logging.DEBUG)
    passphrase = f"session-pass-{secrets.token_hex(8)}"

    auth_harness.client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@showroom.example",
            "password": passphrase,
            "organization_name": "Showroom One",
        },
    )
    raw_verify_token = _extract_verification_token(
        auth_harness.email_sink.outbox[0].verification_url
    )

    # B-03: login before verification fails with generic detail matching wrong pw / unknown email
    unverified_login = auth_harness.client.post(
        "/api/v1/auth/login",
        json={"email": "owner@showroom.example", "password": passphrase},
    )
    wrong_pw_login = auth_harness.client.post(
        "/api/v1/auth/login",
        json={"email": "owner@showroom.example", "password": f"wrong-{secrets.token_hex(8)}"},
    )
    unknown_login = auth_harness.client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@showroom.example", "password": passphrase},
    )
    assert unverified_login.status_code == 401
    assert wrong_pw_login.status_code == 401
    assert unknown_login.status_code == 401
    assert (
        unverified_login.json()["detail"]
        == wrong_pw_login.json()["detail"]
        == unknown_login.json()["detail"]
    )

    # B-07: /me without session fails 401
    assert auth_harness.client.get("/api/v1/me").status_code == 401

    # Verify email and authenticate
    verify_res = auth_harness.client.get("/api/v1/auth/verify", params={"token": raw_verify_token})
    assert verify_res.status_code == 204
    login_res = auth_harness.client.post(
        "/api/v1/auth/login",
        json={"email": "OWNER@SHOWROOM.EXAMPLE", "password": passphrase},
    )
    assert login_res.status_code == 200
    body = login_res.json()
    assert body["email"] == "owner@showroom.example"
    assert body["role"] == "owner"
    csrf_token = body["csrf_token"]

    set_cookie = login_res.headers["set-cookie"]
    assert "__Host-convora_sid=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Secure" in set_cookie
    assert "samesite=lax" in set_cookie.lower()
    assert "Domain=" not in set_cookie

    sid_1 = auth_harness.client.cookies.get("__Host-convora_sid")
    assert sid_1 is not None
    # Server stores only hashes, never raw session cookie or raw CSRF secret
    stored_sessions = list(auth_harness.repo.sessions.values())
    assert len(stored_sessions) == 1
    assert stored_sessions[0].token_hash == hash_token(sid_1)
    assert stored_sessions[0].token_hash != sid_1
    assert stored_sessions[0].csrf_token_hash == hash_token(csrf_token)
    assert stored_sessions[0].csrf_token_hash != csrf_token

    # /me returns active user & organization
    me_res = auth_harness.client.get("/api/v1/me")
    assert me_res.status_code == 200
    assert me_res.json()["active_org_id"] == body["active_org_id"]
    assert me_res.json()["csrf_token"] == csrf_token

    # S-06: session fixation attempt rotates session ID and revokes prior session
    login2_res = auth_harness.client.post(
        "/api/v1/auth/login",
        json={"email": "owner@showroom.example", "password": passphrase},
    )
    assert login2_res.status_code == 200
    sid_2 = auth_harness.client.cookies.get("__Host-convora_sid")
    assert sid_2 is not None and sid_2 != sid_1
    old_session = new_session = None
    for s in auth_harness.repo.sessions.values():
        if s.token_hash == hash_token(sid_1):
            old_session = s
        if s.token_hash == hash_token(sid_2):
            new_session = s
    assert old_session is not None and old_session.revoked_at is not None
    assert new_session is not None and new_session.revoked_at is None
    csrf_2 = login2_res.json()["csrf_token"]

    # Presenting stale sid_1 is immediately rejected
    fresh_stale_me = auth_harness.client.__class__(
        auth_harness.client.app,
        base_url="https://testserver",
        cookies={"__Host-convora_sid": sid_1},
    ).get("/api/v1/me")
    assert fresh_stale_me.status_code == 401
    # Client jar holding sid_2 remains valid
    assert auth_harness.client.get("/api/v1/me").status_code == 200

    # B-09 & S-03: missing/invalid CSRF or forged Origin / Sec-Fetch-Site rejected with 403
    assert auth_harness.client.post("/api/v1/auth/logout").status_code == 403
    assert (
        auth_harness.client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": "wrong-csrf"},
        ).status_code
        == 403
    )
    assert (
        auth_harness.client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": csrf_2, "Origin": "https://evil.example"},
        ).status_code
        == 403
    )
    assert (
        auth_harness.client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": csrf_2, "Sec-Fetch-Site": "cross-site"},
        ).status_code
        == 403
    )
    assert (
        auth_harness.client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": csrf_2, "Referer": "https://evil.example/csrf"},
        ).status_code
        == 403
    )

    # B-05: valid logout returns 204 and revokes session immediately
    logout_res = auth_harness.client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": csrf_2, "Origin": "https://testserver"},
    )
    assert logout_res.status_code == 204

    post_logout_client = auth_harness.client.__class__(
        auth_harness.client.app,
        base_url="https://testserver",
        cookies={"__Host-convora_sid": sid_2},
    )
    assert post_logout_client.get("/api/v1/me").status_code == 401
    assert (
        post_logout_client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": csrf_2},
        ).status_code
        == 401
    )

    # Verify zero secrets/tokens/passwords appeared in server logs
    logs = _server_log_text(caplog)
    for secret in (passphrase, raw_verify_token, sid_1, sid_2, csrf_token, csrf_2):
        assert secret not in logs


def test_b15_extra_fields_and_idle_timeout_revocation(auth_harness: AuthTestHarness) -> None:
    """B-15 rejects extra payload fields as problem+json; idle timeout invalidates session."""
    idle_pass = f"idle-pass-{secrets.token_hex(8)}"
    bad_reg = auth_harness.client.post(
        "/api/v1/auth/register",
        json={
            "email": "extra@acme.example",
            "password": idle_pass,
            "organization_name": "Extra Org",
            "is_platform_admin": True,
        },
    )
    assert bad_reg.status_code == 422
    assert bad_reg.headers["content-type"].startswith("application/problem+json")
    assert bad_reg.json()["status"] == 422

    # Register, verify, login
    auth_harness.client.post(
        "/api/v1/auth/register",
        json={
            "email": "idle@acme.example",
            "password": idle_pass,
            "organization_name": "Idle Org",
        },
    )
    token = _extract_verification_token(auth_harness.email_sink.outbox[0].verification_url)
    auth_harness.client.get("/api/v1/auth/verify", params={"token": token})
    assert (
        auth_harness.client.post(
            "/api/v1/auth/login",
            json={"email": "idle@acme.example", "password": idle_pass},
        ).status_code
        == 200
    )

    # Exceed 60-minute idle timeout
    sid_hash = next(iter(auth_harness.repo.sessions))
    sess = auth_harness.repo.sessions[sid_hash]
    from dataclasses import replace

    auth_harness.repo.sessions[sid_hash] = replace(
        sess,
        last_seen_at=datetime.now(UTC) - timedelta(minutes=65),
    )
    assert auth_harness.client.get("/api/v1/me").status_code == 401
