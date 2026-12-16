"""Unit tests for Argon2id, password policy, email adapters, settings guards, and DDL."""

from __future__ import annotations

import io
import json
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from argon2 import Type
from pydantic import SecretStr

from app.auth.email import (
    DEFAULT_BREVO_API_URL,
    BrevoEmailSender,
    ConsoleEmailSink,
    EmailDeliveryError,
    EmailSandboxRestrictedError,
    HttpsEmailSender,
    build_email_sender,
)
from app.auth.security import PasswordService, normalize_email, validate_password_policy
from app.config import Settings
from app.core.db import Base
from app.core.models import EmailToken
from app.errors import ProblemError

API_ROOT = Path(__file__).resolve().parents[2]


def test_ac02_argon2id_hashing_verification_and_rehash() -> None:
    """AC-02: Verify Argon2id (Type.ID >= OWASP params), random salting, and rehashing."""
    svc = PasswordService()
    alg_type, time_cost, memory_cost, parallelism = svc.algorithm_params
    assert alg_type == Type.ID
    assert time_cost >= 2
    assert memory_cost >= 19456
    assert parallelism >= 1

    raw = "correct horse battery staple"
    hash_a = svc.hash_password(raw)
    hash_b = svc.hash_password(raw)
    assert hash_a != hash_b
    assert hash_a.startswith("$argon2id$")
    assert svc.verify_password(hash_a, raw) is True
    assert svc.verify_password(hash_a, "wrong password candidate") is False
    assert svc.verify_password("malformed-hash", raw) is False
    assert svc.needs_rehash(hash_a) is False

    stronger = PasswordService(time_cost=3, memory_cost=19456, parallelism=1)
    assert stronger.needs_rehash(hash_a) is True
    upgraded = stronger.hash_password(raw)
    assert stronger.needs_rehash(upgraded) is False
    assert stronger.verify_password(upgraded, raw) is True

    with pytest.raises(ValueError, match="OWASP minimums"):
        PasswordService(time_cost=1, memory_cost=1024, parallelism=1)


def test_password_and_email_validation_policies() -> None:
    """Section 12.2 password policy (min 12, common-password block, no gimmicks) & email checks."""
    validate_password_policy("all lowercase twelve chars")
    validate_password_policy("another valid passphrase")

    for bad_pw in (
        "short11char",
        "            ",
        "aaaaaaaaaaaa",
        "Password1234",
        "123456789012",
        "x" * 129,
    ):
        with pytest.raises(ProblemError) as exc_info:
            validate_password_policy(bad_pw)
        assert exc_info.value.status == 422

    assert normalize_email("  Owner.User+Tag@Example.COM ") == "owner.user+tag@example.com"
    for bad_email in ("not-an-email", "bad@domain", "user\r\n@example.com", "a" * 315 + "@b.com"):
        with pytest.raises(ProblemError) as exc_info:
            normalize_email(bad_email)
        assert exc_info.value.status == 422


def test_non_local_settings_fail_closed_on_cookie_and_secret_and_console_email() -> None:
    """Production env rejects insecure cookies, weak secrets, and dev console email sink."""
    generated_key = secrets.token_hex(32)
    with pytest.raises(ValueError, match="Secure outside local/test"):
        _ = Settings(
            app_env="production",
            session_cookie_secure=False,
            secret_key=generated_key,
        ).effective_cookie_secure

    with pytest.raises(ValueError, match="SECRET_KEY"):
        _ = Settings(app_env="staging", secret_key="short").validated_secret_key

    prod_settings = Settings(
        app_env="production",
        secret_key=generated_key,
        email_transport="console",
    )
    assert prod_settings.session_cookie_name == "__Host-convora_sid"
    with pytest.raises(EmailDeliveryError, match="Console email sink cannot be used"):
        build_email_sender(prod_settings)

    local_dev_settings = Settings(app_env="local", session_cookie_secure=False)
    assert local_dev_settings.session_cookie_name == "convora_sid"
    assert isinstance(build_email_sender(local_dev_settings), ConsoleEmailSink)


