"""Regression tests for Audit Batch 1: DB integrity, consent RBAC, rate limits, IDOR & SSRF."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from app.analytics.repository import sanitize_csv_cell
from app.auth.mfa import encrypt_totp_secret, reencrypt_totp_secret
from app.config import Settings
from app.consent.service import ConsentService
from app.core.permissions import find_unprotected_routes
from app.knowledge.parsers import DocumentParseError
from app.knowledge.parsers.docx import _assert_safe_xml_bytes
from app.knowledge.repository import DocumentVersionRecord, FileObjectRecord
from app.knowledge.retrieval import EmbeddingError, OllamaEmbeddingAdapter
from app.main import create_app
from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login


def _invite_user(
    harness: AuthTestHarness,
    *,
    owner_client: TestClient,
    owner_csrf: str,
    email: str,
    role: str,
) -> tuple[TestClient, str, uuid.UUID]:
    inv = owner_client.post(
        "/api/v1/org/invitations",
        json={"email": email, "role": role},
        headers=_csrf(owner_csrf),
    )
    assert inv.status_code == 201, inv.text
    inv_url = harness.email_sink.invitation_outbox[-1].invitation_url
    tok = parse_qs(urlparse(inv_url).query)["token"][0]
    client = harness.new_client()
    acc = client.post(
        "/api/v1/invitations/accept",
        json={"token": tok, "password": "StrongPassword!1234"},
    )
    assert acc.status_code == 200, acc.text
    body = acc.json()
    return client, body["csrf_token"], uuid.UUID(body["user_id"])


@pytest.mark.anyio
async def test_c_db_01_retention_purge_preserves_knowledge_base_files(
    auth_harness: AuthTestHarness,
) -> None:
    """Retention purge must delete expired audio blobs while preserving older KB files."""
    _, _, uid, org_id = _register_and_login(
        auth_harness, email="ret-kb@convora.example", org_name="Retention KB Org"
    )
    now = datetime.now(UTC)
    old_ts = now - timedelta(days=90)

    # Seed an old Knowledge Base file linked to a DocumentVersion (expires_at=None)
    kb_blob = auth_harness.storage.put_bytes(org_id=org_id, extension="txt", data=b"FAQ policy")
    kb_file_id = uuid.uuid4()
    auth_harness.repo.file_objects[kb_file_id] = FileObjectRecord(
        id=kb_file_id,
        org_id=org_id,
        storage_key=kb_blob.storage_key,
        original_filename="faq.txt",
        content_type="text/plain",
        size_bytes=kb_blob.size_bytes,
        sha256=kb_blob.sha256,
        created_by=uid,
        created_at=old_ts,
        expires_at=None,
    )
    doc_ver_id = uuid.uuid4()
    auth_harness.repo.document_versions[doc_ver_id] = DocumentVersionRecord(
        id=doc_ver_id,
        org_id=org_id,
        document_id=uuid.uuid4(),
        version_number=1,
        file_object_id=kb_file_id,
        status="indexed",
        is_active=True,
        failure_reason=None,
        page_count=1,
        chunk_count=1,
        warning_flags=(),
        created_at=old_ts,
        activated_at=old_ts,
    )

    # Seed an old audio file (>30 days)
    audio_blob = auth_harness.storage.put_bytes(org_id=org_id, extension="wav", data=b"RIFFWAVE")
    audio_file_id = uuid.uuid4()
    auth_harness.repo.file_objects[audio_file_id] = FileObjectRecord(
        id=audio_file_id,
        org_id=org_id,
        storage_key=audio_blob.storage_key,
        original_filename="old.wav",
        content_type="audio/wav",
        size_bytes=audio_blob.size_bytes,
        sha256=audio_blob.sha256,
        created_by=uid,
        created_at=old_ts,
        expires_at=None,
    )

    svc = ConsentService(settings=auth_harness.settings, storage=auth_harness.storage)
    summary = await svc.run_retention_purge_for_org(
        repo=auth_harness.consent_repo,
        org_id=org_id,
        actor_user_id=None,
        request_id="req-audit-ret",
        client_ip="127.0.0.1",
        now=now,
    )
    assert summary.deleted_audio_files == 1
    assert audio_file_id not in auth_harness.repo.file_objects
    assert kb_file_id in auth_harness.repo.file_objects


def test_h_sec_01_consent_withdrawal_requires_conv_delete_and_supports_contractual_notice(
    auth_harness: AuthTestHarness,
) -> None:
    """Sales without conv:delete cannot purge via withdrawal; contractual_notice accepted."""
    owner, owner_csrf, _, _ = _register_and_login(
        auth_harness, email="consent-rbac@convora.example", org_name="Consent RBAC Org"
    )
    sales, sales_csrf, _ = _invite_user(
        auth_harness,
        owner_client=owner,
        owner_csrf=owner_csrf,
        email="sales-consent@convora.example",
        role="sales",
    )
    conv_res = sales.post(
        "/api/v1/conversations",
        json={"channel": "live", "title": "Sales Call"},
        headers=_csrf(sales_csrf),
    )
    assert conv_res.status_code == 201
    conv_id = conv_res.json()["id"]

    # contractual_notice lawful basis is accepted (not 422)
    grant = sales.post(
        f"/api/v1/conversations/{conv_id}/consent",
        json={
            "consent_type": "recording",
            "granted": True,
            "lawful_basis": "contractual_notice",
        },
        headers=_csrf(sales_csrf),
    )
    assert grant.status_code == 201, grant.text
    assert grant.json()["lawful_basis"] == "contractual_notice"

    # Sales cannot bypass conv:delete using delete_derived_data=True
    blocked = sales.post(
        f"/api/v1/conversations/{conv_id}/consent",
        json={
            "consent_type": "recording",
            "granted": False,
            "delete_derived_data": True,
        },
        headers=_csrf(sales_csrf),
    )
    assert blocked.status_code == 403

    # Sales CAN still withdraw consent without deleting conversation data
    ok_withdraw = sales.post(
        f"/api/v1/conversations/{conv_id}/consent",
        json={
            "consent_type": "recording",
            "granted": False,
            "delete_derived_data": False,
        },
        headers=_csrf(sales_csrf),
    )
    assert ok_withdraw.status_code == 201
    assert ok_withdraw.json()["granted"] is False
    assert ok_withdraw.json()["derived_data_deleted"] is False


def test_h_sec_02_per_org_rate_limiting_enforced_across_distinct_ips(
    auth_harness: AuthTestHarness,
) -> None:
    """Rate limit dependency must resolve AFTER auth so active_org_id buckets trigger across IPs."""
    owner, csrf, _, _ = _register_and_login(
        auth_harness, email="org-rl@convora.example", org_name="Org RateLimit"
    )
    auth_harness.settings.rate_limit_ai_limit = 2
    sid_cookie = owner.cookies.get(auth_harness.settings.session_cookie_name)
    assert sid_cookie

    statuses: list[int] = []
    for idx in range(3):
        c = TestClient(
            auth_harness.client.app,
            base_url="https://testserver",
            client=(f"198.51.100.{idx + 1}", 50000 + idx),
        )
        c.cookies.set(auth_harness.settings.session_cookie_name, sid_cookie)
        resp = c.post(
            "/api/v1/knowledge/search",
            json={"query": "warranty policy", "top_k": 3},
            headers=_csrf(csrf),
        )
        statuses.append(resp.status_code)
    assert statuses == [200, 200, 429]


def test_h_sec_03_crm_sales_idor_and_cross_tenant_member_validation(
    auth_harness: AuthTestHarness,
) -> None:
    """Sales cannot list/read/patch/tag other reps' customers or link external user UUIDs."""
    owner, owner_csrf, owner_id, _ = _register_and_login(
        auth_harness, email="crm-sec-owner@convora.example", org_name="CRM Sec Org"
    )
    _, _, outsider_id, _ = _register_and_login(
        auth_harness, email="crm-sec-outsider@convora.example", org_name="Outsider Org"
    )
    sales, sales_csrf, sales_id = _invite_user(
        auth_harness,
        owner_client=owner,
        owner_csrf=owner_csrf,
        email="crm-sec-sales@convora.example",
        role="sales",
    )

    # Owner creates a customer owned by owner
    owner_cust = owner.post(
        "/api/v1/customers",
        json={"full_name": "Owner Private VIP", "email": "vip@owner.example"},
        headers=_csrf(owner_csrf),
    )
    assert owner_cust.status_code == 201
    owner_cust_id = owner_cust.json()["id"]

    # Sales cannot list or view owner's customer
    assert sales.get("/api/v1/customers").json() == []
    assert sales.get(f"/api/v1/customers/{owner_cust_id}").status_code == 403
    assert (
        sales.patch(
            f"/api/v1/customers/{owner_cust_id}",
            json={"full_name": "Hijacked"},
            headers=_csrf(sales_csrf),
        ).status_code
        == 403
    )

    # Sales cannot reassign their own customer to another user
    sales_cust = sales.post(
        "/api/v1/customers",
        json={"full_name": "Sales Own Buyer", "email": "buyer@sales.example"},
        headers=_csrf(sales_csrf),
    ).json()
    assert (
        sales.patch(
            f"/api/v1/customers/{sales_cust['id']}",
            json={"owner_user_id": str(owner_id)},
            headers=_csrf(sales_csrf),
        ).status_code
        == 403
    )

    # Sales cannot attach tags to owner's customer or nonexistent tag
    tag = owner.post(
        "/api/v1/tags", json={"name": "Hot", "color": "red"}, headers=_csrf(owner_csrf)
    ).json()
    assert (
        sales.post(
            "/api/v1/tags/attach",
            json={"tag_id": tag["id"], "entity_type": "customer", "entity_id": owner_cust_id},
            headers=_csrf(sales_csrf),
        ).status_code
        == 403
    )
    assert (
        sales.post(
            "/api/v1/tags/attach",
            json={
                "tag_id": str(uuid.uuid4()),
                "entity_type": "customer",
                "entity_id": sales_cust["id"],
            },
            headers=_csrf(sales_csrf),
        ).status_code
        == 404
    )

    # Cross-tenant outsider UUID rejected with 422 across CRM & speaker endpoints
    assert (
        owner.post(
            "/api/v1/customers",
            json={"full_name": "Bad Owner", "owner_user_id": str(outsider_id)},
            headers=_csrf(owner_csrf),
        ).status_code
        == 422
    )
    assert (
        owner.post(
            "/api/v1/leads",
            json={
                "customer_id": owner_cust_id,
                "title": "Bad Assignee",
                "assigned_to": str(outsider_id),
            },
            headers=_csrf(owner_csrf),
        ).status_code
        == 422
    )
    assert (
        owner.post(
            "/api/v1/conversations",
            json={"channel": "upload", "title": "Bad Branch", "branch_id": str(uuid.uuid4())},
            headers=_csrf(owner_csrf),
        ).status_code
        == 422
    )
    assert sales_id != owner_id


