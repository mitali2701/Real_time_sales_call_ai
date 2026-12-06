"""CNV-010 tests for password reset lifecycle (B-06) and logout-all session revocation."""

from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from app.auth.security import hash_token
from app.errors import ProblemError
from tests.auth.conftest import AuthTestHarness


def _extract_token(url: str) -> str:
    return parse_qs(urlparse(url).query)["token"][0]


def _server_log_text(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(
        rec.getMessage() for rec in caplog.records if not rec.name.startswith("httpx")
    )


def _register_and_verify(harness: AuthTestHarness, *, email: str, password: str, org: str) -> None:
    reg = harness.client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "organization_name": org},
    )
    assert reg.status_code == 202
    verify_tok = _extract_token(harness.email_sink.outbox[-1].verification_url)
    res = harness.client.get("/api/v1/auth/verify", params={"token": verify_tok})
    assert res.status_code == 204


def test_b06_password_reset_lifecycle_reuse_expiry_purpose_and_session_revocation(
    auth_harness: AuthTestHarness,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """B-06: verify single-use 15m reset tokens, session revocation, enumeration, and logs."""
    caplog.set_level(logging.DEBUG)
    old_pw = f"old-pass-{secrets.token_hex(8)}"
    new_pw = f"new-pass-{secrets.token_hex(8)}"
    email = "reset-owner@acme.example"

    _register_and_verify(auth_harness, email=email, password=old_pw, org="Reset Org")

    # Open two concurrent sessions on separate clients for the same user
    client_1 = auth_harness.new_client()
    client_2 = auth_harness.new_client()
    login_1 = client_1.post("/api/v1/auth/login", json={"email": email, "password": old_pw})
    login_2 = client_2.post("/api/v1/auth/login", json={"email": email, "password": old_pw})
    assert login_1.status_code == 200 and login_2.status_code == 200
    assert client_1.get("/api/v1/me").status_code == 200
    assert client_2.get("/api/v1/me").status_code == 200

    # 1. Request reset for unknown email -> same 202 response, zero email sent
    unknown_req = auth_harness.client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "does-not-exist@acme.example"},
    )
    assert unknown_req.status_code == 202
    assert len(auth_harness.email_sink.reset_outbox) == 0

    # 2. Request reset for real email -> identical 202 body, raw token hashed in DB
    known_req = auth_harness.client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": f"  {email.upper()} "},
    )
    assert known_req.status_code == 202
    assert known_req.json() == unknown_req.json()
    assert len(auth_harness.email_sink.reset_outbox) == 1

    raw_reset_token = _extract_token(auth_harness.email_sink.reset_outbox[0].reset_url)
    assert raw_reset_token not in auth_harness.repo.email_tokens
    stored_token = auth_harness.repo.email_tokens[hash_token(raw_reset_token)]
    assert stored_token.purpose == "password_reset"
    assert stored_token.used_at is None
    assert stored_token.expires_at - datetime.now(UTC) <= timedelta(minutes=16)

    # 3. Wrong-purpose verify_email token rejected on reset-confirm
    verify_tok = _extract_token(auth_harness.email_sink.outbox[-1].verification_url)
    wrong_purpose = auth_harness.client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": verify_tok, "new_password": new_pw},
    )
    assert wrong_purpose.status_code == 400
    assert wrong_purpose.headers["content-type"].startswith("application/problem+json")

    # 4. Reset token cannot be used on email verify endpoint
    wrong_ep = auth_harness.client.get("/api/v1/auth/verify", params={"token": raw_reset_token})
    assert wrong_ep.status_code == 400

    # 5. Weak password rejected (422) and does NOT consume token
    weak_res = auth_harness.client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": raw_reset_token, "new_password": "password1234"},
    )
    assert weak_res.status_code == 422
    assert auth_harness.repo.email_tokens[hash_token(raw_reset_token)].used_at is None

    # 6. Invalid reset token rejected generically
    invalid_res = auth_harness.client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": "not-a-real-reset-token", "new_password": new_pw},
    )
    assert invalid_res.status_code == 400
    assert invalid_res.json()["detail"] == wrong_purpose.json()["detail"]

    # 7. Valid confirm updates password with Argon2id and revokes ALL sessions (B-06)
    confirm_res = auth_harness.client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": raw_reset_token, "new_password": new_pw},
    )
    assert confirm_res.status_code == 204
    assert auth_harness.repo.email_tokens[hash_token(raw_reset_token)].used_at is not None

    # Old password rejected, new password works
    assert (
        auth_harness.client.post(
            "/api/v1/auth/login", json={"email": email, "password": old_pw}
        ).status_code
        == 401
    )
    assert (
        auth_harness.client.post(
            "/api/v1/auth/login", json={"email": email, "password": new_pw}
        ).status_code
        == 200
    )

    # All pre-reset sessions invalidated immediately
    assert client_1.get("/api/v1/me").status_code == 401
    assert client_2.get("/api/v1/me").status_code == 401

    # 8. Replay of reset token rejected
    replay_res = auth_harness.client.post(
        "/api/v1/auth/reset-password",
        json={"token": raw_reset_token, "new_password": f"third-{secrets.token_hex(8)}"},
    )
    assert replay_res.status_code == 400

    # 9. Expired (> 15m) reset token rejected via Blueprint /forgot-password alias
    auth_harness.clock.advance(seconds=16 * 60)
    assert (
        auth_harness.client.post("/api/v1/auth/forgot-password", json={"email": email}).status_code
        == 202
    )
    exp_token = _extract_token(auth_harness.email_sink.reset_outbox[-1].reset_url)
    auth_harness.repo.expire_all_email_tokens()
    exp_res = auth_harness.client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": exp_token, "new_password": f"fourth-{secrets.token_hex(8)}"},
    )
    assert exp_res.status_code == 400

    # 10. Zero tokens or passwords in server logs
    logs = _server_log_text(caplog)
    for sensitive in (old_pw, new_pw, raw_reset_token, exp_token, verify_tok):
        assert sensitive not in logs


