"""Conversation analysis pipeline, repository, and HTTP routes (CNV-028)."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.adapters.base import (
    LLMAdapter,
    LLMConfigurationError,
    LLMGenerateResult,
    LLMStructuredOutputError,
    LLMUnsafeUrlError,
)
from app.ai.adapters.health import get_llm_adapter
from app.ai.adapters.ollama import MisconfiguredLLMAdapter
from app.ai.adapters.repository import SqlModelConfigRepository
from app.ai.fallback.rules import (
    classify_intent_rules,
    classify_sentiment_rules,
    extract_entities_regex,
    extractive_summary_fallback,
)
from app.ai.guards.security import mask_sensitive_text, sanitize_model_output_text
from app.ai.prompts.templates import build_analysis_prompt
from app.ai.router import (
    CircuitBreaker,
    ModelRouter,
    PerOrgFairScheduler,
    SqlAiUsageRepository,
)
from app.ai.schemas.tasks import (
    ConversationAnalysisV1Out,
    EntitiesOut,
    ProvenanceOut,
    SentimentOut,
)
from app.auth.csrf import verify_csrf_and_origin
from app.auth.service import AuthenticatedSession
from app.business.templates.repository import TemplateRepository
from app.business.templates.router import get_template_repository
from app.business.templates.service import resolve_effective_snapshot
from app.config import Settings
from app.consent.repository import ConsentRepository
from app.consent.router import ConversationOut, _to_conv_out, get_consent_repository
from app.core.db import set_tenant_context
from app.core.models import ConversationAnalysis
from app.core.permissions import can, require_permission
from app.core.rate_limit import RateLimitDecision, rate_limit_dependency
from app.deps import get_app_settings, get_db_session, get_request_id
from app.errors import ProblemError
from app.speech.repository import SpeechRepository
from app.speech.router import TranscriptSegmentOut, _to_segment_out, get_speech_repository

conversations_analysis_router = APIRouter(tags=["conversations"])

_DEFAULT_INTENTS: tuple[str, ...] = (
    "general_inquiry",
    "purchase_intent",
    "pricing_inquiry",
    "product_inquiry",
    "warranty_support",
    "complaint_escalation",
)

_OBJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "price_too_high",
        re.compile(r"\b(?:too expensive|costly|overpriced|high price|budget)\b", re.I),
    ),
    ("delivery_delay", re.compile(r"\b(?:delay|waiting|too long|delivery time)\b", re.I)),
    (
        "competitor_comparison",
        re.compile(r"\b(?:competitor|cheaper elsewhere|other brand)\b", re.I),
    ),
    ("warranty_concern", re.compile(r"\b(?:warranty|broken|defect|return policy)\b", re.I)),
)

_REQUIREMENT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:need|want|looking for|require|prefer)\s+([^.!?\n]{3,80})", re.IGNORECASE),
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConversationDetailOut(_StrictModel):
    """Full tenant-scoped conversation projection with transcript segments & analysis."""

    conversation: ConversationOut
    segments: list[TranscriptSegmentOut]
    analysis: ConversationAnalysisV1Out | None


@dataclass(frozen=True, slots=True)
class ConversationAnalysisRecord:
    """Domain projection of a persisted `conversation_analysis` row."""

    id: uuid.UUID
    org_id: uuid.UUID
    conversation_id: uuid.UUID
    schema_version: str
    intent: str
    sentiment_label: str
    sentiment_score: float
    entities: dict[str, Any]
    requirements: list[str]
    objections: list[str]
    summary: str
    analysis_payload: dict[str, Any]
    provenance: dict[str, Any]
    model_name: str
    model_digest: str
    fallback_tier: str
    created_at: datetime
    updated_at: datetime


class ConversationAnalysisRepository(Protocol):
    """Tenant-scoped persistence for v1 conversation analysis records."""

    async def upsert_analysis(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        analysis: ConversationAnalysisV1Out,
        now: datetime,
    ) -> ConversationAnalysisRecord:
        """Insert or update the latest structured v1 analysis for a conversation."""

    async def get_analysis_for_conversation(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> ConversationAnalysisRecord | None:
        """Fetch latest structured analysis for a conversation within `org_id`."""

    async def commit(self) -> None:
        """Commit pending conversation analysis, status, and AI usage writes."""


def _to_analysis_record(row: ConversationAnalysis) -> ConversationAnalysisRecord:
    return ConversationAnalysisRecord(
        id=row.id,
        org_id=row.org_id,
        conversation_id=row.conversation_id,
        schema_version=row.schema_version,
        intent=row.intent,
        sentiment_label=row.sentiment_label,
        sentiment_score=float(row.sentiment_score),
        entities=dict(row.entities_json or {}),
        requirements=list(row.requirements_json or []),
        objections=list(row.objections_json or []),
        summary=row.summary,
        analysis_payload=dict(row.analysis_payload or {}),
        provenance=dict(row.provenance_json or {}),
        model_name=row.model_name,
        model_digest=row.model_digest,
        fallback_tier=row.fallback_tier,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlConversationAnalysisRepository:
    """PostgreSQL RLS-enforced repository for `conversation_analysis`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def upsert_analysis(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
        analysis: ConversationAnalysisV1Out,
        now: datetime,
    ) -> ConversationAnalysisRecord:
        await set_tenant_context(self._session, org_id)
        stmt = select(ConversationAnalysis).where(
            ConversationAnalysis.org_id == org_id,
            ConversationAnalysis.conversation_id == conversation_id,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        payload = analysis.model_dump(mode="json")
        prov = analysis.provenance.model_dump(mode="json")
        score = Decimal(f"{analysis.sentiment.score:.4f}")

        if row is None:
            row = ConversationAnalysis(
                id=uuid.uuid4(),
                org_id=org_id,
                conversation_id=conversation_id,
                schema_version=analysis.schema_version,
                intent=analysis.intent,
                sentiment_label=analysis.sentiment.label,
                sentiment_score=score,
                entities_json=analysis.entities.model_dump(mode="json"),
                requirements_json=list(analysis.requirements),
                objections_json=list(analysis.objections),
                summary=analysis.summary,
                analysis_payload=payload,
                provenance_json=prov,
                model_name=analysis.provenance.model,
                model_digest=analysis.provenance.digest,
                fallback_tier=analysis.provenance.tier,
                created_at=now,
                updated_at=now,
            )
            self._session.add(row)
        else:
            row.schema_version = analysis.schema_version
            row.intent = analysis.intent
            row.sentiment_label = analysis.sentiment.label
            row.sentiment_score = score
            row.entities_json = analysis.entities.model_dump(mode="json")
            row.requirements_json = list(analysis.requirements)
            row.objections_json = list(analysis.objections)
            row.summary = analysis.summary
            row.analysis_payload = payload
            row.provenance_json = prov
            row.model_name = analysis.provenance.model
            row.model_digest = analysis.provenance.digest
            row.fallback_tier = analysis.provenance.tier
            row.updated_at = now

        await self._session.flush()
        return _to_analysis_record(row)

    async def get_analysis_for_conversation(
        self,
        *,
        org_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> ConversationAnalysisRecord | None:
        await set_tenant_context(self._session, org_id)
        stmt = select(ConversationAnalysis).where(
            ConversationAnalysis.org_id == org_id,
            ConversationAnalysis.conversation_id == conversation_id,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_analysis_record(row) if row is not None else None

    async def commit(self) -> None:
        """Commit active transaction for HTTP request durability."""
        await self._session.commit()


def _extract_template_intents(
    effective_template: dict[str, Any] | None,
) -> tuple[list[str], dict[str, str]]:
    """Extract closed intent enum and descriptions from an organization's effective template."""
    if not effective_template:
        return list(_DEFAULT_INTENTS), {}

    raw_intents = effective_template.get("intents")
    if not isinstance(raw_intents, list) or not raw_intents:
        return list(_DEFAULT_INTENTS), {}

    allowed: list[str] = []
    descriptions: dict[str, str] = {}
    for entry in raw_intents:
        if isinstance(entry, str) and entry.strip():
            key = entry.strip()
            if key not in allowed:
                allowed.append(key)
        elif isinstance(entry, dict):
            key = str(
                entry.get("code")
                or entry.get("key")
                or entry.get("name")
                or entry.get("id")
                or ""
            ).strip()
            if key and key not in allowed:
                allowed.append(key)
                desc = str(entry.get("description") or "").strip()
                if desc:
                    descriptions[key] = desc

    return (allowed or list(_DEFAULT_INTENTS)), descriptions


def _extract_requirements_and_objections(text: str) -> tuple[list[str], list[str]]:
    requirements: list[str] = []
    for pattern in _REQUIREMENT_PATTERNS:
        for match in pattern.findall(text):
            cleaned = " ".join(str(match).split()).strip(" ,;:")
            if cleaned and cleaned not in requirements:
                requirements.append(cleaned[:160])
                if len(requirements) >= 6:
                    break

    objections: list[str] = []
    for label, pattern in _OBJECTION_PATTERNS:
        if pattern.search(text) and label not in objections:
            objections.append(label)

    return requirements, objections


def _mask_and_sanitize(text: str) -> str:
    masked, _ = mask_sensitive_text(text)
    return sanitize_model_output_text(masked)


def _deterministic_analysis_fallback(
    *,
    transcript: str,
    allowed_intents: list[str],
    intent_descriptions: dict[str, str],
) -> dict[str, Any]:
    """Deterministic schema-valid v1 conversation analysis when LLM tiers are unavailable."""
    sentiment = classify_sentiment_rules(transcript)
    intent_res = classify_intent_rules(
        transcript,
        allowed_intents=allowed_intents,
        intent_descriptions=intent_descriptions,
    )
    entities = extract_entities_regex(transcript)
    requirements, objections = _extract_requirements_and_objections(transcript)
    summary_text = extractive_summary_fallback(
        transcript,
        intent=str(intent_res["label"]),
        sentiment_label=str(sentiment["label"]),
    )

    ai_reply = (
        "Thank you for sharing your requirements. Let me confirm the exact options, "
        "pricing, and policies from our verified catalogue and knowledge base."
    )
    objection_handling = (
        "Acknowledge the customer's concern and reference verified pricing, warranty, "
        "or delivery policy documentation."
        if objections
        else ""
    )
    next_questions = [
        "What is your target budget range and preferred timeline?",
        "Which specific features or specifications matter most to you?",
    ]
    if objections:
        next_questions.append("Would you like a side-by-side comparison of matching options?")

    analysis = ConversationAnalysisV1Out(
        schema_version="1",
        sentiment=SentimentOut(
            label=sentiment["label"],
            score=float(sentiment["score"]),
        ),
        intent=str(intent_res["label"]),
        entities=EntitiesOut(
            product=list(entities.get("product", [])),
            price=list(entities.get("price", [])),
            feature=list(entities.get("feature", [])),
            budget=entities.get("budget"),
            dates=list(entities.get("dates", [])),
        ),
        requirements=requirements,
        objections=objections,
        summary=_mask_and_sanitize(summary_text),
        ai_reply=ai_reply,
        next_questions=next_questions[:3],
        objection_handling=objection_handling,
        product_recommendation=[],
        provenance=ProvenanceOut(
            model="deterministic_rules",
            digest="",
            tier="fallback",
            latency_ms=0,
        ),
    )
    return analysis.model_dump(mode="json")


def _analysis_llm_schema() -> dict[str, Any]:
    """Return a compact LLM-facing schema omitting server-owned provenance and unused catalogue."""
    schema = ConversationAnalysisV1Out.model_json_schema()
    props = dict(schema.get("properties") or {})
    for server_only in ("schema_version", "provenance", "product_recommendation"):
        props.pop(server_only, None)
    schema["properties"] = props
    req = [r for r in (schema.get("required") or []) if r in props]
    schema["required"] = req
    defs = dict(schema.get("$defs") or {})
    for unused_def in ("ProvenanceOut", "ProductRecommendationOut"):
        defs.pop(unused_def, None)
    if defs:
        schema["$defs"] = defs
    else:
        schema.pop("$defs", None)
    return schema


class ConversationAnalysisService:
    """Orchestrates template-driven, PII-masked, provenance-tracked conversation analysis."""

    def __init__(self, *, model_router: ModelRouter) -> None:
        self._model_router = model_router

    async def analyze_conversation(
        self,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        request_id: str,
        consent_repo: ConsentRepository,
        speech_repo: SpeechRepository,
        template_repo: TemplateRepository,
        analysis_repo: ConversationAnalysisRepository,
    ) -> ConversationAnalysisV1Out:
        """Analyze a conversation's transcript segments and persist v1 structured analysis."""
        conv = await consent_repo.get_conversation(org_id=org_id, conversation_id=conversation_id)
        if conv is None:
            raise ProblemError(
                status=404,
                title="Conversation not found",
                detail="Conversation does not exist in the active organization.",
                problem_type="conversations/not-found",
            )

        segments = await speech_repo.list_segments(org_id=org_id, conversation_id=conversation_id)
        if not segments:
            raise ProblemError(
                status=422,
                title="Transcript required",
                detail="Conversation has no transcript segments available to analyze.",
                problem_type="conversations/transcript-missing",
            )

        raw_transcript = "\n".join(f"[{seg.speaker_label}] {seg.text}" for seg in segments)
        masked_transcript, _ = mask_sensitive_text(raw_transcript, mask_email=False)

        org_settings = await template_repo.get_org_settings(org_id)
        effective_template: dict[str, Any] | None = None
        if org_settings is not None:
            effective_template, _ = resolve_effective_snapshot(
                org_settings.template_snapshot, org_settings.custom_overrides
            )
        allowed_intents, intent_descriptions = _extract_template_intents(effective_template)
        allowed_intent_set = frozenset(allowed_intents)

        prompt = build_analysis_prompt(
            transcript_text=masked_transcript,
            allowed_intents=allowed_intents,
            template_snapshot=effective_template,
        )

        def _validate_model_result(res: LLMGenerateResult) -> dict[str, Any]:
            raw = res.parsed_json
            if raw is None:
                try:
                    raw = json.loads(res.text)
                except json.JSONDecodeError as exc:
                    raise LLMStructuredOutputError("Model response is not valid JSON.") from exc
            if not isinstance(raw, dict):
                raise LLMStructuredOutputError("Model response must be a JSON object.")

            candidate = dict(raw)
            # Server always owns schema_version and provenance; never let LLM output fail validation
            candidate["schema_version"] = "1"
            candidate["provenance"] = {
                "model": res.model,
                "digest": res.digest,
                "tier": "primary",
                "latency_ms": res.latency_ms,
            }
            try:
                parsed = ConversationAnalysisV1Out.model_validate(candidate)
            except ValidationError as exc:
                raise LLMStructuredOutputError(str(exc)) from exc

            if parsed.intent not in allowed_intent_set:
                raise LLMStructuredOutputError(
                    f"Intent '{parsed.intent}' is outside the organization's closed taxonomy."
                )

            # Sanitize & mask PII in all free-text and entity fields before persistence
            cleaned_entities = EntitiesOut(
                product=[_mask_and_sanitize(p) for p in parsed.entities.product],
                price=[_mask_and_sanitize(p) for p in parsed.entities.price],
                feature=[_mask_and_sanitize(f) for f in parsed.entities.feature],
                budget=(
                    _mask_and_sanitize(parsed.entities.budget)
                    if parsed.entities.budget is not None
                    else None
                ),
                dates=[_mask_and_sanitize(d) for d in parsed.entities.dates],
            )
            cleaned = parsed.model_copy(
                update={
                    "entities": cleaned_entities,
                    "summary": _mask_and_sanitize(parsed.summary),
                    "ai_reply": _mask_and_sanitize(parsed.ai_reply),
                    "objection_handling": _mask_and_sanitize(parsed.objection_handling),
                    "requirements": [_mask_and_sanitize(r) for r in parsed.requirements],
                    "objections": [_mask_and_sanitize(o) for o in parsed.objections],
                    "next_questions": [_mask_and_sanitize(q) for q in parsed.next_questions],
                }
            )
            return cleaned.model_dump(mode="json")

        routed = await self._model_router.execute(
            org_id=org_id,
            actor_user_id=actor_user_id,
            task_type="conversation_analysis",
            system_prompt=prompt.system_prompt,
            user_prompt=prompt.user_prompt,
            request_id=request_id,
            response_schema=_analysis_llm_schema(),
            validator=_validate_model_result,
            fallback_fn=lambda: _deterministic_analysis_fallback(
                transcript=masked_transcript,
                allowed_intents=allowed_intents,
                intent_descriptions=intent_descriptions,
            ),
        )

        payload_dict = dict(routed.payload) if isinstance(routed.payload, dict) else (
            _deterministic_analysis_fallback(
                transcript=masked_transcript,
                allowed_intents=allowed_intents,
                intent_descriptions=intent_descriptions,
            )
        )
        payload_dict["provenance"] = {
            "model": routed.model_name,
            "digest": routed.model_digest,
            "tier": routed.tier,
            "latency_ms": routed.latency_ms,
        }
        final_analysis = ConversationAnalysisV1Out.model_validate(payload_dict)

        now = datetime.now(UTC)
        await analysis_repo.upsert_analysis(
            org_id=org_id,
            conversation_id=conversation_id,
            analysis=final_analysis,
            now=now,
        )
        await consent_repo.update_conversation_audio(
            org_id=org_id,
            conversation_id=conversation_id,
            audio_file_object_id=conv.audio_file_object_id,
            duration_seconds=conv.duration_seconds,
            status="analyzed",
            now=now,
        )
        await analysis_repo.commit()
        return final_analysis


def get_conversation_analysis_repository(
    session: AsyncSession = Depends(get_db_session),
) -> ConversationAnalysisRepository:
    """Provide SQL-backed ConversationAnalysisRepository scoped to active DB session."""
    return SqlConversationAnalysisRepository(session)


def get_model_router(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> ModelRouter:
    """Resolve ModelRouter from app state override or build with app-scoped breaker/scheduler."""
    cached = getattr(request.app.state, "model_router", None)
    if cached is not None:
        return cached  # type: ignore[no-any-return]
    breaker = getattr(request.app.state, "ai_circuit_breaker", None)
    if breaker is None:
        breaker = CircuitBreaker(
            failure_threshold=settings.ai_circuit_failure_threshold,
            open_seconds=settings.ai_circuit_open_seconds,
        )
        request.app.state.ai_circuit_breaker = breaker
    scheduler = getattr(request.app.state, "ai_fair_scheduler", None)
    if scheduler is None:
        scheduler = PerOrgFairScheduler(
            max_per_model=settings.ai_max_concurrent_per_model,
            max_per_org=settings.ai_max_concurrent_per_org,
        )
        request.app.state.ai_fair_scheduler = scheduler
    adapter: LLMAdapter
    try:
        adapter = get_llm_adapter(request, settings)
    except (LLMConfigurationError, LLMUnsafeUrlError) as exc:
        adapter = MisconfiguredLLMAdapter(
            provider_name=settings.llm_provider.strip().lower() or "ollama",
            detail=str(exc),
        )
    return ModelRouter(
        settings=settings,
        primary_adapter=adapter,
        secondary_adapter=adapter,
        config_repo=SqlModelConfigRepository(session),
        usage_repo=SqlAiUsageRepository(
            session,
            session_factory=getattr(request.app.state, "db_session_factory", None),
        ),
        circuit_breaker=breaker,
        scheduler=scheduler,
    )


def _require_active_org_id(auth: AuthenticatedSession) -> uuid.UUID:
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="Select an active organization before accessing conversations.",
            problem_type="tenancy/active-org-required",
        )
    return auth.active_org_id


def _assert_conversation_access(
    auth: AuthenticatedSession, conv: Any, required_permission: str
) -> None:
    """Enforce resource-level ownership unless caller holds org-wide `conv:read_all`."""
    if not can(auth, "conv:read_all") and not can(auth, required_permission, conv):
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail=f"Missing resource permission: {required_permission}.",
            problem_type="auth/forbidden",
        )


@conversations_analysis_router.post(
    "/conversations/{conversation_id}/analyze",
    response_model=ConversationAnalysisV1Out,
)
async def analyze_conversation_route(
    conversation_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("conv:write")),
    _rate: RateLimitDecision = Depends(rate_limit_dependency("ai", scope="org_or_ip")),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
    speech_repo: SpeechRepository = Depends(get_speech_repository),
    template_repo: TemplateRepository = Depends(get_template_repository),
    analysis_repo: ConversationAnalysisRepository = Depends(get_conversation_analysis_repository),
    model_router: ModelRouter = Depends(get_model_router),
    settings: Settings = Depends(get_app_settings),
    request_id: str = Depends(get_request_id),
) -> ConversationAnalysisV1Out:
    """Trigger structured v1 conversation analysis using active org's industry template."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    org_id = _require_active_org_id(auth)
    conv = await consent_repo.get_conversation(org_id=org_id, conversation_id=conversation_id)
    if conv is None:
        raise ProblemError(
            status=404,
            title="Conversation not found",
            detail="Conversation does not exist in the active organization.",
            problem_type="conversations/not-found",
        )
    _assert_conversation_access(auth, conv, "conv:write")
    service = ConversationAnalysisService(model_router=model_router)
    return await service.analyze_conversation(
        org_id=org_id,
        actor_user_id=auth.user.id,
        conversation_id=conversation_id,
        request_id=request_id,
        consent_repo=consent_repo,
        speech_repo=speech_repo,
        template_repo=template_repo,
        analysis_repo=analysis_repo,
    )


@conversations_analysis_router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailOut,
)
async def get_conversation_detail(
    conversation_id: uuid.UUID,
    auth: AuthenticatedSession = Depends(require_permission("conv:read")),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
    speech_repo: SpeechRepository = Depends(get_speech_repository),
    analysis_repo: ConversationAnalysisRepository = Depends(get_conversation_analysis_repository),
) -> ConversationDetailOut:
    """Return tenant-scoped conversation metadata, transcript segments, and latest analysis."""
    org_id = _require_active_org_id(auth)
    conv = await consent_repo.get_conversation(
        org_id=org_id,
        conversation_id=conversation_id,
    )
    if conv is None:
        raise ProblemError(
            status=404,
            title="Conversation not found",
            detail="Conversation does not exist in the active organization.",
            problem_type="conversations/not-found",
        )
    _assert_conversation_access(auth, conv, "conv:read")
    segments = await speech_repo.list_segments(
        org_id=org_id,
        conversation_id=conversation_id,
    )
    analysis_rec = await analysis_repo.get_analysis_for_conversation(
        org_id=org_id,
        conversation_id=conversation_id,
    )
    analysis_out = (
        ConversationAnalysisV1Out.model_validate(analysis_rec.analysis_payload)
        if analysis_rec is not None
        else None
    )
    return ConversationDetailOut(
        conversation=_to_conv_out(conv),
        segments=[_to_segment_out(seg) for seg in segments],
        analysis=analysis_out,
    )