def test_h_sec_04_embedding_adapter_ssrf_and_metadata_host_blocking() -> None:
    """OllamaEmbeddingAdapter must reject public IPs, metadata IPs, and cloud metadata hosts."""
    for unsafe in (
        "http://169.254.169.254",
        "http://metadata.google.internal",
        "https://example.com",
        "http://user:pass@127.0.0.1:11434",
    ):
        with pytest.raises(EmbeddingError):
            OllamaEmbeddingAdapter(base_url=unsafe)


def test_m01_m02_m09_l04_l06_l08_security_hardening_guards() -> None:
    """Verify recursive route guard, X-Request-ID, CSV control chars, prod headers, MFA & DOCX."""
    # M-1: find_unprotected_routes detects unprotected included sub-router routes
    app = create_app(Settings(app_env="test"))
    assert find_unprotected_routes(app) == []
    leaky_router = APIRouter(prefix="/leaky")

    @leaky_router.get("/unprotected")
    async def _unprotected() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(leaky_router, prefix="/api/v1")
    unprotected = find_unprotected_routes(app)
    assert any("/api/v1/leaky/unprotected" in item for item in unprotected)

    # M-02: Overlong/invalid X-Request-ID is replaced with valid UUID4
    client = TestClient(app)
    resp = client.get("/health", headers={"X-Request-ID": "A" * 300})
    assert resp.status_code == 200
    assert len(resp.headers["X-Request-ID"]) == 36
    assert resp.headers["Permissions-Policy"] == "camera=(), geolocation=(), microphone=(self)"

    # L-06: Production mode disables OpenAPI docs & emits HSTS + API CSP
    prod_settings = Settings(
        app_env="production",
        secret_key=secrets.token_hex(32),
        data_encryption_key=secrets.token_hex(32),
        email_transport="https",
        email_api_url="https://api.resend.com/emails",
        email_api_key="re_test_key_placeholder",
        allowed_origins="https://demo.convora.example",
        app_base_url="https://demo.convora.example",
    )
    prod_app = create_app(prod_settings)
    prod_client = TestClient(prod_app, base_url="https://demo.convora.example")
    assert prod_client.get("/docs").status_code == 404
    assert prod_client.get("/openapi.json").status_code == 404
    h = prod_client.get("/api/v1/health")
    assert h.status_code == 200
    assert "max-age=31536000" in h.headers["Strict-Transport-Security"]
    assert h.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"

    # M-09: Leading ASCII control characters neutralized before CSV formula prefix
    assert sanitize_csv_cell("\x01=HYPERLINK(\"http://evil\")").startswith("'")
    assert sanitize_csv_cell("\x00+1+1").startswith("'")
    assert sanitize_csv_cell("Normal value") == "Normal value"

    # L-04: MFA reencrypt_totp_secret handles same key_id with rotated key material
    uid = uuid.uuid4()
    old_key = secrets.token_hex(32)
    new_key = secrets.token_hex(32)
    ct = encrypt_totp_secret("JBSWY3DPEHPK3PXP", user_id=uid, key_material=old_key, key_id="dek-v1")
    rotated_ct, changed = reencrypt_totp_secret(
        ct,
        user_id=uid,
        current_key_material=new_key,
        current_key_id="dek-v1",
        previous_keys=[old_key],
    )
    assert changed is True
    assert rotated_ct != ct

    # L-08: UTF-16 XML DTD/ENTITY blocked in DOCX parser
    utf16_xxe = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'.encode(
        "utf-16"
    )
    with pytest.raises(DocumentParseError):
        _assert_safe_xml_bytes(utf16_xxe)
