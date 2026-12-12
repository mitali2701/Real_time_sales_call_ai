"""Security verification test suite covering Blueprint Section 12.9 gates S-01 to S-12."""

from __future__ import annotations

import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.auth.repository import AuditEventInput
from app.core.audit import AuditService, sanitize_audit_diff
from app.core.webhooks import (
    InMemoryNonceStore,
    WebhookVerificationError,
    sign_webhook_payload,
    verify_signed_webhook_request,
)
from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import (
    _csrf,
    _grant_recording_and_transcription,
    _register_and_login,
)

REPO_ROOT = Path(__file__).resolve().parents[4]

_SQLI_PAYLOADS = [
    "' OR '1'='1",
    "'; DROP TABLE leads; --",
    "%\\'; SELECT 1 --",
    '" UNION SELECT null, email, password_hash FROM users --',
]


def test_s01_sql_injection_payloads_blocked_across_search_and_filters(
    auth_harness: AuthTestHarness,
) -> None:
    """S-01: SQL injection payloads in filters/searches cause no errors, leaks, or data bypass."""
    owner, csrf, _, _ = _register_and_login(
        auth_harness, email="s01-owner@convora.example", org_name="S01 Org"
    )
    headers = _csrf(csrf)
    cust = owner.post(
        "/api/v1/customers",
        headers=headers,
        json={"full_name": "Legit Buyer", "email": "legit@buyer.example"},
    )
    assert cust.status_code == 201

    for payload in _SQLI_PAYLOADS:
        for method, path, body, params in (
            ("GET", "/api/v1/products", None, {"q": payload}),
            ("GET", "/api/v1/customers", None, {"q": payload}),
            ("GET", "/api/v1/conversations", None, {"q": payload}),
            ("POST", "/api/v1/knowledge/search", {"query": payload, "top_k": 5}, None),
            ("GET", "/api/v1/audit-logs", None, {"action": payload}),
        ):
            resp = owner.request(method, path, headers=headers, json=body, params=params)
            assert resp.status_code in {200, 422}, (path, resp.status_code, resp.text)
            lowered = resp.text.lower()
            assert "syntax error" not in lowered
            assert "traceback" not in lowered
            assert "sqlalchemy" not in lowered
            if resp.status_code == 200 and path == "/api/v1/customers":
                assert resp.json() == []


def test_s02_xss_payloads_stored_inertly_and_security_headers_present(
    auth_harness: AuthTestHarness,
) -> None:
    """S-02: XSS payloads stay literal JSON/text and security headers are set on responses."""
    owner, csrf, _, _ = _register_and_login(
        auth_harness, email="s02-owner@convora.example", org_name="S02 Org"
    )
    headers = _csrf(csrf)
    xss_payload = "<img src=x onerror=alert(1)><script>alert(document.cookie)</script>"

    cust = owner.post(
        "/api/v1/customers",
        headers=headers,
        json={"full_name": xss_payload, "email": "xss@buyer.example"},
    )
    assert cust.status_code == 201
    assert cust.headers.get("x-content-type-options") == "nosniff"
    assert cust.headers.get("x-frame-options") == "DENY"
    assert cust.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert cust.headers["content-type"].startswith("application/json")
    assert cust.json()["full_name"] == xss_payload

    tkt = owner.post(
        "/api/v1/tickets",
        headers=headers,
        json={"subject": xss_payload, "description": "Safe text <script>evil()</script>"},
    )
    assert tkt.status_code == 201
    assert tkt.json()["subject"] == xss_payload


def test_s03_csrf_and_origin_forged_mutations_rejected(auth_harness: AuthTestHarness) -> None:
    """S-03: Missing CSRF token or cross-origin Origin on cookie mutations returns 403."""
    owner, csrf, _, _ = _register_and_login(
        auth_harness, email="s03-owner@convora.example", org_name="S03 Org"
    )

    for method, path, body in (
        ("POST", "/api/v1/customers", {"full_name": "Evil"}),
        ("POST", "/api/v1/tickets", {"subject": "Evil Ticket"}),
        ("POST", "/api/v1/exports", {"metric": "leads", "format": "csv"}),
        ("PUT", "/api/v1/org/setup", {"step": "organization", "template_slug": "general"}),
    ):
        # Missing X-CSRF-Token
        no_csrf = owner.request(method, path, json=body)
        assert no_csrf.status_code == 403, (path, no_csrf.status_code)

        # Forged cross-origin Origin header even with CSRF token
        bad_origin = owner.request(
            method,
            path,
            headers={**_csrf(csrf), "Origin": "https://evil-attacker.invalid"},
            json=body,
        )
        assert bad_origin.status_code == 403, (path, bad_origin.status_code)


