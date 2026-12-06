"""CNV-015 tests for TOTP MFA enrollment, challenge, recovery codes, replay, and step-up."""

from __future__ import annotations

import io
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pyotp
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.auth.mfa import (
    MfaCryptoError,
    decrypt_totp_secret,
    encrypt_totp_secret,
)
from app.config import Settings
from app.core.db import Base
from app.core.models import MfaCredential
from tests.auth.conftest import AuthTestHarness


def _csrf(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token, "Origin": "https://testserver"}


def _register_verify_login(
    harness: AuthTestHarness,
    *,
    email: str,
    password: str,
    org_name: str,
) -> tuple[TestClient, str, uuid.UUID, uuid.UUID]:
    client = harness.new_client()
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": password, "organization_name": org_name},
        ).status_code
        == 202
    )
    tok = parse_qs(urlparse(harness.email_sink.outbox[-1].verification_url).query)["token"][0]
    assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    body = login.json()
    assert body["mfa_required"] is False
    return client, body["csrf_token"], uuid.UUID(body["user_id"]), uuid.UUID(body["active_org_id"])


def test_b04_totp_envelope_encryption_aad_and_config_validation() -> None:
    """Envelope AES-GCM binds ciphertext to user_id and production settings require DEK."""
    uid_a = uuid.uuid4()
    uid_b = uuid.uuid4()
    key = secrets.token_hex(32)
    secret = pyotp.random_base32()

    ct = encrypt_totp_secret(secret, user_id=uid_a, key_material=key)
    assert secret not in ct
    assert decrypt_totp_secret(ct, user_id=uid_a, key_material=key) == secret

    # Cross-user ciphertext transplant fails authentication tag verification.
    with pytest.raises(MfaCryptoError):
        decrypt_totp_secret(ct, user_id=uid_b, key_material=key)

    prod_bad = Settings(
        app_env="production",
        session_cookie_secure=True,
        secret_key=secrets.token_hex(32),
        data_encryption_key="",
    )
    with pytest.raises(ValueError, match="DATA_ENCRYPTION_KEY"):
        _ = prod_bad.validated_data_encryption_key


def test_b04_mfa_enrollment_login_challenge_replay_recovery_and_step_up(
    auth_harness: AuthTestHarness,
) -> None:
    """Cover TOTP enrollment, pending lock, replay ban, recovery single-use, and step-up."""
    pw = f"mfa-owner-{secrets.token_hex(8)}"
    client, csrf, uid, _ = _register_verify_login(
        auth_harness, email="mfa@acme.example", password=pw, org_name="MFA Org"
    )

    # Confirm requires prior enrollment
    res_un = client.post("/api/v1/me/mfa/confirm", json={"code": "123456"}, headers=_csrf(csrf))
    assert res_un.status_code == 400

    # Enroll + inspect encrypted DB secret (never stored plaintext)
    enroll = client.post("/api/v1/me/mfa/enroll", headers=_csrf(csrf))
    assert enroll.status_code == 200
    secret = enroll.json()["secret"]
    assert "otpauth://totp/" in enroll.json()["otpauth_uri"]
    stored_cred = auth_harness.repo.mfa_credentials[uid]
    assert secret not in stored_cred.secret_ciphertext
    assert stored_cred.enabled_at is None

    # Wrong code rejected
    res_bad = client.post("/api/v1/me/mfa/confirm", json={"code": "000000"}, headers=_csrf(csrf))
    assert res_bad.status_code == 401

    # Confirm enrollment with current TOTP code -> receives 10 recovery codes once
    totp = pyotp.TOTP(secret)
    confirm = client.post(
        "/api/v1/me/mfa/confirm",
        json={"code": totp.now()},
        headers=_csrf(csrf),
    )
    assert confirm.status_code == 200
    recovery_codes = confirm.json()["recovery_codes"]
    assert len(recovery_codes) == 10
    assert auth_harness.repo.users[uid].id == uid
    assert auth_harness.repo.mfa_credentials[uid].enabled_at is not None

    # /me reflects MFA enabled
    me_res = client.get("/api/v1/me")
    assert me_res.status_code == 200
    assert me_res.json()["mfa_enabled"] is True

    # Simulate stale step-up timestamp -> sensitive ops return 403 mfa-step-up-required
    for sid, srec in list(auth_harness.repo.sessions.items()):
        if srec.user_id == uid:
            from dataclasses import replace

            auth_harness.repo.sessions[sid] = replace(
                srec, mfa_verified_at=datetime.now(UTC) - timedelta(minutes=15)
            )

    suspend_denied = client.put(
        "/api/v1/org",
        json={"status": "suspended"},
        headers=_csrf(csrf),
    )
    assert suspend_denied.status_code == 403
    assert "mfa-step-up-required" in suspend_denied.json()["type"]
    assert (
        client.post("/api/v1/me/mfa/recovery-codes/regenerate", headers=_csrf(csrf)).status_code
        == 403
    )

    # Fresh recovery code works for step-up (single use)
    rec_code_1 = recovery_codes[0]
    step1 = client.post("/api/v1/me/mfa/step-up", json={"code": rec_code_1}, headers=_csrf(csrf))
    assert step1.status_code == 200
    # Replaying same recovery code fails 401
    step2 = client.post("/api/v1/me/mfa/step-up", json={"code": rec_code_1}, headers=_csrf(csrf))
    assert step2.status_code == 401

    # Fresh step-up allows regenerating recovery codes and disabling MFA
    regen = client.post("/api/v1/me/mfa/recovery-codes/regenerate", headers=_csrf(csrf))
    assert regen.status_code == 200
    new_codes = regen.json()["recovery_codes"]
    assert len(new_codes) == 10
    assert new_codes != recovery_codes

    # Sign in with a fresh client: login issues MFA-pending session blocking protected endpoints
    auth_harness.clock.advance(301)
    login_client = auth_harness.new_client()
    login_res = login_client.post(
        "/api/v1/auth/login",
        json={"email": "mfa@acme.example", "password": pw},
    )
    assert login_res.status_code == 200
    login_body = login_res.json()
    assert login_body["mfa_required"] is True
    assert login_body["mfa_verified"] is False
    pending_csrf = login_body["csrf_token"]

    blocked = login_client.get("/api/v1/me")
    assert blocked.status_code == 403
    assert "mfa-required" in blocked.json()["type"]
    assert login_client.get("/api/v1/org").status_code == 403

    # Verify with next TOTP code (+30s step so not matching confirmation step) -> succeeds
    next_code = totp.at(datetime.now(UTC) + timedelta(seconds=30))
    ver = login_client.post(
        "/api/v1/auth/mfa/verify",
        json={"code": next_code},
        headers=_csrf(pending_csrf),
    )
    assert ver.status_code == 200
    ver_body = ver.json()
    assert ver_body["mfa_required"] is False
    assert ver_body["mfa_verified"] is True
    active_csrf = ver_body["csrf_token"]
    assert active_csrf != pending_csrf
    assert login_client.get("/api/v1/me").json()["mfa_verified"] is True

    # Logout and sign in again, try replaying exact same TOTP step -> fails (replay protection!)
    auth_harness.clock.advance(301)
    login_client_2 = auth_harness.new_client()
    l2 = login_client_2.post(
        "/api/v1/auth/login", json={"email": "mfa@acme.example", "password": pw}
    )
    c2_csrf = l2.json()["csrf_token"]
    replay = login_client_2.post(
        "/api/v1/auth/mfa/verify",
        json={"code": next_code},
        headers=_csrf(c2_csrf),
    )
    assert replay.status_code == 401
    assert "already used" in replay.json()["detail"].lower()

    # Single-use recovery code unlocks login cleanly, cannot be reused on another attempt
    assert (
        login_client_2.post(
            "/api/v1/auth/mfa/verify",
            json={"code": new_codes[1]},
            headers=_csrf(c2_csrf),
        ).status_code
        == 200
    )

    # Disable MFA using fresh step-up session on login_client_2
    l2_csrf = login_client_2.get("/api/v1/me").json()["csrf_token"]
    assert login_client_2.post("/api/v1/me/mfa/disable", headers=_csrf(l2_csrf)).status_code == 200
    assert login_client_2.get("/api/v1/me").json()["mfa_enabled"] is False


