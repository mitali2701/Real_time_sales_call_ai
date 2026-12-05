# CONVORA AI — Repository Baseline Audit (`CNV-001`)

> **Task:** `CNV-001` — Resolve repository baseline ([Issue #1](https://github.com/mitali2701/Real_time_sales_call_ai/issues/1))  
> **Milestone:** M0 Foundation  
> **Audit Date:** 2026-12-05  
> **Auditor Scope:** Read-only comparison of `mitali2701/Real_time_sales_call_ai` (`CONVORA_AI`) and local `SalesAI` (`mitali2701/RealTime-Sales-Copilot`); no application behavior changed.

---

## 1. Repositories Compared

| Attribute | Repository A (Target / Canonical) | Repository B (Local `SalesAI`) |
|---|---|---|
| **Local Path** | `C:\Users\ASUS\Documents\GitHub\CONVORA_AI` | `C:\Users\ASUS\Documents\GitHub\SalesAI` |
| **Git Remote (`origin`)** | `https://github.com/mitali2701/Real_time_sales_call_ai.git` | `https://github.com/mitali2701/RealTime-Sales-Copilot.git` |
| **Checked Branch / HEAD** | `main` (`168616ff9c7b4fdc086748cd35e47658dd3d7e08`) | `feat/s3-advanced-ai-rag` (`3e25cd3731c4b0e8491a5f884baf05c80e7067ce`) |
| **Other Remote Heads** | `origin/docs/convora-project-foundation` (`d967ab9c47e7e9a72e3108d98cd5c596f1635bb4`) | `origin/feat/sprint-1` (`c25210e2e8a3772cbbedcf2d49bf1a308a4f3e40`), `origin/feat/s2-realtime-call` (`3e25cd3731c4b0e8491a5f884baf05c80e7067ce`), `origin/feat/s1-backend-ai` (`6ceeb4036e4e2a5f6d2ff705eba01bd08ec90815`), `origin/backup/sprint-1-before-cleanup` (`9f81012`) |
| **Working Tree State** | Clean | Clean |
| **PR History Note** | PR #103 merged `docs/convora-project-foundation` (`d967ab9`) into `main` (`168616f`) at `2026-12-05T14:36:41Z`; duplicate PR #104 from the exact same head/SHA was closed unmerged. | PR #1 merged `feat/s2-realtime-call` into `feat/sprint-1` (`c25210e`). |

---

## 2. Commit Histories & Provenance

- **`CONVORA_AI` (`mitali2701/Real_time_sales_call_ai`):**
  - `168616f` — `Merge pull request #103 from mitali2701/docs/convora-project-foundation`
  - `d967ab9` — `docs: establish CONVORA AI project documentation, templates, and tracking (Refs #1, #2)`
  - `7ccfd13` / `e5c87db` — `Update README.md`
  - `cc69ca3` / `ec6c29d` / `77f5ee3` — `Add files via upload` (flat prototype files placed in `codebase/`)
  - `74d1c3e` .. `9c5db1c` — `Agile documentations/` spreadsheets uploaded
  - `LICENSE` — MIT License (`Copyright (c) 2025 mitali2701`)
- **`SalesAI` (`mitali2701/RealTime-Sales-Copilot`):**
  - `c25210e` — `Merge pull request #1 from mitali2701/feat/s2-realtime-call`
  - `3e25cd3` — `feat: complete sprint 2 realtime sales call pipeline`
  - `6ceeb40` — `feat: complete sprint 1 backend AI pipeline`
  - `28cb9c5` — `feat: complete sprint 1 AI analysis backend`
  - `51ddf12` — `feat: add transcription and sales analysis pipeline`
  - `82c9565` — `feat: add Gemini sales conversation analysis`
  - `9f81012` — `feat: complete sprint 1 sales call ai backend`

---

## 3. Source Structure & Hash Comparison

### 3.1 Legacy Streamlit Prototype (`CONVORA_AI/codebase/` vs `SalesAI` Root)

SHA-256 verification confirms that **all 9 prototype files in `CONVORA_AI/codebase/` are byte-for-byte identical** to the nested prototype files in `SalesAI`:

| `CONVORA_AI` Path | `SalesAI` Path | Size | SHA-256 (prefix) | Match Status |
|---|---|---:|---|---|
| `codebase/app.py` | `app.py` | 2,713 B | `db5df94cf857` | Exact match |
| `codebase/audio_utils.py` | `utils/audio_utils.py` | 197 B | `6f207a630c9b` | Exact match |
| `codebase/mic_recorder.py` | `utils/mic_recorder.py` | 263 B | `c8af42b544a3` | Exact match |
| `codebase/ollama_sales_engine.py` | `nlp/ollama_sales_engine.py` | 1,074 B | `c9bfdf502d09` | Exact match |
| `codebase/prompt_templates.py` | `ai_reasoning/prompt_templates.py` | 480 B | `50b0402ac219` | Exact match |
| `codebase/report_generator.py` | `reports/report_generator.py` | 181 B | `865735fdbfca` | Exact match |
| `codebase/report_utils.py` | `utils/report_utils.py` | 1,045 B | `fa9769b2b228` | Exact match |
| `codebase/whisper_stt.py` | `stt/whisper_stt.py` | 175 B | `74d02374e8f6` | Exact match |
| `codebase/requirements.txt` | `requirements.txt` | 61 B | `4b9228cdd058` | Exact match |

**Key Audit Finding:** `CONVORA_AI/codebase/app.py` imports `stt.whisper_stt`, `utils.mic_recorder`, `utils.audio_utils`, and `nlp.ollama_sales_engine`, while `CONVORA_AI/codebase/ollama_sales_engine.py` imports `ai_reasoning.prompt_templates`. Those package directories exist in `SalesAI` (`stt/`, `utils/`, `nlp/`, `ai_reasoning/`, `reports/`), proving that the files were flattened when uploaded into `CONVORA_AI/codebase/` (causing baseline defect **F1**).

### 3.2 Additional Files Present Only in `SalesAI`

| Category | Paths in `SalesAI` | Notes |
|---|---|---|
| **Extra root prototype utilities** | `utils/llama_client.py` (330 B), `audio/audio_utils.py` (747 B) | `llama_client.py` calls `ollama.chat(model="llama3")`; `audio/audio_utils.py` uses `tempfile.gettempdir()` + `soundfile`. Neither is imported by `app.py`. |
| **Local runtime artifacts** | `audio/9.mp3` (109,968 B), `audio/temp.wav` (882,058 B), `reports/sales_call_report.txt` (2,172 B) | Sample audio and generated report output; must **not** be committed to `CONVORA_AI`. |
| **Container stubs** | `Dockerfile` (317 B), `docker-compose.yml` (153 B), `.gitignore` (90 B) | Targets `SalesAI/backend` (`uvicorn app.main:app`). |
| **Sprint 1–2 FastAPI Backend** | `backend/app/main.py`, `core/config.py`, `ai/gemini_service.py`, `ai/providers/sales_ai.py`, `schemas/sales_analysis.py`, `api/v1/{analyze,analyze_audio,transcribe,websocket}.py`, `services/{audio_processing,diarization,pii,session,stt}_service.py`, `backend/requirements.txt`, `backend/.env.example`, `backend/.env` (uninspected secret file) | FastAPI backend built on `google-genai` (`gemini-3.5-flash`), `faster-whisper`, optional `pyannote.audio`, regex `mask_pii`, and `redis` with in-memory fallback. |
| **Backend Tests** | `backend/tests/test_{analyze,analyze_audio,analyze_validation,health,pii_service,sales_analysis,transcribe_errors,transcription,websocket}.py` | `test_health.py` is 0 bytes; `test_analyze_audio.py` hardcodes `C:\Users\ASUS\sales_call_ai\audio\9.mp3`; `test_analyze.py` hits live Gemini without mocking. |
| **Empty Placeholders** | `docs/`, `evaluation/`, `frontend/`, `sales_call_ai/`, `.github/workflows/` | All empty directories in `SalesAI`. |

### 3.3 Additional Files Present Only in `CONVORA_AI`

- **Planning & Governance (PR #103):** `.github/CODEOWNERS`, `.github/CONTRIBUTING.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/ISSUE_TEMPLATE/{bug_report,feature_request,task}.md`
- **Architecture & Backlog Docs:** `docs/ARCHITECTURE.md`, `docs/BACKLOG.md` (`CNV-001`–`CNV-048`), `docs/ROADMAP.md` (`M0`–`M6`), `docs/PROJECT_STATUS.md`, `docs/DEVELOPMENT_SETUP.md`
- **Automation:** `scripts/update_project_status.py`
- **Legacy Agile Artifacts:** `Agile documentations/{Agile_Template_v0.1,Defect_Tracker Template_v0.1,Unit_Test_Plan_v0.1}.xlsx`

---

## 4. Feature & Discrepancy Comparison

| Capability | `CONVORA_AI` (`main` @ `168616f`) | `SalesAI` (`feat/s3-advanced-ai-rag` @ `3e25cd3`) | Target CONVORA AI State (M0–M6) |
|---|---|---|---|
| **Streamlit Prototype UI** | Broken on import (**F1**: flat files vs package imports; **F2**: missing `audio/` dir) | Runnable in nested layout (`app.py`, `stt/`, `utils/`, `nlp/`, `ai_reasoning/`), still contains **F3–F11** (HTML injection, hardcoded `ollama.exe` path, no timeout, bare `except:`, unsanitized filenames) | Stabilize in `CNV-003` (`codebase/` -> packages + `audio/`), freeze with tests (`CNV-004`), move to `legacy/streamlit_prototype/` (`CNV-005`) |
| **FastAPI Backend API** | Not present | Sprint 1–2 prototype (`analyze`, `analyze-audio`, `transcribe`, `ws/call/{session_id}`, `health`) | Modular monolith `apps/api/` (`CNV-005` onward) with auth, tenancy, Postgres, and grounded AI |
| **LLM Integration** | `ollama_sales_engine.py` (`subprocess.run` to local `ollama.exe` with `phi3:mini`) | `gemini_service.py` (`google-genai`, `gemini-3.5-flash`) — `config.py` declares `ai_provider="ollama"` but `providers/sales_ai.py` routes to Gemini only | Local-first `LLMAdapter` (Ollama HTTP primary, secondary fallback, deterministic fallback) (`CNV-023`–`CNV-025`) |
| **Speech-to-Text** | `openai-whisper` `"base"` loaded at import time | Prototype uses `openai-whisper`; `backend/` uses `faster-whisper` (`WhisperModel("base", device="cpu", compute_type="int8")`) instantiated at router import | `faster-whisper` worker + `ffmpeg` normalization (`CNV-026`) |
| **Diarization & PII** | Not present | `DiarizationService` (`pyannote` if `HF_TOKEN` set, else `identify_speaker` returns `"unknown"`); `mask_pii` (regex for email, Indian mobile, 12-digit ID) | Consent gate + retention (`CNV-027`), optional diarization (`CNV-030`), full privacy/security controls |
| **Persistence, Auth & Multi-Tenancy** | None | Redis list with in-memory fallback (`SessionService`); **no** database, **no** auth, **no** RBAC, **no** multi-tenancy | PostgreSQL 16 + `pgvector` + RLS (`app.org_id`), Argon2id, HttpOnly sessions (`CNV-007`, `CNV-009`–`CNV-015`) |
| **Frontend SPA** | None | `frontend/` directory is empty | React + TypeScript + Vite SPA in `apps/web/` (`CNV-005`, `CNV-014`, M4) |
| **Automated Tests & CI** | None (only Excel test plan) | 9 test files in `backend/tests/` (`test_health.py` empty; `test_analyze_audio.py` has hardcoded machine path; `.github/workflows/` empty) | Characterization tests (`CNV-004`), CI + security gates (`CNV-006`), full test suites (`M1`–`M5`) |

---

## 5. Missing & Broken Modules Identified

### In `CONVORA_AI` (`codebase/`)
1. **F1 (Blocking Import Error):** Missing `stt/`, `utils/`, `nlp/`, `ai_reasoning/`, `reports/` packages (`codebase/*.py` files are flat).
2. **F2 (Runtime `FileNotFoundError`):** `audio/` directory is not created before writing uploads or `mic_recorder` WAV output.
3. **F3–F11 (Tracked for `CNV-004` characterization & later remediation):** Hardcoded `C:\Users\ASUS\AppData\Local\Programs\Ollama\ollama.exe`, missing subprocess timeout, bare `except:`, 8 `unsafe_allow_html=True` calls on unescaped text, prompt injection via raw interpolation, unsanitized upload filenames, eager `whisper.load_model("base")` at import, dead/mismatched `report_generator.py` & `report_utils.py`, and missing `.gitignore`.

### In `SalesAI` (`backend/`)
1. **Broken/Incomplete Provider Routing:** `config.py` defines `ai_provider = "ollama"`, `ollama_url`, `ollama_model`, yet `app/ai/providers/sales_ai.py` calls Gemini unconditionally (`genai.Client(api_key=settings.gemini_api_key)` instantiated at import time).
2. **Import-Time Side Effects:** `transcribe.py` and `analyze_audio.py` instantiate `STTService()` at module import, downloading/loading `faster-whisper` immediately on import.
3. **Hardcoded Machine Paths & Fragile Tests:** `test_analyze_audio.py` references `C:\Users\ASUS\sales_call_ai\audio\9.mp3`; `test_health.py` is 0 bytes; `analyze_audio.py` forces `suffix=".mp3"` regardless of actual upload format.
4. **Missing Core Platform Requirements:** No PostgreSQL persistence, no authentication/sessions/RBAC, no tenant isolation/RLS, no RAG knowledge base, no consent records, no React frontend, and no CI workflows.

---

## 6. Baseline Decision (Section 2.5 — Decision (a)/(b))

**Decision: Option (b) — `mitali2701/Real_time_sales_call_ai` (`CONVORA_AI`) is the canonical baseline repository; the CONVORA AI Agile/Blueprint backlog (`CNV-001`–`CNV-048`, `M0`–`M6`) is confirmed as the forward architectural plan, and `SalesAI` (`RealTime-Sales-Copilot`) will NOT be bulk-imported or used as the baseline.**

### Decision Rationale
1. **Governance & Tracking Continuity:** `CONVORA_AI` (`mitali2701/Real_time_sales_call_ai`) already owns all 48 tracked GitHub Issues (`CNV-001`–`CNV-048`), Milestones `M0`–`M6`, 47 labels, governance templates, MIT `LICENSE`, and `docs/` architecture/roadmap/backlog specifications.
2. **Prototype Parity Verified:** Every line of the original Streamlit prototype in `SalesAI` already exists verbatim in `CONVORA_AI/codebase/` (only flattened during upload). Restoring the package structure in `CNV-003` from `CONVORA_AI`'s own files preserves clean Git history without importing `SalesAI`'s unrelated Git history or unreviewed Sprint 1–2 code.
3. **Architectural Alignment:** `SalesAI/backend/` is a single-tenant, unauthenticated Gemini-coupled prototype lacking PostgreSQL, RLS, consent enforcement, industry templates, and hybrid RAG. Adopting it wholesale would conflict with CONVORA AI's local-first (`LLMAdapter`), multi-tenant, security-first M0–M6 architecture.
4. **Security Hygiene:** Keeping `CONVORA_AI` as the clean baseline avoids accidental exposure of `SalesAI/backend/.env`, local `.venv-1/`, sample audio recordings, or hardcoded paths.

---

## 7. File Reuse Recommendations

### Recommended for Restoration / Future Reference (Strictly via Reviewed Issues & PRs)
- **Immediate (`CNV-003` — within `CONVORA_AI` itself):** Reorganize `CONVORA_AI/codebase/` flat files into `stt/`, `utils/`, `nlp/`, `ai_reasoning/`, `reports/` matching the imports already written in `codebase/app.py` and `codebase/ollama_sales_engine.py`, without copying from `SalesAI`.
- **Selective Pattern Reference in Later Milestones (M3/M4 — do NOT copy blindly):**
  - `SalesAI/backend/app/schemas/sales_analysis.py` — reference field structure when designing `CNV-025` / `CNV-028` Pydantic schemas (aligned to `ConversationAnalysis` v1).
  - `SalesAI/backend/app/services/pii_service.py` — reference regex patterns if PII redaction is added in M3/M5 logging/transcript utilities.
  - `SalesAI/backend/app/services/stt_service.py` — reference `faster-whisper` temp-file cleanup pattern when building `CNV-026`.
  - `SalesAI/backend/app/services/diarization_service.py` — reference optional `pyannote` graceful degradation pattern for `CNV-030` (Class B).

### Recommended NOT to Reuse
- `SalesAI/backend/.env` — **Never inspect, copy, or commit** (local secrets).
- `SalesAI/backend/.venv-1/`, `.pytest_cache/` — local virtual environment and cache artifacts.
- `SalesAI/audio/9.mp3`, `SalesAI/audio/temp.wav`, `SalesAI/reports/sales_call_report.txt` — local sample media/output artifacts.
- `SalesAI/backend/app/ai/gemini_service.py` & `SalesAI/backend/app/ai/providers/sales_ai.py` — hardcoded Gemini-only client at import time; incompatible with CONVORA AI's local-first Ollama `LLMAdapter` (`CNV-023`/`CNV-024`).
- `SalesAI/backend/app/services/session_service.py` — ephemeral Redis/in-memory list store; replaced by PostgreSQL persistence with RLS (`CNV-007`, `CNV-012`, `CNV-031`).
- `SalesAI/backend/tests/test_analyze_audio.py` & `test_health.py` — hardcoded local `C:\Users\ASUS\...` path and empty stub.
- `SalesAI/utils/llama_client.py` & `SalesAI/audio/audio_utils.py` — unreferenced alternative stubs outside the committed `app.py` prototype.
- `SalesAI/Dockerfile` & `SalesAI/docker-compose.yml` — superseded by target `infra/` (`CNV-005`, `CNV-007`).

---

## 8. Risks & Unresolved Questions

1. **PR #103 vs. PR #104 Reference:** Repository history shows PR #103 merged `docs/convora-project-foundation` (`d967ab9`) into `main` (`168616f`), while duplicate PR #104 was closed unmerged. Downstream tracking should reference PR #103 / commit `168616f` accurately.
2. **`SalesAI` Empty Directories:** `docs/`, `evaluation/`, `frontend/`, and `sales_call_ai/` in `SalesAI` are empty; if any design assets or frontend mockups exist outside that folder on another machine, the owner should confirm before M1/M4 UI work begins.
3. **Definition of Done Dependency (`dev` branch & GitHub Auth):** `CNV-001` Issue #1 specifies merging by PR into `dev`, which requires `CNV-002` (`dev` branch creation and protection) and authenticated Git/GitHub CLI access to push and open the PR.
4. **Audio/Media Gitignore:** Before running `CNV-003` locally, `.gitignore` must exclude `audio/`, `reports/`, `.venv/`, and `.env` so test recordings are never staged accidentally.
