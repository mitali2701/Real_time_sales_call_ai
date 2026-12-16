"""Regression tests for Audit Batch 2: AI prompts, workflows, KB isolation & analytics."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest import mock

import pytest

from app.ai.adapters.base import AdapterHealthStatus, LLMGenerateRequest, LLMGenerateResult
from app.ai.adapters.repository import StaticModelConfigRepository
from app.ai.prompts.templates import build_analysis_prompt, build_sales_copilot_prompt
from app.ai.router import ModelRouter
from app.knowledge.retrieval import EmbeddingError
from app.workflows.repository import InMemoryWorkflowRepository
from app.workflows.service import TriggerEventContext, WorkflowEngineService
from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import (
    _csrf,
    _grant_recording_and_transcription,
    _make_wav_bytes,
    _register_and_login,
)


def test_m_ai_01_prompt_templates_include_do_instructions_disclaimers_and_kb_prefix() -> None:
    """Templates read do_instructions/do_not_instructions, extract disclaimer text, & no kb:kb:."""
    snapshot = {
        "prompt_fragments": {
            "tone": "consultative",
            "do_instructions": [
                "Confirm vehicle fuel preference",
                "Quote verified showroom prices",
            ],
            "do_not_instructions": ["Never invent financing APR"],
        },
        "disclaimers": [{"key": "fin", "text": "Financing subject to lender approval."}],
    }
    analysis_prompt = build_analysis_prompt(
        transcript_text="Looking for an SUV",
        allowed_intents=["test_drive"],
        template_snapshot=snapshot,
    )
    assert "Confirm vehicle fuel preference" in analysis_prompt.system_prompt
    assert "Never invent financing APR" in analysis_prompt.system_prompt
    assert "Financing subject to lender approval." in analysis_prompt.system_prompt
    assert "{'key':" not in analysis_prompt.system_prompt

    copilot_prompt = build_sales_copilot_prompt(
        transcript_summary="Customer wants SUV",
        catalogue_candidates=[
            {"id": "p1", "sku": "SUV-1", "name": "Apex SUV", "price": "32000.00", "currency": "USD"}
        ],
        knowledge_hits=[("kb:chunk-123", "5 year warranty")],
        prior_questions=["What is your budget?"],
        template_snapshot=snapshot,
    )
    assert 'label="kb:chunk-123"' in copilot_prompt.user_prompt
    assert "kb:kb:" not in copilot_prompt.user_prompt
    assert 'label="prior_questions"' in copilot_prompt.user_prompt
    assert 'label="catalogue_candidates"' in copilot_prompt.user_prompt


def test_c_ai_01_assistant_and_copilot_degrade_cleanly_on_embedding_error(
    auth_harness: AuthTestHarness,
) -> None:
    """Unavailable embedding backend must NOT crash Support Assistant or Sales Copilot with 500."""
    owner, csrf, _, _ = _register_and_login(
        auth_harness, email="emb-deg@convora.example", org_name="Embed Degrade Org"
    )
    headers = _csrf(csrf)
    conv_id = owner.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Degraded Call"},
        headers=headers,
    ).json()["id"]
    _grant_recording_and_transcription(owner, csrf, conv_id)
    up = owner.post(
        f"/api/v1/conversations/{conv_id}/audio",
        files={"file": ("call.wav", _make_wav_bytes(), "audio/wav")},
        headers=headers,
    )
    assert up.status_code == 202

    class _HealthyCopilotAdapter:
        provider_name = "gemini"

        async def health_check(
            self,
            *,
            model: str,
            connect_timeout_seconds: float = 3.0,
            first_token_timeout_seconds: float = 10.0,
            total_timeout_seconds: float = 15.0,
        ) -> AdapterHealthStatus:
            return AdapterHealthStatus(healthy=True, provider="gemini", model=model)

        async def generate(self, req: LLMGenerateRequest) -> LLMGenerateResult:
            return LLMGenerateResult(
                text=json.dumps(
                    {
                        "ai_reply": "Let me confirm verified catalogue options for you.",
                        "next_questions": ["What budget range are you targeting?"],
                        "objection_handling": "",
                        "product_recommendation": [],
                        "escalation_note": "",
                    }
                ),
                model=req.model,
                provider="gemini",
            )

    adapter = _HealthyCopilotAdapter()
    owner.app.state.model_router = ModelRouter(  # type: ignore[union-attr]
        settings=auth_harness.settings,
        primary_adapter=adapter,
        secondary_adapter=adapter,
        config_repo=StaticModelConfigRepository(settings=auth_harness.settings),
        usage_repo=auth_harness.ai_usage_repo,
    )
    try:
        with mock.patch(
            "app.knowledge.retrieval.HybridRetrievalService.search",
            side_effect=EmbeddingError("Ollama offline"),
        ):
            ask_resp = owner.post(
                "/api/v1/assistant/ask",
                json={"question": "What is the warranty period?"},
                headers=headers,
            )
            assert ask_resp.status_code == 200, ask_resp.text
            assert ask_resp.json()["refused"] is True

            sug_resp = owner.get(f"/api/v1/conversations/{conv_id}/suggestions")
            assert sug_resp.status_code == 200, sug_resp.text
    finally:
        owner.app.state.model_router = None  # type: ignore[union-attr]


@pytest.mark.anyio
async def test_h_be_03_workflow_exhausted_failed_replay_preserves_last_error_and_stage_guard(
    auth_harness: AuthTestHarness,
) -> None:
    """Replaying an exhausted failed execution must replay without wiping last_error."""
    wf_repo = InMemoryWorkflowRepository()
    org_id = uuid.uuid4()
    actor_id = uuid.uuid4()
    now = datetime.now(UTC)

    wf = await wf_repo.create_workflow(
        org_id=org_id,
        name="Broken action rule",
        trigger_event="lead.created",
        condition_json={},
        actions_json=[{"type": "unsupported_action"}],
        is_enabled=True,
        retry_max=2,
        created_by=actor_id,
        now=now,
    )
    svc = WorkflowEngineService(wf_repo=wf_repo, crm_repo=auth_harness.crm_repo)
    evt = TriggerEventContext(
        org_id=org_id,
        trigger_event="lead.created",
        idempotency_key="lead.created:err-test",
        resource_type="lead",
        resource_id=uuid.uuid4(),
        actor_user_id=actor_id,
        title="Test Lead",
    )
    execs1, replayed1, executed1 = await svc.dispatch_event(evt)
    assert executed1 == 1 and replayed1 == 0
    assert execs1[0].status == "failed"
    assert "Unsupported workflow action" in execs1[0].last_error

    # Second dispatch with same idempotency_key must replay & preserve last_error
    execs2, replayed2, executed2 = await svc.dispatch_event(evt)
    assert replayed2 == 1 and executed2 == 0
    assert execs2[0].status == "failed"
    assert "Unsupported workflow action" in execs2[0].last_error
    assert wf.id == execs2[0].workflow_id


def test_h_be_04_inline_kb_upload_never_drains_other_tenants_queued_jobs(
    auth_harness: AuthTestHarness,
) -> None:
    """Org A inline KB upload must process only Org A's job, leaving Org B queued."""
    owner_a, csrf_a, _, _ = _register_and_login(
        auth_harness, email="kb-iso-a@convora.example", org_name="KB Iso A"
    )
    owner_b, csrf_b, _, org_b = _register_and_login(
        auth_harness, email="kb-iso-b@convora.example", org_name="KB Iso B"
    )

    # Queue Org B document while inline processing is disabled
    auth_harness.settings.kb_process_inline = False
    up_b = owner_b.post(
        "/api/v1/knowledge/documents",
        files={"file": ("b.txt", b"Tenant B confidential policy document.", "text/plain")},
        data={"title": "B Policy", "kind": "policy"},
        headers=_csrf(csrf_b),
    )
    assert up_b.status_code == 201, up_b.text
    job_b_id = uuid.UUID(up_b.json()["job"]["id"])
    assert auth_harness.repo.jobs[job_b_id].state == "queued"

    # Re-enable inline processing and upload in Org A
    auth_harness.settings.kb_process_inline = True
    up_a = owner_a.post(
        "/api/v1/knowledge/documents",
        files={"file": ("a.txt", b"Tenant A public FAQ document.", "text/plain")},
        data={"title": "A FAQ", "kind": "faq"},
        headers=_csrf(csrf_a),
    )
    assert up_a.status_code == 201, up_a.text
    job_a_id = uuid.UUID(up_a.json()["job"]["id"])
    assert auth_harness.repo.jobs[job_a_id].state == "succeeded"
    # Org B's queued job must remain strictly untouched by Org A's HTTP request
    assert auth_harness.repo.jobs[job_b_id].org_id == org_b
    assert auth_harness.repo.jobs[job_b_id].state == "queued"


