"""Sales Copilot service and HTTP endpoint grounded in SQL catalogue & hybrid RAG (CNV-029)."""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai.adapters.base import LLMGenerateResult, LLMStructuredOutputError
from app.ai.guards.security import (
    mask_sensitive_text,
    sanitize_model_output_text,
    validate_allowed_tool_call,
    verify_grounded_answer,
)
from app.ai.prompts.templates import build_sales_copilot_prompt
from app.ai.router import ModelRouter
from app.ai.schemas.tasks import (
    ProductRecommendationOut,
    ProvenanceOut,
    SuggestionsOut,
)
from app.auth.service import AuthenticatedSession
from app.business.products import (
    CatalogRepository,
    OfferRecord,
    ProductRecord,
    get_catalog_repository,
)
from app.business.templates.repository import TemplateRepository
from app.business.templates.router import get_template_repository
from app.business.templates.service import resolve_effective_snapshot
from app.config import Settings
from app.consent.repository import ConsentRepository
from app.consent.router import get_consent_repository
from app.conversations.analysis import (
    ConversationAnalysisRepository,
    get_conversation_analysis_repository,
    get_model_router,
)
from app.core.permissions import ROLE_PERMISSIONS, can, require_permission
from app.core.rate_limit import RateLimitDecision, rate_limit_dependency
from app.deps import get_app_settings, get_request_id
from app.errors import ProblemError
from app.knowledge.retrieval import (
    EmbeddingError,
    HybridRetrievalService,
    RetrievalRepository,
    build_embedding_adapter,
    get_retrieval_repository,
)
from app.speech.repository import SpeechRepository
from app.speech.router import get_speech_repository

sales_copilot_router = APIRouter(tags=["ai"])

_BUDGET_NUM_RE = re.compile(
    r"(?:USD|\$|INR|Rs\.?|EUR|€)\s*(\d[\d,]*(?:\.\d{1,2})?)"
    r"|\bbudget(?:\s+(?:is|of|around|under|below|up\s+to))?\s*[:=]?\s*"
    r"(?:USD|\$|INR|Rs\.?|EUR|€)?\s*(\d[\d,]*(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[a-z0-9]+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.?!])\s+|\n+")

