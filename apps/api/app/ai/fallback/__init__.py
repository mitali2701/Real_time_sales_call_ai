"""Deterministic rules and template fallback analyzers (CNV-024)."""

from app.ai.fallback.rules import (
    FallbackUnavailableError,
    build_template_fallback,
    classify_intent_rules,
    classify_sentiment_rules,
    extract_entities_regex,
    extractive_summary_fallback,
)

__all__ = [
    "FallbackUnavailableError",
    "build_template_fallback",
    "classify_intent_rules",
    "classify_sentiment_rules",
    "extract_entities_regex",
    "extractive_summary_fallback",
]
