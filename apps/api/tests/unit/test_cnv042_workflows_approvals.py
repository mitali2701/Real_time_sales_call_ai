"""API and unit tests for CNV-042 automation workflows, replay idempotency, retries & approvals."""

from __future__ import annotations

import asyncio
import uuid

import pytest

from app.errors import ProblemError
from app.workflows.repository import WorkflowRecord
from app.workflows.service import TriggerEventContext, WorkflowEngineService
from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login


def test_cnv042_lead_created_replay_idempotency_and_ticket_escalation(
    auth_harness: AuthTestHarness,
) -> None:
    """B-16 ext: lead.created creates follow-up task & notification once, even under replay."""
    owner, owner_csrf, owner_id, org_id = _register_and_login(
        auth_harness, email="wf-owner@convora.example", org_name="Workflow Org"
    )
    headers = _csrf(owner_csrf)

    # Create lead.created workflow with task + notification actions
    wf_resp = owner.post(
        "/api/v1/workflows",
        headers=headers,
        json={
            "name": "Lead Followup & Notify",
            "trigger_event": "lead.created",
            "actions": [
                {
                    "type": "create_follow_up_task",
                    "title_template": "Call {title}",
                    "due_in_hours": 12,
                },
                {"type": "notify_assignee", "title_template": "New lead: {title}"},
            ],
            "retry_max": 3,
        },
    )
    assert wf_resp.status_code == 201, wf_resp.text
    wf_id = wf_resp.json()["id"]

    # Create customer & lead -> triggers workflow automatically
    cust = owner.post("/api/v1/customers", headers=headers, json={"full_name": "Rhea Nair"}).json()
    lead_resp = owner.post(
        "/api/v1/leads",
        headers=headers,
        json={"customer_id": cust["id"], "title": "SUV Inquiry", "assigned_to": str(owner_id)},
    )
    assert lead_resp.status_code == 201, lead_resp.text
    lead = lead_resp.json()

    tasks = owner.get("/api/v1/tasks").json()
    assert len(tasks) == 1
    assert tasks[0]["title"] == "Call SUV Inquiry"

    notifs = owner.get("/api/v1/notifications").json()
    assert len(notifs) == 1
    assert notifs[0]["title"] == "New lead: SUV Inquiry"
    assert (
        owner.post(f"/api/v1/notifications/{notifs[0]['id']}/read", headers=headers).status_code
        == 200
    )

    # Replay the exact same lead.created event twice -> zero duplicate tasks or notifications
    for _ in range(2):
        replay = owner.post(
            "/api/v1/workflows/events/dispatch",
            headers=headers,
            json={
                "trigger_event": "lead.created",
                "idempotency_key": f"lead.created:{lead['id']}",
                "resource_type": "lead",
                "resource_id": lead["id"],
                "customer_id": cust["id"],
                "assigned_to": str(owner_id),
                "title": "SUV Inquiry",
            },
        )
        assert replay.status_code == 200
        assert replay.json()["replayed_count"] == 1
        assert replay.json()["executed_count"] == 0

    assert len(owner.get("/api/v1/tasks").json()) == 1
    assert len(owner.get("/api/v1/notifications").json()) == 1
    execs = owner.get(f"/api/v1/workflows/{wf_id}/executions").json()
    assert len(execs) == 1 and execs[0]["status"] == "succeeded"

    # Trigger 2: ticket.escalated on urgent/assistant ticket confirmation
    tkt_wf = owner.post(
        "/api/v1/workflows",
        headers=headers,
        json={
            "name": "Ticket Escalation Notify",
            "trigger_event": "ticket.escalated",
            "actions": [{"type": "notify_assignee", "title_template": "Escalated: {title}"}],
        },
    )
    assert tkt_wf.status_code == 201
    draft = owner.post(
        "/api/v1/tickets",
        headers=headers,
        json={
            "subject": "Brake warranty urgent help",
            "source": "assistant",
            "priority": "urgent",
            "customer_id": cust["id"],
        },
    )
    assert draft.status_code == 201
    assert (
        owner.post(
            f"/api/v1/tickets/{draft.json()['id']}/confirm", headers=headers, json={}
        ).status_code
        == 200
    )
    assert any(
        "Escalated: Brake warranty urgent help" in n["title"]
        for n in owner.get("/api/v1/notifications").json()
    )