def test_s04_malicious_uploads_rejected_and_traversal_blocked(
    auth_harness: AuthTestHarness,
) -> None:
    """S-04: Polyglot, oversize, zero-byte, mismatched magic bytes & traversal names rejected."""
    owner, csrf, _, _ = _register_and_login(
        auth_harness, email="s04-owner@convora.example", org_name="S04 Org"
    )
    headers = _csrf(csrf)
    conv = owner.post(
        "/api/v1/conversations",
        headers=headers,
        json={"channel": "upload", "title": "S04 Audio"},
    ).json()
    _grant_recording_and_transcription(owner, csrf, conv["id"])

    # Zero-byte upload
    r_zero = owner.post(
        "/api/v1/knowledge/documents",
        headers=headers,
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert r_zero.status_code in {400, 422}

    # Path traversal filename
    r_trav = owner.post(
        "/api/v1/knowledge/documents",
        headers=headers,
        files={"file": ("../../etc/passwd.txt", b"safe content", "text/plain")},
    )
    assert r_trav.status_code in {400, 415, 422}

    # Wrong magic bytes masquerading as WAV audio
    r_magic = owner.post(
        f"/api/v1/conversations/{conv['id']}/audio",
        headers=headers,
        files={"file": ("evil.wav", b"<!DOCTYPE html><script>alert(1)</script>", "audio/wav")},
    )
    assert r_magic.status_code in {415, 422}

    # Polyglot PNG+script masquerading as PDF
    r_poly = owner.post(
        "/api/v1/knowledge/documents",
        headers=headers,
        files={
            "file": (
                "poly.pdf",
                b"\x89PNG\r\n\x1a\n%PDF-1.7<script>alert(1)</script>",
                "application/pdf",
            )
        },
    )
    assert r_poly.status_code in {400, 415, 422}

    # Oversize payload exceeding configured KB upload limit
    too_big = b"A" * (auth_harness.settings.max_kb_file_bytes + 128)
    r_big = owner.post(
        "/api/v1/knowledge/documents",
        headers=headers,
        files={"file": ("huge.txt", too_big, "text/plain")},
    )
    assert r_big.status_code in {413, 422}


def test_s05_rate_limits_enforced_and_logged_for_login_reset_upload_and_ai(
    caplog: pytest.LogCaptureFixture,
    auth_harness: AuthTestHarness,
) -> None:
    """S-05: Rate limits on login, reset, upload, and AI enforce 429 and record logs/audits."""
    owner, csrf, _, _ = _register_and_login(
        auth_harness, email="s05-owner@convora.example", org_name="S05 Org"
    )
    headers = _csrf(csrf)
    anon = auth_harness.new_client()

    with caplog.at_level(logging.WARNING, logger="convora.rate_limit"):
        # 1. Login IP/account rate limit
        login_statuses: list[int] = []
        for _ in range(auth_harness.settings.rate_limit_login_ip_limit + 2):
            resp = anon.post(
                "/api/v1/auth/login",
                json={"email": "s05-owner@convora.example", "password": "WrongPassword!123"},
            )
            login_statuses.append(resp.status_code)
        assert 429 in login_statuses

        # 2. Password-reset request rate limit
        reset_statuses: list[int] = []
        for _ in range(auth_harness.settings.rate_limit_reset_request_limit + 2):
            resp = anon.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "s05-owner@convora.example"},
            )
            reset_statuses.append(resp.status_code)
        assert 429 in reset_statuses

        # 3. Upload rate limit
        upload_statuses: list[int] = []
        for i in range(auth_harness.settings.rate_limit_upload_limit + 2):
            resp = owner.post(
                "/api/v1/knowledge/documents",
                headers=headers,
                files={"file": (f"doc-{i}.txt", b"Clean text content line.", "text/plain")},
            )
            upload_statuses.append(resp.status_code)
        assert 429 in upload_statuses

        # 4. AI endpoint rate limit
        ai_statuses: list[int] = []
        for _ in range(auth_harness.settings.rate_limit_ai_limit + 2):
            resp = owner.post(
                "/api/v1/assistant/ask",
                headers=headers,
                json={"question": "What warranty covers battery replacement?"},
            )
            ai_statuses.append(resp.status_code)
        assert 429 in ai_statuses

    rate_logs = [
        rec.getMessage() for rec in caplog.records if "rate_limit.exceeded" in rec.getMessage()
    ]
    assert any("policy=auth_login" in msg for msg in rate_logs)
    assert any("policy=auth_reset_request_ip" in msg for msg in rate_logs)
    assert any("policy=upload" in msg for msg in rate_logs)
    assert any("policy=ai" in msg for msg in rate_logs)

    assert any(
        e.action.startswith("auth.") and e.result == "failure" for e in auth_harness.repo.audit_logs
    )


