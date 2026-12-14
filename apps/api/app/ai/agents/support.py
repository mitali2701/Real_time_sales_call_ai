"""Customer Support AI Assistant service & /assistant/ask endpoint (CNV-037, Section 13.3)."""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai.adapters.base import LLMGenerateResult, LLMStructuredOutputError
from app.ai.guards.security import (
    detect_prompt_injection,
    mask_sensitive_text,
    sanitize_model_output_text,
    validate_allowed_tool_call,
    verify_grounded_answer,
)
from app.ai.prompts.templates import build_rag_answer_prompt
from app.ai.router import ModelRouter
from app.ai.schemas.tasks import AnswerOut, ProvenanceOut
from app.auth.csrf import verify_csrf_and_origin
from app.auth.router import _resolved_ip
from app.auth.service import AuthenticatedSession
from app.business.products import CatalogRepository, ProductRecord, get_catalog_repository
from app.business.templates.repository import TemplateRepository
from app.business.templates.router import get_template_repository
from app.business.templates.service import resolve_effective_snapshot
from app.config import Settings
from app.consent.repository import ConsentRepository
from app.consent.router import get_consent_repository
from app.conversations.analysis import get_model_router
from app.core.audit import AuditRepository, AuditService, get_audit_repository
from app.core.permissions import can, require_permission
from app.core.rate_limit import RateLimitDecision, rate_limit_dependency
from app.deps import get_app_settings, get_request_id
from app.errors import ProblemError
from app.knowledge.retrieval import (
    EmbeddingError,
    HybridRetrievalService,
    RetrievalHit,
    RetrievalRepository,
    RetrievalResult,
    build_embedding_adapter,
    get_retrieval_repository,
)
from app.support.schemas import EscalationReason, TicketPriority

assistant_router = APIRouter(tags=["assistant"])

REFUSAL_MESSAGE = "I could not find this in your knowledge base."
_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "what",
        "does",
        "how",
        "much",
        "cost",
        "price",
        "your",
        "have",
        "about",
        "this",
        "that",
        "from",
        "are",
        "you",
        "our",
        "please",
        "can",
        "tell",
    }
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AskIn(_StrictModel):
    """Customer Assistant grounded Q&A request."""

    question: str = Field(..., min_length=2, max_length=1500)
    conversation_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    kind: Literal["faq", "policy", "catalog", "manual"] | None = None


class AssistantSourceOut(_StrictModel):
    """Source chip metadata shown in the assistant console (untrusted text)."""

    id: str
    source_type: Literal["knowledge", "product"]
    title: str
    section: str | None = None
    snippet: str
    signal_score: float = Field(ge=0.0, le=1.0)


class EscalationTicketDraftOut(_StrictModel):
    """Draft support ticket ready for explicit human confirmation via POST /tickets."""

    subject: str
    description: str
    priority: TicketPriority = "normal"
    escalation_reason: EscalationReason = "low_confidence"
    source: Literal["assistant"] = "assistant"
    conversation_id: uuid.UUID | None = None


class AssistantAskOut(_StrictModel):
    """Grounded Q&A answer with verified sources, refusal flag, and optional escalation draft."""

    text: str
    citations: list[str]
    sources: list[AssistantSourceOut]
    confidence: float = Field(ge=0.0, le=1.0)
    refused: bool
    escalation_recommended: bool
    escalation_draft: EscalationTicketDraftOut
    provenance: ProvenanceOut
    injection_flagged: bool = False


def _match_catalogue_products(
    question: str, products: list[ProductRecord]
) -> list[ProductRecord]:
    """Deterministically match active catalogue records mentioned in the question."""
    q_tokens = {w for w in _WORD_RE.findall(question.lower()) if w not in _STOPWORDS}
    if not q_tokens:
        return []
    matches: list[tuple[int, ProductRecord]] = []
    for prod in products:
        if prod.status != "active":
            continue
        blob = f"{prod.name} {prod.sku} {prod.description}".lower()
        p_tokens = {w for w in _WORD_RE.findall(blob) if w not in _STOPWORDS}
        overlap = len(q_tokens & p_tokens)
        if overlap >= 1:
            matches.append((overlap, prod))
    matches.sort(key=lambda item: (-item[0], item[1].price))
    return [prod for _, prod in matches[:5]]


def _guess_escalation_reason(question: str, *, low_confidence: bool) -> EscalationReason:
    lowered = question.lower()
    if any(k in lowered for k in ("price", "cost", "discount", "quote", "fee")):
        return "pricing_question"
    if any(k in lowered for k in ("policy", "refund", "warranty", "return", "terms")):
        return "policy_question"
    return "low_confidence" if low_confidence else "customer_request"


