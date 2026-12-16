"""Strict Pydantic v2 output schemas for all M3 AI tasks (Blueprint Sections 9.4 & 13.6)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _StrictAiSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SentimentOut(_StrictAiSchema):
    """Sentiment label and bounded 0..1 score."""

    label: Literal["positive", "neutral", "negative"]
    score: float = Field(ge=0.0, le=1.0)


class IntentOut(_StrictAiSchema):
    """Classified intent constrained by caller's template taxonomy."""

    label: str = Field(min_length=1, max_length=64)
    confidence: float = Field(ge=0.0, le=1.0)


class EntitiesOut(_StrictAiSchema):
    """Typed normalized entities extracted from conversation turns."""

    product: list[str] = Field(default_factory=list, max_length=20)
    price: list[str] = Field(default_factory=list, max_length=20)
    feature: list[str] = Field(default_factory=list, max_length=20)
    budget: str | None = Field(default=None, max_length=120)
    dates: list[str] = Field(default_factory=list, max_length=20)


class SummaryOut(_StrictAiSchema):
    """Structured concise conversation summary."""

    summary: str = Field(min_length=1, max_length=2000)
    key_points: list[str] = Field(default_factory=list, max_length=10)


class AnswerOut(_StrictAiSchema):
    """Grounded RAG answer with chunk citations or explicit refusal/escalation."""

    text: str = Field(min_length=1, max_length=4000)
    citations: list[str] = Field(default_factory=list, max_length=20)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    refused: bool = False
    escalation_recommended: bool = False


class ProductRecommendationOut(_StrictAiSchema):
    """Catalogue-verified product recommendation backed by source IDs."""

    product_id: uuid.UUID
    sku: str = Field(default="", max_length=64)
    name: str = Field(default="", max_length=200)
    verified_price: str = Field(default="", max_length=64)
    reason: str = Field(min_length=1, max_length=600)
    sources: list[str] = Field(default_factory=list, max_length=10)


class SuggestionsOut(_StrictAiSchema):
    """Draft-only Sales Copilot suggestions grounded in catalogue & KB sources."""

    ai_reply: str = Field(default="", max_length=2000)
    next_questions: list[str] = Field(default_factory=list, max_length=5)
    objection_handling: str = Field(default="", max_length=2000)
    product_recommendation: list[ProductRecommendationOut] = Field(
        default_factory=list, max_length=10
    )
    escalation_note: str = Field(default="", max_length=500)


class ProvenanceOut(_StrictAiSchema):
    """Model provenance attached to every persisted AI analysis/assistant/copilot output."""

    model: str = Field(min_length=1, max_length=120)
    provider: str = Field(default="", max_length=64)
    digest: str = Field(default="", max_length=128)
    tier: Literal["primary", "secondary", "fallback", "escalation"]
    latency_ms: int = Field(default=0, ge=0)


class ConversationAnalysisV1Out(_StrictAiSchema):
    """Canonical schema_version='1' analysis contract (Blueprint Section 13.6)."""

    schema_version: Literal["1"] = "1"
    sentiment: SentimentOut
    intent: str = Field(min_length=1, max_length=64)
    entities: EntitiesOut
    requirements: list[str] = Field(default_factory=list, max_length=20)
    objections: list[str] = Field(default_factory=list, max_length=20)
    summary: str = Field(default="", max_length=2000)
    ai_reply: str = Field(default="", max_length=2000)
    next_questions: list[str] = Field(default_factory=list, max_length=5)
    objection_handling: str = Field(default="", max_length=2000)
    product_recommendation: list[ProductRecommendationOut] = Field(
        default_factory=list, max_length=10
    )
    provenance: ProvenanceOut


class EscalationOut(_StrictAiSchema):
    """Explicit fail-safe escalation output when neither model nor fallback can answer."""

    escalated: Literal[True] = True
    reason: str = Field(min_length=1, max_length=500)
    suggested_queue: str = Field(default="human_support", max_length=64)