def test_b06_concurrent_reset_confirm_allows_only_single_winner(
    auth_harness: AuthTestHarness,
) -> None:
    """Two concurrent confirm_password_reset calls for same token cannot both succeed."""
    from app.auth.service import AuthService

    pw1 = f"concurrent-old-{secrets.token_hex(8)}"
    pw2 = f"concurrent-new-{secrets.token_hex(8)}"
    _register_and_verify(
        auth_harness, email="race@acme.example", password=pw1, org="Race Org"
    )
    assert (
        auth_harness.client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "race@acme.example"},
        ).status_code
        == 202
    )
    raw_tok = _extract_token(auth_harness.email_sink.reset_outbox[0].reset_url)
    svc = AuthService(
        settings=auth_harness.settings,
        password_service=auth_harness.password_service,
        email_sender=auth_harness.email_sink,
    )

    async def _attempt() -> str:
        try:
            await svc.confirm_password_reset(
                repo=auth_harness.repo,
                token=raw_tok,
                new_password=pw2,
                request_id="race-req",
                client_ip="127.0.0.1",
            )
            return "ok"
        except ProblemError as exc:
            return f"err:{exc.status}"

    async def _run_both() -> list[str]:
        return list(await asyncio.gather(_attempt(), _attempt()))

    outcomes = asyncio.run(_run_both())
    assert sorted(outcomes) == ["err:400", "ok"]


def test_logout_all_revokes_all_devices_isolated_by_user(
    auth_harness: AuthTestHarness,
) -> None:
    """logout-all revokes all active sessions for caller only, requiring session + CSRF."""
    pw_a = f"user-a-{secrets.token_hex(8)}"
    pw_b = f"user-b-{secrets.token_hex(8)}"
    _register_and_verify(auth_harness, email="alice@acme.example", password=pw_a, org="Org A")
    _register_and_verify(auth_harness, email="bob@acme.example", password=pw_b, org="Org B")

    # Unauthenticated caller fails 401
    assert auth_harness.client.post("/api/v1/auth/logout-all").status_code == 401

    alice_1 = auth_harness.new_client()
    alice_2 = auth_harness.new_client()
    bob_1 = auth_harness.new_client()

    r_a1 = alice_1.post(
        "/api/v1/auth/login", json={"email": "alice@acme.example", "password": pw_a}
    )
    r_a2 = alice_2.post(
        "/api/v1/auth/login", json={"email": "alice@acme.example", "password": pw_a}
    )
    r_b1 = bob_1.post("/api/v1/auth/login", json={"email": "bob@acme.example", "password": pw_b})
    assert r_a1.status_code == 200 and r_a2.status_code == 200 and r_b1.status_code == 200
    csrf_a1 = r_a1.json()["csrf_token"]

    # Missing or cross-site CSRF rejected 403
    assert alice_1.post("/api/v1/auth/logout-all").status_code == 403
    assert (
        alice_1.post(
            "/api/v1/auth/logout-all",
            headers={"X-CSRF-Token": csrf_a1, "Sec-Fetch-Site": "cross-site"},
        ).status_code
        == 403
    )

    # Valid logout-all revokes both Alice sessions while leaving Bob untouched
    res = alice_1.post(
        "/api/v1/auth/logout-all",
        headers={"X-CSRF-Token": csrf_a1, "Origin": "https://testserver"},
    )
    assert res.status_code == 204
    assert alice_1.get("/api/v1/me").status_code == 401
    assert alice_2.get("/api/v1/me").status_code == 401
    assert bob_1.get("/api/v1/me").status_code == 200
    assert any(
        a.action == "auth.logout_all" and a.result == "success"
        for a in auth_harness.repo.audit_logs
    )