def test_cnv042_sensitive_approval_gate_ai_forbidden_and_cross_tenant(
    auth_harness: AuthTestHarness,
) -> None:
    """Sensitive actions create pending approvals; AI cannot approve; cross-tenant isolated."""
    owner, owner_csrf, owner_id, org_id = _register_and_login(
        auth_harness, email="app-owner@convora.example", org_name="Approval Org"
    )
    headers = _csrf(owner_csrf)
    assert (
        owner.put(
            "/api/v1/org/setup",
            headers=headers,
            json={"step": "organization", "template_slug": "general"},
        ).status_code
        == 200
    )

    wf = owner.post(
        "/api/v1/workflows",
        headers=headers,
        json={
            "name": "High Score Auto-Close Gate",
            "trigger_event": "lead.created",
            "conditions": {"min_score": 80},
            "actions": [
                {
                    "type": "request_status_approval",
                    "target_stage": "won",
                    "approval_action": "lead_status_change",
                }
            ],
        },
    )
    assert wf.status_code == 201

    cust = owner.post(
        "/api/v1/customers", headers=headers, json={"full_name": "High Intent Buyer"}
    ).json()
    lead = owner.post(
        "/api/v1/leads",
        headers=headers,
        json={"customer_id": cust["id"], "title": "Enterprise Deal", "score": 95, "stage": "new"},
    ).json()

    # Lead stage MUST stay 'new' until human approval!
    leads_before = owner.get("/api/v1/leads").json()
    assert next(x for x in leads_before if x["id"] == lead["id"])["stage"] == "new"

    approvals = owner.get("/api/v1/approvals").json()
    assert len(approvals) == 1
    approval_id = approvals[0]["id"]
    assert approvals[0]["status"] == "pending"

    # AI caller is forbidden from approving sensitive actions
    svc = WorkflowEngineService(wf_repo=auth_harness.workflow_repo, crm_repo=auth_harness.crm_repo)
    with pytest.raises(ProblemError) as exc_info:
        asyncio.run(
            svc.decide_approval(
                org_id=org_id,
                approval_id=uuid.UUID(approval_id),
                decision="approve",
                reason="ai auto-approve",
                actor_user_id=owner_id,
                is_ai_caller=True,
            )
        )
    assert exc_info.value.status == 403

    # Cross-tenant outsider cannot read or decide Org A's workflows/approvals
    outsider, outsider_csrf, _, _ = _register_and_login(
        auth_harness, email="outsider-wf@convora.example", org_name="Other WF Org"
    )
    assert outsider.get("/api/v1/approvals").json() == []
    assert (
        outsider.post(
            f"/api/v1/approvals/{approval_id}/decision",
            headers=_csrf(outsider_csrf),
            json={"decision": "approve", "reason": "hijack"},
        ).status_code
        == 404
    )

    # Human owner approves -> stage transitions to 'won' + audit logged
    decided = owner.post(
        f"/api/v1/approvals/{approval_id}/decision",
        headers=headers,
        json={"decision": "approve", "reason": "Verified PO signed"},
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "approved"
    leads_after = owner.get("/api/v1/leads").json()
    assert next(x for x in leads_after if x["id"] == lead["id"])["stage"] == "won"

    # Double decision returns 409 conflict
    assert (
        owner.post(
            f"/api/v1/approvals/{approval_id}/decision",
            headers=headers,
            json={"decision": "reject"},
        ).status_code
        == 409
    )


def test_cnv042_retry_recovery_on_transient_action_failure(auth_harness: AuthTestHarness) -> None:
    """Transient workflow failure retries up to retry_max and succeeds cleanly."""
    owner, csrf, owner_id, org_id = _register_and_login(
        auth_harness, email="retry-wf@convora.example", org_name="Retry Org"
    )
    headers = _csrf(csrf)
    wf = owner.post(
        "/api/v1/workflows",
        headers=headers,
        json={
            "name": "Retryable Notify",
            "trigger_event": "lead.created",
            "actions": [{"type": "notify_assignee", "title_template": "Retry alert"}],
            "retry_max": 3,
        },
    ).json()

    seen_attempts: list[int] = []

    async def _flaky_once(_wf: WorkflowRecord, attempt: int) -> None:
        seen_attempts.append(attempt)
        if attempt == 1:
            raise RuntimeError("Transient queue error")

    svc = WorkflowEngineService(
        wf_repo=auth_harness.workflow_repo,
        crm_repo=auth_harness.crm_repo,
        pre_action_hook=_flaky_once,
    )
    execs, replayed, executed = asyncio.run(
        svc.dispatch_event(
            TriggerEventContext(
                org_id=org_id,
                trigger_event="lead.created",
                idempotency_key="retry-key-1",
                resource_type="lead",
                resource_id=uuid.uuid4(),
                actor_user_id=owner_id,
                assigned_to=owner_id,
                title="Flaky Lead",
            )
        )
    )
    assert seen_attempts == [1, 2]
    assert executed == 1 and replayed == 0
    assert execs[0].status == "succeeded" and execs[0].attempts == 2
    assert len(owner.get(f"/api/v1/workflows/{wf['id']}/executions").json()) == 1