@pytest.mark.anyio
async def test_https_email_sender_validates_https_and_posts_verification() -> None:
    """HttpsEmailSender rejects insecure URLs and transmits JSON cleanly over HTTPS."""
    with pytest.raises(EmailDeliveryError, match="https://"):
        HttpsEmailSender(
            api_url="http://api.mail.example/send",
            api_key=secrets.token_hex(16),
            from_address="noreply@convora.example",
        )

    with pytest.raises(EmailDeliveryError, match="EMAIL_API_KEY"):
        HttpsEmailSender(
            api_url="https://api.mail.example/send",
            api_key="replace-with-email-api-key",
            from_address="noreply@convora.example",
        )

    captured_auth: list[str] = []
    provider_token = secrets.token_hex(16)

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        captured_auth.append(request.headers.get("Authorization", ""))
        return httpx.Response(202, json={"id": "msg_1"})

    sender = HttpsEmailSender(
        api_url="https://api.mail.example/v1/emails",
        api_key=provider_token,
        from_address="noreply@convora.example",
        transport=httpx.MockTransport(_ok_handler),
    )
    await sender.send_verification_email(
        to_email="owner@example.com",
        verification_url="https://app.convora.example/verify-email?token=abc",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    await sender.send_password_reset_email(
        to_email="owner@example.com",
        reset_url="https://app.convora.example/reset-password?token=def",
        expires_at=datetime.now(UTC) + timedelta(minutes=15),
    )
    await sender.send_invitation_email(
        to_email="member@example.com",
        organization_name="Acme Org",
        role_name="sales",
        invitation_url="https://app.convora.example/accept-invite?token=ghi",
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    assert captured_auth == [
        f"Bearer {provider_token}",
        f"Bearer {provider_token}",
        f"Bearer {provider_token}",
    ]

    failing_sender = HttpsEmailSender(
        api_url="https://api.mail.example/v1/emails",
        api_key=provider_token,
        from_address="noreply@convora.example",
        transport=httpx.MockTransport(lambda _req: httpx.Response(502, text="bad gateway")),
    )
    with pytest.raises(EmailDeliveryError, match="status 502"):
        await failing_sender.send_verification_email(
            to_email="owner@example.com",
            verification_url="https://app.convora.example/verify-email?token=abc",
            expires_at=datetime.now(UTC) + timedelta(hours=24),
        )


@pytest.mark.anyio
async def test_https_email_sender_logs_sanitized_status_without_secrets_or_pii(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Provider rejections log sanitized HTTP status and error name without tokens/PII."""
    provider_token = secrets.token_hex(16)
    secret_link_token = "secret-verify-token-98765"
    recipient = "private-user@example.org"
    sender = HttpsEmailSender(
        api_url="https://api.resend.com/emails",
        api_key=provider_token,
        from_address="onboarding@resend.dev",
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                403,
                json={
                    "statusCode": 403,
                    "name": "validation_error",
                    "message": "Testing domain restriction",
                },
            )
        ),
    )

    with caplog.at_level("WARNING", logger="convora.auth.email"):
        with pytest.raises(EmailDeliveryError, match=r"status 403 \(validation_error\)"):
            await sender.send_verification_email(
                to_email=recipient,
                verification_url=f"https://convora-ai-web.pages.dev/verify-email?token={secret_link_token}",
                expires_at=datetime.now(UTC) + timedelta(hours=24),
            )

    joined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "status=403" in joined_logs
    assert "error_name=validation_error" in joined_logs
    assert provider_token not in joined_logs
    assert secret_link_token not in joined_logs
    assert recipient not in joined_logs


@pytest.mark.anyio
async def test_https_email_sender_raises_sandbox_error_without_owner_email_leak(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Resend 403 sandbox rejection raises EmailSandboxRestrictedError and redacts owner PII."""
    owner_email = "private-resend-owner@example.net"
    recipient = "external-visitor@example.com"
    sender = HttpsEmailSender(
        api_url="https://api.resend.com/emails",
        api_key=secrets.token_hex(16),
        from_address="onboarding@resend.dev",
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                403,
                json={
                    "statusCode": 403,
                    "name": "validation_error",
                    "message": (
                        f"You can only send testing emails to your own email address "
                        f"({owner_email})."
                    ),
                },
            )
        ),
    )

    with caplog.at_level("WARNING", logger="convora.auth.email"):
        with pytest.raises(EmailSandboxRestrictedError) as exc_info:
            await sender.send_verification_email(
                to_email=recipient,
                verification_url="https://convora-ai-web.pages.dev/verify-email?token=tok",
                expires_at=datetime.now(UTC) + timedelta(hours=24),
            )

    joined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert owner_email not in str(exc_info.value)
    assert owner_email not in joined_logs
    assert recipient not in joined_logs


def test_problem_error_5xx_logs_request_id_without_detail(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """5xx ProblemError logs request_id and cause class for production diagnostics."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.errors import ProblemError, handle_problem_error

    probe_app = FastAPI()
    probe_app.add_exception_handler(ProblemError, handle_problem_error)

    @probe_app.get("/probe-503")
    async def _probe_503() -> None:
        raise ProblemError(
            status=503,
            title="Verification delivery unavailable",
            detail="Unable to dispatch verification message; please retry later.",
            problem_type="email-delivery-failed",
        ) from EmailDeliveryError("HTTPS email API returned status 403 (validation_error).")

    @probe_app.middleware("http")
    async def _assign_id(request, call_next):  # type: ignore[no-untyped-def]
        request.state.request_id = "req-corr-test-123"
        return await call_next(request)

    with caplog.at_level("WARNING", logger="convora.errors"):
        resp = TestClient(probe_app).get("/probe-503")

    assert resp.status_code == 503
    payload = resp.json()
    assert payload["request_id"] == "req-corr-test-123"
    assert "403" not in payload["detail"]
    assert "validation_error" not in payload["detail"]
    joined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "request_id=req-corr-test-123" in joined_logs
    assert "cause=EmailDeliveryError" in joined_logs


@pytest.mark.anyio
async def test_https_email_sender_sanitizes_crlf_and_handles_transport_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Upstream CRLF/PII in error names and httpx transport exceptions never leak in logs."""
    provider_token = secrets.token_hex(16)
    recipient = "victim-pii@example.org"
    reset_token = "reset-secret-111"
    invite_token = "invite-secret-222"

    injection_sender = HttpsEmailSender(
        api_url="https://api.resend.com/emails",
        api_key=provider_token,
        from_address="onboarding@resend.dev",
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                422,
                json={"name": "bad\r\nINFO: spoofed user@secret.invalid"},
            )
        ),
    )
    with caplog.at_level("WARNING", logger="convora.auth.email"):
        with pytest.raises(EmailDeliveryError, match="status 422"):
            await injection_sender.send_password_reset_email(
                to_email=recipient,
                reset_url=f"https://convora-ai-web.pages.dev/reset-password?token={reset_token}",
                expires_at=datetime.now(UTC) + timedelta(minutes=15),
            )

    def _raise_connect_error(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("https://user:secret-pass@api.resend.com/emails?leak=1")

    transport_fail_sender = HttpsEmailSender(
        api_url="https://api.resend.com/emails",
        api_key=provider_token,
        from_address="onboarding@resend.dev",
        transport=httpx.MockTransport(_raise_connect_error),
    )
    with caplog.at_level("WARNING", logger="convora.auth.email"):
        with pytest.raises(EmailDeliveryError, match="request failed"):
            await transport_fail_sender.send_invitation_email(
                to_email=recipient,
                organization_name="Secret Org",
                role_name="sales",
                invitation_url=f"https://convora-ai-web.pages.dev/accept-invite?token={invite_token}",
                expires_at=datetime.now(UTC) + timedelta(days=7),
            )

    joined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "status=422" in joined_logs
    assert "bad_INFO_spoofed_user_secret.invalid" in joined_logs
    assert "HTTPS email API transport error (ConnectError)." in joined_logs
    assert all(
        "\n" not in rec.getMessage() and "\r" not in rec.getMessage()
        for rec in caplog.records
    )
    for sensitive in (
        provider_token,
        recipient,
        reset_token,
        invite_token,
        "secret-pass",
        "user@secret.invalid",
        "Secret Org",
    ):
        assert sensitive not in joined_logs


def test_email_token_model_and_migration_0002_offline_ddl() -> None:
    """Verify EmailToken metadata and Alembic offline DDL up to 0002_auth_email_tokens."""
    assert "email_tokens" in Base.metadata.tables
    assert EmailToken.__tablename__ == "email_tokens"

    buf = io.StringIO()
    alembic_cfg = Config(str(API_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    alembic_cfg.output_buffer = buf
    command.upgrade(alembic_cfg, "head", sql=True)
    ddl = buf.getvalue()

    for fragment in (
        "CREATE TABLE email_tokens",
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE email_tokens TO convora_app",
        "CREATE OR REPLACE FUNCTION convora_resolve_user_default_org",
        "CREATE OR REPLACE FUNCTION convora_record_global_audit",
    ):
        assert fragment in ddl


@pytest.mark.anyio
async def test_brevo_email_sender_contract_validation_and_secret_redaction(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """BrevoEmailSender enforces SSRF guards, sends api-key + Brevo payload, and redacts PII."""
    provider_token = secrets.token_hex(16)
    recipient = "brevo-recipient@example.org"
    secret_link_token = "brevo-verify-tok-555"

    # SSRF & invalid sender validation
    with pytest.raises(EmailDeliveryError, match="https://"):
        BrevoEmailSender(
            api_url="http://api.brevo.com/v3/smtp/email",
            api_key=provider_token,
            from_address="noreply@convora.example",
        )
    with pytest.raises(EmailDeliveryError, match="EMAIL_FROM"):
        BrevoEmailSender(
            api_key=provider_token,
            from_address="Display Only <bad address>",
        )

    captured: list[tuple[str, str, dict[str, object]]] = []

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            (
                str(request.url),
                request.headers.get("api-key", ""),
                json.loads(request.content.decode("utf-8")),
            )
        )
        return httpx.Response(201, json={"messageId": "<msg-1@brevo>"})

    sender = BrevoEmailSender(
        api_key=provider_token,
        from_address="CONVORA AI <noreply@convora.example>",
        transport=httpx.MockTransport(_ok_handler),
    )
    await sender.send_verification_email(
        to_email=recipient,
        verification_url=f"https://app.convora.example/verify-email?token={secret_link_token}",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    await sender.send_password_reset_email(
        to_email=recipient,
        reset_url="https://app.convora.example/reset-password?token=rst-1",
        expires_at=datetime.now(UTC) + timedelta(minutes=15),
    )
    await sender.send_invitation_email(
        to_email=recipient,
        organization_name="Acme Org",
        role_name="sales",
        invitation_url="https://app.convora.example/accept-invite?token=inv-1",
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )

    assert len(captured) == 3
    for url, header_key, body in captured:
        assert url == DEFAULT_BREVO_API_URL
        assert header_key == provider_token
        assert body["sender"] == {"name": "CONVORA AI", "email": "noreply@convora.example"}
        assert body["to"] == [{"email": recipient}]
        assert "textContent" in body
        assert "from" not in body

    # Verify EMAIL_TRANSPORT=brevo builder default URL and bare email without display name
    built = build_email_sender(
        Settings(
            app_env="production",
            secret_key=SecretStr(secrets.token_hex(32)),
            email_transport="brevo",
            email_api_key=SecretStr(provider_token),
            email_from="noreply@convora.example",
        )
    )
    assert isinstance(built, BrevoEmailSender)
    assert built._sender_obj == {"email": "noreply@convora.example"}  # noqa: SLF001

    # Verify sanitized error code logging on 4xx rejection and zero secret/PII leakage
    err_sender = BrevoEmailSender(
        api_key=provider_token,
        from_address="noreply@convora.example",
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                401,
                json={"code": "unauthorized", "message": "Key not enabled"},
            )
        ),
    )
    with caplog.at_level("WARNING", logger="convora.auth.email"):
        with pytest.raises(EmailDeliveryError, match=r"status 401 \(unauthorized\)"):
            await err_sender.send_verification_email(
                to_email=recipient,
                verification_url=f"https://app.convora.example/verify-email?token={secret_link_token}",
                expires_at=datetime.now(UTC) + timedelta(hours=24),
            )

    joined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "status=401" in joined_logs
    assert "error_name=unauthorized" in joined_logs
    assert provider_token not in joined_logs
    assert recipient not in joined_logs
    assert secret_link_token not in joined_logs
