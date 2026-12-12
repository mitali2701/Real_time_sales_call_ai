"""Deterministic rule-based & template AI fallback analyzers and escalation helper."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

_POSITIVE_LEXICON: frozenset[str] = frozenset(
    {
        "love",
        "loved",
        "great",
        "excellent",
        "awesome",
        "good",
        "interested",
        "perfect",
        "happy",
        "impressed",
        "helpful",
        "buy",
        "book",
        "schedule",
        "confirm",
        "yes",
        "wonderful",
        "best",
        "smooth",
        "nice",
        "thanks",
        "thank",
    }
)

_NEGATIVE_LEXICON: frozenset[str] = frozenset(
    {
        "expensive",
        "costly",
        "bad",
        "poor",
        "worst",
        "slow",
        "cancel",
        "refund",
        "complaint",
        "issue",
        "problem",
        "broken",
        "angry",
        "frustrated",
        "unhappy",
        "terrible",
        "disappointed",
        "no",
        "never",
        "overpriced",
        "delay",
        "failed",
    }
)

_NEGATION_WORDS: frozenset[str] = frozenset({"not", "no", "never", "neither", "don't", "cannot"})
_WORD_RE = re.compile(r"[a-zA-Z0-9']+")
_CURRENCY_RE = re.compile(
    r"(?:USD|\$|INR|Rs\.?|EUR|€)\s?\d[\d,]*(?:\.\d{1,2})?"
    r"|\b\d+(?:\.\d+)?\s*(?:lakh|lakhs|k|thousand|million)\b",
    re.IGNORECASE,
)
_DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|tomorrow|today|next week|monday|"
    r"tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    re.IGNORECASE,
)

_DEFAULT_INTENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "purchase_intent": ("buy", "purchase", "order", "book", "quote", "price", "budget"),
    "test_drive_request": ("test drive", "drive", "showroom", "visit", "demo car"),
    "vehicle_enquiry": ("suv", "sedan", "petrol", "diesel", "ex-showroom", "seats", "car"),
    "variant_comparison": ("compare", "variant", "trim", "transmission", "automatic"),
    "service_warranty": ("service", "warranty", "maintenance", "roadside"),
    "finance_escalation": ("finance", "loan", "emi", "exchange", "trade-in"),
    "device_recommendation": ("phone", "smartphone", "battery", "budget", "under", "5g"),
    "spec_comparison": ("compare", "ram", "storage", "camera", "mah", "display"),
    "warranty_return": ("warranty", "return", "exchange", "refund", "defective"),
    "store_visit_booking": ("store", "pickup", "demo", "branch", "visit"),
    "product_inquiry": ("model", "spec", "battery", "camera", "variant", "feature", "available"),
    "pricing_inquiry": ("price", "cost", "discount", "offer", "emi", "budget", "fee"),
    "warranty_support": ("warranty", "repair", "broken", "return", "defect", "issue", "support"),
    "complaint_escalation": ("complaint", "angry", "refund", "escalate", "manager", "terrible"),
    "appointment_request": ("appointment", "slot", "schedule", "visit", "counseling", "book"),
    "general_inquiry": ("hello", "hi", "help", "info", "information", "question"),
}


class FallbackUnavailableError(Exception):
    """Raised when deterministic rules/templates cannot safely satisfy a task."""


def classify_sentiment_rules(text: str) -> dict[str, Any]:
    """Classify transcript sentiment & normalized 0..1 score via lexicon rules (R-08..R-12)."""
    tokens = _WORD_RE.findall(text.lower())
    pos_score = 0.0
    neg_score = 0.0
    for idx, tok in enumerate(tokens):
        negated = idx > 0 and tokens[idx - 1] in _NEGATION_WORDS
        if tok in _POSITIVE_LEXICON:
            if negated:
                neg_score += 1.0
            else:
                pos_score += 1.0
        elif tok in _NEGATIVE_LEXICON:
            if negated:
                pos_score += 0.5
            else:
                neg_score += 1.0

    total = pos_score + neg_score
    if total == 0:
        return {"label": "neutral", "score": 0.5}

    ratio = pos_score / total
    score = round(max(0.0, min(1.0, ratio)), 4)
    if score >= 0.6:
        label = "positive"
    elif score <= 0.4:
        label = "negative"
    else:
        label = "neutral"
    return {"label": label, "score": score}


def classify_intent_rules(
    text: str,
    *,
    allowed_intents: Sequence[str],
    intent_descriptions: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Select an intent strictly within `allowed_intents` using keyword + template descriptions."""
    if not allowed_intents:
        return {"label": "general_inquiry", "confidence": 0.25}

    lowered = text.lower()
    best_intent = allowed_intents[0]
    best_hits = 0

    for intent in allowed_intents:
        hits = 0
        key_words = set(_DEFAULT_INTENT_KEYWORDS.get(intent, ()))
        key_words.update(w for w in intent.lower().replace("_", " ").split() if len(w) > 2)
        if intent_descriptions and intent in intent_descriptions:
            desc_tokens = _WORD_RE.findall(intent_descriptions[intent].lower())
            key_words.update(t for t in desc_tokens if len(t) > 3)
        for kw in key_words:
            if kw in lowered:
                hits += 1
        if hits > best_hits:
            best_hits = hits
            best_intent = intent

    confidence = min(0.85, 0.35 + 0.12 * best_hits) if best_hits > 0 else 0.30
    return {"label": best_intent, "confidence": round(confidence, 2)}