def test_b04_mfa_rate_limit_and_migration_0006_offline_ddl(auth_harness: AuthTestHarness) -> None:
    """Verify MFA challenge rate limiting (429) and reversible migration 0006 DDL."""
    pw = f"mfa-rl-{secrets.token_hex(8)}"
    client, csrf, _, _ = _register_verify_login(
        auth_harness, email="mfa-rl@acme.example", password=pw, org_name="RL Org"
    )
    enroll = client.post("/api/v1/me/mfa/enroll", headers=_csrf(csrf))
    totp = pyotp.TOTP(enroll.json()["secret"])
    conf_rl = client.post(
        "/api/v1/me/mfa/confirm", json={"code": totp.now()}, headers=_csrf(csrf)
    )
    assert conf_rl.status_code == 200

    c2 = auth_harness.new_client()
    l2 = c2.post("/api/v1/auth/login", json={"email": "mfa-rl@acme.example", "password": pw})
    pending_csrf = l2.json()["csrf_token"]

    # Confirm consumed 1 attempt on IP+user; trigger remaining quota failures to hit 429.
    statuses = [
        c2.post(
            "/api/v1/auth/mfa/verify", json={"code": "999999"}, headers=_csrf(pending_csrf)
        ).status_code
        for _ in range(6)
    ]
    assert 429 in statuses

    assert "mfa_credentials" in Base.metadata.tables
    assert MfaCredential.__tablename__ == "mfa_credentials"

    api_root = Path(__file__).resolve().parents[2]
    buf_up = io.StringIO()
    cfg_up = Config(str(api_root / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(api_root / "alembic"))
    cfg_up.output_buffer = buf_up
    command.upgrade(cfg_up, "head", sql=True)
    ddl_up = buf_up.getvalue()
    assert "CREATE TABLE mfa_credentials" in ddl_up
    assert "ADD COLUMN mfa_pending BOOLEAN" in ddl_up
    assert "ADD COLUMN mfa_verified_at TIMESTAMP WITH TIME ZONE" in ddl_up

    buf_down = io.StringIO()
    cfg_down = Config(str(api_root / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(api_root / "alembic"))
    cfg_down.output_buffer = buf_down
    command.downgrade(cfg_down, "0006_mfa_credentials:0005_tenant_rls_policies", sql=True)
    ddl_down = buf_down.getvalue()
    assert "DROP COLUMN mfa_verified_at" in ddl_down
    assert "DROP COLUMN mfa_pending" in ddl_down
    assert "DROP TABLE mfa_credentials" in ddl_down
