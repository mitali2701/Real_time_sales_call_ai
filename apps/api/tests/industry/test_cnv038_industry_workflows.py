"""End-to-end industry workflow tests for CNV-038 (Car Showroom, Mobile Retail & Class B)."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

import pytest
from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import (
    _csrf,
    _grant_recording_and_transcription,
    _register_and_login,
)

from app.ai.adapters.base import AdapterHealthStatus, LLMGenerateRequest, LLMGenerateResult
from app.ai.adapters.repository import StaticModelConfigRepository
from app.ai.router import ModelRouter
from app.business.seeds import (
    CLASS_A_DEMO_PACKS,
    CLASS_B_SMOKE_FIXTURES,
    seed_organization_demo_pack,
)
from app.business.templates.catalogue import CANONICAL_TEMPLATES_BY_SLUG
from app.speech.transcriber import TranscribedSegment


def _seed_transcript(
    harness: AuthTestHarness,
    *,
    org_id: uuid.UUID,
    conv_id: uuid.UUID,
    lines: list[tuple[str, str]],
) -> None:
    segs = [
        TranscribedSegment(
            segment_index=idx,
            speaker_label=spk,
            start_ms=idx * 2000,
            end_ms=(idx + 1) * 2000 - 100,
            text=txt,
            confidence=0.95,
        )
        for idx, (spk, txt) in enumerate(lines)
    ]

    async def _run() -> None:
        await harness.speech_repo.replace_segments(
            org_id=org_id,
            conversation_id=conv_id,
            segments=segs,
            append=False,
            now=datetime.now(UTC),
        )

    asyncio.run(_run())


def _industry_mock_router(auth_harness: AuthTestHarness) -> ModelRouter:
    class _IndustryAdapter:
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
            text = req.user_prompt
            if req.task_type == "conversation_analysis":
                m = re.search(
                    r"Classify `intent` as strictly ONE of:\s*\[([^\]]+)\]",
                    text,
                )
                intents = (
                    [x.strip().strip("`'\"") for x in m.group(1).split(",") if x.strip()]
                    if m
                    else ["test_drive"]
                )
                payload: dict[str, Any] = {
                    "schema_version": "1",
                    "sentiment": {"label": "positive", "score": 0.9},
                    "intent": intents[0],
                    "entities": {
                        "product": ["SUV"],
                        "price": [],
                        "feature": [],
                        "budget": None,
                        "dates": [],
                    },
                    "requirements": ["Matched vehicle inquiry"],
                    "objections": [],
                    "summary": "Customer inquired about matching catalogue options.",
                    "ai_reply": "Here are matching options from our catalogue.",
                    "next_questions": ["Would you like to schedule a walkthrough?"],
                    "objection_handling": "",
                    "product_recommendation": [],
                }
            elif req.task_type == "sales_suggestions":
                recs: list[dict[str, Any]] = []
                for m in re.finditer(
                    r"product_id=([0-9a-f-]{36})\s+sku=(\S+)\s+name=(.+?)\s+"
                    r"price=([\d.,]+)\s+([A-Z]{3})",
                    text,
                    re.IGNORECASE,
                ):
                    pid, sku, name, raw_price, currency = [g.strip() for g in m.groups()]
                    recs.append(
                        {
                            "product_id": pid,
                            "sku": sku,
                            "name": name,
                            "verified_price": f"{currency} {raw_price}",
                            "reason": f"Matches stated criteria ({sku}).",
                            "sources": [f"product:{pid}"],
                        }
                    )
                payload = {
                    "ai_reply": "We recommend checking our verified matching options.",
                    "next_questions": ["Which trim option would you like to review?"],
                    "objection_handling": "",
                    "product_recommendation": recs,
                    "escalation_note": "",
                }
            else:
                cm = re.search(r'label="(?:chunk:)?((?:product:)?[0-9a-f-]{36})"', text)
                if cm:
                    cites = [cm.group(1)]
                else:
                    u = re.search(
                        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                        text,
                        re.IGNORECASE,
                    )
                    cites = [u.group(0)] if u else []
                payload = {
                    "text": (
                        f"Verified coverage information [{cites[0]}]."
                        if cites
                        else "No verified sources found."
                    ),
                    "citations": cites,
                    "confidence": 0.92 if cites else 0.0,
                    "refused": not bool(cites),
                    "escalation_recommended": not bool(cites),
                }
            return LLMGenerateResult(
                text=json.dumps(payload),
                model=req.model,
                provider="gemini",
            )

    adapter = _IndustryAdapter()
    return ModelRouter(
        settings=auth_harness.settings,
        primary_adapter=adapter,
        secondary_adapter=adapter,
        config_repo=StaticModelConfigRepository(settings=auth_harness.settings),
        usage_repo=auth_harness.ai_usage_repo,
    )


def test_cnv038_car_showroom_and_mobile_retail_journeys_and_live_template_switching(
    auth_harness: AuthTestHarness,
) -> None:
    """Verify full Car Showroom & Mobile Retail journeys plus zero-code template switching."""
    # --- Journey 1: Automotive & Car Showroom ---
    car_client, car_csrf, car_uid, car_org_id = _register_and_login(
        auth_harness, email="showroom@demo.example", org_name="Apex Auto Group"
    )
    car_headers = _csrf(car_csrf)

    car_seed = asyncio.run(
        seed_organization_demo_pack(
            org_id=car_org_id,
            actor_user_id=car_uid,
            slug="car_showroom",
            settings=auth_harness.settings,
            template_repo=auth_harness.template_repo,
            setup_repo=auth_harness.setup_repo,
            catalog_repo=auth_harness.catalog_repo,
            knowledge_repo=auth_harness.knowledge_repo,
            retrieval_repo=auth_harness.retrieval_repo,
            crm_repo=auth_harness.crm_repo,
        )
    )
    assert car_seed.products_created == 2
    assert car_seed.kb_documents_created == 2
    assert car_seed.offers_created == 1

    # Re-seeding is idempotent (creates zero duplicates)
    car_seed_2 = asyncio.run(
        seed_organization_demo_pack(
            org_id=car_org_id,
            actor_user_id=car_uid,
            slug="car_showroom",
            settings=auth_harness.settings,
            template_repo=auth_harness.template_repo,
            setup_repo=auth_harness.setup_repo,
            catalog_repo=auth_harness.catalog_repo,
            knowledge_repo=auth_harness.knowledge_repo,
            retrieval_repo=auth_harness.retrieval_repo,
            crm_repo=auth_harness.crm_repo,
        )
    )
    assert car_seed_2.products_created == 0
    assert car_seed_2.kb_documents_created == 0

    car_customers = car_client.get("/api/v1/customers").json()
    car_cust_id = car_customers[0]["id"]

    car_conv = car_client.post(
        "/api/v1/conversations",
        headers=car_headers,
        json={
            "channel": "live",
            "title": "Atlas X5 Test Drive Enquiry",
            "customer_id": car_cust_id,
        },
    ).json()
    _grant_recording_and_transcription(car_client, car_csrf, car_conv["id"])
    _seed_transcript(
        auth_harness,
        org_id=car_org_id,
        conv_id=uuid.UUID(car_conv["id"]),
        lines=[
            (
                "SPEAKER_01",
                "Need petrol automatic SUV under INR 1500000 for 5 people, book test drive.",
            ),
            ("SPEAKER_00", "Sure, let us check matching SUV variants at our Downtown showroom."),
        ],
    )

    auth_harness.client.app.state.model_router = _industry_mock_router(auth_harness)  # type: ignore[union-attr]
    try:
        car_ana = car_client.post(
            f"/api/v1/conversations/{car_conv['id']}/analyze", headers=car_headers
        )
        assert car_ana.status_code == 200, car_ana.text
        assert car_ana.json()["intent"] in {
            t["code"] for t in CANONICAL_TEMPLATES_BY_SLUG["car_showroom"].model_dump()["intents"]
        }

        car_copilot = car_client.get(f"/api/v1/conversations/{car_conv['id']}/suggestions")
        assert car_copilot.status_code == 200, car_copilot.text
        recs = car_copilot.json()["suggestions"]["product_recommendation"]
        assert any(r["sku"] == "CAR-SUV-X5AT" for r in recs)
        # Hybrid Sedan (1650000) is filtered out by budget cap 1500000
        assert all(r["sku"] != "CAR-SED-HYB2" for r in recs)

        car_asst = car_client.post(
            "/api/v1/assistant/ask",
            headers=car_headers,
            json={"question": "What is the warranty coverage and Atlas X5 ex-showroom price?"},
        )
        assert car_asst.status_code == 200
        assert car_asst.json()["refused"] is False
        assert car_asst.json()["citations"]

        # Confirm lead in car_showroom template stage 'test_drive'
        assert "test_drive" in car_client.get("/api/v1/crm/stages").json()
        car_lead = car_client.post(
            "/api/v1/leads",
            headers={**car_headers, "Idempotency-Key": "car-td-01"},
            json={
                "customer_id": car_cust_id,
                "title": "Atlas X5 Test Drive",
                "stage": "test_drive",
                "source": "ai_copilot",
                "confirmed": True,
                "created_from_conversation": car_conv["id"],
                "assigned_to": str(car_uid),
            },
        )
        assert car_lead.status_code == 201, car_lead.text
        car_task = car_client.post(
            "/api/v1/tasks",
            headers=car_headers,
            json={"title": "Confirm Apex Motors test drive slot", "lead_id": car_lead.json()["id"]},
        )
        assert car_task.status_code == 201

        # --- Journey 2: Mobile & Electronics Retail ---
        mob_client, mob_csrf, mob_uid, mob_org_id = _register_and_login(
            auth_harness, email="mobile@demo.example", org_name="VoltHub Retail"
        )
        mob_headers = _csrf(mob_csrf)
        asyncio.run(
            seed_organization_demo_pack(
                org_id=mob_org_id,
                actor_user_id=mob_uid,
                slug="mobile_retail",
                settings=auth_harness.settings,
                template_repo=auth_harness.template_repo,
                setup_repo=auth_harness.setup_repo,
                catalog_repo=auth_harness.catalog_repo,
                knowledge_repo=auth_harness.knowledge_repo,
                retrieval_repo=auth_harness.retrieval_repo,
                crm_repo=auth_harness.crm_repo,
            )
        )
        mob_cust_id = mob_client.get("/api/v1/customers").json()[0]["id"]
        mob_conv = mob_client.post(
            "/api/v1/conversations",
            headers=mob_headers,
            json={"channel": "live", "title": "Battery Phone Search", "customer_id": mob_cust_id},
        ).json()
        _grant_recording_and_transcription(mob_client, mob_csrf, mob_conv["id"])
        _seed_transcript(
            auth_harness,
            org_id=mob_org_id,
            conv_id=uuid.UUID(mob_conv["id"]),
            lines=[
                ("SPEAKER_01", "Which phone has the best battery under INR 25000?"),
                ("SPEAKER_00", "Let me compare our in-stock 5G models under your budget."),
            ],
        )
        mob_ana = mob_client.post(
            f"/api/v1/conversations/{mob_conv['id']}/analyze", headers=mob_headers
        )
        assert mob_ana.status_code == 200
        mob_copilot = mob_client.get(f"/api/v1/conversations/{mob_conv['id']}/suggestions").json()
        mob_recs = mob_copilot["suggestions"]["product_recommendation"]
        assert any(r["sku"] == "MOB-VOLT-X1" for r in mob_recs)
        assert all(r["sku"] != "MOB-NOVA-PRO" for r in mob_recs)

        # Warranty enquiry escalated to draft ticket and confirmed by support human
        mob_asst = mob_client.post(
            "/api/v1/assistant/ask",
            headers=mob_headers,
            json={
                "question": "Does the Volt X1 include a 7-day dead-on-arrival exchange warranty?"
            },
        )
        assert mob_asst.status_code == 200
        assert mob_asst.json()["refused"] is False
        tkt = mob_client.post(
            "/api/v1/tickets", headers=mob_headers, json=mob_asst.json()["escalation_draft"]
        )
        assert tkt.status_code == 201 and tkt.json()["status"] == "draft"
        assert (
            mob_client.post(
                f"/api/v1/tickets/{tkt.json()['id']}/confirm", headers=mob_headers, json={}
            ).status_code
            == 200
        )
    finally:
        auth_harness.client.app.state.model_router = None  # type: ignore[union-attr]

    # --- Journey 3: Switching template dynamically changes schema, intents, stages & KPIs ---
    sw_client, sw_csrf, _, _ = _register_and_login(
        auth_harness, email="switch@demo.example", org_name="Switch Co"
    )
    sw_headers = _csrf(sw_csrf)
    assert (
        sw_client.put(
            "/api/v1/org/setup",
            headers=sw_headers,
            json={"step": "organization", "template_slug": "car_showroom"},
        ).status_code
        == 200
    )
    assert "test_drive" in sw_client.get("/api/v1/crm/stages").json()

    # Switch to mobile_retail without any code changes: car schema now rejected, mobile accepted
    assert (
        sw_client.put(
            "/api/v1/org/setup",
            headers=sw_headers,
            json={"step": "organization", "template_slug": "mobile_retail"},
        ).status_code
        == 200
    )
    assert "reserved" in sw_client.get("/api/v1/crm/stages").json()
    assert "test_drive" not in sw_client.get("/api/v1/crm/stages").json()

    car_payload = CLASS_A_DEMO_PACKS["car_showroom"].products[0]
    rejected_under_mobile = sw_client.post(
        "/api/v1/products",
        headers=sw_headers,
        json={
            "kind": car_payload.kind,
            "sku": car_payload.sku,
            "name": car_payload.name,
            "price": car_payload.price,
            "currency": car_payload.currency,
            "attributes": car_payload.attributes,
        },
    )
    assert rejected_under_mobile.status_code == 422

    mob_payload = CLASS_A_DEMO_PACKS["mobile_retail"].products[0]
    accepted_under_mobile = sw_client.post(
        "/api/v1/products",
        headers=sw_headers,
        json={
            "kind": mob_payload.kind,
            "sku": mob_payload.sku,
            "name": mob_payload.name,
            "price": mob_payload.price,
            "currency": mob_payload.currency,
            "attributes": mob_payload.attributes,
        },
    )
    assert accepted_under_mobile.status_code == 201


@pytest.mark.parametrize("slug", sorted(CLASS_B_SMOKE_FIXTURES.keys()))
def test_cnv038_all_seven_class_b_templates_smoke_and_disclaimers(
    auth_harness: AuthTestHarness,
    slug: Literal[
        "ecommerce",
        "education",
        "real_estate",
        "healthcare_admin",
        "travel_hospitality",
        "banking_support",
        "b2b_services",
    ],
) -> None:
    """Exercise all 7 seeded Class B templates via API schema validation & disclaimers."""
    client, csrf, _, _ = _register_and_login(
        auth_harness, email=f"smoke-{slug}@demo.example", org_name=f"Smoke {slug}"
    )
    headers = _csrf(csrf)

    apply_resp = client.put(
        "/api/v1/org/setup",
        headers=headers,
        json={"step": "organization", "template_slug": slug},
    )
    assert apply_resp.status_code == 200, apply_resp.text

    tpl = client.get("/api/v1/org/template").json()
    snapshot = tpl["effective_template"]
    assert snapshot["support_class"] == "class_b"
    assert len(snapshot["intents"]) >= 2
    assert len(snapshot["kpis"]) >= 1
    assert len(snapshot["pipeline_stages"]) >= 2

    if slug in {"healthcare_admin", "banking_support"}:
        catalogue_items = client.get("/api/v1/industry-templates").json()
        summary_item = next(item for item in catalogue_items if item["slug"] == slug)
        assert summary_item["compliance_notice"]
        assert snapshot["disclaimers"], f"{slug} missing mandatory compliance disclaimers"

    prod_spec = CLASS_B_SMOKE_FIXTURES[slug]
    created = client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "kind": prod_spec.kind,
            "sku": prod_spec.sku,
            "name": prod_spec.name,
            "description": prod_spec.description,
            "price": prod_spec.price,
            "currency": prod_spec.currency,
            "attributes": prod_spec.attributes,
        },
    )
    assert created.status_code == 201, created.text