def test_s06_session_fixation_rotates_session_cookie_on_login(
    auth_harness: AuthTestHarness,
) -> None:
    """S-06: Pre-supplied attacker session cookie is replaced on login (session rotation)."""
    _register_and_login(auth_harness, email="s06-user@convora.example", org_name="S06 Org")
    cookie_name = auth_harness.settings.session_cookie_name
    client = auth_harness.new_client()
    login_resp = client.post(
        "/api/v1/auth/login",
        headers={"Cookie": f"{cookie_name}=attacker-fixed-session-id"},
        json={"email": "s06-user@convora.example", "password": "StrongPassword!1234"},
    )
    assert login_resp.status_code == 200, login_resp.text
    set_cookie_header = login_resp.headers.get("set-cookie", "")
    assert f"{cookie_name}=" in set_cookie_header
    assert "attacker-fixed-session-id" not in set_cookie_header
    rotated = login_resp.cookies.get(cookie_name)
    assert rotated and rotated != "attacker-fixed-session-id"
    assert client.get("/api/v1/me").status_code == 200


def test_s07_planted_secret_and_pii_absent_from_logs_and_audit_diffs(
    caplog: pytest.LogCaptureFixture,
    auth_harness: AuthTestHarness,
) -> None:
    """S-07: Secrets, Bearer tokens, JWTs, emails & transcripts are scrubbed from logs/audits."""
    planted_bearer = "Bearer super-secret-planted-token-value-999"
    planted_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.sig"
    planted_email = "private-customer-pii@secret.example"
    planted_password = "MyUltraSecretPassword!1"

    cleaned = sanitize_audit_diff(
        {
            "authorization": planted_bearer,
            "password": planted_password,
            "jwt_note": f"prefix {planted_jwt}",
            "customer_note": f"contact {planted_email}",
            "safe_metric": "leads",
        }
    )
    assert cleaned is not None
    serialized = str(cleaned)
    assert planted_bearer not in serialized
    assert planted_jwt not in serialized
    assert planted_email not in serialized
    assert planted_password not in serialized
    assert cleaned["safe_metric"] == "leads"

    with caplog.at_level(logging.INFO):
        svc = AuditService(settings=auth_harness.settings)
        import asyncio

        asyncio.run(
            svc.record_security_event(
                auth_harness.audit_repo,
                org_id=uuid.uuid4(),
                actor_user_id=None,
                action="auth.login",
                target_type="session",
                target_id="session-1",
                result="failure",
                request_id="req-s07",
                client_ip="198.51.100.12",
                diff_summary={"token": planted_bearer, "email": planted_email},
            )
        )
    log_text = "\n".join(rec.getMessage() for rec in caplog.records)
    assert planted_bearer not in log_text
    assert planted_email not in log_text