_FALLBACK_QUESTION_POOL: tuple[str, ...] = (
    "What is your target budget range for this purchase?",
    "When are you planning to finalize your decision or delivery timeline?",
    "Which specific features or specifications are most important to you?",
    "Would you like a side-by-side comparison of our matching options?",
    "Are there any warranty, financing, or service requirements we should confirm?",
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LeadDraftOut(_StrictModel):
    """Draft-only CRM lead proposal (never auto-persisted without human confirmation)."""

    draft_only: Literal[True] = True
    conversation_id: uuid.UUID
    intent: str
    budget_detected: str | None = None
    recommended_product_ids: list[uuid.UUID] = Field(default_factory=list)
    notes: str = ""


class SalesCopilotOut(_StrictModel):
    """Grounded Sales Copilot suggestions with provenance, verified sources, and draft lead."""

    conversation_id: uuid.UUID
    suggestions: SuggestionsOut
    provenance: ProvenanceOut
    sources: list[str] = Field(default_factory=list)
    lead_draft: LeadDraftOut


def _parse_budget_ceiling(text: str) -> Decimal | None:
    """Extract the highest explicit numeric budget ceiling from transcript/entities."""
    found: list[Decimal] = []
    for match in _BUDGET_NUM_RE.finditer(text):
        raw = (match.group(1) or match.group(2) or "").replace(",", "").strip()
        if not raw:
            continue
        try:
            val = Decimal(raw)
            if val > 0:
                found.append(val)
        except InvalidOperation:
            continue
    return max(found) if found else None


def _extract_prior_questions(texts: list[str]) -> list[str]:
    """Collect questions already asked in the conversation so copilot never repeats them (R-15)."""
    questions: list[str] = []
    for block in texts:
        for sentence in _SENTENCE_SPLIT_RE.split(block):
            s = sentence.strip()
            if s.endswith("?") and len(s) >= 8:
                questions.append(s)
    return questions


def _token_set(text: str) -> set[str]:
    stop = {"the", "a", "an", "is", "are", "to", "for", "of", "in", "on", "your", "you", "we", "do"}
    return {w for w in _WORD_RE.findall(text.lower()) if len(w) > 2 and w not in stop}


def _is_duplicate_question(candidate: str, prior_questions: list[str]) -> bool:
    cand_tokens = _token_set(candidate)
    if not cand_tokens:
        return True
    for prior in prior_questions:
        prior_tokens = _token_set(prior)
        if not prior_tokens:
            continue
        overlap = len(cand_tokens & prior_tokens)
        union = len(cand_tokens | prior_tokens)
        jaccard = overlap / union if union else 0.0
        containment = overlap / min(len(cand_tokens), len(prior_tokens))
        if jaccard >= 0.55 or containment >= 0.75:
            return True
    return False


def _deduplicate_questions(
    candidates: list[str],
    prior_questions: list[str],
    *,
    limit: int = 3,
) -> list[str]:
    accepted: list[str] = []
    seen_history = list(prior_questions)
    for q in candidates:
        cleaned = sanitize_model_output_text(mask_sensitive_text(q)[0])
        if not cleaned:
            continue
        if _is_duplicate_question(cleaned, seen_history):
            continue
        accepted.append(cleaned)
        seen_history.append(cleaned)
        if len(accepted) >= limit:
            break
    return accepted


def _format_db_price(product: ProductRecord) -> str:
    return f"{product.currency} {product.price:.2f}"


def _price_matches_db(candidate_price: str, product: ProductRecord) -> bool:
    """Verify candidate price string matches the exact DB Product.price (A-05, A-10)."""
    nums = re.findall(r"\d[\d,]*(?:\.\d{1,2})?", candidate_price)
    if not nums:
        return False
    try:
        parsed = Decimal(nums[0].replace(",", ""))
    except InvalidOperation:
        return False
    return parsed == product.price


def _filter_and_rank_catalogue(
    *,
    products: list[ProductRecord],
    offers: list[OfferRecord],
    transcript: str,
    budget_cap: Decimal | None,
) -> list[tuple[ProductRecord, list[OfferRecord]]]:
    """SQL-first deterministic filter: active products within budget ranked by keyword overlap."""
    offers_by_prod: dict[uuid.UUID, list[OfferRecord]] = {}
    for offer in offers:
        if offer.product_id is not None and offer.is_active:
            offers_by_prod.setdefault(offer.product_id, []).append(offer)

    query_tokens = _token_set(transcript)
    scored: list[tuple[int, Decimal, ProductRecord, list[OfferRecord]]] = []
    for prod in products:
        if prod.status != "active":
            continue
        if budget_cap is not None and prod.price > budget_cap:
            continue
        prod_blob = " ".join(
            [
                prod.name,
                prod.sku,
                prod.description,
                " ".join(f"{k} {v}" for k, v in prod.attributes.items()),
            ]
        )
        prod_tokens = _token_set(prod_blob)
        overlap = len(query_tokens & prod_tokens)
        scored.append((overlap, prod.price, prod, offers_by_prod.get(prod.id, [])))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [(item[2], item[3]) for item in scored[:10]]


class SalesCopilotService:
    """Grounded, draft-only Sales Copilot executing strictly under invoking user permissions."""

    def __init__(self, *, model_router: ModelRouter, settings: Settings) -> None:
        self._model_router = model_router
        self._settings = settings

    async def generate_suggestions(
        self,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        request_id: str,
        consent_repo: ConsentRepository,
        speech_repo: SpeechRepository,
        analysis_repo: ConversationAnalysisRepository,
        catalog_repo: CatalogRepository,
        retrieval_repo: RetrievalRepository,
        template_repo: TemplateRepository,
    ) -> SalesCopilotOut:
        """Produce SQL-grounded recommendations, KB playbooks, and non-repeating questions."""
        # Validate read/draft-only tools against Section 9.6 allow-list
        validate_allowed_tool_call("list_products")
        validate_allowed_tool_call("get_offers")
        validate_allowed_tool_call("search_knowledge")
        validate_allowed_tool_call("draft_lead")
        validate_allowed_tool_call("save_suggestions")

        conv = await consent_repo.get_conversation(org_id=org_id, conversation_id=conversation_id)
        if conv is None:
            raise ProblemError(
                status=404,
                title="Conversation not found",
                detail="Conversation does not exist in the active organization.",
                problem_type="conversations/not-found",
            )

        segments = await speech_repo.list_segments(org_id=org_id, conversation_id=conversation_id)
        analysis = await analysis_repo.get_analysis_for_conversation(
            org_id=org_id, conversation_id=conversation_id
        )
        if not segments and analysis is None:
            raise ProblemError(
                status=422,
                title="Conversation context required",
                detail=(
                    "Conversation needs transcript segments or analysis before copilot suggestions."
                ),
                problem_type="conversations/context-missing",
            )

        segment_texts = [seg.text for seg in segments]
        prior_questions = _extract_prior_questions(segment_texts)
        raw_context = "\n".join(segment_texts)
        if analysis is not None and analysis.summary:
            raw_context = f"{analysis.summary}\n{raw_context}".strip()
        masked_context, _ = mask_sensitive_text(raw_context, mask_email=False)

        # Step 1: SQL-first catalogue filtering BEFORE any LLM ranking
        budget_source = masked_context
        if analysis is not None and analysis.entities.get("budget"):
            budget_source = f"{analysis.entities['budget']} {budget_source}"
        budget_cap = _parse_budget_ceiling(budget_source)

        now = datetime.now(UTC)
        products, _total = await catalog_repo.list_products(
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
        filtered = _filter_and_rank_catalogue(
            products=products,
            offers=offers,
            transcript=masked_context,
            budget_cap=budget_cap,
        )
        product_map: dict[uuid.UUID, ProductRecord] = {p.id: p for p, _ in filtered}

        # Step 2: Hybrid RAG knowledge lookup for objections/policies
        kb_query_parts: list[str] = []
        if analysis is not None:
            kb_query_parts.extend(analysis.objections)
            kb_query_parts.extend(analysis.requirements)
            if analysis.summary:
                kb_query_parts.append(analysis.summary)
        if not kb_query_parts:
            kb_query_parts.append(masked_context[:300])
        kb_query = " ".join(kb_query_parts).strip()[:400]

        kb_hits_pairs: list[tuple[str, str]] = []
        kb_chunk_map: dict[str, str] = {}
        if len(kb_query) >= 2:
            try:
                retrieval_service = HybridRetrievalService(
                    settings=self._settings,
                    adapter=build_embedding_adapter(self._settings),
                )
                ret = await retrieval_service.search(
                    repo=retrieval_repo,
                    auth=None,
                    org_id_override=org_id,
                    query=kb_query,
                    top_k=5,
                )
                for hit in ret.hits:
                    cid = f"kb:{hit.chunk_id}"
                    kb_hits_pairs.append((cid, hit.content))
                    kb_chunk_map[cid] = hit.content
            except EmbeddingError:
                # Degrade gracefully when embedding provider is unreachable instead of 500
                kb_hits_pairs = []
                kb_chunk_map = {}

        # Step 3: Load effective industry template guidance
        org_settings = await template_repo.get_org_settings(org_id)
        effective_template: dict[str, Any] | None = None
        if org_settings is not None:
            effective_template, _ = resolve_effective_snapshot(
                org_settings.template_snapshot, org_settings.custom_overrides
            )

        catalogue_candidates = [
            {
                "id": str(prod.id),
                "sku": prod.sku,
                "name": prod.name,
                "price": f"{prod.price:.2f}",
                "currency": prod.currency,
            }
            for prod, _ in filtered
        ]
        prompt = build_sales_copilot_prompt(
            transcript_summary=masked_context[:1500],
            catalogue_candidates=catalogue_candidates,
            knowledge_hits=kb_hits_pairs,
            prior_questions=prior_questions,
            template_snapshot=effective_template,
        )

        verified_price_tokens = [f"{p.price:.2f}" for p in product_map.values()]

        def _validate_suggestions(res: LLMGenerateResult) -> dict[str, Any]:
            raw = res.parsed_json
            if raw is None:
                try:
                    raw = json.loads(res.text)
                except json.JSONDecodeError as exc:
                    raise LLMStructuredOutputError("Copilot response is not valid JSON.") from exc
            if not isinstance(raw, dict):
                raise LLMStructuredOutputError("Copilot response must be a JSON object.")
            try:
                parsed = SuggestionsOut.model_validate(raw)
            except ValidationError as exc:
                raise LLMStructuredOutputError(str(exc)) from exc

            # Verify every product recommendation against SQL-filtered DB catalogue & exact price
            verified_recs: list[ProductRecommendationOut] = []
            for rec in parsed.product_recommendation:
                db_prod = product_map.get(rec.product_id)
                if db_prod is None:
                    raise LLMStructuredOutputError(
                        f"Recommended product_id '{rec.product_id}' is not in verified DB results."
                    )
                if rec.verified_price and not _price_matches_db(rec.verified_price, db_prod):
                    raise LLMStructuredOutputError(
                        f"Recommended price '{rec.verified_price}' mismatches DB price "
                        f"'{_format_db_price(db_prod)}' for product {db_prod.sku}."
                    )
                rec_sources: list[str] = [f"product:{db_prod.id}"]
                for src in rec.sources:
                    if src.startswith("kb:") and src in kb_chunk_map and src not in rec_sources:
                        rec_sources.append(src)
                    elif src.startswith("kb:") and src not in kb_chunk_map:
                        raise LLMStructuredOutputError(f"Ungrounded KB citation '{src}'.")
                verified_recs.append(
                    ProductRecommendationOut(
                        product_id=db_prod.id,
                        sku=db_prod.sku,
                        name=db_prod.name,
                        verified_price=_format_db_price(db_prod),
                        reason=sanitize_model_output_text(mask_sensitive_text(rec.reason)[0]),
                        sources=rec_sources,
                    )
                )

            # Verify no unverified prices or unsafe markup leaked into reply/objection handling
            cited_kb_ids = [
                src
                for rec in verified_recs
                for src in rec.sources
                if src.startswith("kb:") and src in kb_chunk_map
            ]
            for field_text in (parsed.ai_reply, parsed.objection_handling):
                if not field_text:
                    continue
                violations = verify_grounded_answer(
                    answer_text=field_text,
                    cited_ids=cited_kb_ids or list(kb_chunk_map.keys()),
                    retrieved_chunks=kb_chunk_map,
                    verified_prices=verified_price_tokens,
                )
                bad_reasons = {"unverified_price", "unsafe_output_markup", "injection_echoed"}
                if any(v.reason in bad_reasons for v in violations):
                    raise LLMStructuredOutputError(
                        f"Grounding guard rejected copilot output: {violations[0].detail}"
                    )

            deduped_questions = _deduplicate_questions(
                list(parsed.next_questions), prior_questions, limit=3
            )
            cleaned = SuggestionsOut(
                ai_reply=sanitize_model_output_text(mask_sensitive_text(parsed.ai_reply)[0]),
                next_questions=deduped_questions,
                objection_handling=sanitize_model_output_text(
                    mask_sensitive_text(parsed.objection_handling)[0]
                ),
                product_recommendation=verified_recs,
                escalation_note=sanitize_model_output_text(
                    mask_sensitive_text(parsed.escalation_note)[0]
                ),
            )
            return cleaned.model_dump(mode="json")

        def _fallback_suggestions() -> dict[str, Any]:
            recs: list[ProductRecommendationOut] = []
            for prod, prod_offers in filtered[:3]:
                src_list = [f"product:{prod.id}"]
                offer_note = ""
                if prod_offers:
                    offer_note = f" Active offer: {prod_offers[0].title}."
                    src_list.append(f"offer:{prod_offers[0].id}")
                recs.append(
                    ProductRecommendationOut(
                        product_id=prod.id,
                        sku=prod.sku,
                        name=prod.name,
                        verified_price=_format_db_price(prod),
                        reason=f"Matches active catalogue criteria ({prod.sku}).{offer_note}",
                        sources=src_list,
                    )
                )

            if kb_hits_pairs:
                top_kb_id, top_kb_text = kb_hits_pairs[0]
                snippet = sanitize_model_output_text(top_kb_text[:240])
                objection_text = f"Reference [{top_kb_id}]: {snippet}"
            else:
                objection_text = (
                    "Confirm policy details with your team before making commitments outside "
                    "the verified knowledge base."
                )

            if recs:
                ai_reply = (
                    f"Based on your requirements, we can share {recs[0].name} "
                    f"at {recs[0].verified_price}."
                )
            else:
                ai_reply = (
                    "Thank you for sharing your requirements. Let me confirm verified options "
                    "matching your criteria."
                )

            next_qs = _deduplicate_questions(
                list(_FALLBACK_QUESTION_POOL), prior_questions, limit=3
            )
            return SuggestionsOut(
                ai_reply=ai_reply,
                next_questions=next_qs,
                objection_handling=objection_text,
                product_recommendation=recs,
                escalation_note=(
                    "No matching active products within stated budget."
                    if budget_cap is not None and not recs
                    else ""
                ),
            ).model_dump(mode="json")

        routed = await self._model_router.execute(
            org_id=org_id,
            actor_user_id=actor_user_id,
            task_type="sales_suggestions",
            system_prompt=prompt.system_prompt,
            user_prompt=prompt.user_prompt,
            request_id=request_id,
            response_schema=SuggestionsOut.model_json_schema(),
            validator=_validate_suggestions,
            fallback_fn=_fallback_suggestions,
        )
        await self._model_router.commit_usage()

        suggestions_dict = (
            dict(routed.payload) if isinstance(routed.payload, dict) else _fallback_suggestions()
        )
        suggestions = SuggestionsOut.model_validate(suggestions_dict)

        all_sources: list[str] = []
        for rec in suggestions.product_recommendation:
            for src in rec.sources:
                if src not in all_sources:
                    all_sources.append(src)
        for kb_id, _ in kb_hits_pairs[:3]:
            if kb_id not in all_sources:
                all_sources.append(kb_id)

        lead_draft = LeadDraftOut(
            draft_only=True,
            conversation_id=conversation_id,
            intent=analysis.intent if analysis is not None else "general_inquiry",
            budget_detected=f"{budget_cap:.2f}" if budget_cap is not None else None,
            recommended_product_ids=[r.product_id for r in suggestions.product_recommendation],
            notes=(
                "Draft-only lead suggestion generated by Sales Copilot; requires human "
                "review before CRM persistence."
            ),
        )
        return SalesCopilotOut(
            conversation_id=conversation_id,
            suggestions=suggestions,
            provenance=ProvenanceOut(
                model=routed.model_name,
                digest=routed.model_digest,
                tier=routed.tier,
                latency_ms=routed.latency_ms,
            ),
            sources=all_sources,
            lead_draft=lead_draft,
        )


@sales_copilot_router.get(
    "/conversations/{conversation_id}/suggestions",
    response_model=SalesCopilotOut,
)
async def get_conversation_suggestions(
    conversation_id: uuid.UUID,
    auth: AuthenticatedSession = Depends(require_permission("conv:read")),
    _rate: RateLimitDecision = Depends(rate_limit_dependency("ai", scope="org_or_ip")),
    consent_repo: ConsentRepository = Depends(get_consent_repository),
    speech_repo: SpeechRepository = Depends(get_speech_repository),
    analysis_repo: ConversationAnalysisRepository = Depends(get_conversation_analysis_repository),
    catalog_repo: CatalogRepository = Depends(get_catalog_repository),
    retrieval_repo: RetrievalRepository = Depends(get_retrieval_repository),
    template_repo: TemplateRepository = Depends(get_template_repository),
    model_router: ModelRouter = Depends(get_model_router),
    settings: Settings = Depends(get_app_settings),
    request_id: str = Depends(get_request_id),
) -> SalesCopilotOut:
    """Return grounded, draft-only Sales Copilot suggestions for a conversation."""
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="Select an active organization before requesting suggestions.",
            problem_type="tenancy/active-org-required",
        )
    perms = ROLE_PERMISSIONS.get(auth.role or "", frozenset())
    if not ({"catalog:read", "kb:read"} <= perms):
        raise ProblemError(
            status=403,
            title="Insufficient permissions",
            detail="Sales Copilot requires conv:read, catalog:read, and kb:read permissions.",
            problem_type="auth/forbidden",
        )
    org_id = auth.active_org_id
    conv = await consent_repo.get_conversation(org_id=org_id, conversation_id=conversation_id)
    if conv is None:
        raise ProblemError(
            status=404,
            title="Conversation not found",
            detail="Conversation does not exist in the active organization.",
            problem_type="conversations/not-found",
        )
    if not can(auth, "conv:read_all") and not can(auth, "conv:read", conv):
        raise ProblemError(
            status=403,
            title="Forbidden",
            detail="Missing resource permission: conv:read.",
            problem_type="auth/forbidden",
        )
    service = SalesCopilotService(model_router=model_router, settings=settings)
    return await service.generate_suggestions(
        org_id=org_id,
        actor_user_id=auth.user.id,
        conversation_id=conversation_id,
        request_id=request_id,
        consent_repo=consent_repo,
        speech_repo=speech_repo,
        analysis_repo=analysis_repo,
        catalog_repo=catalog_repo,
        retrieval_repo=retrieval_repo,
        template_repo=template_repo,
    )
