# CONVORA AI

**Every Conversation. Smarter Decisions.**

> **Repository:** [`mitali2701/Real_time_sales_call_ai`](https://github.com/mitali2701/Real_time_sales_call_ai)  
> **Project Status:** Pre-implementation Foundation & Tracking Setup (Baseline Prototype Audit Complete)  
> **License:** [MIT License](LICENSE) (Copyright (c) 2025 mitali2701)

---

## Overview

**CONVORA AI** is the evolution of `Real_time_sales_call_ai` from a single-user Streamlit sales-call prototype into a multi-industry, multi-tenant AI platform for customer conversations, sales intelligence, customer support, light CRM, analytics, and human-approved workflow automation.

> **Honest Baseline Notice:** The original single-user Python/Streamlit prototype has been moved with history preserved to [`legacy/streamlit_prototype/`](legacy/streamlit_prototype) (`CNV-005`), alongside M0 skeletons for [`apps/api/`](apps/api), [`apps/web/`](apps/web), [`infra/`](infra), and [`docs/`](docs). Database migrations (`CNV-007`), full CI/security gates (`CNV-006`), multi-tenancy, authentication, RAG knowledge base, and CRM workflows are **scheduled in subsequent PRs/milestones** and are **not yet implemented**.

---

## Problem Statement

Sales and customer-facing teams lose deal context, miss customer objections, and give inconsistent answers across calls because:
1. Live or recorded customer calls are rarely transcribed, structured, and linked to CRM records in real time.
2. Generic LLM responses without product catalogue or policy grounding risk hallucinating prices, availability, or terms.
3. Single-user prototypes lack tenant isolation, consent enforcement, audit logs, and role-based access control required for real business teams.

---

## Project Objectives

1. **Preserve & Stabilize the Existing Sales-Call Prototype:** Fix baseline import/runtime issues (`CNV-003`), capture characterization tests (`CNV-004`), and retain the sales-call workflow during strangler migration.
2. **Multi-Tenant, Security-First Foundation:** Introduce FastAPI, PostgreSQL 16+ with `pgvector` and Row-Level Security (RLS), Argon2id authentication, server-side sessions, RBAC, consent gates, and append-only audit logs.
3. **Grounded Local-First AI:** Route inference through a local-first `LLMAdapter` (Ollama primary, secondary model, deterministic fallback) grounded strictly in database catalogues and hybrid RAG retrieval.
4. **Configuration-Driven Multi-Industry Platform:** Support multiple industries through data-driven templates rather than code forks.

---

## Target Industries

Planned configuration-driven templates (Milestone M2 / M5):
- **Primary Full Templates (v0.1.0):** General Sales & Customer Support, Automotive & Car Showrooms, Mobile & Electronics Retail
- **Seeded Templates:** E-commerce, Education & Institutes, Real Estate, Healthcare Administration *(requires compliance review before real data)*, Travel & Hospitality, Banking & Financial Customer Support *(requires compliance review before real data)*, B2B Services

---

## Existing Features vs. Planned Features

The table below reflects the **verified audit of the repository** (`main` @ `7ccfd13`):

| Capability | Classification | Actual Repository State |
|---|---|---|
| Streamlit UI layout & chat session state | **Runnable (Legacy Baseline UI)** | [`legacy/streamlit_prototype/app.py`](legacy/streamlit_prototype/app.py) resolves internal imports (`stt`, `utils`, `nlp`) and creates `audio/` at runtime; still has 8 `unsafe_allow_html=True` sinks (`F4`) and rerun re-transcription (`F9`). |
| Audio file upload (`WAV`/`MP3`) | **Partially Implemented (Legacy)** | [`legacy/streamlit_prototype/utils/audio_utils.py`](legacy/streamlit_prototype/utils/audio_utils.py) creates `audio/` automatically before saving `audio/<filename>`; lacks filename sanitization and content validation (`F3`). |
| Audio recording | **Partially Implemented (Legacy Server Mic)** | [`legacy/streamlit_prototype/utils/mic_recorder.py`](legacy/streamlit_prototype/utils/mic_recorder.py) creates `audio/` if missing and records 5s via `sounddevice` (server host mic, not browser audio). |
| Speech-to-Text (Whisper) | **Partially Implemented (Legacy)** | [`legacy/streamlit_prototype/stt/whisper_stt.py`](legacy/streamlit_prototype/stt/whisper_stt.py) resolves `openai-whisper` `"base"` at import time; no timestamps or VAD. |
| Ollama LLM sales analysis & prompt | **Partially Implemented (Legacy Windows Path)** | [`legacy/streamlit_prototype/nlp/ollama_sales_engine.py`](legacy/streamlit_prototype/nlp/ollama_sales_engine.py) resolves [`legacy/streamlit_prototype/ai_reasoning/prompt_templates.py`](legacy/streamlit_prototype/ai_reasoning/prompt_templates.py), still hardcodes a local Windows `ollama.exe` path (`F6`), has no timeout, and uses bare `except:` (`F7`). |
| Conversation summary & text report | **Partially Implemented (Legacy Unused)** | [`legacy/streamlit_prototype/report_generator.py`](legacy/streamlit_prototype/report_generator.py) and [`legacy/streamlit_prototype/utils/report_utils.py`](legacy/streamlit_prototype/utils/report_utils.py) are never imported by `app.py` and have mismatched JSON keys (`F11`). |
| Speaker diarization, Vosk STT, PDF/CSV export | **Planned / Not Implemented** | Mentioned in legacy README/Agile spreadsheets; absent from source code. |
| Multi-tenant auth, RBAC, PostgreSQL + pgvector | **Planned / Not Implemented** | Scheduled in Milestones M0–M1. |
| Industry templates, onboarding, Knowledge RAG | **Planned / Not Implemented** | Scheduled in Milestone M2. |
| Browser recording, Sales Copilot, CRM, Support, Analytics | **Planned / Not Implemented** | Scheduled in Milestones M3–M5. |

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full audit and target design.

---

## System Architecture Overview

- **Current State:** Runnable legacy Streamlit script ([`legacy/streamlit_prototype/app.py`](legacy/streamlit_prototype/app.py)) alongside initial M0 skeletons for [`apps/api/`](apps/api) (`/health`, `/ready` stub) and [`apps/web/`](apps/web) (Vite/React/TS placeholder shell).
- **Planned Target State:** Modular monolith (`apps/api` FastAPI + `apps/web` React/TypeScript/Vite + Postgres-backed worker + PostgreSQL 16 with `pgvector` and Row-Level Security + Ollama HTTP adapter), migrating via the strangler pattern while keeping the legacy prototype under `legacy/streamlit_prototype/`.

Detailed breakdown: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

---

## Architecture & Blueprint Reference

The authoritative planning and architecture reference for **CONVORA AI** lives under `docs/blueprint/`:

- **Implementation Rules & Section Map:** [`docs/blueprint/IMPLEMENTATION_REFERENCE.md`](docs/blueprint/IMPLEMENTATION_REFERENCE.md)
- **Full Technical Blueprint:** [`docs/blueprint/CONVORA_AI_Blueprint.md`](docs/blueprint/CONVORA_AI_Blueprint.md) (also available as [`CONVORA_AI_Blueprint.pdf`](docs/blueprint/CONVORA_AI_Blueprint.pdf))
- **Architecture & Workflow Diagrams:** [`docs/blueprint/diagrams/`](docs/blueprint/diagrams/) (`d01`–`d17`, Mermaid `.mmd` sources and `.png` renders)

Before implementing any `CNV-XXX` issue, consult the blueprint sections and diagrams mapped in [`docs/blueprint/IMPLEMENTATION_REFERENCE.md`](docs/blueprint/IMPLEMENTATION_REFERENCE.md) and follow [`AGENTS.md`](AGENTS.md).

---

## Technology Stack

### Verified Current Stack (`requirements.txt`)
- **Language:** Python (3.13 verified locally)
- **UI:** `streamlit`
- **Speech-to-Text:** `openai-whisper`, `torch`
- **Audio Capture / I/O:** `sounddevice`, `scipy`, `numpy`
- **Local LLM Runtime (Legacy):** Ollama CLI subprocess (`phi3:mini` configured in `legacy/streamlit_prototype/nlp/ollama_sales_engine.py`)

### Planned Target Stack (M0–M6)
- **Backend & Worker:** FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, `faster-whisper`, `argon2-cffi`, `pyotp`
- **Database & Vectors:** PostgreSQL 16+ with `pgvector` (0.8.0+) and Row-Level Security
- **Frontend:** React, TypeScript, Vite, Tailwind CSS, TanStack Query, React Hook Form, Zod, Recharts

---

## Repository Structure

Current repository layout:

```text
CONVORA_AI/
├── .github/
│   ├── workflows/
│   │   └── legacy.yml
│   ├── CODEOWNERS
│   ├── CONTRIBUTING.md
│   ├── PULL_REQUEST_TEMPLATE.md
│   └── ISSUE_TEMPLATE/
│       ├── bug_report.md
│       ├── feature_request.md
│       └── task.md
├── Agile documentations/
│   ├── Agile_Template_v0.1.xlsx
│   ├── Defect_Tracker Template_v0.1.xlsx
│   └── Unit_Test_Plan_v0.1.xlsx
├── apps/
│   ├── api/                           (FastAPI M0 skeleton: /health, /ready stub, domain stubs)
│   └── web/                           (React + TypeScript + Vite M0 shell)
├── docs/
│   ├── adr/
│   ├── api/
│   ├── audit/
│   │   └── baseline.md
│   ├── blueprint/
│   │   ├── diagrams/
│   │   ├── CONVORA_AI_Blueprint.md
│   │   ├── CONVORA_AI_Blueprint.pdf
│   │   ├── IMPLEMENTATION_REFERENCE.md
│   │   └── issues.json
│   ├── runbooks/
│   ├── security/
│   ├── ARCHITECTURE.md
│   ├── BACKLOG.md
│   ├── DEVELOPMENT_SETUP.md
│   ├── PROJECT_STATUS.md
│   └── ROADMAP.md
├── infra/
│   └── README.md
├── legacy/
│   ├── README.md
│   └── streamlit_prototype/           (git mv from codebase/, history preserved)
│       ├── ai_reasoning/
│       ├── nlp/
│       ├── stt/
│       ├── tests/
│       ├── utils/
│       ├── app.py
│       ├── report_generator.py
│       ├── requirements-dev.txt
│       └── requirements.txt
├── scripts/
│   └── update_project_status.py
├── .env.example
├── .gitignore
├── AGENTS.md
├── LICENSE
├── README.md
└── requirements.txt
```

---

## Installation & Local Setup

Full setup notes and troubleshooting: [`docs/DEVELOPMENT_SETUP.md`](docs/DEVELOPMENT_SETUP.md)

### Supported Python Version
- **Python 3.11 – 3.13** (aligned with `streamlit`, `torch`, and `openai-whisper` wheels; Python 3.13 verified locally).

### Quick Start (Windows PowerShell)

```powershell
# 1. Clone the existing repository
gh repo clone mitali2701/Real_time_sales_call_ai C:\Users\ASUS\Documents\GitHub\CONVORA_AI
cd C:\Users\ASUS\Documents\GitHub\CONVORA_AI

# 2. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install legacy prototype dependencies
pip install -r legacy/streamlit_prototype/requirements.txt
```

### Quick Start (macOS / Linux)

```bash
git clone https://github.com/mitali2701/Real_time_sales_call_ai.git
cd Real_time_sales_call_ai
python3 -m venv .venv
source .venv/bin/activate
pip install -r legacy/streamlit_prototype/requirements.txt
```

### Environment & `.env` Configuration
- [`.env.example`](.env.example) provides placeholder-only configuration variables for local development (`apps/api`).
- `.gitignore` excludes `.venv/`, `venv/`, `node_modules/`, `apps/web/dist/`, `__pycache__/`, `.env` (allowing `.env.example`), runtime `audio/`, and report outputs.
- Do **not** commit `.env` files, API keys, or real customer audio/transcripts.
- Local LLM inference for the legacy prototype expects Ollama installed with `phi3:mini` pulled (`ollama pull phi3:mini`). Note: `legacy/streamlit_prototype/nlp/ollama_sales_engine.py` still hardcodes a Windows `ollama.exe` path (`F6`, remediated in `CNV-023`).

### Local Startup Commands

Run from the repository root (`CONVORA_AI/`):

```powershell
# Start the legacy Streamlit prototype (creates runtime audio/ automatically)
streamlit run legacy/streamlit_prototype/app.py

# Start the FastAPI skeleton (/health and /ready stub)
uvicorn app.main:app --app-dir apps/api --host 127.0.0.1 --port 8000

# Refresh PROJECT_STATUS.md from live GitHub issues and milestones
python scripts/update_project_status.py
```

- **Stopping Streamlit:** Press `Ctrl+C` in the terminal running `streamlit run legacy/streamlit_prototype/app.py`.
- **Runtime `audio/` directory:** Created automatically on app startup (`legacy/streamlit_prototype/app.py`) and before upload/recording writes (`legacy/streamlit_prototype/utils/audio_utils.py`, `legacy/streamlit_prototype/utils/mic_recorder.py`); ignored by Git.

### Testing Commands

Install lightweight legacy test dependencies (without pulling PyTorch/Whisper when running mocked tests):

```powershell
pip install -r legacy/streamlit_prototype/requirements-dev.txt
```

Run the legacy characterisation suite, API skeleton tests, web tests, and syntax checks:

```powershell
# Legacy pytest characterisation suite (mocks Whisper, Ollama, and sounddevice)
python -m pytest legacy/streamlit_prototype/tests -v -rxX

# Standalone unittest smoke tests
python -m unittest discover -s legacy/streamlit_prototype/tests -v

# Syntax compilation check across legacy prototype, tests, and tracking scripts
python -m py_compile legacy/streamlit_prototype/app.py legacy/streamlit_prototype/report_generator.py legacy/streamlit_prototype/stt/*.py legacy/streamlit_prototype/utils/*.py legacy/streamlit_prototype/nlp/*.py legacy/streamlit_prototype/ai_reasoning/*.py legacy/streamlit_prototype/tests/*.py scripts/update_project_status.py

# FastAPI skeleton checks (from apps/api/)
ruff check .
mypy app
pytest --cov=app --cov-fail-under=80 -v

# Web frontend skeleton checks (from apps/web/)
npm run lint
npm run typecheck
npm test
npm run build
```

- **Test outcomes (`-rxX`):**
  - `PASS`: Normal characterisation and smoke tests verifying existing behaviour under deterministic mocks.
  - `XFAIL`: Known baseline defects **F3–F11** marked `@pytest.mark.xfail(strict=True)` — deliberately tracked, not fixed in `CNV-004`/`CNV-005`.
  - `XPASS`: Fails the suite because `strict=True` catches unintended behaviour changes before the targeted remediation issue.
- **GitHub Actions CI:** [`.github/workflows/legacy.yml`](.github/workflows/legacy.yml) runs automatically on pull requests touching `legacy/**` using `legacy/streamlit_prototype/requirements-dev.txt`, `py_compile`, and `python -m pytest legacy/streamlit_prototype/tests -v -rxX`.

---

## GitHub Workflow & Contributions

- Issue-first development: every change maps to a tracked GitHub Issue (`CNV-001` through `CNV-048`) across Milestones `M0`–`M6`.
- Branch strategy: `main` (stable/release) and `dev` (active integration) are both protected (PR required, linear history, no force push, no deletion, conversation resolution required). Feature branches (`feature/CNV-XXX-description`, `fix/...`, `docs/...`, `chore/...`) branch from `dev` and open PRs targeting `dev` using [`.github/PULL_REQUEST_TEMPLATE.md`](.github/PULL_REQUEST_TEMPLATE.md).
- Release flow: `dev` promotes to `main` via release Pull Request.
- Current governance notes: while `mitali2701` is the sole contributor, approving review count is `0` (`require_code_owner_reviews: false`) to prevent self-approval deadlock, and required CI status checks will be attached once workflows land in `CNV-004`/`CNV-006`. Secret scanning, push protection, and Dependabot security updates are enabled.
- See [`.github/CONTRIBUTING.md`](.github/CONTRIBUTING.md) for label taxonomy, commit conventions, and merge rules.

---

## Project Roadmap, Milestones & Status

- **Roadmap:** [`docs/ROADMAP.md`](docs/ROADMAP.md)
- **Complete Backlog (CNV-001 – CNV-048):** [`docs/BACKLOG.md`](docs/BACKLOG.md)
- **Live Project Status:** [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md)

| Milestone | Focus |
|---|---|
| **M0 Foundation** | Baseline audit, governance, runnable legacy prototype, characterization tests, restructure, CI, DB core |
| **M1 Identity and Tenancy** | Auth, sessions, rate limits, RBAC, PostgreSQL RLS tenant isolation, audit logs, web auth shell |
| **M2 Configuration and Knowledge** | Industry templates, onboarding wizard, products/offers, document ingestion, pgvector hybrid RAG |
| **M3 AI and Speech** | Ollama HTTP adapter, model router & deterministic fallback, prompt guards, speech pipeline, consent, copilot |
| **M4 UI and CRM** | Browser recording & transcript UI, Sales Copilot panel, CRM (customers/leads/tasks), real dashboard, E2E |
| **M5 Workflows and Security** | Support tickets & handoff, AI Customer Assistant, industry workflows, security suite, regression R-01..R-15 |
| **M6 Release 0.1.0** | Demo deployment, staging CI/CD, accessibility & bug burn-down, verified docs, `v0.1.0` tag |

---

## Security & Privacy Considerations

Audited baseline risks (tracked for remediation in M0–M5):
- **HTML Injection (`legacy/streamlit_prototype/app.py`):** 8 `unsafe_allow_html=True` calls render unescaped transcript/LLM text (`F4`).
- **Prompt Injection (`legacy/streamlit_prototype/ai_reasoning/prompt_templates.py`):** Customer speech is interpolated directly into prompts without delimiting or output validators (`F5`).
- **Unsanitized File Paths (`legacy/streamlit_prototype/utils/audio_utils.py`):** Client filenames are joined directly into `audio/` without sanitization or content-type validation (`F3`).
- **Hardcoded Local Executable & Missing Timeout (`legacy/streamlit_prototype/nlp/ollama_sales_engine.py`):** Hardcoded `C:\Users\ASUS\...\ollama.exe` path with no subprocess timeout and bare `except:` (`F6`, `F7`).
- **Missing Consent & Retention Controls:** No consent gate, retention policy, or access control exists in the baseline prototype (`F15`).

---

## Known Limitations

1. External prerequisites: `ffmpeg` is required by `openai-whisper` to decode `.mp3` files (`F13`), and local LLM calls require Ollama (`phi3:mini`) at the hardcoded Windows path in `legacy/streamlit_prototype/nlp/ollama_sales_engine.py` (`F6`).
2. Live microphone capture uses server-side `sounddevice` (`F10`) rather than browser audio.
3. Deferred baseline defects (`F3`–`F15`) remain intentionally untouched in `CNV-003` and are tracked for `CNV-004` onward.
4. No database persistence, authentication, multi-tenancy, or automated end-to-end AI tests exist yet.
5. No security certification or regulatory compliance is claimed for this pre-implementation baseline.

---

## License

Verified in [`LICENSE`](LICENSE): **MIT License**, Copyright (c) 2025 `mitali2701`.
