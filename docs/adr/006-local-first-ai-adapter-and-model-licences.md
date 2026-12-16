# ADR-006: Local-First AI Adapter Layer, Fallback Routing, and Model Licences (Blueprint D6, D7, Sec 9.2)

- **Status:** Accepted
- **Date:** 2026-12-06
- **Blueprint Reference:** [Section 1.4 (`D6`, `D7`)](../blueprint/CONVORA_AI_Blueprint.md#14-recommended-approach), [Section 9.1–9.7](../blueprint/CONVORA_AI_Blueprint.md#92-licence-and-model-evaluation), [Diagrams `d06_models.mmd`](../blueprint/diagrams/d06_models.mmd), [`d07_agents.mmd`](../blueprint/diagrams/d07_agents.mmd)
- **Tracking Issue:** [`CNV-008` (#11)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/11)

## Context

The legacy prototype invokes a hardcoded Windows `ollama.exe` subprocess with no timeout (`F6`), swallows failures via bare `except:` (`F7`), omits output schema checks (`F8`), passes raw customer text directly in prompts (`F5`), and generates ungrounded product recommendations (`F12`). Additionally, open-weight AI models carry varying commercial licence obligations that must be recorded before model adoption (Section 9.2 / Day 1 plan).

## Decision

1. **Local-First Adapter Abstraction (`D6`):** Route all model inference through typed `LLMAdapter` and `EmbeddingAdapter` protocols using **Ollama over HTTP** (private network / tunnel only; explicit connect, first-token, and total timeouts; `num_ctx` limits; circuit breaker opening after 3 consecutive failures for 60 s).
2. **Ordered Fallback Routing:** Execute `primary -> secondary -> deterministic rule/template fallback -> human escalation` so no outage produces unhandled crashes or stack traces.
3. **Database Grounding (`D7`):** Product names, prices, stock, and policy citations must originate from PostgreSQL queries and hybrid RAG (`pgvector` + `tsvector`), validated by Pydantic schemas (`A-01`, `A-05`, `A-10`), never invented by the model.
4. **Cloud Opt-In Gate:** Cloud inference (`ALLOW_CLOUD_INFERENCE=false` by default) requires explicit deployment configuration plus per-organisation Owner opt-in, PII redaction, and audit logging.

## Model & Runtime Licence Evaluation Record (Blueprint Section 9.2)

Confirm the exact upstream model card before pinning model digests in `model_configs`:

| Component | Recommended Default / Candidate | Recorded Licence (Verify on Pull) | SaaS Adoption Policy |
|---|---|---|---|
| **Primary LLM** | Qwen3 or Gemma 4 (`4B`–`12B` Apache 2.0 checkpoints) | Apache 2.0 | Permissive; retain `LICENSE` and `NOTICE` files. Avoid custom-terms Gemma 3 / Qwen Max gated checkpoints as defaults. |
| **Secondary LLM** | Alternate Apache 2.0 family (`Gemma 4` / `Qwen3`) | Apache 2.0 | Provides diversity when primary model fails or degrades. |
| **Low-Resource Fallback** | `phi3:mini` | MIT | Retained for low-VRAM local environments (`<= 3 GB`). |
| **Embeddings** | `bge-m3` | MIT | Permissive multilingual `1024`-dim embeddings. |
| **Speech-to-Text** | `faster-whisper` (MIT) + Whisper weights (MIT) | MIT | Permissive; replaces `openai-whisper` import-time load with worker execution + timestamps. |
| **Diarization (Class B)** | `pyannote` community-1 (`pyannote.audio` 4.x) | CC-BY-4.0 (HF gated repo) | Attribution required in `NOTICE`; fetch at build/pre-stage time only (`HF_TOKEN` never baked into layers). |
| **Inference Runtime** | Ollama | MIT | Must remain private (no unauthenticated public exposure). |

## Alternatives Considered

- **Direct `subprocess` calls to `ollama` CLI:** Unportable across OS/containers, hangs indefinitely without stream/HTTP timeouts, and cannot report generation health cleanly.
- **Cloud-first proprietary LLM APIs:** Violates free-first local development and privacy-first customer audio guarantees.

## Consequences

- Automated CI runs mock HTTP adapters without GPU or live quota consumption, while manual staging evaluations benchmark real Gemini and local Ollama models.
- Live AI endpoints (`assistant`, `copilot`, `conversations/{id}/analyze`) follow the fail-closed provider chain (`Gemini Primary -> Gemini Secondary -> Optional Ollama Fallback -> HTTP 503 Unavailable`) and never fabricate canned text as an AI response (`PR #197`); UI demos without live providers remain explicitly isolated on read-only `/demo` (`DemoStatusBanner` reports `"AI unavailable"` honestly).

## Security Considerations

- `OLLAMA_BASE_URL` is allow-listed to private/loopback network targets; customer transcripts and retrieved documents are wrapped in untrusted-data delimiters; `ai_usage_logs` records metadata only (no prompt text by default).

## Linked Backlog Issues

- [`CNV-023` (#37)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/37) — LLM adapter interface and Ollama HTTP adapter
- [`CNV-024` (#38)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/38) — Model router, secondary model, deterministic fallback
- [`CNV-025` (#40)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/40) — Output schemas, prompts and injection guards
- [`CNV-026` (#42)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/42) — Speech pipeline: validation, normalisation, transcription
- [`CNV-028` (#46)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/46) — Conversation analysis pipeline
- [`CNV-029` (#48)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/48) — Sales Copilot service
- [`CNV-030` (#51)](https://github.com/mitali2701/Real_time_sales_call_ai/issues/51) — Automatic diarization engine
- Full index: [`docs/BACKLOG.md`](../BACKLOG.md)
