"""CI-only mock Ollama HTTP server for Docker Compose Playwright E2E.

Responds to GET /api/tags and POST /api/chat with NDJSON streaming payloads so
end-to-end tests exercise real HTTP OllamaHttpLLMAdapter requests without keeping
deterministic fake fallbacks inside the CONVORA API runtime.
"""

from __future__ import annotations

import json
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _extract_allowed_intents(prompt_text: str) -> list[str]:
    for line in prompt_text.splitlines():
        for marker in ("Classify `intent` as strictly ONE of:", "Allowed intent labels:"):
            if marker in line:
                tail = line.split(marker, 1)[1].strip()
                if "[" in tail and "]" in tail:
                    tail = tail.split("[", 1)[1].split("]", 1)[0]
                labels = [part.strip().strip("`'\"") for part in tail.split(",") if part.strip()]
                if labels:
                    return labels
    return ["inquiry", "test_drive", "general_inquiry"]


def _extract_first_product(prompt_text: str) -> tuple[str, str, str, str] | None:
    for line in prompt_text.splitlines():
        if "product_id=" not in line or " sku=" not in line or " price=" not in line:
            continue
        if " name=" not in line:
            continue
        after_pid = line.split("product_id=", 1)[1]
        pid, rest = after_pid.split(" sku=", 1)
        sku, rest = rest.split(" name=", 1)
        name, raw_price = rest.rsplit(" price=", 1)
        price_parts = raw_price.strip().split()
        if len(price_parts) >= 2:
            verified_price = f"{price_parts[1]} {price_parts[0]}"
            return pid.strip(), sku.strip(), name.strip(), verified_price
    return None


def _extract_first_citation(prompt_text: str) -> list[str]:
    for line in prompt_text.splitlines():
        for prefix in ('label="chunk:', 'label="product:'):
            if prefix in line:
                val = line.split(prefix, 1)[1].split('"', 1)[0].strip()
                if prefix == 'label="product:':
                    val = f"product:{val}" if not val.startswith("product:") else val
                if val:
                    return [val]
    return []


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
        prod = _extract_first_product(prompt_text)
        recs: list[dict[str, Any]] = []
        reply = "Thank you for sharing your requirements."
        if prod is not None:
            pid, sku, name, verified_price = prod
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

    citations = _extract_first_citation(prompt_text)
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