def test_m_an_01_analytics_summary_filters_tasks_by_branch(auth_harness: AuthTestHarness) -> None:
    """Dashboard summary open/overdue task counts must respect branch_id filtering."""
    owner, csrf, owner_id, _ = _register_and_login(
        auth_harness, email="ana-branch@convora.example", org_name="Ana Branch Org"
    )
    headers = _csrf(csrf)
    b1 = owner.post("/api/v1/org/branches", json={"name": "Branch 1"}, headers=headers).json()["id"]
    b2 = owner.post("/api/v1/org/branches", json={"name": "Branch 2"}, headers=headers).json()["id"]
    c1 = owner.post(
        "/api/v1/conversations",
        json={"channel": "live", "title": "B1 Call", "branch_id": b1},
        headers=headers,
    ).json()["id"]
    cust = owner.post(
        "/api/v1/customers",
        json={"full_name": "Branch Buyer", "email": "branch@buyer.example"},
        headers=headers,
    ).json()["id"]
    lead = owner.post(
        "/api/v1/leads",
        json={
            "customer_id": cust,
            "title": "B1 Deal",
            "assigned_to": str(owner_id),
            "created_from_conversation": c1,
        },
        headers=headers,
    ).json()["id"]
    past_due = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    task = owner.post(
        "/api/v1/tasks",
        json={"title": "Overdue B1 Task", "lead_id": lead, "due_at": past_due},
        headers=headers,
    )
    assert task.status_code == 201

    s1 = owner.get("/api/v1/analytics/summary", params={"branch_id": b1}).json()
    s2 = owner.get("/api/v1/analytics/summary", params={"branch_id": b2}).json()
    assert s1["open_tasks_count"] == 1
    assert s1["overdue_tasks_count"] == 1
    assert s2["open_tasks_count"] == 0
    assert s2["overdue_tasks_count"] == 0
