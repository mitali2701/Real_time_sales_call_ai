"""CNV-017 tests for 7-step onboarding setup, branches, AI opt-in confirmation & retention."""

from __future__ import annotations

import io
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from tests.auth.conftest import AuthTestHarness

from app.core.db import Base
from app.core.models import Branch, RetentionPolicy
from app.core.tenancy import TENANT_TABLE_NAMES
from app.orgs.setup import CLOUD_OPT_IN_CONFIRMATION


def _extract_token(url: str) -> str:
    return parse_qs(urlparse(url).query)["token"][0]


def _csrf(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token, "Origin": "https://testserver"}


def _register_and_login(
    harness: AuthTestHarness,
    *,
    email: str,
    password: str,
    org_name: str,
    industry: str = "general",
) -> tuple[TestClient, str, uuid.UUID, uuid.UUID]:
    client = harness.new_client()
    assert (
        client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": password,
                "organization_name": org_name,
                "industry": industry,
            },
        ).status_code
        == 202
    )
    tok = _extract_token(harness.email_sink.outbox[-1].verification_url)
    assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    body = login.json()
    return client, body["csrf_token"], uuid.UUID(body["user_id"]), uuid.UUID(body["active_org_id"])


def test_cnv017_models_tenancy_and_migration_0011_offline_ddl(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Confirm Branch and RetentionPolicy tables, TENANT_TABLE_NAMES, and 0011 DDL."""
    assert {Branch.__tablename__, RetentionPolicy.__tablename__} <= set(Base.metadata.tables)
    assert {Branch.__tablename__, RetentionPolicy.__tablename__} <= TENANT_TABLE_NAMES

    alembic_dir = Path(__file__).resolve().parents[2]
    cfg = Config(str(alembic_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(alembic_dir / "alembic"))

    command.upgrade(
        cfg, "0010_knowledge_ingestion_jobs:0011_branches_retention", sql=True
    )
    command.downgrade(
        cfg, "0011_branches_retention:0010_knowledge_ingestion_jobs", sql=True
    )

    ddl_sql = capsys.readouterr().out
    assert "CREATE TABLE branches" in ddl_sql
    assert "CREATE TABLE retention_policies" in ddl_sql
    assert "ENABLE ROW LEVEL SECURITY" in ddl_sql
    assert "DROP TABLE retention_policies" in ddl_sql
    assert "DROP TABLE branches" in ddl_sql


def test_cnv017_ac05_seven_step_wizard_validation_resumption_and_security(
    auth_harness: AuthTestHarness,
) -> None:
    """AC-05: End-to-end 7-step setup, branch duplication, cloud confirmation, RBAC & resume."""
    pw = "CorrectHorseBattery!2026"
    owner_a, csrf_a, _uid_a, org_a = _register_and_login(
        auth_harness,
        email="owner-onboard-a@convora.example",
        password=pw,
        org_name="Start Motors",
    )
    owner_b, _csrf_b, _uid_b, _org_b = _register_and_login(
        auth_harness,
        email="owner-onboard-b@convora.example",
        password=pw,
        org_name="Other Org",
    )

    # Initial state: cloud_opt_in defaults strictly to False, 0 completed steps.
    init_state = owner_a.get("/api/v1/org/setup")
    assert init_state.status_code == 200
    s0 = init_state.json()
    assert s0["completed_steps"] == []
    assert s0["next_step"] == "organization"
    assert s0["is_completed"] is False
    assert s0["ai_settings"]["cloud_opt_in"] is False

    # Invite an admin and a manager: admin has org:write (allowed Steps 1-7);
    # manager lacks org:write (denied 403 + durable audit event).
    for inv_email, inv_role in [
        ("admin-setup@convora.example", "admin"),
        ("manager-setup@convora.example", "manager"),
    ]:
        assert (
            owner_a.post(
                "/api/v1/org/invitations",
                json={"email": inv_email, "role": inv_role},
                headers=_csrf(csrf_a),
            ).status_code
            == 201
        )
    inv_admin_tok = _extract_token(auth_harness.email_sink.invitation_outbox[-2].invitation_url)
    admin_client = auth_harness.new_client()
    acc_admin = admin_client.post(
        "/api/v1/invitations/accept", json={"token": inv_admin_tok, "password": pw}
    )
    assert acc_admin.status_code == 200
    admin_csrf = acc_admin.json()["csrf_token"]

    inv_mgr_tok = _extract_token(auth_harness.email_sink.invitation_outbox[-1].invitation_url)
    mgr_client = auth_harness.new_client()
    acc_mgr = mgr_client.post(
        "/api/v1/invitations/accept", json={"token": inv_mgr_tok, "password": pw}
    )
    assert acc_mgr.status_code == 200
    mgr_csrf = acc_mgr.json()["csrf_token"]

    # Step 1: Invalid company name (<2 chars) fails 422; valid org name + template pass.
    assert (
        owner_a.put(
            "/api/v1/org/setup",
            json={
                "step": "organization",
                "organization_name": "X",
                "template_slug": "car_showroom",
            },
            headers=_csrf(csrf_a),
        ).status_code
        == 422
    )
    step1 = owner_a.put(
        "/api/v1/org/setup",
        json={
            "step": "organization",
            "organization_name": "Apex Car Showroom",
            "template_slug": "car_showroom",
        },
        headers=_csrf(csrf_a),
    )
    assert step1.status_code == 200
    assert step1.json()["organization_name"] == "Apex Car Showroom"
    assert step1.json()["template_slug"] == "car_showroom"
    assert step1.json()["completed_steps"] == ["organization"]
    assert step1.json()["next_step"] == "business_profile"

    # Step 2: Business profile validation (bad TZ / http:// website) & branch creation.
    bad_tz = owner_a.put(
        "/api/v1/org/setup",
        json={
            "step": "business_profile",
            "business_profile": {"timezone": "Invalid/Mars", "default_language": "en"},
        },
        headers=_csrf(csrf_a),
    )
    assert bad_tz.status_code == 422

    bad_url = owner_a.put(
        "/api/v1/org/setup",
        json={
            "step": "business_profile",
            "business_profile": {
                "timezone": "Asia/Kolkata",
                "default_language": "en",
                "website_url": "http://insecure.example",
            },
        },
        headers=_csrf(csrf_a),
    )
    assert bad_url.status_code == 422

    br1 = owner_a.post(
        "/api/v1/org/branches",
        json={
            "name": "Indiranagar Hub",
            "city": "Bengaluru",
            "address": "100 Feet Road",
            "phone": "+91-80-12345678",
            "operating_hours": {"mon": "09:30-19:30", "sat": "10:00-18:00"},
        },
        headers=_csrf(csrf_a),
    )
    assert br1.status_code == 201
    # Duplicate branch name blocked (409); cross-org branch listing stays empty for Org B.
    assert (
        owner_a.post(
            "/api/v1/org/branches",
            json={"name": "Indiranagar Hub", "city": "Bengaluru"},
            headers=_csrf(csrf_a),
        ).status_code
        == 409
    )
    assert owner_b.get("/api/v1/org/branches").json() == []

    step2 = admin_client.put(
        "/api/v1/org/setup",
        json={
            "step": "business_profile",
            "business_profile": {
                "timezone": "Asia/Kolkata",
                "default_language": "en",
                "supported_languages": ["en", "hi"],
                "phone_format": "+91",
                "website_url": "https://apexshowroom.example",
                "operating_hours": {"mon": "09:30-19:30"},
            },
        },
        headers=_csrf(admin_csrf),
    )
    assert step2.status_code == 200
    assert step2.json()["branches_count"] == 1
    assert step2.json()["completed_steps"] == ["organization", "business_profile"]

    # Step 3: Add car product and complete Step 3.
    prod = owner_a.post(
        "/api/v1/products",
        json={
            "kind": "product",
            "sku": "CRETA-SX-01",
            "name": "Hyundai Creta SX",
            "price": 1850000.0,
            "currency": "INR",
            "attributes": {
                "make": "Hyundai",
                "model": "Creta",
                "variant": "SX",
                "fuel": "hybrid",
                "transmission": "automatic",
                "body_type": "suv",
                "seats": 5,
                "ex_showroom_price": 1850000.0,
            },
        },
        headers=_csrf(csrf_a),
    )
    assert prod.status_code == 201
    step3 = owner_a.put(
        "/api/v1/org/setup", json={"step": "products"}, headers=_csrf(csrf_a)
    )
    assert step3.status_code == 200
    assert step3.json()["products_count"] == 1

    # Step 4: Upload KB doc and complete Step 4.
    kb_up = owner_a.post(
        "/api/v1/knowledge/documents",
        files={"file": ("warranty.txt", b"5 year standard showroom warranty.", "text/plain")},
        data={"title": "Showroom Warranty", "kind": "policy"},
        headers=_csrf(csrf_a),
    )
    assert kb_up.status_code == 201
    step4 = owner_a.put(
        "/api/v1/org/setup", json={"step": "knowledge"}, headers=_csrf(csrf_a)
    )
    assert step4.status_code == 200
    assert step4.json()["knowledge_documents_count"] == 1

    # Step 5: Team step reflects owner + admin members cleanly.
    step5 = owner_a.put("/api/v1/org/setup", json={"step": "team"}, headers=_csrf(csrf_a))
    assert step5.status_code == 200
    assert step5.json()["members_and_invites_count"] >= 2

    # Logout + re-login resumes seamlessly at Step 6 (ai_settings) with cloud_opt_in still False!
    assert owner_a.post("/api/v1/auth/logout", headers=_csrf(csrf_a)).status_code == 204
    relogin_client = harness_client = auth_harness.new_client()
    relogin = relogin_client.post(
        "/api/v1/auth/login",
        json={"email": "owner-onboard-a@convora.example", "password": pw},
    )
    assert relogin.status_code == 200
    csrf_re = relogin.json()["csrf_token"]
    resumed = relogin_client.get("/api/v1/org/setup").json()
    assert resumed["next_step"] == "ai_settings"
    assert resumed["ai_settings"]["cloud_opt_in"] is False

    # Step 6: cloud_opt_in=True WITHOUT exact confirmation fails 422!
    bad_cloud = relogin_client.put(
        "/api/v1/org/ai-settings",
        json={
            "tone": "consultative",
            "response_language": "en",
            "escalation_rules": ["Escalate discount requests above 5%"],
            "cloud_opt_in": True,
            "cloud_opt_in_confirmation": "yes",
        },
        headers=_csrf(csrf_re),
    )
    assert bad_cloud.status_code == 422
    assert relogin_client.get("/api/v1/org/ai-settings").json()["cloud_opt_in"] is False

    # Explicit typed confirmation enables cloud_opt_in cleanly and completes Step 6.
    ok_cloud = relogin_client.put(
        "/api/v1/org/setup",
        json={
            "step": "ai_settings",
            "ai_settings": {
                "tone": "consultative",
                "response_language": "en",
                "escalation_rules": ["Escalate financing above $50k"],
                "cloud_opt_in": True,
                "cloud_opt_in_confirmation": CLOUD_OPT_IN_CONFIRMATION,
            },
        },
        headers=_csrf(csrf_re),
    )
    assert ok_cloud.status_code == 200
    assert ok_cloud.json()["ai_settings"]["cloud_opt_in"] is True
    assert ok_cloud.json()["next_step"] == "privacy"

    # Step 7: Manager lacks org:write -> 403 + durable denial audit event;
    # Admin (org:write) succeeds per Section 6.4/7.2; whitespace & bad days -> 422.
    denied_privacy = mgr_client.put(
        "/api/v1/org/retention",
        json={
            "transcript_days": 180,
            "audit_days": 365,
            "audio_retention_enabled": False,
            "audio_days": 30,
            "consent_notice": "Calls are transcribed with your consent.",
        },
        headers=_csrf(mgr_csrf),
    )
    assert denied_privacy.status_code == 403

    denied_setup_privacy = mgr_client.put(
        "/api/v1/org/setup",
        json={
            "step": "privacy",
            "retention": {
                "transcript_days": 180,
                "audit_days": 365,
                "audio_retention_enabled": False,
                "audio_days": 30,
                "consent_notice": "Calls are transcribed with your consent.",
            },
        },
        headers=_csrf(mgr_csrf),
    )
    assert denied_setup_privacy.status_code == 403

    admin_step7 = admin_client.put(
        "/api/v1/org/retention",
        json={
            "transcript_days": 200,
            "audit_days": 400,
            "audio_retention_enabled": False,
            "audio_days": 30,
            "consent_notice": "Admin configured canonical org:write consent notice.",
        },
        headers=_csrf(admin_csrf),
    )
    assert admin_step7.status_code == 200

    # Whitespace-only strings and script tags rejected cleanly (422).
    assert (
        relogin_client.post(
            "/api/v1/org/branches",
            json={"name": "  ", "city": "Austin"},
            headers=_csrf(csrf_re),
        ).status_code
        == 422
    )
    assert (
        relogin_client.put(
            "/api/v1/org/retention",
            json={
                "transcript_days": 180,
                "audit_days": 365,
                "audio_retention_enabled": False,
                "audio_days": 30,
                "consent_notice": "          ",
            },
            headers=_csrf(csrf_re),
        ).status_code
        == 422
    )
    assert (
        relogin_client.put(
            "/api/v1/org/setup",
            json={"step": "organization", "organization_name": "<script>alert(1)</script>"},
            headers=_csrf(csrf_re),
        ).status_code
        == 422
    )

    bad_days = relogin_client.put(
        "/api/v1/org/retention",
        json={
            "transcript_days": 2,
            "audit_days": 365,
            "audio_retention_enabled": False,
            "audio_days": 30,
            "consent_notice": "Calls are transcribed with your consent.",
        },
        headers=_csrf(csrf_re),
    )
    assert bad_days.status_code == 422

    # Owner saves Step 7 Privacy cleanly -> 100% completed!
    step7 = relogin_client.put(
        "/api/v1/org/setup",
        json={
            "step": "privacy",
            "retention": {
                "transcript_days": 180,
                "audit_days": 730,
                "audio_retention_enabled": True,
                "audio_days": 14,
                "consent_notice": (
                    "Welcome to Apex Showroom. This call may be recorded and transcribed."
                ),
            },
        },
        headers=_csrf(csrf_re),
    )
    assert step7.status_code == 200
    final_state = step7.json()
    assert final_state["is_completed"] is True
    assert final_state["next_step"] is None
    assert len(final_state["completed_steps"]) == 7
    assert final_state["retention"]["transcript_days"] == 180
    assert final_state["retention"]["audio_retention_enabled"] is True

    # Verify direct REST endpoints GET/PUT /org/ai-settings, /org/retention & /org/setup errors.
    assert relogin_client.get("/api/v1/org/retention").json()["transcript_days"] == 180
    direct_ret = relogin_client.put(
        "/api/v1/org/retention",
        json={
            "transcript_days": 240,
            "audit_days": 730,
            "audio_retention_enabled": False,
            "audio_days": 30,
            "consent_notice": "Updated owner retention disclosure statement.",
        },
        headers=_csrf(csrf_re),
    )
    assert direct_ret.status_code == 200
    assert direct_ret.json()["transcript_days"] == 240

    direct_ai = relogin_client.put(
        "/api/v1/org/ai-settings",
        json={
            "tone": "friendly",
            "response_language": "en",
            "escalation_rules": [],
            "cloud_opt_in": False,
        },
        headers=_csrf(csrf_re),
    )
    assert direct_ai.status_code == 200
    assert direct_ai.json()["cloud_opt_in"] is False

    # Missing required nested step payloads & invalid weekday hours reject with 422 cleanly.
    for step_body in [
        {"step": "business_profile"},
        {"step": "ai_settings"},
        {"step": "privacy"},
        {
            "step": "business_profile",
            "business_profile": {
                "timezone": "UTC",
                "operating_hours": {"funday": "09:00-17:00"},
            },
        },
    ]:
        assert (
            relogin_client.put(
                "/api/v1/org/setup", json=step_body, headers=_csrf(csrf_re)
            ).status_code
            == 422
        )

    # Cross-org isolation: Org B sees completely separate untouched state & retention.
    b_state = owner_b.get("/api/v1/org/setup").json()
    assert b_state["org_id"] != str(org_a)
    assert b_state["completed_steps"] == []
    assert b_state["ai_settings"]["cloud_opt_in"] is False
    assert b_state["branches_count"] == 0
    _ = io.StringIO()
    del harness_client
