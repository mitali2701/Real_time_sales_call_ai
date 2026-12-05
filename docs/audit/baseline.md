# CONVORA AI — Repository Baseline Audit (`CNV-001`)

> **Issue:** [`#1` — `[CNV-001] Resolve repository baseline`](https://github.com/mitali2701/Real_time_sales_call_ai/issues/1)  
> **Milestone:** M0 Foundation | **Priority:** `P0` | **Class:** `A`  
> **Authoritative References:** [`AGENTS.md`](../../AGENTS.md), [`IMPLEMENTATION_REFERENCE.md`](../blueprint/IMPLEMENTATION_REFERENCE.md), [`CONVORA_AI_Blueprint.md`](../blueprint/CONVORA_AI_Blueprint.md) (Sections 1, 2, 5.4, 15–17), [`d01_system.mmd`](../blueprint/diagrams/d01_system.mmd), [`d02_fe_be.mmd`](../blueprint/diagrams/d02_fe_be.mmd), [`d15_security.mmd`](../blueprint/diagrams/d15_security.mmd), [`d16_cicd.mmd`](../blueprint/diagrams/d16_cicd.mmd)  
> **Audit Date:** 2026-12-05

---

## 1. Repository Baseline & Commit Hashes

| Attribute | `CONVORA_AI` (Canonical Repository) | Local `SalesAI` (Comparison Reference) |
|---|---|---|
| **Local Path** | `C:\Users\ASUS\Documents\GitHub\CONVORA_AI` | `C:\Users\ASUS\Documents\GitHub\SalesAI` |
| **Remote (`origin`)** | `https://github.com/mitali2701/Real_time_sales_call_ai.git` | `https://github.com/mitali2701/RealTime-Sales-Copilot.git` |
| **Main / Current HEAD** | `main` @ `dc77834b70336cd434b7b79776c215f00cd97c43` (PR #105 merge) | `feat/s3-advanced-ai-rag` @ `3e25cd3731c4b0e8491a5f884baf05c80e7067ce` |
| **Prior Milestones on `main`** | `168616f` (PR #103 foundation docs merge), `7ccfd13` (pre-foundation prototype baseline) | `origin/feat/sprint-1` @ `c25210e2e8a3772cbbedcf2d49bf1a308a4f3e40` (PR #1) |
| **Other Remote Branches** | `origin/docs/convora-project-foundation` (`d967ab9`), `origin/docs/blueprint-reference` (`0166b6c`) | `origin/feat/s1-backend-ai` (`6ceeb40`), `origin/feat/s2-realtime-call` (`3e25cd3`), `origin/backup/sprint-1-before-cleanup` (`9f81012`) |

> **PR History Clarification:** PR #103 (`168616f`) merged `docs/convora-project-foundation` (`d967ab9`) into `main`, which closed duplicate PR #104 unmerged. PR #105 (`dc77834`) merged `docs/blueprint-reference` (`0166b6c`) into `main`.

---

## 2. Existing Modules & Architecture (`CONVORA_AI` @ `dc77834`)

```text
CONVORA_AI/
├── .github/                  # CODEOWNERS, CONTRIBUTING.md, PULL_REQUEST_TEMPLATE.md, ISSUE_TEMPLATE/*
├── Agile documentations/     # Agile_Template_v0.1.xlsx, Defect_Tracker Template_v0.1.xlsx, Unit_Test_Plan_v0.1.xlsx
├── codebase/                 # 8 flat Python files (~180 lines) + requirements.txt
│   ├── app.py                # 71 lines — Streamlit UI (fails on import)
│   ├── audio_utils.py        #  7 lines — raw file write to audio/<name>
│   ├── mic_recorder.py       #  8 lines — sounddevice 5s server-mic capture to audio/temp.wav
│   ├── ollama_sales_engine.py# 34 lines — subprocess call to hardcoded Windows ollama.exe
│   ├── prompt_templates.py   # 25 lines — monolithic JSON prompt with raw interpolation
│   ├── report_generator.py   #  5 lines — unused chat concatenator
│   ├── report_utils.py       # 20 lines — unused text report writer with mismatched keys
│   ├── whisper_stt.py        #  7 lines — import-time whisper.load_model("base")
│   └── requirements.txt      #  6 unpinned packages (identical to root requirements.txt)
├── docs/                     # ARCHITECTURE.md, BACKLOG.md, DEVELOPMENT_SETUP.md, PROJECT_STATUS.md, ROADMAP.md
│   └── blueprint/            # CONVORA_AI_Blueprint.{md,pdf}, IMPLEMENTATION_REFERENCE.md, issues.json, diagrams/*
├── scripts/
│   └── update_project_status.py  # 249 lines — GitHub status sync script via gh CLI
├── AGENTS.md, LICENSE, README.md, requirements.txt
```

- **Current Runtime Topology:** Single-process Streamlit script (`codebase/app.py`) intended to call local `openai-whisper` and local `ollama.exe` via `subprocess.run`, storing messages only in `st.session_state.chat`. No FastAPI backend, background worker, database, authentication, or React SPA exists in `CONVORA_AI`.

---

## 3. Baseline Audit Across Blueprint Areas (Phase 3)

Classification key: **Implemented and verified** | **Partially implemented** | **Missing** | **Broken** | **Not verified**

| # | Audit Area | Classification | Verified Evidence & Observations |
|---|---|---|---|
| 1 | **Frontend & User Interface** | **Broken** | Only `codebase/app.py` (71 lines, Streamlit) exists; fails on import (`ModuleNotFoundError`). Uses 8 `unsafe_allow_html=True` sinks on unescaped transcript/LLM text (`app.py:46-71`). Planned React + TS + Vite SPA (`apps/web/`, Blueprint Sec. 7) is **Missing**. |
| 2 | **Backend & API Architecture** | **Missing** | No FastAPI app, routers (`/api/v1/*`), dependencies, repositories, or `SKIP LOCKED` job worker (`apps/api/`, Blueprint Sec. 6, `d02_fe_be.mmd`). All logic is synchronous inside Streamlit. |
| 3 | **Application Startup & Runtime** | **Broken** | Running `import app` with `codebase/` on `sys.path` fails immediately (`ModuleNotFoundError: No module named 'streamlit'` in global Python `3.13.17`, and `app.py:2-5` imports absent `stt`, `utils`, `nlp` packages [F1]). `audio/` is never created [F2]. No `.venv` or `.gitignore` exists in repo. |
| 4 | **Speech-to-Text & Audio Processing** | **Broken** | `codebase/whisper_stt.py` loads `openai-whisper` `"base"` at import time (no timestamps, VAD, or `faster-whisper`); `mic_recorder.py` records server mic via `sounddevice` (not browser `MediaRecorder`); `audio_utils.py` fails without `audio/`. Actual Whisper execution is **Not verified** (packages absent from global Python). `ffmpeg` `8.0.1` is present on `PATH`. |
| 5 | **AI / LLM Integration** | **Broken** | `codebase/ollama_sales_engine.py` imports absent `ai_reasoning.prompt_templates` [F1], hardcodes `C:\Users\ASUS\AppData\Local\Programs\Ollama\ollama.exe` (`Test-Path` = `False`, `ollama` absent from `PATH`) [F6], has no timeout, and hides all errors behind bare `except:` [F7]. No HTTP `LLMAdapter`, secondary model, or circuit breaker exists (Blueprint Sec. 9). |
| 6 | **Conversation Processing & Intelligence** | **Partially implemented** | `prompt_templates.py` defines the v1 JSON schema (`sentiment`, `intent`, `entities`, `ai_reply`, `next_questions`, `objection_handling`, `product_recommendation`), and `ollama_sales_engine.py` slices `{...}` with a static fallback. `report_generator.py` and `report_utils.py` are dead code with mismatched keys (`next_question`/`auto_reply`) [F11]. Grounded RAG, conversation history, and diarization are **Missing**. |
| 7 | **Database & Data Models** | **Missing** | No PostgreSQL 16, `pgvector`, SQLAlchemy models, or Alembic migrations (`d14a_er_core.mmd`, `d14b_er_ops.mmd`, Blueprint Sec. 11). `st.session_state` is ephemeral [F14]. |
| 8 | **Authentication & Authorization** | **Missing** | No registration, Argon2id hashing, HttpOnly server-side sessions, CSRF tokens, password reset, rate limiting, TOTP MFA, or RBAC permission matrix (Blueprint Sec. 6.3, 12.2–12.3, `d04_auth.mmd`). |
| 9 | **Multi-Tenant Architecture** | **Missing** | No `org_id` columns, composite tenant FKs, transaction-local `app.org_id` context, or PostgreSQL Row-Level Security policies (Blueprint Sec. 11.2, 12.4, `d05_tenant.mmd`). |
| 10 | **CRM & Business Workflows** | **Missing** | No industry templates, onboarding wizard, products/offers catalog, knowledge base ingestion/RAG (`d09_rag.mmd`), CRM customers/leads/tasks (`d12_crm.mmd`), support tickets, Customer Assistant console (`d10_assistant.mmd`), real analytics, or approval-gated automations (`d13_automation.mmd`). |
| 11 | **Configuration & Environment Variables** | **Missing** | Model name (`phi3:mini`) and Windows executable path are hardcoded constants (`ollama_sales_engine.py:4-5`). No `.env.example`, Pydantic settings, or `.gitignore` exists. |
| 12 | **Security & Privacy** | **Broken** | Active prototype defects: HTML injection (`unsafe_allow_html=True` x8) [F4], prompt injection via raw string interpolation [F5], unsanitized upload filename path join [F3], bare `except:` [F7], and no consent gate, retention policy, or audit log [F15] (`d15_security.mmd`). On GitHub, `secret_scanning` and `secret_scanning_push_protection` are `enabled`, whereas `dependabot_security_updates` is `disabled`, `main` is unprotected (`protected: false`, `rulesets: []`), and no `dev` branch exists. |
| 13 | **Testing & CI/CD** | **Missing** | Zero automated tests (`pytest` absent; `Unit_Test_Plan_v0.1.xlsx` is a manual spreadsheet of 15 cases) and zero `.github/workflows/*` pipelines (`d16_cicd.mmd`). **Exception (Verified):** `scripts/update_project_status.py` and all 8 `codebase/*.py` files pass `python -m py_compile` and AST parsing. |
| 14 | **Deployment Readiness** | **Missing** | No `Dockerfile`, `infra/docker-compose.yml`, `/health` or `/ready` endpoints, pinned lockfiles (`requirements.txt` has 6 unpinned packages), or Render/Cloudflare/Neon deployment config (Blueprint Sec. 14, `d17_deploy.mmd`). |

---

## 4. Working vs. Broken Functionality & Verification Evidence

### Verified Checks Executed This Session (2026-12-05)
1. **Syntax & AST Import Audit (`python -m py_compile` + `ast.parse`):**
   - **Passed (`exit 0`):** All 8 `codebase/*.py` files and `scripts/update_project_status.py` parse and compile cleanly.
   - **AST Imports Found:** `codebase/app.py` imports `stt.whisper_stt`, `utils.mic_recorder`, `utils.audio_utils`, `nlp.ollama_sales_engine`; `codebase/ollama_sales_engine.py` imports `ai_reasoning.prompt_templates`. None of those 4 package directories exist under `codebase/`.
2. **Runtime Startup Check (`python -c "import sys; sys.path.insert(0, 'codebase'); import app"`):**
   - **Failed (`exit 1`):** `ModuleNotFoundError: No module named 'streamlit'`. Global Python (`3.13.17`) has only `lxml`, `pip`, `pypdf`, `python-docx`, `pywin32`, `typing_extensions` installed; even inside a venv with `requirements.txt`, startup fails at line 2 on missing `stt` package (`CNV-003`).
3. **System Tooling Checks:**
   - `ffmpeg -version`: `ffmpeg version 8.0.1-essentials_build-www.gyan.dev` (present).
   - `ollama --version`: command not found; `C:\Users\ASUS\AppData\Local\Programs\Ollama\ollama.exe` does not exist (`False`).
   - `Agile documentations/*.xlsx`: Verified sheet structure via XML inspection (`Agile_Template_v0.1.xlsx`, `Defect_Tracker Template_v0.1.xlsx`, `Unit_Test_Plan_v0.1.xlsx`).
4. **Governance & Tracking Automation:**
   - GitHub Issues (`#1`–`#88`, 48 issues), Milestones (`M0`–`M6`, 7 milestones), and 47 labels exist on GitHub; PR #103 (`168616f`) and PR #105 (`dc77834`) merged cleanly into `main`. `scripts/update_project_status.py` compiles (`py_compile` exit `0`).

---

## 5. Comparison with Local `SalesAI` (`C:\Users\ASUS\Documents\GitHub\SalesAI`)

### 5.1 SHA-256 Prototype Comparison
All 9 files in `CONVORA_AI/codebase/` are **byte-for-byte identical** to the nested prototype files in `SalesAI` (`mitali2701/RealTime-Sales-Copilot`):

| `CONVORA_AI` Path | `SalesAI` Path | Size | SHA-256 (prefix) | Status |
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

**Provenance Conclusion:** `SalesAI` retains the original nested directory structure (`stt/`, `utils/`, `nlp/`, `ai_reasoning/`, `reports/`), proving `CONVORA_AI/codebase/` became broken when those files were uploaded flat via GitHub Web (`77f5ee3`).

### 5.2 Evaluation of `SalesAI`-Only Files
- **`SalesAI/backend/` (Sprint 1–2 FastAPI Prototype):** Implements FastAPI routes (`/api/v1/health`, `/transcribe`, `/analyze`, `/analyze-audio`, `/ws/call/{session_id}`), `STTService` (`faster-whisper`), optional `DiarizationService` (`pyannote.audio`), regex `mask_pii`, Redis/in-memory `SessionService`, and `gemini_service.py` (`google-genai` `gemini-3.5-flash`).
  - **Verified Defects in `SalesAI/backend/`:** `config.py` declares `ai_provider="ollama"` yet `providers/sales_ai.py` calls Gemini unconditionally with an import-time `genai.Client(...)`; `transcribe.py` and `analyze_audio.py` instantiate `STTService()` at import time; `analyze_audio.py` forces `suffix=".mp3"`; `test_analyze_audio.py` hardcodes `C:\Users\ASUS\sales_call_ai\audio\9.mp3`; `test_health.py` is 0 bytes; zero database, auth, RBAC, RLS, consent, or RAG exists.
- **Empty `SalesAI` Directories:** `docs/`, `evaluation/`, `frontend/`, `sales_call_ai/`, and `.github/workflows/` contain no files.
- **Artifacts Excluded from Reuse:** `SalesAI/backend/.env` (uninspected local secrets), `backend/.venv-1/`, `audio/9.mp3`, `audio/temp.wav`, `reports/sales_call_report.txt`, `utils/llama_client.py`, `audio/audio_utils.py`, `Dockerfile`, and `docker-compose.yml`.

---

## 6. Blueprint Section 2.5 Discrepancy Table & Baseline Decision

### 6.1 Updated Discrepancy Table

| Claim / Artifact | Blueprint / Agile Source | Verified Repository Reality (`dc77834` + `SalesAI`) |
|---|---|---|
| Noise reduction + resampling fixed | Defect Tracker #1 | Absent in `CONVORA_AI/codebase/` and `SalesAI` root; not implemented. |
| Timestamp-based speaker diarization | Defect Tracker #3; Unit Tests 5–7 | Absent in `CONVORA_AI`. `SalesAI/backend/` has an optional `pyannote` stub requiring `HF_TOKEN` (returns `"unknown"` otherwise). |
| Conversation history context in prompt | Defect Tracker #8 | Absent; `prompt_templates.py` passes only single-turn `customer_text`. |
| Entity-based budget filtering | Defect Tracker #9 | Absent; no product catalogue or filtering exists. |
| PDF/CSV report download working | Defect Tracker #11 | Absent; `report_utils.py` writes hardcoded `call_report.txt` and is unused. |
| Ollama availability check & model check | Defect Tracker #12; Unit Test 13 | Absent; `ollama_sales_engine.py` uses bare `except:` and never lists models. |
| Live browser audio recording | Legacy `README` | `codebase/mic_recorder.py` records server microphone via `sounddevice`. `SalesAI/backend/` adds a WebSocket stub for `.webm` chunks, with no frontend client (`frontend/` empty). |
| Whisper / Vosk STT | Legacy `README` | `openai-whisper` only in `CONVORA_AI` (`faster-whisper` in `SalesAI/backend/`); no Vosk anywhere. |
| Agile Backlog completion statuses | `Agile_Template_v0.1.xlsx` | Claims "In Progress"/"Completed" tasks not backed by `CONVORA_AI` source. |

### 6.2 Recorded Section 2.5 Decision

**Decision: Option (b) — `mitali2701/Real_time_sales_call_ai` (`CONVORA_AI`) is confirmed as the canonical baseline repository; the legacy Agile status claims are aspirational, and unimplemented capabilities will be built cleanly in the CONVORA AI target architecture (`CNV-001`–`CNV-048`) rather than bulk-importing `SalesAI`.**

**Rationale & Reuse Policy:**
1. Every line of the original Streamlit prototype already exists verbatim in `CONVORA_AI/codebase/`. `CNV-003` only needs to reorganize `CONVORA_AI`'s own flat files into `stt/`, `utils/`, `nlp/`, `ai_reasoning/`, `reports/` and create `audio/` safely at runtime.
2. `SalesAI/backend/` lacks PostgreSQL, `pgvector`, RLS, auth, RBAC, consent gates, industry templates, and Ollama routing (coupling directly to Gemini instead). Bulk-copying it would contradict Blueprint Decisions D1–D8.
3. Selected patterns from `SalesAI/backend/` (such as regex `pii_service.py` or `faster-whisper` temp-file cleanup in `stt_service.py`) may be referenced selectively during `M3` (`CNV-026`, `CNV-028`) via issue-scoped PRs, never copied blindly.

---

## 7. Security & Technical Risks Summary

- **Immediate Blockers (M0):** F1 (missing internal packages prevent startup), F2 (`audio/` missing), F13 (`ffmpeg` dependency undocumented in `requirements.txt` — present locally, needed on fresh installs), unprotected `main` & missing `dev` branch.
- **High-Severity Prototype Security/Logic Risks (freeze in `CNV-004`, remediate in M1–M5):** F3 (unsanitized upload filenames), F4 (8 `unsafe_allow_html=True` XSS sinks), F5 (prompt injection), F6 (hardcoded Windows `ollama.exe` path & no subprocess timeout), F10 (hardcoded `"customer"` speaker), F12 (unconstrained hallucinated product recommendations), F14 (no persistence), F15 (no consent, retention, auth, or tenant isolation).
- **Medium-Severity Risks:** F7 (bare `except:` masking failures), F8 (unvalidated JSON substring slicing), F9 (Streamlit rerun re-transcription), F11 (dead/mismatched report utilities).

---

## 8. Recommended Implementation Order & Blockers

1. **Completed Setup:** PR #103 (foundation docs/templates) & PR #105 (`AGENTS.md`, `docs/blueprint/*`).
2. **Active (`CNV-001`):** Merge this baseline audit (`docs/audit/baseline.md`).
3. **Next (`CNV-002`):** Create `dev`, enable branch protection/rulesets on `main` and `dev`, enable `dependabot_security_updates` (note: `secret_scanning` and `secret_scanning_push_protection` are already verified `enabled`), and verify direct push to `main` fails.
4. **Then Sequential M0 Chain:** `CNV-003` (runnable prototype without behavior change) → `CNV-004` (`pytest` characterization suite + `xfail` for F3–F11) → `CNV-005` (`git mv codebase legacy/streamlit_prototype`, `apps/api`, `apps/web`, `infra` skeletons) → `CNV-006` (CI & security workflows) → `CNV-007` (PostgreSQL + `pgvector` + Alembic core) → `CNV-008` (ADRs 001–006) → Milestones `M1`–`M6`.

### Exact Blockers, Dependencies & Governance Conflict Note
- **Governance / PR Target Conflict (`CNV-001` DoD vs. Repository State):** Issue `#1`'s Definition of Done states *"Merged by pull request into `dev` with all required checks green and at least one review"*. However, `dev` does **not** exist yet (`dev` creation is scoped to `CNV-002`, `#2`), and no CI workflows exist yet (`CNV-006`, `#8`). Per `AGENTS.md` conflict-resolution rules and `CNV-001` task instructions, this conflict is documented here explicitly and the `CNV-001` PR targets `main` directly (without self-approving or merging).
- **Project Board Scope:** `gh auth status` currently has scopes `gist`, `read:org`, `repo` (missing `project`, `read:project` for Project v2 Board updates); GitHub Issues & Milestones remain the active tracking source of truth.
- **Local Prototype Runtime Blockers:** Global Python lacks `requirements.txt` packages (`streamlit`, `openai-whisper`, `torch`, `sounddevice`, `scipy`, `numpy`), and local `ollama` is not installed (`CNV-003`/`CNV-004` will handle clean setup and mocked tests).