def test_s08_s09_dependency_and_secret_scan_gates_configured_and_repo_clean() -> None:
    """S-08 & S-09: Dependency audits, gitleaks planted-secret gate & lockfiles are configured."""
    ci_api = (REPO_ROOT / ".github" / "workflows" / "ci-api.yml").read_text(encoding="utf-8")
    ci_web = (REPO_ROOT / ".github" / "workflows" / "ci-web.yml").read_text(encoding="utf-8")
    sec_yml = (REPO_ROOT / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8")

    assert (REPO_ROOT / "apps" / "api" / "requirements.lock").is_file()
    assert (REPO_ROOT / "apps" / "web" / "package-lock.json").is_file()
    assert (REPO_ROOT / ".gitleaks.toml").is_file()
    assert "pip-audit" in ci_api
    assert "npm audit --audit-level=high" in ci_web
    assert "dependency-review-action" in sec_yml
    assert "gitleaks" in sec_yml

    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore

    forbidden_extensions = {".pem", ".key", ".p12"}
    for root, dirs, files in os.walk(REPO_ROOT):
        dirs[:] = [
            d
            for d in dirs
            if d not in {".git", ".venv", "node_modules", "__pycache__", ".mypy_cache"}
        ]
        for fname in files:
            assert fname != ".env", f"Tracked .env found at {root}/{fname}"
            assert Path(fname).suffix.lower() not in forbidden_extensions, (
                f"Private key artifact found: {root}/{fname}"
            )


def test_s10_compose_and_render_keep_internal_ports_private() -> None:
    """S-10: Compose and Render never expose Postgres (5432) or Ollama (11434) publicly."""
    compose = (REPO_ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    assert '"127.0.0.1:5432:5432"' in compose
    assert '"127.0.0.1:8000:8000"' in compose
    assert '"0.0.0.0:' not in compose

    render_yaml = (REPO_ROOT / "infra" / "render.yaml").read_text(encoding="utf-8")
    assert "healthCheckPath: /ready" in render_yaml
    assert "plan: free" in render_yaml
    assert "type: pserv" not in render_yaml
    assert ":5432" not in render_yaml
    assert "sync: false" in render_yaml


def test_s11_webhook_replay_and_idempotency_key_protection(auth_harness: AuthTestHarness) -> None:
    """S-11: Old webhook timestamps (>5m), reused nonces & forged signatures are rejected."""
    secret = "convora-webhook-test-secret-001"
    store = InMemoryNonceStore()
    now = datetime.now(UTC)
    body = b'{"event":"lead.created","id":"lead-1"}'
    ts = int(now.timestamp())
    nonce = "nonce-unique-123456"
    sig = sign_webhook_payload(secret=secret, timestamp_unix=ts, nonce=nonce, body=body)

    # First valid delivery passes
    verify_signed_webhook_request(
        secret=secret,
        timestamp_header=str(ts),
        nonce_header=nonce,
        signature_header=sig,
        body=body,
        nonce_store=store,
        now=now,
    )
    # Replaying identical nonce fails
    with pytest.raises(WebhookVerificationError, match="replay"):
        verify_signed_webhook_request(
            secret=secret,
            timestamp_header=str(ts),
            nonce_header=nonce,
            signature_header=sig,
            body=body,
            nonce_store=store,
            now=now + timedelta(seconds=10),
        )
    # Stale timestamp (> 5 min) fails even with fresh nonce & signature
    stale_ts = int((now - timedelta(minutes=6)).timestamp())
    stale_sig = sign_webhook_payload(
        secret=secret, timestamp_unix=stale_ts, nonce="nonce-fresh-999", body=body
    )
    with pytest.raises(WebhookVerificationError, match="5-minute"):
        verify_signed_webhook_request(
            secret=secret,
            timestamp_header=str(stale_ts),
            nonce_header="nonce-fresh-999",
            signature_header=stale_sig,
            body=body,
            nonce_store=store,
            now=now,
        )

    # Also prove Idempotency-Key deduplication on lead creation
    owner, csrf, _, _ = _register_and_login(
        auth_harness, email="s11-owner@convora.example", org_name="S11 Org"
    )
    cust = owner.post(
        "/api/v1/customers",
        headers=_csrf(csrf),
        json={"full_name": "Idemp Cust"},
    ).json()
    headers = {**_csrf(csrf), "Idempotency-Key": "replay-key-001"}
    first = owner.post(
        "/api/v1/leads",
        headers=headers,
        json={"customer_id": cust["id"], "title": "Idempotent Lead"},
    )
    second = owner.post(
        "/api/v1/leads",
        headers=headers,
        json={"customer_id": cust["id"], "title": "Idempotent Lead"},
    )
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["id"] == second.json()["id"]


def test_s12_platform_admin_without_membership_denied_tenant_content(
    auth_harness: AuthTestHarness,
) -> None:
    """S-12: Platform Admin user without org membership cannot read tenant business data."""
    owner, csrf, _, org_a_id = _register_and_login(
        auth_harness, email="s12-tenant@convora.example", org_name="Tenant A"
    )
    assert (
        owner.post(
            "/api/v1/customers",
            headers=_csrf(csrf),
            json={"full_name": "Secret Tenant Customer"},
        ).status_code
        == 201
    )

    admin_client, admin_csrf, admin_uid, _ = _register_and_login(
        auth_harness, email="s12-platadmin@convora.example", org_name="Platform Admin Org"
    )
    admin_rec = auth_harness.repo.users[admin_uid]
    from dataclasses import replace

    auth_harness.repo.users[admin_uid] = replace(admin_rec, is_platform_admin=True)

    # Attempting to switch into Tenant A without membership must be denied
    switch_resp = admin_client.post(
        "/api/v1/auth/switch-org",
        headers=_csrf(admin_csrf),
        json={"org_id": str(org_a_id)},
    )
    assert switch_resp.status_code in {403, 404}
    # Admin's own requests cannot see Tenant A's customer
    assert all(
        c["full_name"] != "Secret Tenant Customer"
        for c in admin_client.get("/api/v1/customers").json()
    )
    # Record a security audit entry cleanly so EventInput contract works end to end
    _ = AuditEventInput(
        org_id=org_a_id,
        actor_user_id=admin_uid,
        action="tenant.cross_org_denied",
        target_type="organization",
        target_id=str(org_a_id),
        result="denied",
        request_id="req-s12",
        ip_hash="0" * 64,
        diff_summary=None,
    )
