"""CI-only mock Ollama HTTP server for Docker Compose Playwright E2E.

Responds to GET /api/tags and POST /api/chat with NDJSON streaming payloads so
end-to-end tests exercise real HTTP OllamaHttpLLMAdapter requests without keeping
deterministic fake fallbacks inside the CONVORA API runtime.
"""

from __future__ import annotations

import json
import re
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)


def _extract_allowed_intents(prompt_text: str) -> list[str]:
    match = re.search(
        r"(?:Classify `intent` as strictly ONE of:|Allowed intent labels[^\n]*:)"
        r"\s*\[?([^\n\]]+)\]?",
        prompt_text,
    )
    if not match:
        return ["inquiry", "test_drive", "general_inquiry"]
    raw = match.group(1)
    labels = [part.strip().strip("`'\"") for part in raw.split(",") if part.strip()]
    return labels or ["inquiry", "test_drive", "general_inquiry"]


def _build_chat_payload(prompt_text: str) -> dict[str, Any]:
    lower = prompt_text.lower()
    if (
        '"schema_version"' in lower
        or "classify `intent` as strictly one of" in lower
        or "conversation_analysis" in lower
        or "conversation_transcript" in lower
    ):
        intents = _extract_allowed_intents(prompt_text)
        chosen_intent = intents[0]
        return {
            "schema_version": "1",
            "sentiment": {"label": "positive", "score": 0.88},
            "intent": chosen_intent,
            "entities": {
                "product": ["SUV"],
                "price": ["USD 30000"],
                "feature": ["automatic"],
                "budget": "USD 30000",
                "dates": [],
            },
            "requirements": ["Automatic SUV under USD 30000"],
            "objections": [],
            "summary": "Customer inquired about an automatic SUV under USD 30000.",
            "ai_reply": "We have an automatic SUV under your budget ready to review.",
            "next_questions": [
                "Would you like a breakdown of trim features?",
                "When would you like to book a test drive?",
            ],
            "objection_handling": "",
            "product_recommendation": [],
        }

    if (
        "verified catalogue candidates" in lower
        or "sales copilot" in lower
        or "catalogue_candidates" in lower
        or "suggestionsout" in lower
    ):
        # Extract product ID, sku, name, price & currency from VERIFIED CATALOGUE CANDIDATES
        prod_match = re.search(
            r"product_id=([0-9a-f-]{36})\s+sku=(\S+)\s+name=(.+?)\s+price=([\d.,]+)\s+([A-Z]{3})",
            prompt_text,
            re.IGNORECASE,
        )
        recs: list[dict[str, Any]] = []
        reply = "Thank you for sharing your requirements."
        if prod_match:
            pid, sku, name, raw_price, currency = [g.strip() for g in prod_match.groups()]
            verified_price = f"{currency} {raw_price}"
            recs.append(
                {
                    "product_id": pid,
                    "sku": sku,
                    "name": name,
                    "verified_price": verified_price,
                    "reason": f"Matches stated budget criteria ({sku}).",
                    "sources": [f"product:{pid}"],
                }
            )
            reply = f"Based on your requirements, we recommend {name} at {verified_price}."
        return {
            "ai_reply": reply,
            "next_questions": [
                "Would you like to schedule a test drive or walkthrough this week?",
                "Are you comparing specific trim levels or warranty packages?",
                "What delivery timeline are you targeting?",
            ],
            "objection_handling": "Reference our verified product brochure and warranty coverage.",
            "product_recommendation": recs,
            "escalation_note": "",
        }

    # RAG support assistant answer citing first chunk/product label ID found in prompt context
    cite_match = re.search(r'label="(?:chunk:)?((?:product:)?[0-9a-f-]{36})"', prompt_text)
    if cite_match is None:
        u = _UUID_RE.search(prompt_text)
        citations = [u.group(0)] if u else []
    else:
        citations = [cite_match.group(1)]
    return {
        "text": (
            f"Based on verified source [{citations[0]}], coverage terms apply."
            if citations
            else "No verified context found for this request."
        ),
        "citations": citations,
        "confidence": 0.9 if citations else 0.0,
        "refused": not bool(citations),
        "escalation_recommended": not bool(citations),
    }


class _MockOllamaHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") == "/api/tags":
            body = json.dumps(
                {
                    "models": [
                        {"name": "qwen3:8b", "digest": "sha256:ci-mock-primary"},
                        {"name": "gemma4:e4b", "digest": "sha256:ci-mock-secondary"},
                    ]
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        if self.path.rstrip("/") != "/api/chat":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        req = json.loads(raw)
        model = str(req.get("model") or "qwen3:8b")
        messages = req.get("messages") or []
        prompt_text = "\n".join(str(m.get("content", "")) for m in messages if isinstance(m, dict))
        payload = _build_chat_payload(prompt_text)
        chunk = (
            json.dumps(
                {
                    "model": model,
                    "digest": f"sha256:ci-mock-{uuid.uuid4().hex[:8]}",
                    "message": {"role": "assistant", "content": json.dumps(payload)},
                    "done": True,
                    "prompt_eval_count": 40,
                    "eval_count": 64,
                }
            )
            + "\n"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Content-Length", str(len(chunk)))
        self.end_headers()
        self.wfile.write(chunk)


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", 11434), _MockOllamaHandler)  # noqa: S104
    print("CI Mock Ollama listening on 0.0.0.0:11434", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
