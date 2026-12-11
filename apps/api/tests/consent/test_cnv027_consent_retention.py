"""CNV-027 tests for consent capture, gates, retention purge (B-17), & cascade (B-18)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from tests.auth.conftest import AuthTestHarness

from app.consent.service import ConsentService
from app.knowledge.repository import FileObjectRecord


def _register_and_login(
    harness: AuthTestHarness, *, email: str, org_name: str
) -> tuple[object, str, uuid.UUID, uuid.UUID]:
    client = harness.new_client()
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "StrongPassword!1234", "organization_name": org_name},
        ).status_code
        == 202
    )
    tok = parse_qs(urlparse(harness.email_sink.outbox[-1].verification_url).query)["token"][0]
    assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    res = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword!1234"},
    )
    assert res.status_code == 200
    body = res.json()
    return (
        client,
        body["csrf_token"],
        uuid.UUID(body["user_id"]),
        uuid.UUID(body["active_org_id"]),
    )


def _csrf(tok: str) -> dict[str, str]:
    return {"X-CSRF-Token": tok, "Origin": "https://testserver"}


def test_ac15_consent_gate_append_only_withdrawal_and_cross_tenant_idor(
    auth_harness: AuthTestHarness,
) -> None:
    """AC-15: Live capture blocked (409) until consent granted; withdrawal deletes derived data."""
    client_a, csrf_a, _uid_a, org_a = _register_and_login(
        auth_harness, email="consent-a@acme.example", org_name="Consent Org A"
    )
    client_b, csrf_b, _uid_b, _org_b = _register_and_login(
        auth_harness, email="consent-b@beta.example", org_name="Consent Org B"
    )

    conv_res = client_a.post(  # type: ignore[attr-defined]
        "/api/v1/conversations",
        json={"channel": "live", "title": "Discovery Call", "language": "en"},
        headers=_csrf(csrf_a),
    )
    assert conv_res.status_code == 201
    conv_id = conv_res.json()["id"]

    # Gate blocks capture before consent exists (409)
    blocked = client_a.post(  # type: ignore[attr-defined]
        f"/api/v1/conversations/{conv_id}/live-gate",
        headers=_csrf(csrf_a),
    )
    assert blocked.status_code == 409
    assert "recording" in blocked.json()["detail"]

    # Grant recording consent only -> still missing transcription
    g1 = client_a.post(  # type: ignore[attr-defined]
        f"/api/v1/conversations/{conv_id}/consent",
        json={"consent_type": "recording", "granted": True, "lawful_basis": "customer_affirmative"},
        headers=_csrf(csrf_a),
    )
    assert g1.status_code == 201
    blocked2 = client_a.post(  # type: ignore[attr-defined]
        f"/api/v1/conversations/{conv_id}/live-gate",
        headers=_csrf(csrf_a),
    )
    assert blocked2.status_code == 409
    assert "transcription" in blocked2.json()["detail"]

    # Grant transcription -> gate passes
    g2 = client_a.post(  # type: ignore[attr-defined]
        f"/api/v1/conversations/{conv_id}/consent",
        json={
            "consent_type": "transcription",
            "granted": True,
            "lawful_basis": "customer_affirmative",
        },
        headers=_csrf(csrf_a),
    )
    assert g2.status_code == 201
    allowed = client_a.post(  # type: ignore[attr-defined]
        f"/api/v1/conversations/{conv_id}/live-gate",
        headers=_csrf(csrf_a),
    )
    assert allowed.status_code == 200
    assert allowed.json()["allowed"] is True

    # Cross-tenant Org B cannot read or mutate Org A conversation/consent (404)
    assert client_b.get(f"/api/v1/conversations/{conv_id}/consent").status_code == 404  # type: ignore[attr-defined]
    assert (
        client_b.post(  # type: ignore[attr-defined]
            f"/api/v1/conversations/{conv_id}/consent",
            json={"consent_type": "recording", "granted": False},
            headers=_csrf(csrf_b),
        ).status_code
        == 404
    )

    # Append-only history keeps both records before withdrawal
    hist = client_a.get(f"/api/v1/conversations/{conv_id}/consent").json()  # type: ignore[attr-defined]
    assert len(hist["history"]) == 2
    assert hist["effective"]["recording"] is True

    # Store an audio blob attached to conv to verify withdrawal deletion cleans storage + DB
    blob = auth_harness.storage.put_bytes(org_id=org_a, extension="wav", data=b"RIFF1234")
    f_id = uuid.uuid4()
    auth_harness.repo.file_objects[f_id] = FileObjectRecord(
        id=f_id,
        org_id=org_a,
        storage_key=blob.storage_key,
        original_filename="secret.wav",
        content_type="audio/wav",
        size_bytes=blob.size_bytes,
        sha256=blob.sha256,
        created_by=None,
        created_at=datetime.now(UTC),
    )
    conv_obj = auth_harness.consent_repo.conversations[uuid.UUID(conv_id)]
    from dataclasses import replace

    auth_harness.consent_repo.conversations[conv_obj.id] = replace(
        conv_obj, audio_file_object_id=f_id
    )

    # Withdraw with immediate derived data deletion
    wd = client_a.post(  # type: ignore[attr-defined]
        f"/api/v1/conversations/{conv_id}/consent",
        json={
            "consent_type": "recording",
            "granted": False,
            "delete_derived_data": True,
        },
        headers=_csrf(csrf_a),
    )
    assert wd.status_code == 201
    assert wd.json()["granted"] is False
    assert wd.json()["derived_data_deleted"] is True
    assert uuid.UUID(conv_id) not in auth_harness.consent_repo.conversations
    assert f_id not in auth_harness.repo.file_objects
    assert any(
        a.action == "conversation.derived_data_deleted" for a in auth_harness.repo.audit_logs
    )


@pytest.mark.anyio
async def test_b17_b18_retention_purge_and_customer_delete_cascade(
    auth_harness: AuthTestHarness,
) -> None:
    """AC-16 / B-17 / B-18: Retention purge & customer deletion remove all derived rows/blobs."""
    client, csrf, uid, org_id = _register_and_login(
        auth_harness, email="privacy@acme.example", org_name="Privacy Org"
    )
    now = datetime.now(UTC)

    # B-18: Create customer + conversation + audio blob, then trigger POST /privacy/delete
    cust = await auth_harness.consent_repo.create_customer(
        org_id=org_id,
        full_name="Alice Prospect",
        email="alice@customer.example",
        phone="+15550001",
        source="call",
        owner_user_id=uid,
        now=now,
    )
    conv = await auth_harness.consent_repo.create_conversation(
        org_id=org_id,
        customer_id=cust.id,
        branch_id=None,
        owner_user_id=uid,
        channel="upload",
        title="SENSITIVE_CONVERSATION_TITLE_NEVER_LOGGED",
        language="en",
        expires_at=now + timedelta(days=90),
        now=now,
    )
    blob = auth_harness.storage.put_bytes(org_id=org_id, extension="wav", data=b"WAVDATA")
    f_id = uuid.uuid4()
    auth_harness.repo.file_objects[f_id] = FileObjectRecord(
        id=f_id,
        org_id=org_id,
        storage_key=blob.storage_key,
        original_filename="call.wav",
        content_type="audio/wav",
        size_bytes=blob.size_bytes,
        sha256=blob.sha256,
        created_by=uid,
        created_at=now,
    )
    from dataclasses import replace

    auth_harness.consent_repo.conversations[conv.id] = replace(conv, audio_file_object_id=f_id)

    del_res = client.post(  # type: ignore[attr-defined]
        "/api/v1/privacy/delete",
        json={"customer_id": str(cust.id)},
        headers=_csrf(csrf),
    )
    assert del_res.status_code == 200
    assert del_res.json()["conversations_deleted"] == 1
    assert del_res.json()["audio_blobs_removed"] == 1
    assert cust.id not in auth_harness.consent_repo.customers
    assert conv.id not in auth_harness.consent_repo.conversations
    assert f_id not in auth_harness.repo.file_objects

    # Audit event records deletion fact without customer content
    cust_audit = [a for a in auth_harness.repo.audit_logs if a.action == "customer.deleted"][-1]
    assert "SENSITIVE_CONVERSATION_TITLE_NEVER_LOGGED" not in str(cust_audit.diff_summary)

    # B-17: Expired conversation & temp audio purged cleanly by ConsentService
    expired_conv = await auth_harness.consent_repo.create_customer(
        org_id=org_id,
        full_name="Bob Expired",
        email="",
        phone="",
        source="call",
        owner_user_id=uid,
        now=now - timedelta(days=400),
    )
    conv_exp = await auth_harness.consent_repo.create_conversation(
        org_id=org_id,
        customer_id=expired_conv.id,
        branch_id=None,
        owner_user_id=uid,
        channel="upload",
        title="Expired Call",
        language="en",
        expires_at=now - timedelta(hours=1),
        now=now - timedelta(days=400),
    )
    svc = ConsentService(settings=auth_harness.settings, storage=auth_harness.storage)
    summary = await svc.run_retention_purge_for_org(
        repo=auth_harness.consent_repo,
        org_id=org_id,
        actor_user_id=None,
        request_id="req-retention-1",
        client_ip="127.0.0.1",
        now=now,
    )
    assert summary.deleted_conversations == 1
    assert conv_exp.id not in auth_harness.consent_repo.conversations
    assert any(a.action == "retention.purged" for a in auth_harness.repo.audit_logs)


@pytest.mark.anyio
async def test_def_m3_03_daily_retention_job_commits_before_blob_delete_and_isolates_org_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DEF-M3-03: run_daily_retention_job commits DB before blob deletion & isolates failures."""
    from contextlib import asynccontextmanager

    from app.config import Settings
    from app.consent import service as consent_mod
    from app.consent.service import RetentionPurgeSummary, run_daily_retention_job
    from app.knowledge.storage import InMemoryFileStorageBackend

    org_fail = uuid.uuid4()
    org_ok = uuid.uuid4()
    events: list[str] = []

    class _FakeSession:
        def __init__(self, tag: str) -> None:
            self._tag = tag

        async def commit(self) -> None:
            events.append(f"commit:{self._tag}")

    @asynccontextmanager
    async def _fake_session_scope(_factory: object):
        yield _FakeSession("root")

    @asynccontextmanager
    async def _fake_tenant_scope(_factory: object, org_id: uuid.UUID):
        yield _FakeSession(str(org_id))

    async def _fake_list_orgs(_s: object) -> list[uuid.UUID]:
        return [org_fail, org_ok]

    async def _fake_purge(
        self: ConsentService,
        *,
        repo: object,
        org_id: uuid.UUID,
        actor_user_id: object,
        request_id: str,
        client_ip: str,
        now: object = None,
    ) -> tuple[RetentionPurgeSummary, list[str]]:
        del self, repo, actor_user_id, request_id, client_ip, now
        if org_id == org_fail:
            raise RuntimeError("Simulated DB error for org_fail")
        return (
            RetentionPurgeSummary(org_id=org_id, deleted_conversations=2, deleted_audio_files=1),
            [f"org/{org_id}/audio/expired.wav"],
        )

    class _TrackingStorage(InMemoryFileStorageBackend):
        def delete_object(self, *, org_id: uuid.UUID, storage_key: str) -> None:
            events.append(f"delete_blob:{org_id}:{storage_key}")

    monkeypatch.setattr(consent_mod, "session_scope", _fake_session_scope)
    monkeypatch.setattr(consent_mod, "tenant_session_scope", _fake_tenant_scope)
    monkeypatch.setattr(consent_mod, "list_active_organization_ids", _fake_list_orgs)
    monkeypatch.setattr(ConsentService, "_purge_org_db_only", _fake_purge)

    summaries = await run_daily_retention_job(
        session_factory=object(),  # type: ignore[arg-type]
        settings=Settings(app_env="test"),
        storage=_TrackingStorage(),
    )
    assert len(summaries) == 1
    assert summaries[0].org_id == org_ok
    assert summaries[0].deleted_conversations == 2
    assert events == [
        f"commit:{org_ok}",
        f"delete_blob:{org_ok}:org/{org_ok}/audio/expired.wav",
    ]


def test_def_m3_final_02_http_consent_writes_and_deletes_commit_transactions(
    auth_harness: AuthTestHarness,
) -> None:
    """DEF-M3-FINAL-02: HTTP conversation create, consent, and delete commit DB transactions."""
    client, csrf, _uid, _org_id = _register_and_login(
        auth_harness, email="commit-027@example.com", org_name="Commit Consent Org"
    )
    before = auth_harness.repo.commits
    created = client.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Durable Call"},
        headers=_csrf(csrf),
    )
    assert created.status_code == 201
    assert auth_harness.repo.commits > before

    conv_id = created.json()["id"]
    c_before = auth_harness.repo.commits
    assert (
        client.post(
            f"/api/v1/conversations/{conv_id}/consent",
            json={
                "consent_type": "recording",
                "granted": True,
                "lawful_basis": "customer_affirmative",
            },
            headers=_csrf(csrf),
        ).status_code
        == 201
    )
    assert auth_harness.repo.commits > c_before

    d_before = auth_harness.repo.commits
    assert client.delete(f"/api/v1/conversations/{conv_id}", headers=_csrf(csrf)).status_code == 204
    assert auth_harness.repo.commits > d_before