def _build_escalation_draft(
    *,
    question: str,
    conversation_id: uuid.UUID | None,
    low_confidence: bool,
) -> EscalationTicketDraftOut:
    safe_q = sanitize_model_output_text(mask_sensitive_text(question)[0])[:150]
    reason = _guess_escalation_reason(safe_q, low_confidence=low_confidence)
    return EscalationTicketDraftOut(
        subject=f"Assistant escalation: {safe_q}"[:190],
        description=(
            f"Customer question requiring human verification:\n{safe_q}\n\n"
            f"Reason: {reason}"
        ),
        priority="high" if reason in {"policy_question", "pricing_question"} else "normal",
        escalation_reason=reason,
        source="assistant",
        conversation_id=conversation_id,
    )


class SupportAssistantService:
    """Grounded Customer Support Q&A pipeline (Section 9.6 & 13.3)."""

    def __init__(self, *, model_router: ModelRouter, settings: Settings) -> None:
        self._model_router = model_router
        self._settings = settings

    async def ask(
        self,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        question: str,
        conversation_id: uuid.UUID | None,
        branch_id: uuid.UUID | None,
        kind: str | None,
        request_id: str,
        retrieval_repo: RetrievalRepository,
        catalog_repo: CatalogRepository,
        template_repo: TemplateRepository,
    ) -> AssistantAskOut:
        """Answer a question strictly from tenant KB & catalogue or refuse/escalate."""
        validate_allowed_tool_call("search_knowledge")
        validate_allowed_tool_call("list_products")
        validate_allowed_tool_call("get_offers")
        validate_allowed_tool_call("draft_ticket")

        masked_question, _ = mask_sensitive_text(question, mask_email=False)
        clean_question = sanitize_model_output_text(masked_question) or masked_question.strip()
        q_injection_flags = detect_prompt_injection(masked_question)

        # Retrieve hybrid KB hits under caller's active org_id (degrade cleanly if embeddings down)
        ret: RetrievalResult
        try:
            retrieval_service = HybridRetrievalService(
                settings=self._settings,
                adapter=build_embedding_adapter(self._settings),
            )
            ret = await retrieval_service.search(
                repo=retrieval_repo,
                auth=None,
                org_id_override=org_id,
                query=clean_question,
                kind=kind,
                branch_id=branch_id,
                top_k=5,
                request_id=request_id,
            )
        except EmbeddingError:
            ret = RetrievalResult(
                query=clean_question,
                abstained=True,
                message="Knowledge retrieval temporarily unavailable.",
                hits=[],
                vector_candidates=0,
                keyword_candidates=0,
                threshold_applied=0.0,
            )

        # Also query SQL product catalogue & offers for verified prices (A-05)
        now = datetime.now(UTC)
        products, _ = await catalog_repo.list_products(
            org_id=org_id,
            q=None,
            kind=None,
            status_filter="active",
            sort="price_asc",
            limit=50,
            offset=0,
        )
        offers = await catalog_repo.list_offers(
            org_id=org_id,
            product_id=None,
            active_only=True,
            now=now,
        )
        matched_products = _match_catalogue_products(clean_question, products)

        # Build verified context map: chunk ID -> safe text, plus source chips
        context_pairs: list[tuple[str, str]] = []
        context_chunks: dict[str, str] = {}
        source_chips: list[AssistantSourceOut] = []
        chunk_injection_found = False

        hit: RetrievalHit
        for hit in ret.hits:
            if detect_prompt_injection(hit.content):
                chunk_injection_found = True
            cid = str(hit.chunk_id)
            safe_chunk_text = sanitize_model_output_text(mask_sensitive_text(hit.content)[0])
            context_pairs.append((cid, safe_chunk_text))
            context_chunks[cid] = safe_chunk_text
            source_chips.append(
                AssistantSourceOut(
                    id=cid,
                    source_type="knowledge",
                    title=hit.document_title,
                    section=hit.section,
                    snippet=safe_chunk_text[:280],
                    signal_score=min(1.0, max(0.0, float(hit.signal_score))),
                )
            )

        verified_prices: list[str] = []
        active_offers_by_prod: dict[uuid.UUID, list[str]] = {}
        for off in offers:
            if off.product_id is not None and off.is_active:
                active_offers_by_prod.setdefault(off.product_id, []).append(off.title)

        for prod in matched_products:
            pid = f"product:{prod.id}"
            price_str = f"{prod.currency} {prod.price:.2f}"
            verified_prices.append(f"{prod.price:.2f}")
            offer_titles = active_offers_by_prod.get(prod.id, [])
            offer_suffix = f" Active offers: {', '.join(offer_titles)}." if offer_titles else ""
            summary_text = (
                f"Product {prod.name} (SKU {prod.sku}) listed price is {price_str}."
                f"{offer_suffix}"
            )
            context_pairs.append((pid, summary_text))
            context_chunks[pid] = summary_text
            source_chips.append(
                AssistantSourceOut(
                    id=pid,
                    source_type="product",
                    title=prod.name,
                    section=prod.sku,
                    snippet=summary_text,
                    signal_score=0.95,
                )
            )

        injection_flagged = bool(q_injection_flags or chunk_injection_found)
        draft = _build_escalation_draft(
            question=clean_question,
            conversation_id=conversation_id,
            low_confidence=(ret.abstained and not matched_products),
        )

        # Relevance gate (A-04): abstain without calling LLM if nothing cleared the threshold
        if not context_pairs:
            return AssistantAskOut(
                text=REFUSAL_MESSAGE,
                citations=[],
                sources=[],
                confidence=0.0,
                refused=True,
                escalation_recommended=True,
                escalation_draft=draft,
                provenance=ProvenanceOut(
                    model="relevance-gate",
                    digest="",
                    tier="fallback",
                    latency_ms=0,
                ),
                injection_flagged=injection_flagged,
            )

        org_settings = await template_repo.get_org_settings(org_id)
        effective_template: dict[str, Any] | None = None
        response_language = "en"
        tone_override: str | None = None
        if org_settings is not None:
            effective_template, _ = resolve_effective_snapshot(
                org_settings.template_snapshot, org_settings.custom_overrides
            )
            ai_cfg = org_settings.ai_settings or {}
            if isinstance(ai_cfg.get("response_language"), str):
                response_language = ai_cfg["response_language"]
            if isinstance(ai_cfg.get("tone"), str):
                tone_override = ai_cfg["tone"]

        prompt = build_rag_answer_prompt(
            question=clean_question,
            retrieved_chunks=context_pairs,
            template_snapshot=effective_template,
            tone_override=tone_override,
            response_language=response_language,
        )

        def _validate_answer(res: LLMGenerateResult) -> dict[str, Any]:
            raw = res.parsed_json
            if raw is None:
                try:
                    raw = json.loads(res.text)
                except json.JSONDecodeError as exc:
                    raise LLMStructuredOutputError("Assistant output is not valid JSON.") from exc
            if not isinstance(raw, dict):
                raise LLMStructuredOutputError("Assistant output must be a JSON object.")
            try:
                parsed = AnswerOut.model_validate(raw)
            except ValidationError as exc:
                raise LLMStructuredOutputError(str(exc)) from exc

            safe_text = sanitize_model_output_text(mask_sensitive_text(parsed.text)[0])
            valid_citations: list[str] = []
            invalid_citations: list[str] = []
            for raw_cit in parsed.citations:
                cleaned_cit = raw_cit.strip()
                resolved_cit: str | None = None
                if cleaned_cit in context_chunks:
                    resolved_cit = cleaned_cit
                elif cleaned_cit.startswith("chunk:"):
                    stripped_cit = cleaned_cit[6:]
                    if stripped_cit in context_chunks:
                        resolved_cit = stripped_cit
                    elif f"product:{stripped_cit}" in context_chunks:
                        resolved_cit = f"product:{stripped_cit}"
                elif f"product:{cleaned_cit}" in context_chunks:
                    resolved_cit = f"product:{cleaned_cit}"
                if resolved_cit is not None:
                    if resolved_cit not in valid_citations:
                        valid_citations.append(resolved_cit)
                else:
                    invalid_citations.append(raw_cit)
            if invalid_citations:
                raise LLMStructuredOutputError(
                    f"Ungrounded citation ID(s): {', '.join(invalid_citations)}"
                )
            if not parsed.refused and not valid_citations:
                raise LLMStructuredOutputError(
                    "Non-refusal assistant answer must cite at least one retrieved source."
                )

            violations = verify_grounded_answer(
                answer_text=safe_text,
                cited_ids=valid_citations,
                retrieved_chunks=context_chunks,
                verified_prices=verified_prices,
            )
            if violations:
                raise LLMStructuredOutputError(
                    f"Grounding guard rejected assistant output: {violations[0].detail}"
                )

            cleaned = AnswerOut(
                text=safe_text or REFUSAL_MESSAGE,
                citations=valid_citations,
                confidence=parsed.confidence if not parsed.refused else 0.0,
                refused=parsed.refused or not bool(safe_text),
                escalation_recommended=parsed.escalation_recommended or parsed.refused,
            )
            return cleaned.model_dump(mode="json")

        def _fallback_answer() -> dict[str, Any]:
            if ret.abstained and not matched_products:
                return AnswerOut(
                    text=REFUSAL_MESSAGE,
                    citations=[],
                    confidence=0.0,
                    refused=True,
                    escalation_recommended=True,
                ).model_dump(mode="json")

            snippets: list[str] = []
            cited: list[str] = []
            for cid, text_body in context_pairs[:2]:
                cited.append(cid)
                snippets.append(f"[{cid}] {text_body[:260]}")
            best_score = max((chip.signal_score for chip in source_chips), default=0.5)
            return AnswerOut(
                text="Based on verified organization sources: " + " | ".join(snippets),
                citations=cited,
                confidence=round(min(0.95, max(0.3, best_score)), 2),
                refused=False,
                escalation_recommended=False,
            ).model_dump(mode="json")

        routed = await self._model_router.execute(
            org_id=org_id,
            actor_user_id=actor_user_id,
            task_type="rag_answer",
            system_prompt=prompt.system_prompt,
            user_prompt=prompt.user_prompt,
            request_id=request_id,
            response_schema=AnswerOut.model_json_schema(),
            validator=_validate_answer,
            fallback_fn=_fallback_answer,
        )
        await self._model_router.commit_usage()

        ans_payload = (
            dict(routed.payload) if isinstance(routed.payload, dict) else _fallback_answer()
        )
        ans = AnswerOut.model_validate(ans_payload)

        cited_set = set(ans.citations)
        filtered_sources = (
            [s for s in source_chips if s.id in cited_set] if cited_set else source_chips[:3]
        )
        return AssistantAskOut(
            text=ans.text,
            citations=list(ans.citations),
            sources=filtered_sources,
            confidence=ans.confidence,
            refused=ans.refused,
            escalation_recommended=ans.escalation_recommended,
            escalation_draft=draft,
            provenance=ProvenanceOut(
                model=routed.model_name,
                digest=routed.model_digest,
                tier=routed.tier,
                latency_ms=routed.latency_ms,
            ),
            injection_flagged=injection_flagged,
        )