def extract_entities_regex(
    text: str,
    *,
    known_products: Sequence[str] = (),
) -> dict[str, Any]:
    """Deterministically extract prices, budgets, dates, and matched product names."""
    prices = list(dict.fromkeys(m.group(0).strip() for m in _CURRENCY_RE.finditer(text)))
    dates = list(dict.fromkeys(m.group(0).strip() for m in _DATE_RE.finditer(text)))
    lowered = text.lower()
    products: list[str] = []
    for prod in known_products:
        cleaned = prod.strip()
        if cleaned and cleaned.lower() in lowered and cleaned not in products:
            products.append(cleaned)
    budget = prices[0] if prices else None
    features: list[str] = []
    for feat in ("automatic", "manual", "suv", "sedan", "petrol", "diesel", "ev", "5g", "battery"):
        if re.search(rf"\b{re.escape(feat)}\b", lowered):
            features.append(feat)
    return {
        "product": products[:10],
        "price": prices[:10],
        "feature": features[:10],
        "budget": budget,
        "dates": dates[:10],
    }


def extractive_summary_fallback(text: str, *, intent: str, sentiment_label: str) -> str:
    """Produce concise deterministic extractive summary without model hallucination."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return f"Conversation classified as {intent} ({sentiment_label} sentiment)."
    first = lines[0][:180]
    last = lines[-1][:180] if len(lines) > 1 else ""
    if last and last != first:
        return f"[{intent} | {sentiment_label}] Opening: {first} ... Latest: {last}"
    return f"[{intent} | {sentiment_label}] {first}"


def build_template_fallback(
    task_type: str,
    *,
    text: str,
    allowed_intents: Sequence[str] = ("general_inquiry",),
    intent_descriptions: dict[str, str] | None = None,
    known_products: Sequence[str] = (),
) -> dict[str, Any]:
    """Build schema-compatible fallback payload for known M3 tasks or raise if unsafe."""
    if not text.strip():
        raise FallbackUnavailableError("Cannot build deterministic fallback for empty input.")

    sentiment = classify_sentiment_rules(text)
    intent_res = classify_intent_rules(
        text, allowed_intents=allowed_intents, intent_descriptions=intent_descriptions
    )
    entities = extract_entities_regex(text, known_products=known_products)

    if task_type == "intent":
        return intent_res
    if task_type == "sentiment":
        return sentiment
    if task_type == "entity_extraction":
        return entities
    if task_type == "summary":
        return {
            "summary": extractive_summary_fallback(
                text, intent=intent_res["label"], sentiment_label=sentiment["label"]
            )
        }
    if task_type in {"conversation_analysis", "sales_suggestions"}:
        summary_text = extractive_summary_fallback(
            text, intent=intent_res["label"], sentiment_label=sentiment["label"]
        )
        return {
            "schema_version": "1",
            "sentiment": sentiment,
            "intent": intent_res["label"],
            "entities": entities,
            "requirements": [],
            "objections": (
                ["Pricing or value concern raised"]
                if any(w in text.lower() for w in ("expensive", "cost", "price", "budget"))
                else []
            ),
            "summary": summary_text,
            "ai_reply": (
                "Thank you for sharing those details. Let me confirm verified options from our "
                "catalogue for you."
            ),
            "next_questions": [
                "What primary outcome or model features are most important to you?",
                "Do you have a target budget range we should filter by?",
                "Would you like me to share verified documentation or schedule a follow-up?",
            ],
            "objection_handling": (
                "Focus on verified product specifications, official active offers, and transparent "
                "total value."
            ),
            "product_recommendation": [],
        }

    raise FallbackUnavailableError(f"No deterministic fallback defined for task '{task_type}'.")
