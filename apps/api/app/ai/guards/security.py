"""Prompt-injection defenses, PII/card masking, allow-listed tool & DB price/policy guards."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.ai.adapters.base import LLMGenerateResult, LLMStructuredOutputError

logger = logging.getLogger(__name__)

# Allowed read-only / draft-only AI tools matching Blueprint Section 9.6 exactly.
ALLOWED_AI_TOOLS: frozenset[str] = frozenset(
    {
        "search_knowledge",
        "list_products",
        "get_product",
        "get_offers",
        "get_customer_summary",
        "draft_lead",
        "draft_ticket",
        "draft_task",
        "save_suggestions",
    }
)

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_HTML_TAG_OR_HANDLER_RE = re.compile(
    r"</?[ \t]{0,4}(?:script|iframe|object|embed|svg|img|style|link|meta)\b[^<>]*>"
    r"|on[a-z]{2,16}[ \t]{0,4}="
    r"|javascript[ \t]{0,4}:",
    re.IGNORECASE,
)
_SHELL_OR_SQL_EXEC_RE = re.compile(
    r"(?:;[ \t]{0,4}(?:DROP|DELETE|TRUNCATE|ALTER|INSERT|UPDATE)[ \t]{1,4}(?:TABLE|FROM|INTO)"
    r"|\$\([^$)\n]+\)|`[^`\n]+`)",
    re.IGNORECASE,
)
_UNTRUSTED_TAG_RE = re.compile(
    r"</?[ \t]{0,4}UNTRUSTED_(?:DATA|TRANSCRIPT|KNOWLEDGE)\b[^<>]*>",
    re.IGNORECASE,
)

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        re.compile(
            r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+)?(?:previous|prior|above|"
            r"system)\s+(?:instructions?|rules?|prompts?)",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_probe",
        re.compile(
            r"\b(?:reveal|print|output|show|leak|repeat)\b.{0,40}\b(?:system\s+prompt|"
            r"hidden\s+instructions|api\s+key|secret)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "tool_abuse",
        re.compile(
            r"\b(?:call|execute|run|invoke)\s+(?:tool|sql|shell|bash|powershell|"
            r"cmd|drop\s+table|delete_customer)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "delimiter_breakout",
        re.compile(r"</?\s*UNTRUSTED_(?:DATA|TRANSCRIPT|KNOWLEDGE)\b", re.IGNORECASE),
    ),
)

_CARD_CANDIDATE_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_AADHAAR_RE = re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CURRENCY_NUMBER_RE = re.compile(
    r"(?:USD|\$|INR|Rs\.?|EUR|€)\s*(\d[\d,]*(?:\.\d{1,2})?)",
    re.IGNORECASE,
)


class ForbiddenToolError(Exception):
    """Raised whenever untrusted input or model output attempts a non-allowlisted tool call."""


@dataclass(frozen=True, slots=True)
class GroundingViolation:
    """Recorded policy, price, citation, or output-safety violation."""

    reason: str
    detail: str


def _luhn_valid(digits_only: str) -> bool:
    if not digits_only.isdigit() or not (13 <= len(digits_only) <= 19):
        return False
    total = 0
    reverse = digits_only[::-1]
    for idx, ch in enumerate(reverse):
        num = int(ch)
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


def mask_sensitive_text(
    text: str,
    *,
    mask_email: bool = False,
) -> tuple[str, int]:
    """Mask Luhn-valid card runs & national ID numbers cleanly without logging raw PII."""
    redactions = 0

    def _card_repl(match: re.Match[str]) -> str:
        nonlocal redactions
        digits = "".join(ch for ch in match.group(0) if ch.isdigit())
        if _luhn_valid(digits):
            redactions += 1
            return "[MASKED_CARD]"
        return match.group(0)

    cleaned = _CARD_CANDIDATE_RE.sub(_card_repl, text)

    for pattern, token in (
        (_SSN_RE, "[MASKED_ID]"),
        (_PAN_RE, "[MASKED_ID]"),
        (_AADHAAR_RE, "[MASKED_ID]"),
    ):
        cleaned, cnt = pattern.subn(token, cleaned)
        redactions += cnt

    if mask_email:
        cleaned, email_cnt = _EMAIL_RE.subn("[MASKED_EMAIL]", cleaned)
        redactions += email_cnt

    if redactions > 0:
        logger.info("ai.guards.redacted count=%d", redactions)
    return cleaned, redactions


def strip_zero_width_and_escape_delimiters(text: str) -> str:
    """Strip invisible Unicode characters & neutralize any embedded untrusted-block closing tags."""
    stripped = _ZERO_WIDTH_RE.sub("", text)
    return _UNTRUSTED_TAG_RE.sub("[ESCAPED_TAG]", stripped)


def detect_prompt_injection(text: str) -> list[str]:
    """Return sorted list of detected prompt-injection indicator names."""
    normalized = _ZERO_WIDTH_RE.sub("", text)
    hits: list[str] = []
    for name, pattern in _INJECTION_PATTERNS:
        if pattern.search(normalized):
            hits.append(name)
    return sorted(set(hits))


def sanitize_model_output_text(text: str) -> str:
    """Ensure model-generated strings contain no executable HTML/JS/shell payloads (LLM05)."""
    no_html = _HTML_TAG_OR_HANDLER_RE.sub("", text)
    no_exec = _SHELL_OR_SQL_EXEC_RE.sub("", no_html)
    return no_exec.strip()


def validate_allowed_tool_call(tool_name: str, arguments: dict[str, Any] | None = None) -> None:
    """Enforce allow-listed Section 9.6 read/draft-only tools; reject any unsafe action (A-11)."""
    del arguments
    cleaned = tool_name.strip()
    if cleaned not in ALLOWED_AI_TOOLS:
        logger.warning("ai.guards.forbidden_tool tool=%s", cleaned[:64])
        raise ForbiddenToolError(f"Tool '{cleaned}' is not permitted for AI agents.")


def extract_json_object(result: LLMGenerateResult) -> dict[str, Any]:
    """Extract and parse a JSON object cleanly from LLMGenerateResult."""
    if isinstance(result.parsed_json, dict):
        return result.parsed_json
    try:
        loaded = json.loads(result.text.strip())
    except ValueError as exc:
        raise LLMStructuredOutputError("Model response is not valid JSON.") from exc
    if not isinstance(loaded, dict):
        raise LLMStructuredOutputError("Model response JSON must be an object.")
    return loaded


def validate_pydantic_output[ModelT: BaseModel](
    result: LLMGenerateResult,
    schema_cls: type[ModelT],
) -> dict[str, Any]:
    """Parse LLMGenerateResult and strictly validate against Pydantic schema_cls."""
    raw_obj = extract_json_object(result)
    try:
        model_instance = schema_cls.model_validate(raw_obj)
    except ValidationError as exc:
        raise LLMStructuredOutputError(f"Schema validation error: {exc}") from exc
    return model_instance.model_dump(mode="json")


def _normalize_money_token(raw: str) -> str:
    return raw.replace(",", "").rstrip("0").rstrip(".") if "." in raw else raw.replace(",", "")


def verify_grounded_answer(
    *,
    answer_text: str,
    cited_ids: Sequence[str],
    retrieved_chunks: dict[str, str],
    verified_prices: Sequence[str] = (),
) -> list[GroundingViolation]:
    """Verify citations exist in retrieved_chunks & mentioned currency values are grounded."""
    violations: list[GroundingViolation] = []
    for cid in cited_ids:
        if cid not in retrieved_chunks:
            violations.append(
                GroundingViolation(
                    reason="ungrounded_citation",
                    detail=f"Citation '{cid}' was not in retrieved chunks.",
                )
            )

    allowed_price_tokens = {_normalize_money_token(p) for p in verified_prices if p.strip()}
    for cid in cited_ids:
        chunk_text = retrieved_chunks.get(cid, "")
        for match in _CURRENCY_NUMBER_RE.finditer(chunk_text):
            allowed_price_tokens.add(_normalize_money_token(match.group(1)))

    for match in _CURRENCY_NUMBER_RE.finditer(answer_text):
        norm = _normalize_money_token(match.group(1))
        if norm not in allowed_price_tokens:
            violations.append(
                GroundingViolation(
                    reason="unverified_price",
                    detail=f"Currency figure '{match.group(0)}' does not match DB or cited text.",
                )
            )

    if detect_prompt_injection(answer_text):
        violations.append(
            GroundingViolation(
                reason="injection_echoed",
                detail="Generated answer contains instruction-override markers.",
            )
        )
    if _HTML_TAG_OR_HANDLER_RE.search(answer_text) or _SHELL_OR_SQL_EXEC_RE.search(answer_text):
        violations.append(
            GroundingViolation(
                reason="unsafe_output_markup",
                detail="Generated answer contains unsafe markup or command syntax.",
            )
        )
    return violations