@assistant_router.post("/assistant/ask", response_model=AssistantAskOut)
async def ask_customer_assistant(
    payload: AskIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("assistant:use")),
    _rate: RateLimitDecision = Depends(rate_limit_dependency("ai", scope="org_or_ip")),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
    retrieval_repo: RetrievalRepository = Depends(get_retrieval_repository),
    catalog_repo: CatalogRepository = Depends(get_catalog_repository),
    template_repo: TemplateRepository = Depends(get_template_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
    model_router: ModelRouter = Depends(get_model_router),
    settings: Settings = Depends(get_app_settings),
    request_id: str = Depends(get_request_id),
) -> AssistantAskOut:
    """Answer a customer support question strictly from verified org KB/catalogue or escalate."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Active organization context is required.",
            problem_type="tenant-required",
        )
    org_id = auth.active_org_id

    if payload.conversation_id is not None:
        conv = await consent_repo.get_conversation(
            org_id=org_id, conversation_id=payload.conversation_id
        )
        if conv is None:
            raise ProblemError(
                status=404,
                title="Conversation not found",
                detail="Referenced conversation does not exist in this organization.",
                problem_type="not-found",
            )
        if not can(auth, "conv:read_all") and not can(auth, "conv:read", conv):
            raise ProblemError(
                status=403,
                title="Forbidden",
                detail="You do not have access to reference this conversation.",
                problem_type="forbidden",
            )

    svc = SupportAssistantService(model_router=model_router, settings=settings)
    result = await svc.ask(
        org_id=org_id,
        actor_user_id=auth.user.id,
        question=payload.question,
        conversation_id=payload.conversation_id,
        branch_id=payload.branch_id,
        kind=payload.kind,
        request_id=request_id,
        retrieval_repo=retrieval_repo,
        catalog_repo=catalog_repo,
        template_repo=template_repo,
    )

    audit_svc = AuditService(settings=settings)
    await audit_svc.record_security_event(
        audit_repo,
        org_id=org_id,
        actor_user_id=auth.user.id,
        action="assistant.ask",
        target_type="assistant",
        target_id=str(payload.conversation_id or org_id),
        result="success",
        request_id=request_id,
        client_ip=_resolved_ip(request, settings),
        diff_summary={
            "refused": result.refused,
            "escalation_recommended": result.escalation_recommended,
            "citation_count": len(result.citations),
            "injection_flagged": result.injection_flagged,
            "tier": result.provenance.tier,
        },
    )
    await audit_repo.commit()
    return result
