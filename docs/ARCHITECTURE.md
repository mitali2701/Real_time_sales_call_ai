# CONVORA AI — System Architecture

> **Project:** CONVORA AI (*Every Conversation. Smarter Decisions.*)  
> **Repository:** `mitali2701/Real_time_sales_call_ai`  
> **Audit Baseline:** Commit `7ccfd13` on `main` (inspected 2026-12-05)

This document strictly separates the **Current Verified Architecture** (what actually exists in the repository today) from the **Target Planned Architecture** (from `CONVORA_AI_Blueprint.md`, tracked in `CNV-001` through `CNV-048`).

---

## 1. Current Architecture (Verified Baseline)

The repository currently contains a minimal single-user Streamlit prototype of ~180 lines across 8 Python files inside `codebase/`, plus 3 Agile Excel spreadsheets in `Agile documentations/`.

```
+-------------------------------------------------------------------+
|  codebase/app.py (Streamlit UI - currently fails on import [F1])  |
+-------------------------------------------------------------------+
         |                      |                       |
         v                      v                       v
  [stt.whisper_stt]    [utils.mic_recorder /     [nlp.ollama_sales_engine]
  (missing pkg; flat    utils.audio_utils]        (missing pkg; flat file
   whisper_stt.py)      (missing pkg; flat         ollama_sales_engine.py)
                         files; no audio/ dir)            |
                                                          v
                                            [ai_reasoning.prompt_templates]
                                            (missing pkg; flat file
                                             prompt_templates.py)
                                                          |
                                                          v
                                            Local subprocess:
                                            C:\Users\ASUS\...\ollama.exe
                                            run phi3:mini
```

### 1.1 Frontend (Current)
- **Framework:** Streamlit (`codebase/app.py`, 71 lines).
- **UI State:** Stored exclusively in `st.session_state.chat` (in-memory per browser session; lost on refresh).
- **Capabilities in code:** File uploader (`wav`, `mp3`), 5-second recording trigger button, transcript/NLP display, AI suggestion cards, and conversation history display.
- **Known UI Defects:**
  - `st.markdown(..., unsafe_allow_html=True)` is used 8 times in `codebase/app.py` with unescaped transcript and LLM text (XSS / HTML injection risk).
  - Re-runs full transcription and analysis on Streamlit UI reruns while `audio_path` remains populated.
  - `codebase/report_generator.py` and `codebase/report_utils.py` are never imported or exposed in the UI.

### 1.2 Backend (Current)
- **Status:** No dedicated API server, REST endpoints, or background worker exist.
- All execution happens synchronously inside the Streamlit script process.
- **Blocking Import Defect (F1):** `codebase/app.py` imports `stt.whisper_stt`, `utils.mic_recorder`, `utils.audio_utils`, and `nlp.ollama_sales_engine`, and `codebase/ollama_sales_engine.py` imports `ai_reasoning.prompt_templates`. None of those subdirectories/packages exist; all files reside flat inside `codebase/`.

### 1.3 AI Processing (Current)
- **Engine:** `codebase/ollama_sales_engine.py` (34 lines) calls local Ollama via `subprocess.run([OLLAMA_PATH, "run", "phi3:mini"], ...)` with a hardcoded Windows user path (`C:\Users\ASUS\AppData\Local\Programs\Ollama\ollama.exe`) and no timeout.
- **Prompting:** `codebase/prompt_templates.py` (25 lines) interpolates raw `customer_text` directly into a single prompt requesting JSON (`sentiment`, `intent`, `entities`, `ai_reply`, `next_questions`, `objection_handling`, `product_recommendation`).
- **Parsing & Error Handling:** Extracts substring between the first `{` and last `}`, with a bare `except:` returning a static fallback dictionary. No Pydantic schema validation, no RAG, no product catalogue grounding, and no conversation history context.

### 1.4 Speech Pipeline (Current)
- **STT:** `codebase/whisper_stt.py` (7 lines) runs `whisper.load_model("base")` at module import time and returns `model.transcribe(audio_path)["text"].strip()` (no timestamps or word segments).
- **Audio Capture:** `codebase/mic_recorder.py` (8 lines) uses `sounddevice.rec` + `scipy.io.wavfile.write` to record 5 seconds from the **server machine's microphone** (not browser audio) to `audio/temp.wav`.
- **Upload Storage:** `codebase/audio_utils.py` (7 lines) writes uploaded files directly to `audio/<uploaded_file.name>` without creating the `audio/` directory (`FileNotFoundError` on clean clone) and without filename sanitization or size/type validation.
- **Not Implemented Despite README Claims:** Speaker diarization, Vosk STT, browser-side recording, audio noise reduction/resampling, and PDF/CSV report downloads.

### 1.5 Data Storage (Current)
- **Database:** None.
- **Persistence:** None beyond temporary local files (`audio/` and unused `report_utils.py` writing `call_report.txt`).

### 1.6 Authentication & Tenancy (Current)
- **Authentication:** None.
- **Authorization / Multi-tenancy:** None.
- **Consent / Privacy Controls:** None.

### 1.7 API Integrations & Deployment (Current)
- **External Integrations:** None (local `ollama.exe` subprocess only).
- **CI/CD & Containers:** None (no `.github/workflows/`, no `Dockerfile`, no `docker-compose.yml`).
- **Tests:** None (only a manual spreadsheet `Agile documentations/Unit_Test_Plan_v0.1.xlsx`).

### 1.8 Summary of Existing Architecture Limitations
1. **Unrunnable baseline:** Unresolved internal package imports (`stt`, `utils`, `nlp`, `ai_reasoning`) prevent startup (`CNV-003`).
2. **Hardcoded local environment assumptions:** Hardcoded Windows path to `ollama.exe` and missing `audio/` directory creation.
3. **Security defects:** Unescaped HTML rendering (`unsafe_allow_html=True`), unsanitized upload paths, direct prompt interpolation (prompt injection), missing subprocess timeouts, and silent bare `except:`.
4. **No persistence, auth, consent, or multi-tenancy:** Single-user ephemeral prototype unsuitable for business or multi-tenant deployment.
5. **Unverified claims & dead code:** `report_generator.py` and `report_utils.py` are dead code with mismatched dictionary keys (`next_question` vs `next_questions`, `auto_reply` vs `ai_reply`).

---

## 2. Target Architecture (Planned — Blueprint Roadmap)

The target architecture transforms the repository via a **strangler migration** (`CNV-001` to `CNV-048`), keeping the legacy prototype under `legacy/streamlit_prototype/` until feature parity is achieved.

```
[React + TS + Vite SPA (apps/web)]
        |  HTTPS (HttpOnly session cookies + CSRF)
        v
[FastAPI Modular Monolith (apps/api)] <---> [Background Worker (SKIP LOCKED)]
   |           |               |                    |
   |           |               +---> [faster-whisper + ffmpeg (+ optional pyannote)]
   |           +-------------------> [LLM Router: Ollama HTTP -> Fallback -> Escalate]
   v
[PostgreSQL 16+ with pgvector 0.8.0+ & Row-Level Security (org_id)]
```

### 2.1 Planned Component Stack
| Layer | Planned Technology | Milestone |
|---|---|---|
| **Frontend** | React, TypeScript, Vite, Tailwind CSS, React Router, TanStack Query, React Hook Form, Zod, Recharts (`apps/web/`) | M1–M4 |
| **Backend API** | FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic (`apps/api/`) | M0–M1 |
| **Worker / Queue** | Python worker polling PostgreSQL job table with `FOR UPDATE SKIP LOCKED` | M2–M3 |
| **Database & Vectors** | PostgreSQL 16+ with `pgvector` (1,024-dim HNSW + `tsvector` GIN hybrid retrieval) and Row-Level Security (`app.org_id`) | M0–M2 |
| **Auth & Security** | Argon2id password hashing, server-side HttpOnly session cookies, CSRF tokens, DB-backed rate limiter, append-only `audit_logs`, optional TOTP MFA | M1 |
| **Speech Pipeline** | Browser `MediaRecorder` chunked upload, content-sniffed validation, `ffmpeg` normalization, `faster-whisper` worker with timestamps, TTL temp cleanup, optional `pyannote` diarization | M3–M4 |
| **AI & Grounding** | `LLMAdapter` protocol, Ollama HTTP adapter with timeouts/health checks, circuit breaker & deterministic fallback, Pydantic output guards, catalogue/RAG grounded-or-silent policy | M3 |
| **Multi-Industry & CRM** | JSON-schema industry templates (10 seeded industries), products/offers, CRM (customers, leads, timeline, tasks), support tickets & human handoff | M2, M4, M5 |
| **Deployment (Demo)** | Docker Compose locally; Render (Free API/Worker), Cloudflare Pages (web), Neon (PostgreSQL + pgvector) | M6 |

For the step-by-step delivery plan across Milestones `M0`–`M6`, see [ROADMAP.md](ROADMAP.md) and [BACKLOG.md](BACKLOG.md).
