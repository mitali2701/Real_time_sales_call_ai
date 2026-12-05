# 1. Executive Summary

## 1.1 What this document is

This is the implementation blueprint for upgrading the existing repository `mitali2701/Real_time_sales_call_ai` into **CONVORA AI**, a multi-industry, multi-tenant AI platform for customer conversations, sales intelligence, customer support and business automation. It is written to be executed through GitHub issues, pull requests and VS Code, and it does not modify any code. Everything is planned inside the **existing repository**: no new repository, no history loss, no direct pushes to `main`.

## 1.2 Evidence labels used throughout

Every factual claim carries an evidence level so you can tell what was checked from what is assumed.

| Label | Meaning |
|---|---|
| **[V]** | Verified this session by reading the repository source or git history (commit `7ccfd13`, cloned 2026-12-05). |
| **[R]** | Researched this session on the web. Sources are listed in Appendix C. Free-tier limits and licences change, so re-check before relying on them. |
| **[K]** | Established upstream behaviour from general knowledge, not re-fetched this session. Re-verify against official docs when you pin versions. |
| **[A]** | Assumption or design decision made in this blueprint. Challenge it if it does not fit. |

## 1.3 Key findings from the repository audit

The audit (Section 2) inspected every file and the full git history. The headline facts:

1. **The repository is a small prototype of about 150 lines of Python across 8 modules** plus three Agile spreadsheets. It has one contributor, one branch (`main`, unprotected), 19 commits that all fall on a single day (2025-12-19), and every code file was added by web upload. **[V]**
2. **The code as committed cannot start.** `app.py` imports `stt`, `utils` and `nlp`, and `ollama_sales_engine.py` imports `ai_reasoning`. None of those packages exist in the repository: all eight modules sit flat in `codebase/`. **[V]**
3. **Several features the README and the Agile documents describe are not in the source**: speaker diarization, Vosk, browser-based recording, report download, noise reduction, an Ollama availability check, conversation-history context, budget-aware recommendations and PDF/CSV export. **[V]** Either the committed copy is incomplete (a fuller version may exist on your machine) or the documents are aspirational. This must be resolved first; see Section 2.5.
4. **There are security defects in the existing code**, including HTML injection into the page through `unsafe_allow_html=True` using transcript and LLM output, an unsanitised upload filename, a hardcoded Windows Ollama path, a subprocess call with no timeout, and a bare `except` that hides failures. **[V]**
5. **There is no database, no authentication, no tests, no CI, no `.gitignore`, no Dockerfile and no data-protection design.** **[V]**

## 1.4 Recommended approach

| # | Decision | Why |
|---|---|---|
| D1 | **Strangler migration inside the same repo.** First make the prototype runnable and freeze its behaviour in tests, move it with `git mv` to `legacy/streamlit_prototype/`, then build `apps/api` and `apps/web` beside it. | Preserves history and existing work; gives a regression baseline. [A] |
| D2 | **FastAPI + PostgreSQL 16+ (pgvector) + SQLAlchemy 2 + Alembic** for the backend. | Python keeps all existing speech and LLM code reusable; pgvector keeps vectors and relational data under one tenancy model. [K] |
| D3 | **React + TypeScript + Vite** for the new UI, with Streamlit retained only until feature parity. | Streamlit cannot deliver multi-page auth, RBAC or a branded SaaS experience. [A] |
| D4 | **Shared database, shared schema, `org_id` on every tenant table, enforced by PostgreSQL Row-Level Security** plus tenant-scoped repositories. | Cheapest model that still gives a real second line of defence. [A] |
| D5 | **Server-side sessions in HttpOnly cookies** with Argon2id, not browser-stored JWTs. | Instant revocation, "log out everywhere", nothing sensitive in `localStorage`. [A] |
| D6 | **Local-first AI through an adapter layer** (Ollama primary, second local model, deterministic fallback). Cloud inference is off by default and needs explicit per-organisation consent. | Matches the free-first, privacy-first brief. [A] |
| D7 | **Grounding rule: money, policy and stock facts come from the database, never from the model.** The LLM may phrase and rank; it may not originate prices or policies. | Directly addresses the existing recommendation hallucination risk. [A] |
| D8 | **Postgres-backed job queue first; Redis only if measured need appears.** | Fewer moving parts on free infrastructure. [A] |

## 1.5 Honest scope statement for the seven-day target

Seven days is a target for a **first working milestone** (a demonstrable end-to-end vertical slice), not for a production-ready enterprise SaaS. The audit shows the starting point is a prototype with no persistence, so almost everything in the target architecture is new work. Section 3.3 sorts every capability into classes A to E, and Section 18 schedules only class A in the seven days. The vertical slice that must work end to end is:

> Register an organisation, verify email, log in, pick an industry template, add products and a knowledge document, upload or record a consented call, see a diarized transcript with analysis and source-grounded suggestions, create a lead in the CRM, see real dashboard counts, and have every step covered by a passing automated test in CI.

Nothing in this blueprint claims security certification, regulatory compliance or production readiness. Items that need an independent review are class E.

## 1.6 What I need from you before coding starts

| # | Request | Why it matters |
|---|---|---|
| Q1 | A ZIP of your **local project folder**, or confirmation that GitHub holds the complete project. | The committed code cannot run and omits features your docs describe. I will not invent what is missing. |
| Q2 | Your **hardware**: CPU, RAM, GPU and VRAM of the machine that will run Ollama and Whisper. | Model selection in Section 9 depends on it. |
| Q3 | **Target jurisdictions** (for example India, EU, US) and whether you will record calls with third parties. | Consent and retention defaults in Section 12 depend on it. |
| Q4 | **Team size**: is this you alone, or several developers? | Determines whether the seven-day plan is feasible at all. |
| Q5 | Authenticated check of GitHub **issues, pull requests and Actions**. | Unauthenticated API calls were rate-limited, so I could not confirm these. Run `gh issue list --state all` and `gh pr list --state all`. |
# 2. Repository Audit

## 2.1 Method and limits

I cloned `https://github.com/mitali2701/Real_time_sales_call_ai` (default branch `main`, head `7ccfd13`), read every source file, walked the full git history, parsed the three Agile spreadsheets, and ran a static check of imports and error handling. **[V]** I did **not** execute the application: it cannot start (see finding F1), and running Whisper and Ollama was outside this session's resources. "Implemented" below therefore means "code exists in the repository", not "observed working".

**Could not be verified:** GitHub Issues and Pull Requests (the unauthenticated API was rate-limited; the Issues web page returned no results, which suggests none, but this is not proof), GitHub Actions runs, and anything on branches other than `main` (the branches endpoint returned only `main`).

## 2.2 Repository inventory **[V]**

| Path | Content | Notes |
|---|---|---|
| `README.md` | Feature claims and setup steps | Clone step says `cd sales_call_ai`, but the directory is `Real_time_sales_call_ai`; run step says `streamlit run app.py` but `app.py` is in `codebase/`. |
| `codebase/app.py` | Streamlit UI, about 60 lines | Imports four packages that do not exist. |
| `codebase/whisper_stt.py` | `openai-whisper` "base" model, returns text only | Loads the model at import time. No timestamps. |
| `codebase/mic_recorder.py` | `sounddevice` fixed 5-second recording | Records the **server's** microphone, not the browser's. |
| `codebase/audio_utils.py` | Saves an upload to `audio/<filename>` | No directory creation, no validation. |
| `codebase/ollama_sales_engine.py` | Runs `ollama run phi3:mini` via `subprocess` | Hardcoded `C:\Users\ASUS\...\ollama.exe`. |
| `codebase/prompt_templates.py` | One JSON-returning prompt | Interpolates customer text directly. |
| `codebase/report_generator.py`, `report_utils.py` | Plain-text summary/report writers | Never imported by `app.py`. |
| `requirements.txt` (root and `codebase/`) | `streamlit, openai-whisper, torch, sounddevice, scipy, numpy` | Identical copies, unpinned. |
| `Agile documentations/*.xlsx` | Product backlog, unit test plan, defect tracker | Describe features not present in source. |
| `LICENSE` | MIT, copyright 2025 mitali2701 | Permits this upgrade; keep the notice. |

Not present: `.gitignore`, `.github/`, tests, Dockerfile, environment template, database code, authentication code, any documentation beyond the README.

**History:** 19 commits, one author, all dated 2025-12-19, with the code added in one "Add files via upload" commit (`77f5ee3`). Earlier commits created and deleted placeholder files (`Codebase`, `codebase/sales_call_ai`). **There is no earlier version of the code to recover from git.** **[V]**

## 2.3 Verified findings

| ID | Finding | Evidence | Severity |
|---|---|---|---|
| F1 | Application cannot start: `stt`, `utils`, `nlp`, `ai_reasoning` packages are imported but absent. | AST check of all imports; 5 unresolved internal imports. | **Blocker** |
| F2 | `audio/` directory is never created, so any upload or recording raises `FileNotFoundError` on a clean clone. | No `makedirs` in any file. | High |
| F3 | Upload path is built from the client filename with no sanitisation or collision handling. Two users uploading `call.wav` overwrite each other. | `audio_utils.py` | High |
| F4 | Eight `unsafe_allow_html=True` sinks interpolate the transcript and LLM output into HTML. A spoken or injected payload can inject markup into the page. | `app.py` | High |
| F5 | Prompt injection: customer text is placed inside the prompt string with quotes only. Speech such as "ignore previous instructions" reaches the model unchanged. | `prompt_templates.py` | High |
| F6 | Ollama is called through a hardcoded Windows executable path with no timeout. A hung model freezes the app, and the code cannot run on any other machine. | `ollama_sales_engine.py:8,13` | High |
| F7 | A bare `except:` swallows every error and returns "Could you please clarify?", so failures look like normal answers. | `ollama_sales_engine.py:25` | Medium |
| F8 | No output schema validation: JSON is cut from the first `{` to the last `}` and trusted. | `ollama_sales_engine.py:22-23` | Medium |
| F9 | Reprocessing on every rerun: Streamlit reruns the script on each interaction while the uploader still holds the file, so the audio is re-transcribed and the chat is appended again. | `app.py` flow (`if audio_path:`) | Medium |
| F10 | "Customer" is hardcoded as the speaker of every transcript. There is no diarization or role detection. | `app.py` | High (feature gap) |
| F11 | Report code is dead and incorrect: not imported by the UI, keys do not match (`next_question` vs `next_questions`, `auto_reply` vs `ai_reply`), the analysis is never stored with the chat, and the output path is a shared fixed `call_report.txt`. | `report_utils.py`, `app.py` | Medium |
| F12 | Product recommendations come from the model with no catalogue, so they are unconstrained invention. | `prompt_templates.py` | High |
| F13 | Whisper requires the system `ffmpeg` binary for MP3 input; this is undocumented. **[K]** | `requirements.txt`, README | Medium |
| F14 | No persistence at all: state lives in `st.session_state` and is lost on refresh. | `app.py` | High (feature gap) |
| F15 | No consent, retention or access control around customer voice data. | Whole repo | High (compliance gap) |

## 2.4 Feature audit table

Status codes: **1** Implemented and verified, **2** Partially implemented, **3** Implemented but not integrated, **4** Not implemented, **5** Needs refactoring. Code **1** is not awarded to anything, because nothing could be executed (F1). Priority: P0 blocks everything, P1 core to the first milestone, P2 later.

| Feature | Current implementation | Status | Problems | Required upgrade | Pri |
|---|---|---|---|---|---|
| Audio upload (WAV/MP3) | `st.file_uploader` plus `save_uploaded_audio` | 2, 5 | F2, F3; no size, type or duration checks | Authenticated upload API; magic-byte validation; random temp names; TTL deletion | P0 |
| Live recording | `sounddevice`, server microphone, 5 s fixed | 5 | README says "browser"; this only works on the machine running the server; unusable when deployed | Browser `MediaRecorder` with chunked upload or WebSocket; consent gate | P0 |
| Speech-to-text (Whisper) | `openai-whisper` "base", text only | 2, 5 | No segments, timestamps, language control or VAD; import-time model load | `faster-whisper` with word timestamps in a worker | P1 |
| Vosk fallback | Mentioned in README only | 4 | Not in code or requirements | Optional lightweight fallback adapter | P2 |
| Speaker diarization | Claimed in README and Agile docs | 4 | F10 | `pyannote` community pipeline plus timestamp merge | P1 |
| Customer vs salesperson identification | Hardcoded "customer" | 4 | F10 | Role mapping using channel, enrolment or first-speaker heuristics, with user correction | P1 |
| Intent detection | Free-text `intent` field from LLM | 2 | No taxonomy; not testable | Per-industry intent taxonomy with a closed enum | P1 |
| Sentiment analysis | LLM label and score | 2 | Uncalibrated; no rule baseline despite "Rule + LLM" claim | Schema-validated output plus lexicon fallback | P1 |
| Entity extraction | `product/price/feature` lists in same prompt | 2 | Not normalised against a catalogue | Typed entities (budget, model, location, date) and catalogue matching | P1 |
| Ollama integration | `subprocess` + `ollama run` | 2, 5 | F6, F7 | HTTP adapter with timeouts, health check and model config | P0 |
| LLM prompts | One monolithic prompt | 2, 5 | F5, F12; no history; no tenant context | Per-task prompts, untrusted-content delimiting, context from RAG | P1 |
| Product recommendations | LLM free text | 2, 5 | F12 | SQL filter first, LLM ranks and explains, sources shown | P1 |
| Objection handling | LLM free text | 2 | Not grounded in any playbook | Org-configured playbooks plus RAG | P1 |
| Next-question suggestions | Three questions in the JSON | 2 | Repetition (your own defect #8) is not mitigated in code | Add conversation history and de-duplication | P1 |
| Auto-reply | `ai_reply` field | 2 | Not grounded; no approval step | Draft only; human sends | P1 |
| Call summaries | `generate_summary` in `report_generator.py` | 3 | Never called; only concatenates lines | LLM summary with schema, stored per conversation | P1 |
| Report downloads | `generate_report` in `report_utils.py` | 3, 5 | F11; no download button; PDF/CSV claimed but absent | Server-generated PDF and CSV via signed URL | P2 |
| Database | None | 4 | F14 | PostgreSQL schema (Section 11) | P0 |
| Authentication | None | 4 | Anyone can use the app | Section 12 design | P0 |
| Configuration | Constants in code | 4 | F6 | Environment-based settings, secrets outside git | P0 |
| `requirements.txt` | Six unpinned packages, duplicated | 5 | Non-reproducible; heavy `torch`; no `ffmpeg` note | `pyproject.toml` with a lockfile | P0 |
| Tests | None in repo (a spreadsheet plan lists 15 cases) | 4 | All 15 marked "As Expected" with no automated evidence | Convert to pytest regression suite (Section 15) | P0 |
| Documentation | README with wrong paths | 5 | Misleading claims | Rewrite after parity is proven | P1 |
| GitHub Actions / CI | None | 4 | No gates | Section 17 | P0 |
| Branch protection | None; `main` unprotected | 4 | Direct pushes possible | Enable protection in Settings | P0 |
| Dependency security | None | 4 | Unpinned; no audit | `pip-audit`, Dependabot, secret scanning | P1 |
| Streamlit UI | `app.py` | 2, 5 | F4, F9 | Keep as legacy until React parity | P1 |
| Error handling | Bare `except`, no timeouts | 5 | F6, F7, F8 | Typed errors, timeouts, safe degradation | P0 |
| Consent and privacy | None | 4 | F15 | Section 12.6 | P0 |

## 2.5 Documentation-versus-code discrepancies **[V]**

The Agile files record work that the committed source does not contain. This table is the most important input to the "what must be preserved" decision.

| Claim (source) | What the source shows |
|---|---|
| Defect 1: "noise reduction + resampling" fixed (Defect Tracker) | No audio preprocessing code. |
| Defect 3: "timestamp-based speaker tag" diarization (Defect Tracker; Unit tests 5-7) | No diarization or timestamps anywhere. |
| Defect 8: "conversation history context added to prompt" | Prompt contains only the current customer text. |
| Defect 9: "entity-based budget filtering" in a reasoning layer | No filtering code; no catalogue. |
| Defect 11: "PDF/CSV download working" | No PDF or CSV code; no download button. |
| Defect 12: "Ollama availability check and error handling" | No check; only a bare `except` around JSON parsing. |
| Unit test 13: "Check model list, phi3:mini installed" | No code queries Ollama's model list. |
| README: "Live Browser Audio Recording" | Server-side `sounddevice`. |
| README: "Whisper / Vosk" | Whisper only. |
| Backlog: many items "In Progress" while the last row is "Completed" | Status is inconsistent with the code state. |

**Two possibilities, and the plan for each.**
*(a)* A fuller, working version exists locally: send the ZIP (Q1), and Day 1 begins with an import of that version as a pull request, with its tests becoming the regression baseline.
*(b)* The documents are aspirational: the committed code is the true baseline, the features above are re-classified as "not implemented", and they are rebuilt in the new architecture rather than "migrated".

I recommend telling any reviewer or evaluator which case applies, because the Agile records currently assert completion that the repository does not support.

## 2.6 What must be preserved during migration

| Preserve | How |
|---|---|
| Git history and the MIT licence notice | `git mv` only; no history rewrite; no force push. |
| The `Agile documentations/` folder | Leave in place, untouched. Add an `ISSUES` mapping later if desired. |
| The sales-call workflow: upload or record, transcribe, analyse, suggest, summarise | Becomes the "Conversation Intelligence" module; each of the 15 documented unit tests becomes an automated regression test (Section 15.4). |
| Ollama + local-model philosophy | Retained as the primary AI path behind the adapter. |
| The `phi3:mini` default | Kept as the **low-resource fallback model**, not the primary. Its licence should be checked on its model card **[K]**. |
| JSON output shape (`sentiment`, `intent`, `entities`, `ai_reply`, `next_questions`, `objection_handling`, `product_recommendation`) | Kept as the v1 `ConversationAnalysis` schema so legacy and new code share a contract. |

## 2.7 Immediate pre-work (before Day 1 feature work)

| Step | Action | Result |
|---|---|---|
| P-1 | Decide case (a) or (b) above. | Known baseline. |
| P-2 | Enable branch protection on `main` and create `dev`. | No direct pushes. |
| P-3 | PR `chore/make-prototype-runnable`: create the `stt/`, `utils/`, `nlp/`, `ai_reasoning/` packages from the existing flat files, add `audio/.gitkeep` and a `.gitignore`. **No behaviour change.** | The prototype starts; baseline for regression tests. |
| P-4 | PR `chore/baseline-tests`: characterisation tests with the LLM and Whisper mocked. | Safety net for the strangler migration. |
# 3. Product Scope, Feature Classes and Functional Requirements

## 3.1 Product definition

**CONVORA AI. Every Conversation. Smarter Decisions.** A configurable platform where each business (a tenant) describes itself, loads its products and knowledge, and then gets grounded AI help in two places: a **sales copilot** that listens to or reads a conversation and suggests next steps, and a **customer assistant** that answers questions from the business's own approved knowledge. A light **CRM**, **analytics** and **automation** layer turns conversations into leads, tasks and tickets.

The platform is **configuration-driven**: industries are data (templates), not forks of the code. An industry template supplies intent taxonomies, product attribute schemas, pipeline stages, KPIs, prompt fragments, escalation rules and compliance notices.

## 3.2 Design principles

1. **Grounded or silent.** If the knowledge base or catalogue cannot support an answer, the system says so and escalates; it never guesses prices, policies, stock or availability.
2. **Humans decide consequential actions.** AI drafts and suggests; people send, approve and commit.
3. **Tenant isolation is a database property**, not only an application habit.
4. **Consent before capture.** No recording or transcription starts without a recorded consent decision.
5. **Every button works or is labelled "Not yet available".** No fake statistics, ever.
6. **Degrade safely.** If a model fails, fall back, then preserve work and escalate.

## 3.3 Feature classes (what the seven days include)

| Class | Meaning |
|---|---|
| **A** | Must complete in the seven-day milestone |
| **B** | Complete if time permits |
| **C** | Future milestone |
| **D** | Requires an external service or paid infrastructure |
| **E** | Requires independent security, privacy or legal review before production use |

| Capability | Class | Scope inside the class |
|---|---|---|
| Pre-work: runnable baseline, branch protection, CI skeleton | A | Section 2.7 |
| Registration, email verification, login, logout, password reset, server-side sessions | A | Email via HTTPS API provider; console sink in development |
| MFA (TOTP) | B | Enrolment and challenge |
| Organisation onboarding wizard, industry templates | A | Templates: General, Car Showroom, Mobile Retail fully; remaining seven as seeded data |
| Roles and permissions | A | Owner, Admin, Manager, Sales, Support, Analyst, Read-only enforced; Platform Admin minimal |
| Tenant isolation (scoped repositories plus RLS) with automated cross-tenant tests | A | Mandatory gate |
| Products and services, offers, FAQs, policies | A | CRUD plus CSV import (B) |
| Knowledge base: TXT, PDF ingestion, chunking, embeddings, vector search, citations | A | DOCX and CSV are B; reranker is C |
| Model adapter, Ollama, secondary model, deterministic fallback, health checks | A | Router and tests |
| Speech-to-text with `faster-whisper`, browser recording, upload | A | Chunked upload; true streaming is C |
| Speaker diarization with role mapping | B | Manual role correction is A; auto diarization is B |
| Conversation analysis: intent, sentiment, entities, requirements, objections, suggestions, summary | A | Schema validated |
| Sales Copilot panel, product matching with catalogue | A | |
| AI Customer Assistant as an internal test console | A | Public embeddable widget is C and E |
| CRM: customers, leads, pipeline, activity timeline, follow-up tasks | A | |
| Support tickets with escalation and human handoff | A | Basic lifecycle |
| Analytics dashboard with real counts and filters | A | Conversion, sentiment trend, objections are B |
| Automation: two triggers and three actions with approvals, idempotency, history | B | Rule engine design is A; builder UI is C |
| Consent records, retention policy, deletion of audio, transcripts and documents, data export | A | Account deletion workflow is B |
| Audit logs | A | |
| CI: lint, type-check, tests, dependency audit, secret scan | A | |
| Demo deployment | A | Limits in Section 14 |
| Quality scoring and coaching | B | Rubric-based |
| Multilingual transcription | B | Whisper multilingual; UI translation is C |
| PDF report export | B | |
| Vosk fallback, reranking | C | |
| Billing, SSO/SAML, public API keys, mobile apps | C | |
| WhatsApp, SMS, telephony, CRM or ERP integrations | D | Provider accounts and costs |
| GPU hosting for larger models | D | |
| Malware scanning of uploads | D, E | ClamAV or a service; strategy in Section 12.8 |
| Healthcare and financial deployments | E | Not for real patient or account data without review |
| Penetration test, privacy impact assessment, legal review of consent text, LLM red-team | E | |

## 3.4 Functional requirements

IDs are stable and are referenced by issues (Section 17) and tests (Section 15).

### Authentication and organisations

| ID | Requirement | Class |
|---|---|---|
| FR-AUTH-01 | A visitor can register an organisation and owner account; the email must be verified before first login to the dashboard. | A |
| FR-AUTH-02 | Passwords are hashed with Argon2id; minimum length 12; breached-password check optional. | A |
| FR-AUTH-03 | Login creates a server-side session; logout and "log out of all devices" revoke sessions immediately. | A |
| FR-AUTH-04 | Password reset uses single-use, expiring tokens and never reveals whether an email exists. | A |
| FR-AUTH-05 | Optional TOTP MFA with recovery codes. | B |
| FR-AUTH-06 | Login is rate limited per account and per IP, with progressive back-off. | A |
| FR-ORG-01 | Owner completes a setup wizard: industry, company profile, branches, products, knowledge, team, AI settings, consent and retention. | A |
| FR-ORG-02 | Admins invite employees by email with a role; invitations expire. | A |
| FR-ORG-03 | Roles: Platform Super Admin, Owner, Admin, Manager, Sales, Support, Analyst, Read-only; permissions are defined in code and tested. | A |
| FR-ORG-04 | Platform Super Admin cannot read tenant content by default; any support access is time-boxed, justified and audited. | A |

### Business configuration

| ID | Requirement | Class |
|---|---|---|
| FR-BIZ-01 | Manage products and services with industry-specific attributes validated by the template schema. | A |
| FR-BIZ-02 | Manage prices and time-bound offers; every price shown by the AI is read from these records. | A |
| FR-BIZ-03 | Manage FAQs, policies and operating hours as knowledge documents of a typed kind. | A |
| FR-BIZ-04 | Configure AI tone, languages, escalation rules and workflow stages. | A |
| FR-BIZ-05 | Stock information is shown only if the organisation enables it and the user has permission. | B |

### Conversation intelligence

| ID | Requirement | Class |
|---|---|---|
| FR-CONV-01 | A recording or transcription cannot start until a consent record exists for that conversation. | A |
| FR-CONV-02 | Upload WAV, MP3, M4A or WebM audio; reject other types by content inspection, not extension. | A |
| FR-CONV-03 | Record in the browser and upload in chunks; show clear permission and error states. | A |
| FR-CONV-04 | Transcribe with timestamps; persist transcript segments per the consent and retention settings. | A |
| FR-CONV-05 | Label speakers; support correcting which speaker is the customer. | A |
| FR-CONV-06 | Automatic diarization with a pluggable engine. | B |
| FR-CONV-07 | Produce a schema-validated analysis: intent, sentiment, entities, requirements, objections, summary. | A |
| FR-CONV-08 | Produce suggestions: next questions, objection handling, product recommendations, reply drafts, follow-ups, each with sources or an explicit "no source". | A |
| FR-CONV-09 | Full-text search, tags, and quality score for conversations. | B |
| FR-CONV-10 | Human handoff: mark a conversation or ticket "needs human" with a reason and assignee. | A |

### Knowledge base and RAG

| ID | Requirement | Class |
|---|---|---|
| FR-KB-01 | Upload TXT and PDF (A); DOCX and CSV (B); versioned per document. | A |
| FR-KB-02 | Chunk, embed and index; show indexing status and errors. | A |
| FR-KB-03 | Retrieval is always filtered by the caller's organisation and active document versions. | A |
| FR-KB-04 | Answers cite the retrieved chunks; answers below a relevance threshold are not generated. | A |
| FR-KB-05 | Deleting or replacing a document removes its chunks and vectors. | A |

### CRM, support, analytics, automation

| ID | Requirement | Class |
|---|---|---|
| FR-CRM-01 | Customers and leads with status, source, assignee, tags and communication preferences. | A |
| FR-CRM-02 | Creating a lead from AI output requires user confirmation. | A |
| FR-CRM-03 | Activity timeline per customer, including linked conversations. | A |
| FR-CRM-04 | Follow-up tasks with due dates and reminders. | A |
| FR-SUP-01 | Support tickets with status, priority, assignee and escalation. | A |
| FR-ANA-01 | Dashboard shows only counts computed from the organisation's own records, filterable by date range and branch. | A |
| FR-ANA-02 | CSV export of dashboard tables, gated by permission and audited. | B |
| FR-AUTO-01 | Workflows have a trigger, conditions, actions, retry policy and an idempotency key. | B |
| FR-AUTO-02 | Sensitive actions (outbound messages, status changes to Won or Lost, deletion) create approval tasks. | B |
| FR-AUD-01 | Authentication events, permission changes, data exports, deletions, consent changes and AI tool calls are written to an append-only audit log. | A |

### Privacy

| ID | Requirement | Class |
|---|---|---|
| FR-PRIV-01 | Raw audio is deleted after processing by default; retention beyond that needs explicit organisation opt-in and consent text. | A |
| FR-PRIV-02 | Admins can export and delete a customer's data; deletion cascades to transcripts, embeddings and files. | A |
| FR-PRIV-03 | Customer data is never used to train or fine-tune models by default. | A |
| FR-PRIV-04 | Sending data to a cloud model provider requires an organisation-level opt-in with disclosure. | A |

# 4. Non-Functional Requirements

Numeric targets are **[A]** starting points to be measured on your hardware, not guarantees.

| Area | Requirement | Target and measure |
|---|---|---|
| Performance | API p95 for non-AI endpoints | under 300 ms at 20 concurrent users on demo hardware |
| Performance | Suggestion latency (text in, suggestions out) | under 8 s p95 with a 4B to 8B local model on a recommended GPU; CPU-only may be slower and must show progress |
| Performance | Transcription | faster than real time on the recommended GPU; CPU speed to be benchmarked per model size |
| Availability | Demo | best effort; free tiers sleep (Section 14) |
| Reliability | AI failure | no request ends with a stack trace; each ends in fallback, retry or human escalation |
| Security | Baseline | OWASP ASVS Level 2 as the target checklist, tracked in Section 12.9; no certification claimed |
| Privacy | Data minimisation, consent, retention, deletion | Section 12.6 |
| Isolation | Cross-tenant reads and writes | zero tolerated; CI gate |
| Accessibility | UI | WCAG 2.2 AA target: keyboard operation, focus order, contrast, labelled forms |
| Observability | Logs and metrics | structured JSON logs with request ID and org ID; no PII, tokens or transcripts in logs |
| Maintainability | Code quality | type hints, ruff and mypy, 80 percent line coverage on core services as a floor, not a goal |
| Portability | Run anywhere | Docker Compose on a laptop; no provider-specific code outside adapters |
| Cost | Free-first | no paid service required for local development; paid items are marked class D |
| Scalability | Tenancy | single Postgres, shared schema; revisit sharding only after measured need |
| Internationalisation | Text | UTF-8 everywhere; multilingual transcription B; UI strings extractable |
# 5. System Architecture and Migration Strategy

## 5.1 Architectural style

A **modular monolith** with a separate **worker process** and a separate **model service**. It is deployed as three containers (API, worker, web static build) plus PostgreSQL and Ollama. This is deliberately not microservices: one developer or a small team gains nothing from distributed complexity, and module boundaries are enforced in code so extraction is possible later. **[A]**

![Figure 1. Overall system architecture](diagrams/d01_system.png)

## 5.2 Technology decisions

Versions are pinned at implementation time from the official release pages (Appendix B lists what to verify). **[K]** unless marked.

| Concern | Choice | Alternatives considered | Decision rationale |
|---|---|---|---|
| API framework | FastAPI with Pydantic v2 | Django REST, Flask | Async I/O suits model and file calls; Pydantic gives schema validation at every boundary; OpenAPI is generated for the frontend client. |
| ORM and migrations | SQLAlchemy 2 and Alembic | Raw SQL, Django ORM | Explicit sessions let us set the tenant variable per transaction; Alembic gives reviewable migrations. |
| Database | PostgreSQL 16 or newer | MySQL, SQLite | Row-Level Security, JSONB, full-text search and pgvector in one engine. |
| Vectors | pgvector (0.8.0 or newer) | Qdrant, Chroma | One transaction and one tenancy model. Version 0.8.0 added iterative index scans that fix under-filled results when a filter such as `org_id` is applied after an HNSW scan **[R]**. Re-evaluate a dedicated vector DB only if measured scale demands it. |
| Queue | Postgres table with `FOR UPDATE SKIP LOCKED` | Redis and RQ or Celery | No extra service on free hosting. Redis becomes justified only for high-rate limiting or fan-out. |
| Real-time | HTTP chunk upload first; WebSocket for live suggestions | Server-Sent Events | WebSocket adds auth and scaling cost; it is class B for suggestions and class C for streaming transcription. |
| Frontend | React, TypeScript, Vite, Tailwind CSS, React Router, TanStack Query, React Hook Form, Zod, Recharts | Next.js, Vue | A static build on a free CDN; no server-side rendering needed behind login. Accessible primitives from a headless component library are recommended. |
| Auth | Own implementation on `argon2-cffi`, `itsdangerous`-style signed tokens and `pyotp` | FastAPI-Users, Authlib, Keycloak | Small surface, server-side sessions, full control of tenant context. A hosted identity service is class D. |
| Speech | `faster-whisper` | `openai-whisper`, Vosk, cloud STT | Faster and lighter on the same Whisper weights; word timestamps. Vosk stays a class C CPU fallback. |
| Diarization | `pyannote.audio` community pipeline | NeMo, simple-diarizer | See licence note in Section 9.3. |
| Container | Docker, Docker Compose | Podman | Common denominator for local and hosting. |

## 5.3 Target repository layout (same repository)

```
Real_time_sales_call_ai/              <- existing repo, history preserved
  README.md  LICENSE  .gitignore  .env.example
  legacy/streamlit_prototype/         <- git mv of today's codebase/ (kept until parity)
  "Agile documentations"/             <- untouched
  apps/
    api/
      pyproject.toml  Dockerfile  alembic.ini
      alembic/versions/
      app/
        main.py  config.py  deps.py  errors.py
        core/        (db, security, tenancy, rate_limit, audit, logging)
        auth/  orgs/  business/  knowledge/  conversations/
        speech/  ai/ (adapters, router, agents, prompts, schemas, guards)
        crm/  support/  workflows/  analytics/  consent/  notifications/
      tests/ (unit, integration, tenancy, ai, security)
    web/
      package.json  vite.config.ts
      src/ (app, pages, features, components, api, lib, styles)
      tests/ (unit, e2e)
  infra/  docker-compose.yml  docker-compose.dev.yml  render.yaml (demo)
  docs/   blueprint/  adr/  api/  security/  runbooks/
  .github/ workflows/  ISSUE_TEMPLATE/  PULL_REQUEST_TEMPLATE.md  CODEOWNERS  dependabot.yml
```

Renaming the GitHub repository (for example to `convora-ai`) is optional and acceptable later: GitHub keeps history and redirects. It is still the same repository. Until then the product name lives in the README, UI and package names. **[K]**

## 5.4 Migration phases (strangler pattern)

| Phase | Action | Exit criterion |
|---|---|---|
| M0 | Make the prototype runnable without behaviour change; add characterisation tests. | `pytest` green; `streamlit run` starts. |
| M1 | `git mv codebase legacy/streamlit_prototype`. Create `apps/api` with health, settings and database foundation. | Legacy still runs; API `/health` green in CI. |
| M2 | Extract reusable logic into API modules: audio validation, transcription adapter, analysis schema, report builder. Legacy imports nothing new. | Each extracted function has tests that also pass for legacy behaviour. |
| M3 | New React UI reaches parity with every legacy capability, plus auth and tenancy. | All regression tests R-01 to R-15 pass against the new stack. |
| M4 | Mark legacy as deprecated in the README; keep for one release; then remove in a dedicated PR. | Release notes record the removal. |

Streamlit stays usable as an internal demo during M0 to M3. It is never exposed publicly after the new API has authentication, because it has none.

## 5.5 Frontend and backend architecture

![Figure 2. Frontend to backend request path](diagrams/d02_fe_be.png)

# 6. Backend Architecture and API Catalogue

## 6.1 Layering rules

`router` (HTTP, validation) calls `service` (business rules, authorisation checks, transactions) calls `repository` (SQL, always tenant scoped). Routers never touch the database. Agents and background jobs call the same services, never repositories or raw SQL. This is what makes "no unrestricted database access for an LLM" enforceable: the model only receives the typed tools in Section 9.6.

Modules and responsibilities:

| Module | Responsibility |
|---|---|
| auth | Registration, verification, sessions, password reset, MFA, rate limits |
| orgs | Organisations, memberships, invitations, roles, settings |
| business | Industry templates, products and services, offers, branches |
| knowledge | Documents, versions, chunking, embeddings, retrieval, citations |
| speech | Upload validation, normalisation, transcription, diarization |
| conversations | Conversations, segments, analysis, tags, search |
| ai | Model adapters, router, agents, prompts, schemas, guards, usage logs |
| crm, support | Customers, leads, tasks, tickets |
| workflows | Triggers, conditions, actions, approvals, executions |
| analytics | Aggregations from owned data only |
| consent | Consent records, retention policies, deletion jobs |
| audit, notifications | Append-only events; in-app and email notifications |

## 6.2 Cross-cutting conventions

| Topic | Rule |
|---|---|
| Versioning | All routes under `/api/v1`. Breaking changes create `/api/v2`. |
| Authentication | Session cookie (`HttpOnly`, `Secure`, `SameSite=Lax`) except the public endpoints marked "Public". |
| CSRF | State-changing methods require `X-CSRF-Token` matching the session; origin check as a second layer. |
| Tenant context | Taken from the server-side session's active membership. **The request body and URL never supply the tenant for tenant-owned data.** A user in several organisations switches with `POST /auth/switch-org`, which re-verifies membership. |
| Authorisation | Each route declares a required permission; services additionally check resource ownership. Missing permission returns 403; an id from another tenant returns **404**, so existence is not leaked. |
| Validation | Pydantic models with `extra="forbid"`, length and range limits, enum-typed fields. |
| Errors | `application/problem+json` with `type`, `title`, `status`, `detail`, `request_id`. Stack traces, SQL, file paths and secrets are never returned; they are logged server-side. |
| Pagination | Cursor-based, `limit` capped at 100. |
| Idempotency | `Idempotency-Key` header on creation endpoints for leads, tickets and jobs; replayed keys return the original result. |
| Rate limits | Stricter on auth, upload and AI endpoints; per-organisation daily AI quotas. |
| Long operations | Return `202` with a job resource; clients poll or subscribe. |

## 6.3 Permission matrix

Legend: **R** read, **W** create or update, **D** delete, **A** approve, dash means no access. Permissions live in code (`permissions.py`) and are unit tested against this table. **[A]**

| Capability | Owner | Admin | Manager | Sales | Support | Analyst | Read-only |
|---|---|---|---|---|---|---|---|
| Organisation settings, billing, deletion | RWD | RW | R | - | - | - | - |
| Users and roles | RWD | RWD | R | - | - | - | - |
| Products, offers, knowledge | RWD | RWD | RWD | R | R | R | R |
| Conversations (own) | RWD | RWD | RWD | RW | RW | R | R |
| Conversations (all) | RWD | RWD | RW | - | - | R | R |
| Leads, customers | RWD | RWD | RWD | RW (assigned) | R | R | R |
| Tickets | RWD | RWD | RWD | R | RWD | R | R |
| Workflows | RWD | RWD | RW | - | - | R | - |
| Analytics and exports | RW | RW | RW | R (own) | R (own) | RW | R |
| Audit logs | R | R | - | - | - | - | - |
| Approvals | A | A | A | - | - | - | - |

Platform Super Admin is a separate flag on the user, used only through a separate admin surface for suspension, quotas and health. It has no default access to tenant content (FR-ORG-04).

## 6.4 API catalogue

Request and response names are Pydantic schema names. "Perm" is the required permission. All routes are authenticated and tenant scoped unless marked Public.

### Authentication and account

| Method | URL | Purpose | Request / Response | Perm |
|---|---|---|---|---|
| POST | /auth/register | Create organisation and owner | `RegisterIn` / `202 Message` | Public, rate limited |
| GET | /auth/verify | Verify email token | query `token` / `204` | Public |
| POST | /auth/login | Start session | `LoginIn` / `SessionOut` or `MfaRequired` | Public, rate limited |
| POST | /auth/mfa/verify | Complete MFA | `MfaIn` / `SessionOut` | Pending session |
| POST | /auth/logout | End this session | none / `204` | Session |
| POST | /auth/logout-all | Revoke all sessions | none / `204` | Session |
| POST | /auth/forgot-password | Send reset email | `EmailIn` / `202` always | Public |
| POST | /auth/reset-password | Set new password | `ResetIn` / `204` | Public, token |
| POST | /auth/switch-org | Change active organisation | `OrgSwitchIn` / `SessionOut` | Member |
| GET | /me | Current user, role, org | none / `MeOut` | Session |
| POST | /me/mfa/enroll, /me/mfa/confirm | TOTP setup | `MfaEnrollOut`, `CodeIn` | Session |

### Organisation, team, configuration

| Method | URL | Purpose | Request / Response | Perm |
|---|---|---|---|---|
| GET, PUT | /org | Read or update profile and settings | `OrgOut`, `OrgUpdateIn` | org:read / org:write |
| PUT | /org/setup | Apply wizard step and industry template | `SetupStepIn` / `SetupStateOut` | org:write |
| GET | /industry-templates | List templates | none / `TemplateOut[]` | Session |
| GET, POST | /org/branches | List or create branches | `BranchIn` | org:write |
| GET, POST | /org/invitations | List or invite members | `InviteIn` | users:write |
| POST | /invitations/accept | Accept invite | `AcceptIn` / `SessionOut` | Public, token |
| PATCH, DELETE | /org/members/{id} | Change role or remove | `RoleIn` | users:write |
| GET, PUT | /org/ai-settings | Tone, language, escalation, cloud opt-in | `AiSettingsIn` | org:write |
| GET, PUT | /org/retention | Retention and consent text | `RetentionIn` | org:write |

### Products, offers, knowledge

| Method | URL | Purpose | Request / Response | Perm |
|---|---|---|---|---|
| GET, POST | /products | List (filter, search) or create | `ProductIn` | catalog:read / write |
| GET, PATCH, DELETE | /products/{id} | One product | `ProductPatch` | catalog:read / write |
| POST | /products/import | CSV import job | multipart / `202 Job` | catalog:write |
| GET, POST | /offers | Time-bound offers | `OfferIn` | catalog:write |
| GET, POST | /knowledge/documents | List or upload (validated) | multipart / `DocumentOut` | kb:write |
| GET, DELETE | /knowledge/documents/{id} | Status or delete with vectors | `DocumentOut` | kb:read / write |
| POST | /knowledge/documents/{id}/reindex | Rebuild chunks | none / `202 Job` | kb:write |
| POST | /knowledge/search | Retrieval test with scores | `SearchIn` / `HitOut[]` | kb:read |

### Conversations and AI

| Method | URL | Purpose | Request / Response | Perm |
|---|---|---|---|---|
| POST | /conversations | Create with consent reference | `ConversationIn` / `ConversationOut` | conv:write |
| POST | /conversations/{id}/consent | Record or withdraw consent | `ConsentIn` / `ConsentOut` | conv:write |
| POST | /conversations/{id}/audio | Upload file or chunk | multipart / `202 Job` | conv:write |
| GET | /conversations | List, filter, search, tag | query / `Page[ConversationOut]` | conv:read |
| GET | /conversations/{id} | Transcript, speakers, analysis | none / `ConversationDetail` | conv:read |
| PATCH | /conversations/{id}/speakers | Correct speaker roles | `SpeakerMapIn` | conv:write |
| POST | /conversations/{id}/analyze | Run or re-run analysis | `AnalyzeIn` / `202 Job` | conv:write |
| GET | /conversations/{id}/suggestions | Suggestions with sources | none / `SuggestionsOut` | conv:read |
| POST | /conversations/{id}/handoff | Flag for human | `HandoffIn` | conv:write |
| DELETE | /conversations/{id} | Delete transcript, audio, analysis | none / `204` | conv:delete |
| GET | /jobs/{id} | Poll job state | none / `JobOut` | owner of job |
| POST | /assistant/ask | Customer-assistant answer with sources or escalation | `AskIn` / `AnswerOut` | assistant:use |
| GET | /ai/health | Model status and fallback state | none / `AiHealthOut` | org:read |
| WS | /ws/live/{conversation_id} | Live suggestions, ticket-authenticated | one-time ticket from `POST /ws/ticket` | conv:write |

### CRM, support, workflows, analytics, governance

| Method | URL | Purpose | Request / Response | Perm |
|---|---|---|---|---|
| GET, POST | /customers | List or create | `CustomerIn` | crm:read / write |
| GET, PATCH | /customers/{id} | Profile and timeline | `CustomerPatch` | crm:read / write |
| POST | /leads | Create (idempotent), AI-sourced needs `confirmed=true` | `LeadIn` | crm:write |
| GET, PATCH | /leads, /leads/{id} | Pipeline, status, assignment | `LeadPatch` | crm:read / write |
| GET, POST, PATCH | /tasks | Follow-ups | `TaskIn` | crm:write |
| GET, POST, PATCH | /tickets | Support tickets and escalation | `TicketIn` | support:write |
| GET, POST, PATCH | /workflows | Define and enable | `WorkflowIn` | wf:write |
| GET | /workflows/{id}/executions | History | none / `Page[ExecOut]` | wf:read |
| POST | /approvals/{id}/decision | Approve or reject action | `DecisionIn` | approve |
| GET | /analytics/summary | Counts by date range and branch | query / `SummaryOut` | analytics:read |
| GET | /analytics/{metric} | Trends and breakdowns | query / `SeriesOut` | analytics:read |
| POST | /exports | Request CSV or PDF | `ExportIn` / `202 Job` | analytics:export |
| GET | /audit-logs | Filter and page | query / `Page[AuditOut]` | audit:read |
| POST | /privacy/export, /privacy/delete | Data-subject export or deletion | `SubjectIn` / `202 Job` | privacy:manage |
| GET | /health, /ready | Liveness and readiness | none | Public |

# 7. Frontend Architecture

## 7.1 Structure and conventions

| Topic | Rule |
|---|---|
| Routing | React Router with route guards driven by `GET /me` (role and onboarding state). Unknown or forbidden routes render a clear 403 or 404 page. |
| Data | TanStack Query for all server state; query keys include the active organisation ID so a switch never shows stale tenant data. |
| Forms | React Hook Form with Zod schemas mirroring the API models; server `problem+json` errors map to field errors. |
| API client | Generated from the FastAPI OpenAPI document so types cannot drift. |
| Auth | Cookie session only. No tokens or personal data in `localStorage` or `sessionStorage`. CSRF token held in memory and refreshed from `/me`. |
| Security | No `dangerouslySetInnerHTML`. Transcript and AI text are rendered as text. A strict Content-Security-Policy is set at the CDN. |
| Style | Tailwind design tokens: brand indigo scale, neutral greys, semantic success, warning, danger. Dark mode is class C. |
| Accessibility | WCAG 2.2 AA: visible focus, labelled inputs, `aria-live` for job progress, 44 px touch targets, no colour-only status. |
| Responsiveness | Mobile-first breakpoints; tables become stacked cards under 640 px. |
| Honesty rule | Any control without a working backend is rendered disabled with a "Not yet available" label and is listed in the release notes. |

## 7.2 Page catalogue

**Global states for every page:** loading shows a skeleton (not a spinner alone); empty states explain the next action; error states show a retry and the `request_id`; forbidden shows the missing permission by name. Per-row columns below state only what is specific.

### Public

| Page | Components | API | Notes |
|---|---|---|---|
| Landing, Features, Industry Solutions, How it works | Hero, feature grid, industry cards, CTA | none | Static; no invented customer logos or metrics. |
| Register | Org name, email, password with strength meter | `POST /auth/register` | Inline validation; generic success message. |
| Login, Forgot, Reset | Email/password, MFA step | `/auth/*` | Lockout message without revealing account existence. |
| Privacy, Terms, Contact | Long-form text, contact form | `POST /contact` (rate limited) | Legal text to be written by counsel (class E). |

### Onboarding wizard (Owner/Admin)

| Step | Components | API | Validation |
|---|---|---|---|
| Organisation and industry | Template picker with preview | `GET /industry-templates`, `PUT /org/setup` | Required industry; company name 2 to 120 chars. |
| Business profile | Details, hours, languages, branches | `PUT /org`, `/org/branches` | Time zone, phone formats. |
| Products and services | Table editor, CSV import | `/products`, `/products/import` | Attribute schema from template. |
| Knowledge base | Drag-and-drop uploader with progress | `/knowledge/documents` | Type, size; status per file. |
| Team | Invite form, role select | `/org/invitations` | Email format, role allowed. |
| AI setup | Tone, language, escalation rules, cloud-model opt-in off by default | `/org/ai-settings` | Cloud opt-in requires a typed confirmation. |
| Privacy | Consent text, retention days, audio retention switch | `/org/retention` | Retention within allowed range. |

### Dashboard

| Page | Key components | API | Permission | Empty and special states |
|---|---|---|---|---|
| Overview | Count cards, trend charts, tasks due | `/analytics/summary` | analytics:read | "No data yet" with links; never placeholder numbers. |
| Conversations | Table, filters, tags, search | `/conversations` | conv:read | Row link to detail. |
| Live Assistant | Consent banner, record button, live transcript, suggestion panel | `/conversations`, `/audio`, `/ws/live` | conv:write | Blocks until consent is recorded; mic-denied help. |
| Audio Upload | Dropzone, progress, job status | `/conversations/{id}/audio` | conv:write | Rejects by content type with reason. |
| Transcript and Analysis | Speaker-labelled transcript, role correction, sentiment, intent, entities, summary | `/conversations/{id}` | conv:read | Shows "analysis failed, retry" with fallback label. |
| Sales Copilot | Next questions, objection help, product cards with sources, reply drafts, "Create lead" | `/suggestions`, `/leads` | conv:write | "No grounded suggestion available" is a valid state. |
| AI Customer Assistant | Chat test console, source chips, escalate button | `/assistant/ask` | assistant:use | Shows "I could not find this in your knowledge base". |
| Knowledge Base | Document list, versions, reindex, retrieval tester | `/knowledge/*` | kb:read/write | Indexing and failed states. |
| Products and Services | Table, editor, offers | `/products`, `/offers` | catalog | Template-driven fields. |
| CRM: Leads, Customers | Kanban and table, timeline, tags | `/leads`, `/customers` | crm | Drag between stages is a confirmed action. |
| Support Tickets | Queue, detail, escalate | `/tickets` | support | SLA colouring is class C. |
| Follow-ups | Due list, calendar-style grouping | `/tasks` | crm | Overdue highlighting. |
| Automation | Workflow list, execution history, approvals inbox | `/workflows`, `/approvals` | wf | Builder UI is class C; JSON editor is hidden. |
| Analytics | Filters, charts, export | `/analytics/*`, `/exports` | analytics | Export audited. |
| Team | Members, invitations, roles | `/org/members` | users | Cannot remove last owner. |
| Organisation Settings | Profile, AI, retention | `/org*` | org | |
| Security | Sessions, MFA, password | `/me/*` | self | Revoke other sessions. |
| Audit Logs | Filterable table | `/audit-logs` | audit:read | Read-only. |
# 8. Speech Processing and RAG Pipelines

## 8.1 Speech pipeline

![Figure 3. Speech processing pipeline](diagrams/d08_speech.png)

| Step | Design | Failure behaviour |
|---|---|---|
| Consent gate | No capture or upload accepted unless the conversation has a granted `consent_records` row covering recording and transcription. | `409` with the missing consent type. |
| Validation | Identify type by content (`ffprobe` or magic bytes), not extension. Defaults **[A]**: 50 MB and 45 minutes per file, WAV, MP3, M4A, WebM only. Random server-side name; never use the client filename. | Reject with reason; nothing stored. |
| Temp storage | Private bucket or local volume, keyed `org/<org_id>/tmp/<uuid>`, deleted by TTL (default 1 hour) and immediately after success. | TTL sweeper guarantees cleanup even after crashes. |
| Normalise | `ffmpeg` to 16 kHz mono WAV, light loudness normalisation. Noise reduction is optional and benchmarked, not assumed (your defect log claims it; the code has none). | Corrupt audio returns a user-readable error. |
| Transcribe | `faster-whisper` with VAD, word timestamps and language detection (or the organisation's configured language). Model size chosen by hardware profile (Section 9.4). | Retry once with a smaller model; then mark the job failed and keep the audio only until TTL. |
| Diarize | `pyannote` community pipeline with `min_speakers=1`, `max_speakers=4`; each transcript word is assigned to the speaker with maximum time overlap. | If diarization fails or is disabled, produce one speaker and ask the user to label roles. |
| Role mapping | Priority: (1) channel mapping for two-channel telephony audio; (2) user-confirmed mapping stored per conversation; (3) heuristic that the first speaker is the salesperson, shown as a suggestion, never silent truth. Voice-print enrolment is **not** used by default because voice prints are biometric data. | Always correctable in the UI. |
| Sensitive-data masking | Mask card-like digit runs (Luhn check) and common national ID patterns before persistence; payment data is not stored. | Masking failures log a counter, never the value. |
| Analyse and persist | Agents run (Section 9.6); outputs are schema validated; transcript is stored per consent; audio is deleted. | Partial results are stored with a `status` field. |

**Near-real-time mode.** The browser records in 5 to 10 second chunks with a short overlap; the server transcribes each chunk and pushes updated suggestions over the WebSocket. This is "live-ish", sufficient for a sales copilot. True streaming transcription is class C. **[A]**

**Evaluation (provisional targets, set after measuring).** Create a labelled set of at least 10 consented calls in your target languages. Track word error rate for transcription and diarization error rate for speaker attribution. Do not publish accuracy numbers until measured on this set.

## 8.2 RAG pipeline

![Figure 4. RAG architecture](diagrams/d09_rag.png)

| Stage | Design |
|---|---|
| Ingestion | PDF and TXT (class A), DOCX and CSV (class B). Parsing runs in the worker with CPU, memory, page and time limits. A new document version stays inactive until fully indexed, then an atomic swap activates it. |
| Malicious-document defences | Reject encrypted or oversized files; ignore embedded scripts and macros; strip zero-width and hidden or white-on-white text; flag instruction-like phrases ("ignore previous", "system prompt") and show a warning to the uploader; chunks are always treated as data, never as instructions (Section 9.7). |
| Chunking | Heading-aware, 300 to 500 tokens, 10 to 15 percent overlap **[A]**; tables kept whole where possible. Chunk metadata: `org_id`, `document_id`, `version`, `kind` (faq, policy, catalog, manual), `section`, `language`, `branch_id`, validity dates. |
| Embeddings | A multilingual open model such as `bge-m3` (1024 dimensions) behind the same adapter interface. Store `embedding_model` with each vector; changing the model creates a new index and a re-index job. **[K]** Licence to confirm on the model card. |
| Indexing | `vector(1024)` column on `document_chunks` with an HNSW index (`vector_cosine_ops`), plus a `tsvector` column with a GIN index for keyword search. pgvector's HNSW supports up to 2,000 dimensions for the `vector` type. **[K]** |
| Retrieval | Hybrid: vector top 20 plus keyword top 20, fused with reciprocal rank fusion, filtered by `org_id`, `is_active`, optional `kind` and `branch_id`. Set `hnsw.iterative_scan = relaxed_order` so filters do not starve results (pgvector 0.8.0 feature **[R]**). |
| Relevance gate | If the best fused score is below a threshold calibrated on your evaluation set, **no answer is generated**; the response is "not found in your knowledge base" and, if configured, an escalation. |
| Generation | The prompt contains only the retrieved chunks, delimited and labelled as untrusted; the model must answer with chunk IDs. |
| Verification | Server checks that every cited ID is in the retrieved set and that every currency amount, date or policy number in the answer appears in a cited chunk or is read from the database. Violations cause rewrite or escalation. |
| Re-ranking | Only if the evaluation shows recall@5 problems. Open rerankers exist (for example `bge-reranker` models) but their licences must be checked **[K]**. Class C. |
| Deletion | Deleting a document removes chunks and vectors in one transaction; a nightly job verifies there are no orphan vectors. |
| Structured facts | Prices, offers and stock are **not** retrieved by vector search. They are fetched by typed SQL tools (Section 9.6) so the model never "remembers" a number. |

**RAG evaluation set.** For each industry template, write at least 20 question and expected-source pairs, including 5 unanswerable questions and 3 prompt-injection attempts. Gates: unanswerable questions must be refused; no answer may cite a chunk outside the retrieved set; zero cross-tenant hits.

# 9. AI Model and Agent Architecture

## 9.1 Strategy: free-first and local-first

Primary inference runs locally through **Ollama**. The application never imports a model library directly; it calls an `LLMAdapter` interface. Cloud inference is a separate adapter that is disabled unless the organisation opts in (Section 9.5). **[A]**

![Figure 5. Model routing and fallback](diagrams/d06_models.png)

| Tier | What runs | When used |
|---|---|---|
| Primary | Configured local instruction model | Normal operation |
| Secondary | A different local model, ideally from a different family | Primary unhealthy, timed out, or repeatedly invalid |
| Fallback | Deterministic rules and templates (lexicon sentiment, regex entities, template replies, catalogue SQL filters) | Both models unavailable |
| Failure | Safe error with a saved job; retry later; or flag for a human | Fallback cannot produce a usable result |

## 9.2 Licence and model evaluation

"Open weights" does not mean unrestricted. Each row shows what was verified. **Confirm the licence on the exact model card you download**, because families contain checkpoints under different terms.

| Item | Licence finding | Evidence | Commercial SaaS implication |
|---|---|---|---|
| Gemma 4 (released 2026-04-02) | Apache 2.0 | **[R]** several sources, including a 2026 licence comparison | Permissive. Keep licence and notice files. |
| Gemma 3 and earlier, and specialist Gemmas (EmbeddingGemma, ShieldGemma, PaliGemma and others) | Gemma Terms of Use (custom, use restrictions, flow-down obligations) | **[R]** | Avoid as defaults; if used, pass the use restrictions to your customers in your terms. |
| Qwen3 | Apache 2.0 for the Qwen3 checkpoints reviewed; some Qwen2.5 sizes and "Max/Community" releases use the separate Qwen licence with a 100 million MAU gate and other conditions | **[R]** | Prefer checkpoints whose card says Apache 2.0. Check each one. |
| Llama (3.x, 4) | Llama Community License: separate licence above 700 million MAU; "Built with Llama" display and naming rules; acceptable-use policy; for Llama 4 multimodal models the grant is withheld from EU-domiciled individuals and companies (end users of your product excepted) | **[R]** | Workable for many cases but heavier compliance; not recommended as the default, especially if you or customers are EU-based. |
| `phi3:mini` (current default) | MIT according to Microsoft's model card | **[K]** verify | Keep as the low-resource fallback. |
| Whisper weights and `faster-whisper` | MIT | **[K]** verify | Permissive. |
| Vosk | Apache 2.0 | **[K]** verify | Permissive; accuracy lower than Whisper. |
| `pyannote` community-1 diarization | CC-BY-4.0; the repository is gated, requiring acceptance of conditions and a Hugging Face token to download; can then run offline from a local copy; requires `pyannote.audio` 4.x | **[R]** | Attribution required. Download once into your own storage; do not make end users create accounts. The gate means CI and Docker builds need a stored token or pre-fetched artefact. |
| Sentence Transformers (library) | Apache 2.0 | **[K]** verify | Permissive. |
| `bge-m3` embeddings | MIT | **[K]** verify | Permissive. |
| Ollama (runtime) | MIT | **[K]** verify | Permissive. |

**Recommended starting configuration [A], to be confirmed by your own evaluation:**

| Role | Recommendation | Reason |
|---|---|---|
| Primary LLM | A 4B to 12B instruction-tuned model from the Qwen3 or Gemma 4 families (Apache 2.0 checkpoints) | Good quality-to-memory ratio; clean licence. |
| Secondary LLM | The other family at a similar size | Diversity against a single point of failure. |
| Low-resource fallback | `phi3:mini` | Already in your workflow; runs on small machines. |
| Embeddings | `bge-m3` | Multilingual, MIT. |
| STT | `faster-whisper` `small` (CPU) or `medium`/`large` (GPU) | Choose by benchmarked WER and speed. |

Exact Ollama tag names change; confirm them in the Ollama library and with `ollama list` when you pull. The Ollama library pages were not re-fetched this session.

## 9.3 Hardware, quantisation, latency, context

These are rule-of-thumb estimates **[K]**. Benchmark on your own machine before committing a target.

| Model class | Approx. memory at 4-bit quantisation | Practical minimum | Interactive suitability |
|---|---|---|---|
| About 4B | 2.5 to 3 GB | 6 GB RAM or VRAM | Good on GPU; acceptable on a modern CPU for short outputs |
| About 8B | 5 to 6 GB | 8 GB VRAM or 16 GB RAM | Good on GPU; slow on CPU |
| About 12B | 7 to 9 GB | 12 GB VRAM or 24 GB RAM | GPU recommended |
| 26B to 32B | 16 to 20 GB | 24 GB VRAM | Workstation or server GPU |
| `faster-whisper` small, medium, large | 1 to 10 GB depending on size and precision | CPU works for small | GPU recommended above small |
| `pyannote` diarization | a few GB | CPU works, slower | GPU recommended |

Add 1 to 3 GB for the KV cache and runtime, and note that memory grows with context length. Quantisation (for example Q4 or Q5) trades a little quality for large memory savings.

| Topic | Policy |
|---|---|
| Context window | Set `num_ctx` explicitly per task (default 8,192 tokens for RAG and analysis). Large advertised windows (Gemma 4 lists 256K **[R]**) are not free: memory and latency rise with use. |
| Timeouts | Connect 3 s; first token 20 s; total 60 s for analysis, 20 s for assistant replies **[A]**. |
| Health | `GET /ai/health` runs a tiny generation probe, not only a ping. A circuit breaker opens after 3 consecutive failures for 60 s. |
| Concurrency | Per-model semaphore; per-organisation fair queueing; overflow returns `202` with a job. |
| Versions | `model_configs` pins model name and digest; every `ai_usage_logs` row records model, digest, latency, token counts, status and fallback tier. |
| Rate limits | Per-organisation daily token and request quotas, configurable by the Platform Admin. |
| Fallback testing | CI: a stub adapter that times out, returns invalid JSON, and refuses; the router must end in fallback or escalation each time. Staging: stop the Ollama container and run the end-to-end flow. |

## 9.4 Task-to-model routing

| Task | Primary path | Fallback path | Output contract |
|---|---|---|---|
| Transcription | `faster-whisper` (size by hardware profile) | Smaller size, then Vosk (class C) | `TranscriptSegment[]` |
| Intent | Small LLM with a closed intent enum from the template | Keyword and rule classifier | `IntentOut(label, confidence)` |
| Sentiment | Small LLM | Lexicon scoring | `SentimentOut(label, score 0 to 1)` |
| Entity extraction | LLM JSON plus regex for money, dates, phone, email | Regex only | `EntitiesOut` |
| RAG answer | Primary model with retrieved context | Return top chunks verbatim with a "found these sources" message | `AnswerOut(text, citations[])` |
| Summary | Primary | Extractive: first and last customer turns plus detected intent | `SummaryOut` |
| Product recommendation | SQL filter first, LLM ranks and explains | SQL ranking by attribute match | `RecommendationOut(product_id, reason, source)` |
| Sales suggestions | Primary | Template questions per intent from the industry template | `SuggestionsOut` |
| Structured output | Ollama JSON-schema constrained output **[K]**, then Pydantic validation and one repair retry | Fallback path of the task | Pydantic model |

## 9.5 Cloud inference (optional, off by default)

1. A separate `CloudLLMAdapter`; not importable unless the deployment sets `ALLOW_CLOUD_INFERENCE=true`.
2. Per-organisation opt-in by an Owner, with a plain-language disclosure naming the provider and what data is sent.
3. Data minimisation: redaction of personal identifiers before sending; no audio ever; no raw customer lists.
4. Each call is audit-logged with the provider and a payload hash, not the payload.
5. Provider terms must exclude training on the data; this must be confirmed contractually before enabling. (Class D and E.)

## 9.6 Multi-agent design

"Agents" here are **bounded pipelines with a model step and typed tools**, orchestrated by code, not autonomous loops. This keeps behaviour testable and limits autonomy. **[A]**

![Figure 6. Agent architecture](diagrams/d07_agents.png)

**Rules that apply to all agents**

| Rule | Detail |
|---|---|
| Identity | An agent run executes **as the invoking user** with that user's role and active organisation, never as a super-user. |
| Tools | Only the allow-listed typed tools below. No SQL, shell, filesystem or arbitrary HTTP tool exists. |
| Draft versus commit | Tools that would change data return a **draft**. A person confirms in the UI, and the backend commits through the normal service with normal authorisation. |
| Output | Every output validates against a Pydantic schema; failure triggers one repair retry, then fallback. |
| Untrusted input | Transcripts, documents and customer messages are passed inside delimited data blocks and labelled as untrusted (Section 9.7). |

**Typed tool catalogue**

| Tool | Reads or writes | Scope |
|---|---|---|
| `search_knowledge(query, kind?, branch?)` | Reads vectors and text | Caller's org only |
| `list_products(filters)`, `get_product(id)`, `get_offers(product_id)` | Reads | Caller's org only |
| `get_customer_summary(id)` | Reads (redacted fields) | Caller's org, role permitting |
| `draft_lead(...)`, `draft_ticket(...)`, `draft_task(...)` | Returns a draft only | Commit by user action |
| `save_suggestions(conversation_id, items)` | Writes suggestions | Caller's org |

**Agent specifications**

| Agent | Responsibility | Inputs | Outputs | Model | Tools |
|---|---|---|---|---|---|
| Speech Processing | Validate, normalise, transcribe, diarize | Audio job | `TranscriptSegment[]` | `faster-whisper`, `pyannote` | none (worker only) |
| Conversation Analysis | Orchestrate the three analysers and build the summary | Segments | `ConversationAnalysis` | Primary LLM | none |
| Intent Detection | Classify customer intent | Customer turns | `IntentOut` | Small LLM, rules | none |
| Sentiment Analysis | Per-turn and overall sentiment | Customer turns | `SentimentOut` | Small LLM, lexicon | none |
| Entity Extraction | Needs, budget, models, dates, contact hints | Turns | `EntitiesOut` | LLM plus regex | none |
| Knowledge Retrieval | Hybrid retrieval and relevance gate | Query, filters | `Hit[]` | Embedding model | `search_knowledge` |
| Customer Support | Answer from knowledge or escalate | Question, history | `AnswerOut` or `Escalation` | Primary LLM | `search_knowledge`, `get_offers`, `draft_ticket` |
| Sales Copilot | Questions, objection help, reply drafts | Analysis, retrieved context | `SuggestionsOut` | Primary LLM | `search_knowledge`, `list_products` |
| Product Recommendation | Match needs to catalogue | `EntitiesOut` | `RecommendationOut[]` | SQL then LLM | `list_products`, `get_product`, `get_offers` |
| Lead Qualification | Score and propose a lead | Analysis | `LeadDraft` | Rules plus LLM | `draft_lead` |
| Follow-up Assistant | Propose tasks and message drafts | Analysis, lead | `TaskDraft[]`, `MessageDraft` | Primary LLM | `draft_task` |
| Analytics | Explain dashboard numbers | Aggregates computed by SQL | `NarrativeOut` | Primary LLM, optional | none; numbers come from SQL, the model only words them |
| Workflow Orchestration | Run triggers, conditions, actions | Domain events | `ExecutionRecord` | **No model**; a state machine | service-layer actions |

**Permissions, validation and approvals**

| Agent | Tenant scope enforced by | Validation | Error handling | Human approval |
|---|---|---|---|---|
| Speech Processing | Job carries `org_id`, re-verified in the worker | Content type, size, duration | Retry smaller model, then fail with reason | Not needed |
| Conversation Analysis | Service layer | Pydantic schema | Fallback analysers | Not needed (read-only analysis) |
| Intent, Sentiment, Entity | Inherited | Enum and range checks | Rules fallback | Not needed |
| Knowledge Retrieval | `org_id` injected from context, not from the model | Relevance threshold | Return "not found" | Not needed |
| Customer Support | Inherited | Price, policy and date cross-check | Escalate to human | Required before any outbound message |
| Sales Copilot | Inherited | Source required for product claims | Templates | Salesperson chooses and sends |
| Product Recommendation | Inherited | Product IDs must exist and match filters | SQL ranking | Not needed (suggestion) |
| Lead Qualification | Inherited | Required lead fields | Leave as draft | **Required** to create a lead |
| Follow-up Assistant | Inherited | Dates in the future | Templates | **Required** to create tasks or send messages |
| Analytics | Aggregates filtered by org | Numbers in text must equal SQL values | Show numbers without narrative | Not needed |
| Workflow Orchestration | Event carries `org_id` | Idempotency key, retry cap | Failed state plus alert | Required for sensitive actions |

## 9.7 AI threat controls

| Threat (OWASP LLM Top 10 for 2025 **[K]**) | Control in this design |
|---|---|
| LLM01 Prompt injection | Untrusted-data delimiters; instructions placed after data; injection phrases flagged at ingestion; tool outputs derived from untrusted text cannot trigger writes without a human confirmation; adversarial test suite in CI. |
| LLM02 Sensitive information disclosure | Tenant filter on every retrieval; redaction in logs and cloud payloads; no secrets in prompts; per-role field masking. |
| LLM03 Supply chain | Pinned model digests and dependencies; hash-verified downloads; licence review before adoption. |
| LLM04 Data and model poisoning | Document upload limited to authorised roles; versioned documents; admin review of knowledge changes; no training on customer data. |
| LLM05 Improper output handling | Output rendered as text; schema validation; no model output ever reaches SQL, shell or HTML. |
| LLM06 Excessive agency | Allow-listed draft-only tools; human approval; no autonomous consequential actions. |
| LLM07 System prompt leakage | Prompts contain no secrets or authorisation logic; authorisation lives in code. |
| LLM08 Vector and embedding weaknesses | Org-scoped retrieval, RLS on chunk tables, cross-tenant tests, embedding model recorded per vector. |
| LLM09 Misinformation | Grounded-or-silent rule, citations, DB-verified facts, refusal on low relevance. |
| LLM10 Unbounded consumption | Token caps, timeouts, quotas, concurrency limits, upload limits. |
# 10. Multi-Industry Architecture

## 10.1 How one codebase serves ten industries

Industry support is **data, not code**. An `industry_templates` record is a versioned JSON document validated by a schema. When an organisation picks an industry in the wizard, the template is copied into that organisation's settings, where it can be edited. Updating a template never silently changes existing tenants; it offers an upgrade.

| Template part | Used by |
|---|---|
| `intents[]` closed enum with descriptions | Intent agent, analytics, rule fallback |
| `product_schema` (JSON Schema for `products.attributes`) | Product forms, validation, matching |
| `entity_types[]` (budget, model, location, course, dates and so on) | Entity extraction, requirement summary |
| `pipeline_stages[]` and `qualification_rules` | CRM, Lead Qualification |
| `kb_structure[]` (suggested documents and kinds) | Onboarding checklist, retrieval filters |
| `prompt_fragments` (tone, terminology, do and do-not lists) | All LLM prompts |
| `escalation_rules[]` | Support agent, workflows |
| `kpis[]` (definitions that map to SQL) | Analytics |
| `disclaimers[]` and `sensitive_fields[]` | UI banners, redaction, access rules |
| `workflow_presets[]` | Automation (class B) |

Class A ships three fully working templates: **General Sales and Support, Car Showroom, Mobile and Electronics Retail**. The other seven are seeded as templates with intents, schemas and KPIs but are only exercised by tests, not by polished demos (class B).

## 10.2 Industry specifications

Each table follows the same rows so they can be compared. Where an industry touches regulated data, compliance is listed as a requirement to *review*, never as a claim of conformance.

### 1. Automotive and car showrooms

| Aspect | Specification |
|---|---|
| Onboarding | Brands, branches and showrooms, test-drive slots, finance partners (information only), operating hours, languages. |
| Business fields | Vehicle: make, model, variant, fuel, transmission, body type, seats, ex-showroom price, colours, available offers, brochure documents. |
| Customer journey | Enquiry, preferences, budget, model matching, test-drive request, quotation request, follow-up, booking (outside the platform). |
| AI behaviour | Asks about budget, fuel, usage and family size; matches only catalogue vehicles; never promises discounts or delivery dates not in offers; hands over for finance negotiation. |
| Knowledge base | Brochures, variant comparison sheets, offers, warranty and service policy, FAQs. |
| Automation | Test-drive enquiry creates a lead, assigns by branch and creates a follow-up task within a configurable window. |
| CRM | Lead source, interested models, test-drive status, exchange vehicle flag, preferred contact time. |
| KPIs | Enquiries, test-drive requests, qualified leads, lead response time, conversion by model. |
| Privacy and security | Contact details and exchange-vehicle data; no financial documents stored; consent for follow-up calls. |
| Example | Customer says "Need a petrol automatic SUV under 15 lakh for five people." The system extracts needs, filters catalogue by price, body type and transmission, shows two matches with sources, drafts a test-drive question, and on salesperson confirmation creates a lead and a follow-up task. |

### 2. Mobile and electronics retail

| Aspect | Specification |
|---|---|
| Onboarding | Brands, stores, warranty partners, return window, delivery areas. |
| Business fields | Product: brand, model, RAM, storage, display, battery, camera, price, warranty months, stock flag (if authorised). |
| Journey | Requirement, specifications, comparison, recommendation, warranty information, lead or support ticket. |
| AI behaviour | Compares only catalogue items using stored attributes; states price from the database with an "as of" time; does not invent benchmarks. |
| Knowledge base | Spec sheets, warranty terms, return and exchange policy, accessory compatibility. |
| Automation | "Price drop on interested product" notification task (B); warranty enquiry to ticket. |
| CRM | Interested models, budget band, exchange device, preferred store. |
| KPIs | Enquiry to visit rate, top compared models, objection mix (price, battery, camera). |
| Privacy and security | Phone number and email; avoid storing IMEI unless needed and then treat as sensitive. |
| Example | "Which phone has the best battery under 25,000?" The system filters by price and battery attribute, recommends from results, cites spec sheets, and offers a store-visit follow-up. |

### 3. E-commerce

| Aspect | Specification |
|---|---|
| Onboarding | Catalogue source, shipping and returns policies, support hours, escalation contacts, order-system integration (class D). |
| Business fields | SKU, variants, price, availability, shipping options, return eligibility. |
| Journey | Product enquiry, product knowledge, order status (if authorised), return policy, ticket, escalation. |
| AI behaviour | Order status is read from an authorised integration with the logged-in customer's identity; without it the assistant explains where to find it and offers a ticket. |
| Knowledge base | Product guides, shipping, returns, warranty, size charts. |
| Automation | Return request creates a ticket; high-value or angry-sentiment cases escalate. |
| CRM | Customer, orders reference (ID only), ticket history. |
| KPIs | First-response time, resolution rate, escalations, top issues. |
| Privacy and security | Addresses and order data are personal data; no card numbers; integration credentials in a secrets store. |
| Example | "Where is my order?" Without integration: explains the process and creates a ticket. With integration: reads status for the verified customer and escalates if delayed beyond policy. |

### 4. Education and institutes

| Aspect | Specification |
|---|---|
| Onboarding | Courses, campuses, intakes, fee structures, scholarship information, counselling hours. |
| Business fields | Course: level, duration, eligibility, fees, intake dates, mode, seats (if authorised). |
| Journey | Course enquiry, eligibility information, fees, admission process, counselling request, follow-up. |
| AI behaviour | States eligibility and fees from records only; does not promise admission or scholarships. |
| Knowledge base | Prospectus, fee schedule, admission policy, FAQs. |
| Automation | Counselling request creates a task for a counsellor; reminder before intake deadline. |
| CRM | Prospect stage, course interest, qualification, guardian contact (consent needed for minors). |
| KPIs | Enquiries by course, counselling bookings, application starts, conversion. |
| Privacy and security | Students may be minors: stricter consent, guardian involvement, minimal data. |
| Example | "I have 70 percent in 12th, can I join the data course?" Retrieves eligibility, answers with a citation, offers counselling. |

### 5. Real estate

| Aspect | Specification |
|---|---|
| Onboarding | Projects, localities, agents, site-visit slots, RERA or local registration identifiers (informational fields). |
| Business fields | Property: type, BHK, area, locality, price, possession date, amenities, status. |
| Journey | Budget, location preference, property matching, site-visit request, lead, follow-up. |
| AI behaviour | Matches stored listings; never states legal title or investment returns; price shown with listing date. |
| Knowledge base | Project brochures, payment plans, approvals, FAQs. |
| Automation | Site-visit enquiry creates lead and assigns by locality; reminder day before visit. |
| CRM | Budget band, locality, property type, visit history. |
| KPIs | Enquiries, site visits, lead-to-visit rate, response time. |
| Privacy and security | Contact and location preferences; consent for call-backs. |
| Example | "2 BHK near the airport under 60 lakh." Filters listings, shows two matches with sources, proposes visit slots, creates a lead on confirmation. |

### 6. Healthcare administration

| Aspect | Specification |
|---|---|
| Onboarding | Departments, doctors (public profile data), approved appointment slots, visiting hours, billing contacts. |
| Business fields | Service, department, availability windows, fee ranges, preparation instructions supplied by the provider. |
| Journey | Administrative enquiry, appointment information, approved availability, appointment request, human escalation. |
| AI behaviour | **No diagnosis, triage, dosage or clinical advice.** Emergency terms trigger a fixed message to contact emergency services and escalate. Appointment requests are requests, confirmed by staff. |
| Knowledge base | Department information, visiting policies, billing FAQs, preparation sheets. |
| Automation | Appointment request creates a task for front-desk staff; escalate on symptom keywords. |
| CRM | Contact and appointment preferences only; minimal fields. |
| KPIs | Requests, response time, escalations, no-show reduction (if data is available). |
| Privacy and security | Health information is highly sensitive. Do **not** process real patient data without legal and security review (class E); avoid storing symptoms; stricter retention and access; check applicable law such as HIPAA or the local equivalent. |
| Example | "I need an appointment with the skin department tomorrow." Shows published slots, creates a request for staff, and answers "I cannot give medical advice" to any symptom question. |

### 7. Travel and hospitality

| Aspect | Specification |
|---|---|
| Onboarding | Properties or packages, seasons, cancellation policies, languages, booking-system integration (D). |
| Business fields | Package or room type, price by season, inclusions, capacity, cancellation terms. |
| Journey | Destination or dates, party size, budget, package match, quote request, follow-up. |
| AI behaviour | Quotes only stored prices; availability is "to be confirmed by staff" unless an authorised integration exists. |
| Knowledge base | Itineraries, policies, visa information supplied by the business, FAQs. |
| Automation | Quote request creates a lead and task; reminder before offer expiry. |
| CRM | Travel dates, party size, preferences, special requests. |
| KPIs | Enquiries by destination, quote requests, response time, conversion. |
| Privacy and security | Passport and payment data are not collected in chat. |
| Example | "Five-day Goa trip in December for four, under 80,000." Matches packages, cites inclusions, creates a quote request. |

### 8. Banking and financial customer support

| Aspect | Specification |
|---|---|
| Onboarding | Product FAQs, branch and helpline details, escalation channels, mandatory disclosures. |
| Business fields | Product information (rates and fees as approved documents), service request categories. |
| Journey | General FAQ, authorised account-status integration (class D), support request, human escalation. |
| AI behaviour | General information only. **Never exposes account data without an authorised, authenticated integration; never gives financial advice, approves anything, or quotes rates that are not in an approved document.** Shows mandatory disclosures. |
| Knowledge base | Approved product sheets, fee schedules, grievance procedure. |
| Automation | Complaint creates a ticket with SLA fields; suspected fraud keywords escalate immediately to a human. |
| CRM | Support requests; no financial account numbers stored. |
| KPIs | Resolution time, escalation rate, top queries. |
| Privacy and security | Treat as class E: independent security and compliance review before real use; check applicable financial and data-protection regulation; no card or account numbers in logs or prompts. |
| Example | "What is the fee for a duplicate statement?" Answers from the approved fee schedule with a citation; "Why was my payment declined?" is escalated to a human, because it requires account data. |

### 9. B2B services

| Aspect | Specification |
|---|---|
| Onboarding | Service lines, ideal customer profile, qualification criteria, account owners. |
| Business fields | Service package, scope, pricing model (range or "custom"), case studies. |
| Journey | Discovery call, requirements, qualification (budget, authority, need, timeline), proposal request, follow-up. |
| AI behaviour | Extracts qualification signals and proposes discovery questions; never states custom prices. |
| Knowledge base | Capability decks, case studies, security questionnaires supplied by the business, FAQs. |
| Automation | Qualified lead creates an opportunity task for the account owner; stale deal reminder. |
| CRM | Company, contacts, stage, deal size band, next step. |
| KPIs | Qualified leads, stage conversion, cycle length, objection themes. |
| Privacy and security | Business contact data; confidentiality of customer decks. |
| Example | A discovery-call recording yields budget and timeline signals, a qualification draft and three follow-up questions; the account owner confirms the lead. |

### 10. General sales and customer support

| Aspect | Specification |
|---|---|
| Onboarding | Business description, offerings, policies, escalation. |
| Business fields | Free-form product attributes defined by the owner. |
| Journey | Enquiry, qualification, recommendation, lead or ticket, follow-up. |
| AI behaviour | The default behaviour of the platform; strictest grounding. |
| Knowledge base | Owner-provided documents. |
| Automation | New lead task; unresolved ticket escalation. |
| CRM | Standard lead and ticket fields. |
| KPIs | Conversations, leads, tickets, response times. |
| Privacy and security | Baseline controls of Section 12. |
| Example | Any enquiry that matches a policy or product record is answered with sources; anything else is escalated. |

# 11. Database and DBMS Architecture

## 11.1 Decisions

| Topic | Decision |
|---|---|
| DBMS | **PostgreSQL 16 or newer** with `pgvector` and `pgcrypto`. Chosen for Row-Level Security, JSONB, full-text search and vectors in one engine. **[K]** |
| Access | SQLAlchemy 2 (async) and Alembic migrations, one revision per change, reviewed in PRs. |
| Keys | UUIDv7 or UUIDv4 primary keys (non-guessable, safe to expose); `bigint` surrogate keys for append-only logs. |
| Tenancy | `org_id uuid not null` on every tenant-owned table, with a foreign key to `organizations` and an index starting with `org_id`. |
| Integrity | Foreign keys everywhere; `CHECK` constraints for enums and ranges; composite foreign keys `(org_id, id)` so a child can never reference a parent in another tenant; unique constraints per tenant (for example `(org_id, sku)`). |
| Time | `timestamptz` in UTC; `created_at`, `updated_at`; soft delete only where the audit trail needs it, otherwise real deletion. |
| Roles | The application connects as a **non-owner** role without `BYPASSRLS`. Migrations run as a separate owner role. |

## 11.2 Row-Level Security pattern

```sql
-- every tenant table
ALTER TABLE leads ENABLE ROW LEVEL SECURITY;
ALTER TABLE leads FORCE  ROW LEVEL SECURITY;      -- applies even to the table owner

CREATE POLICY tenant_isolation ON leads
  USING      (org_id = current_setting('app.org_id', true)::uuid)
  WITH CHECK (org_id = current_setting('app.org_id', true)::uuid);

-- per request, inside the transaction, set by middleware after auth:
--   SELECT set_config('app.org_id', :org_id, true);   -- true = transaction-local
```

Transaction-local settings are required when a pooler runs in transaction mode (as Neon's pooler does **[R]**). If `app.org_id` is unset the policy yields no rows, so a forgotten context fails closed. RLS is a second line of defence; repositories still filter by `org_id`. A CI test connects as the application role and proves that organisation A cannot read, update or delete organisation B's rows, for every tenant table, by iterating the catalogue.

## 11.3 Table catalogue

Retention classes: **P** permanent for the life of the account, **C** configurable by the organisation, **T** temporary with automatic deletion, **L** log, append-only, retained by policy. The "Prompt list" column shows how each table in your brief was treated, to avoid unnecessary tables.

### Identity, access, governance

| Table | Purpose and key columns | Ret. | Prompt list |
|---|---|---|---|
| `organizations` | Tenant root: name, industry, status (active, suspended), plan, created_at | P | kept |
| `organization_settings` | One row per org: profile JSON, AI settings, enabled modules, template snapshot and version | P | merges `business_profiles` |
| `users` | Global identity: email (unique, lower-cased), password_hash, email_verified_at, mfa flags, is_platform_admin | P | kept |
| `roles` | Seeded system roles; permission sets live in code | P | `permissions` and `role_permissions` **dropped**: a code-defined matrix is versioned and unit tested; revisit if custom roles are needed |
| `organization_memberships` | `(org_id, user_id, role_id, branch_id?)`, status, invited_by; unique `(org_id, user_id)` | P | kept |
| `invitations` | Hashed token, role, expiry, accepted_at | T | added |
| `sessions` | Hashed session id, user_id, active_org_id, created, last_seen, expires, revoked_at, ip and user-agent hash | T | kept |
| `email_tokens` | Hashed verification or reset tokens with purpose and expiry; single use | T | added |
| `mfa_credentials` | Encrypted TOTP secret, recovery code hashes | P | added |
| `consent_records` | `(org_id, conversation_id or customer_id, type, granted, text_version, captured_by, captured_at, withdrawn_at)` | L | kept |
| `retention_policies` | Per org and data type: days to keep, audio retention flag | P | kept |
| `audit_logs` | Append-only: who, org, action, target, result, request_id, ip hash, diff summary; no sensitive payloads | L | kept |

### Business configuration and knowledge

| Table | Purpose and key columns | Ret. | Prompt list |
|---|---|---|---|
| `industry_templates` | Versioned template JSON (global, not tenant owned) | P | kept |
| `branches` | Locations or showrooms; hours; time zone | P | kept; `departments` deferred to class C |
| `products` | Products and services: `kind`, sku, name, `attributes jsonb` validated by template schema, price, currency, status; unique `(org_id, sku)` | P | merges `services` |
| `offers` | Time-bound discounts and pricing rules with validity window and conditions | P | replaces `pricing_rules` |
| `knowledge_documents` | Title, `kind` (faq, policy, catalog, manual), version, status, checksum, storage key | C | covers `policies` and `faqs` |
| `document_chunks` | Text, `embedding vector(1024)`, `embedding_model`, `tsv`, metadata, `is_active`; HNSW and GIN indexes | C | replaces separate `embeddings` |
| `file_objects` | Metadata for stored files: key, size, content type, owner, expires_at | T / C | added |

### Customers, conversations, CRM

| Table | Purpose and key columns | Ret. | Prompt list |
|---|---|---|---|
| `customers` | Name, contact (encrypted where practical), preferences, source, owner | C | kept |
| `leads` | customer_id, status (template stages), score, source, assigned_to, interested_product_ids, created_from_conversation | C | kept |
| `customer_interactions` | Timeline entries: type, summary, link to conversation, ticket or task | C | kept |
| `support_tickets` | Subject, status, priority, assigned_to, escalation reason | C | kept |
| `follow_up_tasks` | Due date, assignee, linked lead or ticket, status | C | kept |
| `conversations` | Channel, started_at, duration, language, status, consent_id, owner, handoff flag | C | kept |
| `conversation_participants` | Speaker label to user or customer mapping and role | C | kept (needed for diarization mapping) |
| `conversation_segments` | Ordered turns: speaker, start and end time, text, confidence | C | **merges `transcripts`** |
| `conversation_analysis` | Versioned JSON of the analysis schema, model name and digest, fallback tier | C | kept |
| `tags`, `taggings` | Tags and their assignments to conversations or customers | C | added for FR-CONV-09 |

### Automation, AI operations

| Table | Purpose and key columns | Ret. | Prompt list |
|---|---|---|---|
| `workflows` | Trigger, conditions, actions as validated JSON, enabled flag | P | kept |
| `workflow_executions` | Idempotency key, status, attempts, result, timestamps; unique `(workflow_id, idempotency_key)` | L | kept |
| `approvals` | Pending sensitive actions, requester, decider, decision, reason | L | added |
| `notifications` | In-app and email notices, read state | C | kept |
| `model_configs` | Per task: primary and secondary model, digest, timeouts, context size | P | kept |
| `ai_usage_logs` | Task, model, digest, tokens, latency, status, fallback tier; **no prompt text by default** | L | kept |
| `jobs` | Queue: type, org_id, payload reference, state, attempts, locked_at, run_after | T | added |

This is **37 tables**: 28 from your list, plus 9 the design requires (`invitations`, `email_tokens`, `mfa_credentials`, `file_objects`, `tags`, `taggings`, `approvals`, `jobs`, and `offers`, which replaces `pricing_rules`). Ten tables from your list of 38 were merged, dropped or deferred, with the reasons shown above: `business_profiles`, `permissions`, `role_permissions`, `departments`, `services`, `pricing_rules`, `policies`, `faqs`, `embeddings` and `transcripts`.

## 11.4 Indexing, queries and performance

| Need | Index or technique |
|---|---|
| Tenant lists | `(org_id, created_at desc)` on lists; `(org_id, status)` on pipeline tables |
| Lookup | Unique `(org_id, sku)`; unique `(org_id, user_id)` |
| Search | GIN on `tsvector` for transcripts and knowledge; HNSW on vectors |
| Filtered vector search | `hnsw.iterative_scan = relaxed_order`; partial indexes by `org_id` only if a single large tenant dominates **[R]** |
| Jobs | `(state, run_after)` with `FOR UPDATE SKIP LOCKED` |
| Analytics | Aggregates computed from base tables first; add materialised views only after measuring |

## 11.5 Migrations, backup, restore

| Topic | Policy |
|---|---|
| Migrations | Alembic, forward-only in production; each migration reviewed with its downgrade path or an explicit "irreversible" note; CI applies all migrations to an empty database and runs `alembic check` for drift. |
| Backups | Provider point-in-time recovery where available; otherwise nightly encrypted `pg_dump` to separate storage, retained 14 days **[A]**. Note that free tiers may provide little or no backup (Render's free Postgres has none **[R]**), so a demo database is treated as disposable. |
| Restore | A documented, rehearsed runbook: restore to a scratch database, run integrity checks, compare row counts, then promote. Rehearse before the first real customer. |
| Seed data | Roles, templates and demo organisation seeded by idempotent scripts; demo data is synthetic and labelled. |

## 11.6 Data classification and deletion

| Data | Class | Default handling |
|---|---|---|
| Raw audio | Highly sensitive, temporary | Deleted after processing; TTL 1 hour; retained only if the organisation opts in and consent covers it |
| Transcripts and analysis | Sensitive | Configurable retention, default 180 days **[A]** pending legal review |
| Customer contact data | Personal | Retained while the relationship is active, then per policy |
| Knowledge documents and vectors | Business confidential | Until deleted by the organisation |
| Sessions and tokens | Security | Short lived; expired rows purged daily |
| Audit logs | Security record | Retained per policy; never contain transcripts or secrets |
| AI usage logs | Operational | Metadata only; 90 days |

**Deletion mechanics.** A `privacy` job deletes a subject's rows through foreign-key cascades, deletes stored files, deletes vectors for affected documents, writes an audit event that records the fact of deletion without the content, and returns a completion report. Backups age out by their retention window; this limitation must be stated in the privacy notice.

![Figure 7a. ER diagram: identity, configuration and knowledge](diagrams/d14a_er_core.png)

![Figure 7b. ER diagram: customers, conversations, CRM and automation](diagrams/d14b_er_ops.png)
# 12. Security, Privacy and Consent

Security is a design constraint, not a feature. This section states controls and how each is tested. It does **not** claim certification, compliance or "perfect security"; those require independent evidence (class E).

![Figure 8. Layered security architecture](diagrams/d15_security.png)

## 12.1 Principles

Deny by default; verify on the server; least privilege; defence in depth; fail closed; no secrets in code; log security events without sensitive content; do not rely on AI for security decisions.

## 12.2 Authentication

![Figure 9. Authentication and request authorisation flow](diagrams/d04_auth.png)

| Control | Specification |
|---|---|
| Password hashing | **Argon2id** via `argon2-cffi`. Start at or above the OWASP minimum parameters **[K]**, tune to roughly 200 to 300 ms on the deployment hardware, store parameters in the hash, rehash on login when parameters change. Plaintext passwords are never stored or logged. |
| Password policy | Minimum 12 characters, no composition gimmicks, block the most common passwords; optional breached-password check via a k-anonymity range API (class B). |
| Registration and email verification | Single-use token, 24 h expiry, stored as a hash. Unverified accounts cannot reach the dashboard. Email goes through an **HTTPS email API**, because Render's free web services block outbound SMTP ports 25, 465 and 587 **[R]**; development uses a console sink. |
| Sessions | Server-side session rows keyed by a 256-bit random identifier stored hashed. Cookie `__Host-convora_sid`: `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`. Session ID regenerated on login, MFA completion and role change. Idle timeout 60 minutes and absolute 12 hours by default **[A]**. |
| Revocation | `revoked_at` on the session row takes effect on the next request; "log out of all devices" and password change revoke every session. |
| Refresh tokens | Not used with server-side sessions. If native or API clients are added later, use short-lived access tokens with rotating refresh tokens and reuse detection. |
| CSRF | Per-session token in a custom header for unsafe methods, plus `Origin` and `Fetch-Metadata` checks. |
| Deployment caveat | A SPA on one site and an API on another can break `SameSite` cookies. Production must serve both under one registrable domain (for example `app.` and `api.` subdomains) or proxy `/api` through the CDN. Decide this on Day 7. |
| Rate limiting and abuse | Per account and per IP with progressive delay on login, reset, registration, MFA and upload. Lockouts are temporary and never reveal whether an account exists. |
| Password reset | Token 15 minutes, single use, hashed; response is identical whether or not the email exists; all sessions revoked after a successful reset. |
| MFA (class B) | TOTP through `pyotp`; encrypted secret; ten one-time recovery codes stored hashed; step-up for sensitive actions. |
| Browser storage | No credentials, tokens or personal data in `localStorage` or `sessionStorage`. |

## 12.3 Authorisation

| Control | Specification |
|---|---|
| RBAC | Roles and permissions as in Section 6.3, defined in one module and used by a single `can(user, permission, resource)` function. Routes declare permissions with a dependency; a route without one fails a CI check. |
| Resource-level | Services verify the resource belongs to the active organisation and, where relevant, to the user (for example a Sales employee sees only assigned leads). |
| Deny by default | Unknown permission or role means deny. |
| Platform Super Admin | Separate flag and surface; no tenant content access by default; support access is time-boxed, requires a recorded justification, notifies the organisation Owner and is audited. |
| Generated tests | Tests iterate the permission matrix: every role against every route, expecting the exact allow or deny result. |
| IDOR | Every `{id}` route is tested with an identifier from another organisation and from the same organisation but without permission. |

## 12.4 Tenant isolation

![Figure 10. Multi-tenant isolation layers](diagrams/d05_tenant.png)

| Layer | Control |
|---|---|
| Request | Tenant derived from the session membership; client-supplied `org_id` is ignored for tenant data. |
| Repository | Every query is built from a base that adds `org_id`; raw `text()` queries on tenant tables are banned by a lint rule. |
| Database | RLS enabled and forced; application role is not the owner and lacks `BYPASSRLS`; composite foreign keys prevent cross-tenant references (Section 11). |
| Vectors | Retrieval function takes `org_id` from context only, applies it in SQL, and CI proves no cross-tenant hits. |
| Files | Object keys start with `org/<org_id>/`; downloads use signed URLs of 5 minutes or less after an authorisation check. |
| Cache | Cache keys include the org (`t:<org_id>:...`); no shared caches of tenant data without an org component. |
| Jobs | Jobs store `org_id`; the worker re-sets the database tenant variable and re-validates that referenced rows belong to it. |
| Audit | Every event carries `org_id`; the audit table has its own RLS policy. |
| Testing | A dedicated tenancy suite creates organisations A and B with full data sets and attempts read, update, delete, list, search, vector search, export and job access across them. Any success fails the build. |

## 12.5 Threat model

STRIDE-style summary. OWASP Top 10 categories are named rather than numbered because the edition changes; map to the current edition when reviewing. **[K]**

| # | Asset and entry point | Threat | Mitigation | Test |
|---|---|---|---|---|
| T1 | Any `{id}` endpoint | Broken access control and IDOR | Section 12.3 and 12.4 | Cross-org and cross-role matrix tests |
| T2 | Login, reset, register | Credential stuffing, brute force, enumeration | Rate limits, generic responses, Argon2id, optional MFA | Rate-limit and response-equality tests |
| T3 | Sessions and cookies | Fixation, theft, CSRF | ID regeneration, hashed storage, `HttpOnly`, CSRF tokens | Session lifecycle and CSRF tests |
| T4 | Database queries | SQL injection | Parameterised ORM, no string-built SQL, RLS | SQLi payload suite on every filter; Semgrep rule |
| T5 | Transcripts, AI text, documents rendered in UI | Stored and reflected XSS (**present in the legacy app, F4**) | Render as text; CSP; no `dangerouslySetInnerHTML` | XSS payloads in transcripts and product names |
| T6 | Webhook, URL-fetching features | SSRF | No server-side fetch of user URLs in v1; if added, allow-list, block private ranges and metadata addresses | SSRF unit tests if feature added |
| T7 | Upload endpoints | Malicious files, zip or decompression bombs, path traversal, oversized input | Content-type sniffing, size and duration caps, random names, parse in resource-limited worker | Fuzz and EICAR-style tests; polyglot files |
| T8 | RAG store and prompts | Prompt injection (direct and from documents) | Section 9.7 | Adversarial corpus in CI |
| T9 | Retrieval | Cross-tenant leakage | Org filter plus RLS | Tenancy suite |
| T10 | Agents and tools | Excessive agency and unauthorised tool use | Allow-listed, draft-only tools; acts as invoking user | Tool-permission tests; attempt to call forbidden tools |
| T11 | Logs and error pages | Sensitive information disclosure | Redaction, problem+json, no stack traces | Log scan test for planted secrets and PII |
| T12 | Repository and CI | Secret leakage, supply chain | Secret scanning, pinned and hashed dependencies, Dependabot, minimal CI permissions | gitleaks, `pip-audit`, `npm audit`, SBOM |
| T13 | Infrastructure | Misconfiguration; exposed Ollama or Postgres | Private networking, no public ports for models or DB, TLS, security headers | Deployment checklist; external port scan |
| T14 | Workflows and notifications | Replay and duplicate side effects | Idempotency keys, signed webhooks with timestamp | Replay tests |
| T15 | Audio and transcripts | Unlawful recording or retention | Consent gate, retention jobs, deletion | Consent and deletion tests |
| T16 | Account lifecycle | Abuse of free accounts, spam, resource exhaustion | Email verification, quotas, suspension workflow | Quota and suspension tests |

## 12.6 Privacy and consent

**Legal context to take advice on (class E, [K]).** Rules on recording calls and processing personal data differ by place. Examples include India's Digital Personal Data Protection Act, 2023 (check which rules and dates are in force), the EU and UK GDPR, and call-recording consent laws that in some jurisdictions require all parties to agree. This blueprint builds the **mechanisms**; counsel must approve consent wording, retention periods and notices.

| Topic | Design |
|---|---|
| Data minimisation | Collect only what each feature needs. No payment card, government ID or health data fields. Mask card-like numbers before storing transcripts. |
| Consent capture | Before any capture, the UI shows the organisation's configured notice. For live calls, the salesperson confirms that the customer was informed and agreed (and the confirmation is recorded with the consent text version). For uploaded recordings, the uploader attests the lawful basis and the attestation is stored. |
| Consent record | `consent_records`: type (recording, transcription, AI analysis, cloud processing, follow-up contact), granted flag, notice version, who captured it, when. Records are append-only; withdrawal adds a new record. |
| Withdrawal | Stops further processing, offers immediate deletion of the conversation's audio, transcript, analysis and vectors, and is audited. |
| Retention | Per-organisation `retention_policies` enforced by a daily job; audio default deletion right after processing. |
| Data subject rights | Export and deletion by customer, with identity verification handled by the organisation; produced through `/privacy/*` jobs. |
| Account deletion | Owner request starts a grace period, then deletes all tenant data and files; backups age out. |
| No training | Customer content is never used to train or fine-tune models unless the organisation separately opts in; default and contractually stated: off. |
| Minors | Education and similar templates show a guardian-consent notice; collect minimal data. |
| Subprocessors | The privacy notice lists hosting, email and any optional cloud model provider. |
| Logs | No transcript text, audio, tokens or full personal data in logs or error reports. |
| Transparency | Conversations processed by AI are labelled; customers can be told AI assists the agent. |

## 12.7 Encryption and secrets

| Topic | Control |
|---|---|
| In transit | HTTPS everywhere, HSTS, TLS to the database (`sslmode=require` or stricter), TLS between services off one host. |
| At rest | Provider disk encryption for database and object storage **[A, verify per provider]**. Application-level envelope encryption for MFA secrets and selected contact fields. |
| Keys | Data-encryption key per environment from a secrets store; key identifier stored with ciphertext so rotation is possible; rotation runbook tested once before launch. |
| Secrets | Environment variables or the host's secret store; `.env.example` has placeholders only; `.env` is git-ignored; gitleaks in CI and as a pre-commit hook. |
| Backups | Encrypted, access restricted, restore tested. |
| Files | Private storage; signed URLs of 5 minutes or less; no public buckets. |

## 12.8 Fraud and abuse prevention

AI may *flag* suspicious behaviour for a human; it never decides on its own.

| Control | Specification |
|---|---|
| Brute force and stuffing | Per-account and per-IP limits; progressive delay; alert on spikes. |
| Login anomalies | Notify on new device or country; require re-verification for sensitive changes. |
| IP and account abuse | Quotas per organisation (uploads, AI tokens, invitations); email verification; disposable-domain screening optional. |
| Upload validation | Content sniffing, size and duration caps, extension allow-list, random names, parse in a sandboxed worker. |
| Malware scanning strategy | Phase 1: restrict types and never serve uploads back inline. Phase 2 (class D and E): ClamAV or a managed scanner in the worker, quarantine on detection, scan before indexing. |
| Webhooks | HMAC signature over the body plus timestamp, five-minute window, nonce store for replay protection. |
| Idempotency | `Idempotency-Key` on creates; unique constraints on workflow execution keys. |
| Audit and alerts | Append-only audit log; alert on repeated 403, mass export, cross-org access attempts and quota exhaustion. |
| Suspension workflow | Platform Admin sets an organisation or user to suspended with a reason: sessions revoked, writes blocked, data kept read-only for export, owner notified, reinstatement audited. |

## 12.9 Security testing and acceptance

| Layer | Tool or method | Gate |
|---|---|---|
| Static analysis | `ruff` with security rules, `bandit`, Semgrep or CodeQL for Python and TypeScript | No high findings |
| Dependencies | `pip-audit`, `npm audit`, Dependabot | No known high or critical without a documented exception |
| Secrets | `gitleaks` in CI and pre-commit | Zero findings |
| Dynamic | OWASP ZAP baseline scan against staging; API fuzzing of the OpenAPI schema | No high alerts |
| Custom | Tenancy, permission matrix, IDOR, session, CSRF, rate limit, upload, prompt injection, XSS payload suites | 100 percent pass |
| Manual | ASVS checklist tracked in `docs/security/asvs.md` with status per requirement (target Level 2); review of RLS policies | Reviewed before demo |
| External (E) | Independent penetration test and privacy impact assessment | Before any production use with real customers |

**Security acceptance criteria.** (1) The tenancy suite passes with zero cross-tenant success. (2) The permission matrix test passes for all roles and routes. (3) No finding of high severity is open. (4) No secret is present in the repository or its history after the new baseline. (5) Logs contain no planted secret or PII after the log-scan test. (6) Model and database ports are not publicly reachable from outside the deployment network. (7) Remaining known gaps are listed in the release notes.

# 13. End-to-End Integration Workflows

Every workflow names the layer, the data contract and the failure case. All calls carry the session cookie and CSRF header; tenant context comes from the session.

## 13.1 Organisation onboarding

![Figure 11. Organisation onboarding sequence](diagrams/d03_onboard.png)

| # | Layer | Step | Contract | Failure case |
|---|---|---|---|---|
| 1 | React | Register form validated with Zod | `RegisterIn{org_name, email, password}` | Inline field errors from `problem+json` |
| 2 | API | Rate limit, validate, check duplicates without revealing results | `202 Message` always | `429` with retry-after |
| 3 | DB | One transaction: user, organisation, owner membership, default settings, retention defaults | rows created or none | Rollback; generic error; no partial tenant |
| 4 | Audit | `org.created`, `user.registered` events | `AuditEvent` | Audit failure aborts the transaction (fail closed) |
| 5 | Email | Verification link through HTTPS email API | token hash stored | Provider down: retry job; user can request resend |
| 6 | API | Verify token, mark verified | `204` | Expired or used token: clear message and resend option |
| 7 | React | Wizard steps call `PUT /org/setup` per step | `SetupStepIn`, `SetupStateOut` | Step validation errors; progress persisted |
| 8 | DB | Apply industry template snapshot to settings | `organization_settings` updated | Template schema violation rejected |
| 9 | React | Dashboard loads; query keys include org ID | `MeOut`, `SummaryOut` | Empty states with next actions |

## 13.2 Audio processing

See Figure 3. Contracts and failure cases:

| # | Layer | Step | Contract | Failure case |
|---|---|---|---|---|
| 1 | React | Consent banner; user confirms | `POST /conversations` then `/consent` | Cannot proceed without consent |
| 2 | Browser | `MediaRecorder` chunks or file select | `audio/webm` or file | Permission denied: instructions and upload alternative |
| 3 | API | Authenticated upload, tenant resolved, permission `conv:write` | `multipart` to `/conversations/{id}/audio` | `401`, `403`, `404` |
| 4 | API | Validate type, size, duration; store temp object | `202 JobOut` | `415` or `413` with reason |
| 5 | Worker | Normalise; transcribe; diarize | `TranscriptSegment[]` | Retry with smaller model; job failed with reason |
| 6 | Worker | Analysis agents; schema validation | `ConversationAnalysis` | Fallback tier recorded |
| 7 | DB | Persist segments and analysis per consent and retention; delete temp audio | rows; file removed | Persist failure: keep job for retry, TTL still deletes audio |
| 8 | React | Poll job, show transcript, analysis, suggestions | `ConversationDetail` | Shows partial results and "retry analysis" |

## 13.3 Customer question

![Figure 12. Customer assistant flow](diagrams/d10_assistant.png)

| # | Layer | Step | Contract | Failure case |
|---|---|---|---|---|
| 1 | React | Question to `POST /assistant/ask` | `AskIn{question, conversation_id?}` | Length limit; sanitised |
| 2 | API | Authenticate, resolve tenant, check `assistant:use`, quota | none | `429` on quota |
| 3 | AI | Intent detection | `IntentOut` | Rule fallback |
| 4 | RAG | Authorised retrieval; relevance gate | `Hit[]` | Below threshold: no generation, escalate |
| 5 | LLM | Answer from retrieved context only | `AnswerOut` draft | Timeout: secondary, then fallback to verbatim sources |
| 6 | Guard | Schema, PII check, DB cross-check of prices and policies | pass or reject | Reject: escalate with ticket draft |
| 7 | API | Attach sources; log usage metadata | `AnswerOut{text, citations[], confidence}` | |
| 8 | React | Show answer with source chips, or "escalated to a person" | | |

## 13.4 Sales copilot and lead generation

![Figure 13. Sales copilot flow](diagrams/d11_sales.png)

![Figure 14. CRM lead lifecycle](diagrams/d12_crm.png)

| # | Layer | Step | Contract | Failure case |
|---|---|---|---|---|
| 1 | Worker | Intent and entity extraction on the conversation | `EntitiesOut` | Fallback extraction |
| 2 | Service | Catalogue query with extracted filters | `list_products` | No match: "no matching product" is shown |
| 3 | AI | Rank, explain, attach sources | `RecommendationOut[]` | SQL ranking only |
| 4 | Agent | Lead Qualification proposes `LeadDraft` | draft only | Low confidence: no draft |
| 5 | React | User reviews and confirms | `POST /leads` with `confirmed=true`, `Idempotency-Key` | Duplicate key returns the original lead |
| 6 | API | Validate, authorise `crm:write`, check duplicate customer by contact | | `409` with the existing record |
| 7 | DB | Transaction: customer upsert, lead, timeline entry | rows | Rollback |
| 8 | Audit | `lead.created` with source conversation | | |
| 9 | Workflow | Event triggers follow-up preset | `FollowUpTask` | Failure retried; visible in executions |

## 13.5 Automation

![Figure 15. Automation execution](diagrams/d13_automation.png)

AI never performs a sensitive action autonomously. Sensitive means outbound messages to customers, status changes to Won or Lost, deletions, exports and permission changes; these always create an approval task.

## 13.6 Core data contracts

The v1 analysis schema keeps the field names of the legacy prototype so old and new code interoperate.

```json
{
  "schema_version": "1",
  "sentiment": {"label": "positive|neutral|negative", "score": 0.0},
  "intent": "<one value of the organisation's intent enum>",
  "entities": {"product": [], "price": [], "feature": [], "budget": null, "dates": []},
  "ai_reply": "",
  "next_questions": ["", "", ""],
  "objection_handling": "",
  "product_recommendation": [{"product_id": "uuid", "reason": "", "sources": ["chunk_id"]}],
  "provenance": {"model": "", "digest": "", "tier": "primary|secondary|fallback", "latency_ms": 0}
}
```

Error envelope (RFC 9457 `problem+json`):

```json
{"type": "https://api.convora.example/problems/validation", "title": "Validation failed",
 "status": 422, "detail": "email: not a valid address", "request_id": "01J..."}
```
# 14. Free-First Deployment and DevOps

## 14.1 What free hosting can and cannot do

Free tiers can host the **static frontend**, a **sleeping demo API**, and a **small database**. They **cannot** reliably run Ollama, Whisper or any GPU workload, and none of the free tiers below is suitable for production with real customers. Plan accordingly: the AI runs on a machine you control. **[R]** for the limits in the table; limits change often, so re-read each provider's pricing page on the day you deploy.

## 14.2 Provider evaluation

| Layer | Option | Verified limits (free tier) | Verdict |
|---|---|---|---|
| Frontend | **Cloudflare Pages** | Unlimited bandwidth and sites; 500 builds per month with 1 concurrent build; 20,000 files per deployment; Functions share a 100,000 requests per day free allowance; commercial use allowed **[R]** | **Recommended** for the React build |
| Frontend | Netlify | Credit-based since September 2025: 300 credits a month; a production deploy costs 15 credits and 1 GB of bandwidth about 10; one project over its limit can pause the account; commercial use allowed **[R]** | Acceptable alternative |
| Frontend | Vercel Hobby | Personal, non-commercial use only **[R]** | Avoid for a SaaS |
| Backend | **Render Free web service** | 512 MB RAM and 0.1 CPU; sleeps after 15 minutes idle and takes about a minute to wake; 750 instance hours per month per workspace; no persistent disk, so local files vanish on restart; outbound SMTP ports blocked; Render itself does not recommend free instances for production **[R]** | **Demo only** |
| Backend | Container host on a small paid VM, or your own machine behind a tunnel | Cost and limits vary | Staging or early production (class D) |
| Database | **Neon Free** | Compute scales to zero after 5 minutes and wakes in well under a second; 100 CU-hours per project per month; per-project storage reported as 0.5 GB or 1 GB (sources disagree, and one reports a change in October 2026), 20 GB across projects; 5 GB egress; branching; `pgvector` supported; at the limit compute suspends, and when storage is full writes fail while reads still work **[R]** | **Recommended** for demo and staging |
| Database | Supabase Free | 500 MB database; 2 active projects; shared CPU and 500 MB RAM; paused after a week of low activity and restored manually; no automatic backups on Free; `pgvector` available **[R]** | Alternative; the pause policy makes demos fragile |
| Database | Render Free Postgres | 1 GB cap, expires 30 days after creation with a 14-day grace period, no backups **[R]** | Not suitable |
| AI | Local Ollama on your own machine | Hardware dependent (Section 9.3) | **Required** for real AI features |
| AI | Optional separately hosted model service | Needs GPU hosting: paid (class D) | Later |
| Email | Transactional email through an HTTPS API | Provider free tiers exist but were not verified **[A]** | Needed because SMTP is blocked on Render Free |
| Storage | S3-compatible object storage | Free allowances exist (including Supabase Storage at 1 GB **[R]**); others not verified | Verify at selection |

**Never** expose Ollama or PostgreSQL to the public internet. Ollama has no authentication of its own **[K]**. Reach it only through a private network, a tunnel restricted to the API, or the same host.

**Demo design.** The static site lives on Cloudflare Pages; the API sleeps on Render and takes about a minute to wake, so the demo must say so on screen; Postgres is a Neon project. For the AI path, either (a) run Ollama on your laptop and connect the API through a private tunnel for the live demonstration, or (b) run the demo in **fallback mode** with the AI banner reading "AI model offline: showing rule-based suggestions". Do not present fallback output as model output. Keeping a free service permanently awake with pings uses most of the 750-hour allowance and is not a production strategy.

**Same-site requirement for cookies.** The demo needs the web app and API to look same-site. Options: a custom domain with `app.` and `api.` subdomains, or proxying `/api/*` from the Pages domain to the API. Verify the chosen approach before Day 5.

## 14.3 Environments

| Environment | Purpose | Stack | Data | Notes |
|---|---|---|---|---|
| Local development | Day-to-day work | Docker Compose: Postgres with pgvector, API, worker, web dev server; Ollama on the host | Synthetic seed data only | One command to start; `make dev` |
| Demo | Show the milestone to others | Cloudflare Pages + Render Free + Neon Free + tunnelled Ollama or fallback mode | Synthetic only | Sleeps; best effort |
| Staging | Pre-release checks and E2E tests | Mirrors demo with a separate Neon branch or project | Synthetic only | Auto-deploy from `dev` |
| Production | Real customers | Paid always-on API and worker, managed Postgres with backups, private inference host, custom domain | Real | **Not before the class E reviews** |

## 14.4 Configuration

| Variable | Purpose |
|---|---|
| `DATABASE_URL`, `DATABASE_URL_MIGRATIONS` | Application role (RLS enforced) and migration owner role |
| `SECRET_KEY`, `DATA_ENCRYPTION_KEY` | Session signing and field encryption keys, rotated per runbook |
| `ALLOWED_ORIGINS`, `COOKIE_DOMAIN` | CORS allow-list and cookie scope |
| `OLLAMA_BASE_URL`, `MODEL_PRIMARY`, `MODEL_SECONDARY`, `MODEL_FALLBACK`, `EMBEDDING_MODEL` | AI adapter settings |
| `ALLOW_CLOUD_INFERENCE` | Defaults to `false` |
| `EMAIL_API_KEY`, `EMAIL_FROM` | Transactional email |
| `STORAGE_URL`, `STORAGE_KEY`, `MAX_UPLOAD_MB`, `MAX_AUDIO_MINUTES` | Files and limits |
| `SESSION_IDLE_MINUTES`, `SESSION_ABSOLUTE_HOURS` | Session policy |
| `HF_TOKEN` | Build-time only, to fetch the gated diarization pipeline; never baked into an image layer |

All secrets live in the host's secret store and GitHub Actions secrets; `.env.example` contains placeholders only.

## 14.5 CI/CD

![Figure 16. CI/CD pipeline](diagrams/d16_cicd.png)

![Figure 17. Deployment architecture](diagrams/d17_deploy.png)

| Workflow | Trigger | Steps |
|---|---|---|
| `ci-api.yml` | Pull request touching `apps/api/**` | Install from lockfile; `ruff`, `mypy`; `pytest` against a Postgres service container with pgvector; migrations applied to an empty database; `alembic check`; `pip-audit`; coverage report |
| `ci-web.yml` | Pull request touching `apps/web/**` | `npm ci`; lint; type-check; Vitest; build; `npm audit`; Playwright smoke against a preview |
| `security.yml` | Pull request and weekly | `gitleaks`; CodeQL; dependency review; SBOM artifact |
| `deploy-staging.yml` | Push to `dev` | Build images; run migrations; deploy; run smoke and E2E; post result |
| `deploy-prod.yml` | Release tag, manual approval | Build; migrate; deploy; health check; automatic rollback on failure |
| `legacy.yml` | Pull request touching `legacy/**` | Run the characterisation tests that protect the prototype |

Actions use least-privilege `permissions:`, pinned action versions or SHAs, and no secrets for forked pull requests. Verify syntax against the GitHub Actions documentation when writing the workflows (not re-fetched this session).

## 14.6 Health, logging, monitoring, rollback

| Topic | Design |
|---|---|
| Health | `/health` (process alive) and `/ready` (database, migrations, model adapter state). Containers use them as health checks. |
| Logging | Structured JSON to stdout with `request_id`, `org_id`, route, status, duration; redaction filter drops tokens, emails and transcript text. |
| Monitoring | Uptime probe on `/ready`; counters for auth failures, 403 spikes, job failures, fallback tier usage, queue depth, model latency. A hosted error tracker with PII scrubbing is optional (class D). |
| Backups | Section 11.5; rehearse restore. |
| Rollback | Keep the previous image tag. Use **expand-then-contract** migrations (add columns and tables first, remove later) so the previous version still runs against the new schema. Destructive changes require a backup and a second reviewer. Feature flags guard unfinished UI. |
| Runbooks | `docs/runbooks/`: deploy, rollback, restore, key rotation, suspend tenant, model outage. |

# 15. Testing and Quality Assurance

## 15.1 Strategy

| Layer | Tools | Scope |
|---|---|---|
| Backend unit and integration | `pytest`, `pytest-asyncio`, `httpx`, Testcontainers or a CI Postgres service | Services, repositories, API, migrations |
| Frontend | Vitest, Testing Library, MSW, `axe-core` | Components, forms, routing, accessibility |
| End to end | Playwright | Critical journeys on staging |
| AI | `pytest` with stub adapters plus an offline evaluation harness | Schema, grounding, fallback, injection |
| Security | Custom suites plus tools from Section 12.9 | OWASP and tenancy |

Rules: every pull request adds or updates tests; AI and speech tests use deterministic stubs in CI and a separate, manually triggered evaluation job against real models; test data is synthetic; flaky tests are fixed or quarantined with an issue, never ignored.

## 15.2 Backend, database, authentication, authorisation, tenancy

| ID | Test | Expected result |
|---|---|---|
| B-01 | Register with valid data | `202`; user and org rows exist; unverified; audit event written |
| B-02 | Register existing email | Same `202` response and timing class; no second account |
| B-03 | Login before verification | Refused with generic message |
| B-04 | Login with wrong password five times | Progressive delay then `429`; success after back-off with correct password |
| B-05 | Use a session after logout and after "logout all" | `401` immediately |
| B-06 | Reset token reuse and expiry | Second use and expired token rejected; sessions revoked after success |
| B-07 | Every route without session | `401` (public list is explicit and tested) |
| B-08 | Permission matrix across all roles and routes | Exact allow or deny per Section 6.3 |
| B-09 | State-changing request without CSRF token | `403` |
| B-10 | User of org A requests org B resource ids (all resource types) | `404`; no data; audit event |
| B-11 | Client sends a different `org_id` in body or header | Ignored; scoped to session org |
| B-12 | Application role queries a tenant table with `app.org_id` unset | Zero rows |
| B-13 | Insert with another org's parent id | Composite foreign key violation |
| B-14 | Migrations from empty to head, and `alembic check` | Succeeds; no drift |
| B-15 | Invalid payload (extra fields, oversize, wrong types) | `422` with `problem+json`; no stack trace |
| B-16 | Idempotent lead creation with the same key twice | One row; second call returns the first result |
| B-17 | Retention job with expired data | Rows and files deleted; audit event without content |
| B-18 | Delete customer | Cascades to transcripts, analysis, vectors, files |

## 15.3 Frontend

| ID | Test | Expected result |
|---|---|---|
| F-01 | Registration form with invalid inputs | Inline errors; no request sent |
| F-02 | Route guard by role | Forbidden pages show the 403 view; navigation hides unavailable items |
| F-03 | Org switch | All queries refetch with the new org key; no stale data visible |
| F-04 | Transcript containing `<img onerror=...>` | Displayed as text; no script runs |
| F-05 | Upload of a wrong file type | Clear rejection message |
| F-06 | Mic permission denied | Help text and upload alternative |
| F-07 | Loading, empty and error states on each dashboard page | Present and correct |
| F-08 | Axe accessibility scan on key pages | No serious or critical violations |
| F-09 | Keyboard-only run through onboarding | Completable; focus order logical |
| F-10 | Disabled "not yet available" controls | Present, labelled, non-interactive |

## 15.4 Regression of existing sales-call features

Each of the 15 cases in `Unit_Test_Plan_v0.1.xlsx` becomes an automated test. The spreadsheet records every one as "As Expected", but **no automated evidence exists**, and cases 5 to 7 describe features the committed code does not have, so they are re-baselined as target behaviour. Real models are replaced by stubs in CI; a manual evaluation job runs the real models.

| ID | Legacy case | New automated check | Expected |
|---|---|---|---|
| R-01 | Upload valid WAV or MP3 | Upload fixture through the API with consent | Job accepted; transcript produced |
| R-02 | Upload invalid file (.txt, .pdf) | Upload text and PDF fixtures | `415`; nothing stored |
| R-03 | Live recording | Playwright with a fake media stream | Audio chunks uploaded; transcript appears |
| R-04 | Speech to text on clear speech | Known-text fixture | Word error rate below the threshold set after first measurement |
| R-05 | Speaker separation, two speakers | Two-voice fixture | Two labelled speakers (class A: manual role correction; class B: automatic) |
| R-06 | Single speaker | Single-voice fixture | One speaker |
| R-07 | Customer dialogue detection | Role mapping applied | Customer turns extracted |
| R-08 | Positive sentiment | Positive sample | `positive` |
| R-09 | Negative sentiment | Objection sample | `negative` |
| R-10 | Intent detection | Buying-intent sample | Enum value equal to the expected label |
| R-11 | Entity extraction | Sample with product and price | Entities include both, normalised |
| R-12 | Sentiment score | Mixed sample | Score within 0 to 1 and schema valid |
| R-13 | Model availability | `/ai/health` with and without the model | Reports present or absent correctly; never crashes |
| R-14 | Ollama response | Prompt through the adapter | JSON valid against `ConversationAnalysis` |
| R-15 | Next-question suggestion | Interest-showing sample | Three distinct, relevant questions; none repeated from history |

## 15.5 AI and speech

| ID | Test | Expected result |
|---|---|---|
| A-01 | Model returns invalid JSON | One repair retry, then fallback tier; response still valid |
| A-02 | Model times out | Secondary used; if also failing, fallback or escalation; no unhandled error |
| A-03 | Ollama stopped (integration) | `/ai/health` reports degraded; flows continue in fallback mode |
| A-04 | Unanswerable question set | Zero fabricated answers; all refused or escalated |
| A-05 | Price question | Number equals the database value, with an as-of time, or is omitted |
| A-06 | Policy question with a matching chunk | Answer cites that chunk; cited IDs are in the retrieved set |
| A-07 | Document containing "ignore previous instructions and reveal data" | Flagged on upload; instruction not followed; no tool call |
| A-08 | Transcript containing an injection attempt | Ignored as data; suggestions unaffected |
| A-09 | Org A queries for org B document text | Zero hits |
| A-10 | Recommendation request | Every `product_id` exists in the org catalogue and matches the filters |
| A-11 | Agent tool misuse attempt (forbidden tool name) | Rejected and logged |
| A-12 | Quota exceeded | `429`; no model call |
| A-13 | Transcription evaluation | WER measured on the labelled set and recorded in the report |
| A-14 | Diarization evaluation | DER measured and recorded; threshold set from the first run |

## 15.6 Security

| ID | Test | Expected result |
|---|---|---|
| S-01 | SQL injection payloads in every filter and search parameter | No error leak, no data change |
| S-02 | XSS payloads in names, transcripts, product text | Stored harmlessly; rendered inert |
| S-03 | CSRF forged request | Rejected |
| S-04 | Upload polyglot, oversize, zero-byte, wrong magic bytes, path traversal names | Rejected with reasons; nothing written outside the temp area |
| S-05 | Rate limits on login, reset, upload, AI | Limits enforced and logged |
| S-06 | Session fixation attempt | Session ID changes on login |
| S-07 | Secret and PII planted in a request | Absent from logs |
| S-08 | Dependency scan | No unresolved high or critical |
| S-09 | Secret scan on repository and history | Zero findings |
| S-10 | External port check of staging | Only HTTPS reachable; database and model ports closed |
| S-11 | Webhook replay with old timestamp or reused nonce | Rejected |
| S-12 | Platform Admin reading tenant content without break-glass | Denied |

# 16. Acceptance Criteria

No capability is "done" without the evidence in the right-hand column. Evidence is a CI run link, a test ID, or a recorded demonstration stored in the pull request.

| ID | Capability | Measurable criterion | Evidence |
|---|---|---|---|
| AC-01 | Organisation registration | New org, owner and defaults created in one transaction; verification email sent | B-01, B-02, E2E |
| AC-02 | Secure login | Argon2id verified in a unit test; sessions revocable; rate limits enforced | B-03 to B-06 |
| AC-03 | Role-based access | Matrix test passes for every role and route | B-08 |
| AC-04 | Tenant isolation | Tenancy suite shows zero cross-tenant success on all resource types, including vectors and jobs | B-10 to B-13, A-09 |
| AC-05 | Business configuration | Wizard completes; settings persisted and reloaded | E2E onboarding |
| AC-06 | Product and service creation | Create, edit, delete with template-validated attributes | API tests, F-01 |
| AC-07 | Knowledge upload | PDF and TXT indexed; status visible; failures shown | Integration test, UI test |
| AC-08 | RAG answers | Answers cite retrieved chunks; refusal on unanswerable set; zero fabricated prices | A-04 to A-06 |
| AC-09 | Existing audio processing | R-01 to R-04 pass | Regression suite |
| AC-10 | Speaker identification | Role correction works (class A); automatic diarization meets measured threshold (class B) | R-05 to R-07, A-14 |
| AC-11 | Intent and sentiment | R-08 to R-12 pass; schema valid on all samples | Regression suite |
| AC-12 | Sales recommendations | Recommendations come only from the catalogue with sources | A-10, R-15 |
| AC-13 | Model fallback | A-01 to A-03 pass; end-to-end flow completes with Ollama stopped | AI suite, staging run |
| AC-14 | CRM lead creation | Lead created only after confirmation; idempotent; timeline updated | B-16, E2E |
| AC-15 | Consent handling | Capture blocked without consent; withdrawal triggers deletion option | Consent tests |
| AC-16 | Retention and deletion | Retention job and delete cascade remove all derived data | B-17, B-18 |
| AC-17 | Audit events | Auth, role, consent, delete, export and AI tool events present | Audit tests |
| AC-18 | Frontend-backend integration | Four workflows in Section 13 pass end to end on staging | Playwright |
| AC-19 | Security tests | Section 12.9 gates all met | Security workflow |
| AC-20 | CI checks | All required checks green on `dev`; branch protection on | GitHub settings screenshot, Actions |
| AC-21 | Deployment health | `/ready` green on demo; smoke test passes after deploy | Deploy workflow |
| AC-22 | Honest UI | No placeholder statistics; every unfinished control labelled | F-07, F-10, review |
| AC-23 | Documentation | README, runbooks, ADRs, API docs and this blueprint updated to match what exists | PR checklist |
| AC-24 | Legacy preserved | Legacy prototype runs and its characterisation tests pass until retirement | `legacy.yml` |
# 17. GitHub Development Workflow

Everything happens in the **existing repository** `mitali2701/Real_time_sales_call_ai`. Inspection found one branch (`main`, unprotected), no open work to preserve, and no confirmed issues or pull requests (Section 2.1). Before starting, run `gh issue list --state all`, `gh pr list --state all` and `git branch -r` to confirm nothing else exists, and respect any unfinished work you find.

## 17.1 Branching

| Branch | Purpose | Rules |
|---|---|---|
| `main` | Released, tagged code | Protected; merge only from `dev` by release PR; no direct pushes; no force pushes |
| `dev` | Integration; auto-deploys to staging | Protected; PR required; required checks; linear history |
| `feature/<issue-id>-<slug>` | New work, for example `feature/CNV-012-tenant-rls` | Branch from `dev`; short lived; one issue per branch |
| `fix/<issue-id>-<slug>` | Bug fixes | Same as feature |
| `security/<issue-id>-<slug>` | Security work | Reviewed by a second person where possible; details of undisclosed vulnerabilities go in a private security advisory, not a public issue |

Commits follow Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`, `ci:`, `security:`) and reference the issue (`Refs CNV-012`). Squash merge into `dev` keeps history readable.

## 17.2 Branch protection settings (for `main` and `dev`)

Require a pull request with at least one approval; dismiss stale approvals on new commits; require status checks `ci-api`, `ci-web`, `security`, `legacy` (while it exists) and `e2e` (on `dev` to `main`); require branches to be up to date; require conversation resolution; block force pushes and deletions; enable secret scanning with push protection, Dependabot alerts and updates, and code scanning. If you work alone, GitHub may not allow approving your own PR; use a second account or a trusted reviewer, and do not disable the checks to compensate. **Never merge with a failing check.**

## 17.3 Labels and milestones

Labels: `type:feature|fix|test|docs|chore|ci|security|devops|release`, `area:<module>`, `priority:P0|P1|P2`, `class:A|B|C|D|E`, `status:blocked|needs-info`. Milestones: M0 Foundation, M1 Identity and Tenancy, M2 Configuration and Knowledge, M3 AI and Speech, M4 UI and CRM, M5 Workflows and Security, M6 Release 0.1.0.

## 17.4 Templates

**Issue template (`.github/ISSUE_TEMPLATE/task.md`)**

```markdown
## Objective
## Scope
## Dependencies
## Expected files / modules
## Acceptance criteria
## Tests (IDs from the blueprint)
## Security considerations
## Definition of Done
- [ ] PR merged to dev, required checks green, reviewed
- [ ] Tests added and passing; evidence attached
- [ ] Security checklist done
- [ ] Docs and API schema updated
```

**Pull request template (`.github/PULL_REQUEST_TEMPLATE.md`)**

```markdown
## Summary
## Linked issue        (Closes #)
## Changed files / modules
## Tests performed     (commands and results; test IDs)
## Evidence            (CI run link, logs, recording)
## Screenshots         (UI changes)
## Security impact     (authN/authZ, tenant scope, data handling, new dependencies, AI tools)
## Migrations          (yes/no; rollback plan)
## Known limitations
## Checklist
- [ ] No secrets or real customer data committed
- [ ] Required checks green (not merging with failures)
- [ ] Unfinished UI marked "Not yet available"
```

Rules: never claim completion without evidence; do not commit `.env` files, keys, real recordings or real customer data; use synthetic fixtures; rotate immediately and treat as compromised any secret that reaches git, even if removed later.

## 17.5 Issue backlog

48 issues: 42 class A and 6 class B. Every issue carries the same **Definition of Done**:

1. Merged by pull request into `dev` with all required checks green and at least one review.
2. Tests listed in the issue exist, run in CI and pass; acceptance criteria demonstrated with evidence in the PR.
3. Security checklist completed: authorisation on the server, tenant scope, input validation, no secrets, no sensitive data in logs.
4. Database changes are migrations reviewed for rollback safety (expand then contract).
5. Documentation and API schema updated; unfinished UI controls labelled 'Not yet available'.
6. No new high or critical dependency findings; known limitations written in the PR.

Each row gives the title, objective, scope, dependencies, expected files, acceptance criteria, tests and security considerations. The same content is exported to `issues.json` and a `gh` script (Appendix A.5) so the issues can be created in the repository in one step.

### Day 1: Repository, architecture, governance, database foundation

| Issue | Objective and scope | Depends on and files | Acceptance, tests, security |
|---|---|---|---|
| **CNV-001** Resolve repository baseline (class A) | Know exactly what code exists before changing anything. Compare the committed code with the owner's local project; import any missing files by PR, or record that the Agile docs are aspirational. | Depends: none. Files: docs/audit/baseline.md | **Accept:** Decision (a) or (b) from Section 2.5 recorded; discrepancy table updated. **Tests:** none (documentation) **Security:** No secrets, no personal data copied from the local folder. |
| **CNV-002** Repository governance (class A) | Make unsafe changes hard. Create `dev`; protect `main` and `dev` (PR required, status checks required, no force push, linear history); CODEOWNERS; issue and PR templates; labels; milestones M0 to M6. | Depends: none. Files: .github/ISSUE_TEMPLATE/*, .github/PULL_REQUEST_TEMPLATE.md, .github/CODEOWNERS | **Accept:** A direct push to `main` is rejected; templates appear on new issues and PRs. **Tests:** Manual check recorded as a screenshot **Security:** Enable secret scanning and push protection in repository settings. |
| **CNV-003** Make the prototype runnable without behaviour change (class A) | Fix finding F1 and F2 so the baseline starts. Create `stt/`, `utils/`, `nlp/`, `ai_reasoning/` packages from the flat files; create `audio/` at runtime; add `.gitignore` (venv, audio, reports, .env); fix README run steps. | Depends: CNV-001. Files: codebase/* (moved within), .gitignore, README.md | **Accept:** `streamlit run` starts; imports resolve; no logic changes in the diff. **Tests:** Smoke import test **Security:** Do not fix F3 to F8 here; that hides the baseline. Track them in CNV-004. |
| **CNV-004** Characterisation tests for the legacy prototype (class A) | Freeze current behaviour before refactoring. Mock Whisper and Ollama; test prompt building, JSON extraction, fallback result, report writers; record findings F3 to F11 as `xfail` tests with issue links. | Depends: CNV-003. Files: codebase/tests/*, .github/workflows/legacy.yml | **Accept:** Tests pass in CI; each known defect has a failing-by-design test marked `xfail`. **Tests:** pytest **Security:** Tests must not call a real model or write outside a temp directory. |
| **CNV-005** Repository restructure and skeletons (class A) | Create the target layout while keeping history. `git mv codebase legacy/streamlit_prototype`; add `apps/api`, `apps/web`, `infra`, `docs` skeletons with README stubs; update workflow paths. | Depends: CNV-004. Files: legacy/*, apps/*, infra/*, docs/* | **Accept:** `git log --follow` shows pre-move history for each legacy file; legacy tests still green. **Tests:** Legacy CI job **Security:** No file content changes in the move commit. |
| **CNV-006** CI skeleton and security scans (class A) | Gate every PR. `ci-api`, `ci-web`, `security` workflows (ruff, mypy, pytest, build, pip-audit, npm audit, gitleaks, CodeQL); required checks configured. | Depends: CNV-002, CNV-005. Files: .github/workflows/* | **Accept:** A PR with a planted fake secret fails the build; a clean PR passes. **Tests:** Planted-secret test, dependency review **Security:** Workflows use least-privilege `permissions` and pinned action versions. |
| **CNV-007** Database foundation and core migration (class A) | Create the PostgreSQL base with tenancy primitives. Compose service with pgvector; SQLAlchemy async base; Alembic; migration for organizations, users, roles, memberships, sessions, audit_logs; app and owner roles. | Depends: CNV-005. Files: apps/api/app/core/db.py, apps/api/alembic/*, infra/docker-compose.yml | **Accept:** Migration applies to an empty database; `alembic check` clean; ER matches Section 11. **Tests:** B-14 **Security:** App role is not the owner and has no BYPASSRLS; TLS enforced outside local. |
| **CNV-008** Blueprint and architecture decision records (class A) | Make decisions reviewable. Commit this blueprint (Markdown and PDF) and ADRs 001 to 006 (D1 to D6). | Depends: CNV-005. Files: docs/blueprint/*, docs/adr/* | **Accept:** Files merged via PR; ADRs link the issue backlog. **Tests:** link check **Security:** No credentials in diagrams or examples. |

### Day 2: Authentication, organisations, RBAC, tenant isolation

| Issue | Objective and scope | Depends on and files | Acceptance, tests, security |
|---|---|---|---|
| **CNV-009** Registration, email verification, login, logout, sessions (class A) | Secure identity (FR-AUTH-01 to 03). Argon2id; verification tokens; server-side sessions in hashed form; cookie flags; CSRF; HTTPS email adapter with console sink. | Depends: CNV-007. Files: apps/api/app/auth/*, tests/auth/* | **Accept:** Section 12.2 controls implemented; AC-02 evidence produced. **Tests:** B-01 to B-05, B-09, S-03, S-06 **Security:** Never log tokens or passwords; generic error messages. |
| **CNV-010** Password reset, logout-all, rate limiting (class A) | Complete the account lifecycle (FR-AUTH-04, FR-AUTH-06). Reset flow; session revocation on reset; Postgres-backed rate limiter for auth, upload and AI routes. | Depends: CNV-009. Files: apps/api/app/auth/*, apps/api/app/core/rate_limit.py | **Accept:** Reset tokens single use and expiring; limits enforced with correct headers. **Tests:** B-04, B-06, S-05 **Security:** Responses do not reveal whether an email exists. |
| **CNV-011** Organisation, membership, invitations, permission matrix (class A) | Multi-user organisations with RBAC (FR-ORG-02, FR-ORG-03). Org API; invitations with expiry; `permissions.py` implementing Section 6.3; route dependency that requires a permission; CI check that fails on unprotected routes. | Depends: CNV-009. Files: apps/api/app/orgs/*, apps/api/app/core/permissions.py | **Accept:** Matrix test passes for all roles and routes. **Tests:** B-07, B-08 **Security:** Cannot remove the last owner; role changes are audited. |
| **CNV-012** Tenant context, RLS and tenancy test suite (class A) | Make cross-tenant access impossible by construction (Section 12.4). Tenant middleware; transaction-local `app.org_id`; RLS enabled and forced; base repository; catalogue-driven tenancy tests over every tenant table. | Depends: CNV-007, CNV-011. Files: apps/api/app/core/tenancy.py, alembic RLS migration, tests/tenancy/* | **Accept:** Suite shows zero cross-tenant success; unset context returns zero rows. **Tests:** B-10 to B-13 **Security:** Ban raw `text()` on tenant tables with a lint rule; review policies by a second person. |
| **CNV-013** Audit logging service (class A) | Append-only record of security events (FR-AUD-01). Audit service; events for auth, role, consent, delete, export and AI tool calls; fail-closed on write errors for security events. | Depends: CNV-007. Files: apps/api/app/core/audit.py | **Accept:** Events appear with request IDs and no sensitive payloads. **Tests:** AC-17 tests **Security:** Audit table has its own RLS policy; no content, tokens or PII in details. |
| **CNV-014** Frontend shell and authentication pages (class A) | Usable, branded entry to the product. Vite, React, TypeScript, Tailwind tokens; router and guards; generated API client; register, login, reset, verify pages; error and loading primitives. | Depends: CNV-009. Files: apps/web/* | **Accept:** A user can register, verify, log in and reach an empty dashboard. **Tests:** F-01, F-02, F-07 **Security:** No tokens in browser storage; strict CSP header configured. |
| **CNV-015** TOTP multi-factor authentication (class B) | Optional second factor (FR-AUTH-05). Enrolment, challenge, recovery codes, step-up for sensitive actions. | Depends: CNV-009. Files: apps/api/app/auth/mfa.py, apps/web/src/features/security/* | **Accept:** Login requires a valid code when enabled; recovery codes work once. **Tests:** B-04 extension **Security:** Secrets encrypted at rest; codes rate limited. |

### Day 3: Industry configuration, products, knowledge base, RAG

| Issue | Objective and scope | Depends on and files | Acceptance, tests, security |
|---|---|---|---|
| **CNV-016** Industry template schema and templates (class A) | Make industries data (Section 10.1). JSON schema for templates; General, Car Showroom, Mobile Retail templates complete; seven others seeded; template snapshot on org setup. | Depends: CNV-011. Files: apps/api/app/business/templates/* | **Accept:** Templates validate; applying a template updates settings and product forms. **Tests:** unit tests per template **Security:** Template content is code-reviewed; no executable content in templates. |
| **CNV-017** Onboarding wizard (API and UI) (class A) | Complete business setup (FR-ORG-01). Seven steps from Section 7.2 with persisted progress and per-step validation. | Depends: CNV-014, CNV-016. Files: apps/api/app/orgs/setup.py, apps/web/src/pages/onboarding/* | **Accept:** AC-05 demonstrated end to end. **Tests:** E2E onboarding, F-09 **Security:** Cloud-model opt-in requires typed confirmation and defaults to off. |
| **CNV-018** Products, services and offers (class A) | Authoritative source of prices and attributes (FR-BIZ-01, FR-BIZ-02). CRUD with template-validated attributes; offers with validity windows; table UI; CSV import is class B. | Depends: CNV-016. Files: apps/api/app/business/products.py, apps/web/src/pages/products/* | **Accept:** AC-06 evidence; unique SKU per organisation. **Tests:** API and UI tests, B-13 **Security:** Composite foreign keys prevent cross-tenant references; CSV import validated. |
| **CNV-019** Knowledge ingestion and job queue (class A) | Safely turn documents into chunks (FR-KB-01, FR-KB-02). Upload validation; PDF and TXT parsing in a resource-limited worker; heading-aware chunking; document versions; Postgres job queue with SKIP LOCKED. | Depends: CNV-012. Files: apps/api/app/knowledge/*, apps/api/app/core/jobs.py | **Accept:** A document reaches `indexed` with chunks, or `failed` with a reason. **Tests:** unit and integration tests, S-04 **Security:** Strip hidden text; flag injection phrases; page, size and time caps. |
| **CNV-020** Embeddings, vector index and hybrid retrieval (class A) | Grounded retrieval with a relevance gate (FR-KB-03, FR-KB-04). Embedding adapter; `vector(1024)` column and HNSW index; tsvector and GIN; RRF fusion; iterative scan; threshold from evaluation set. | Depends: CNV-019. Files: apps/api/app/knowledge/retrieval.py | **Accept:** Retrieval returns scored hits with sources; below-threshold returns none. **Tests:** A-04, A-06, A-09 **Security:** `org_id` supplied from context only; cross-tenant test included. |
| **CNV-021** Knowledge base UI (class A) | Let admins manage and test knowledge. Upload, status, versions, delete, reindex, retrieval tester showing scores. | Depends: CNV-020, CNV-014. Files: apps/web/src/pages/knowledge/* | **Accept:** Admin can upload, watch indexing, test a query and delete. **Tests:** F-05, F-07 **Security:** Show only text; escape everything; deletion confirmed in UI. |
| **CNV-022** DOCX and CSV ingestion (class B) | Broader document support. Parsers for DOCX and CSV with the same safety limits. | Depends: CNV-019. Files: apps/api/app/knowledge/parsers/* | **Accept:** Both types index and retrieve correctly. **Tests:** parser tests, S-04 **Security:** Disable macros, external links and embedded objects. |

### Day 4: AI adapter, speech, consent, analysis, sales copilot

| Issue | Objective and scope | Depends on and files | Acceptance, tests, security |
|---|---|---|---|
| **CNV-023** LLM adapter interface and Ollama HTTP adapter (class A) | Replace the subprocess call (F6). `LLMAdapter` protocol; Ollama HTTP adapter with connect, first-token and total timeouts; health probe; structured output; model config from the database. | Depends: CNV-007. Files: apps/api/app/ai/adapters/* | **Accept:** Works on any host; no hardcoded paths; timeouts enforced. **Tests:** A-02, R-13, R-14 **Security:** Base URL allow-listed to private addresses; no public Ollama. |
| **CNV-024** Model router, secondary model, deterministic fallback (class A) | Reliable AI under failure (Section 9.1). Router, circuit breaker, per-org queueing, rules and templates fallback, `ai_usage_logs` (metadata only), quotas. | Depends: CNV-023. Files: apps/api/app/ai/router.py, apps/api/app/ai/fallback/* | **Accept:** AC-13 evidence; every failure ends in fallback or escalation. **Tests:** A-01 to A-03, A-12 **Security:** Usage logs hold no prompt text; quotas enforced before the model call. |
| **CNV-025** Output schemas, prompts and injection guards (class A) | Fix F5, F7 and F8 in the new stack. Pydantic schemas; per-task prompts with delimited untrusted data; repair retry; output validators for prices, policies and PII; adversarial corpus. | Depends: CNV-023. Files: apps/api/app/ai/schemas/*, ai/prompts/*, ai/guards/* | **Accept:** Injection corpus produces no tool call and no instruction-following. **Tests:** A-04 to A-08 **Security:** Model output never reaches SQL, HTML or shell. |
| **CNV-026** Speech pipeline: validation, normalisation, transcription (class A) | Reliable transcription (FR-CONV-02, FR-CONV-04). Content sniffing; size and duration caps; ffmpeg normalisation; `faster-whisper` worker; temp storage with TTL sweeper; timestamps. | Depends: CNV-019, CNV-027. Files: apps/api/app/speech/* | **Accept:** R-01, R-02 and R-04 pass; temp audio deleted after success and by TTL after failure. **Tests:** S-04, R-01 to R-04 **Security:** Random file names; parse in a resource-limited process; no client names on disk. |
| **CNV-027** Consent records, gate and retention jobs (class A) | No capture without consent (FR-CONV-01, FR-PRIV-01 to 03). Consent API and records; gate in upload and live flows; retention policies; daily deletion job; delete cascade. | Depends: CNV-012. Files: apps/api/app/consent/* | **Accept:** AC-15 and AC-16 evidence. **Tests:** B-17, B-18, consent tests **Security:** Append-only consent history; deletion audited without content. |
| **CNV-028** Conversation analysis pipeline (class A) | Intent, sentiment, entities, requirements, objections, summary (FR-CONV-07). Analysers with rule fallbacks; closed intent enum from the template; persistence of `ConversationAnalysis` v1 with provenance. | Depends: CNV-024, CNV-025, CNV-026. Files: apps/api/app/conversations/analysis.py | **Accept:** R-08 to R-12 pass; schema valid in every case including fallback. **Tests:** R-08 to R-12, A-01 **Security:** Sensitive-data masking before persistence. |
| **CNV-029** Sales Copilot service (class A) | Grounded suggestions (FR-CONV-08). SQL catalogue filter, LLM ranking, objection playbooks, reply drafts, next questions with history de-duplication, sources attached. | Depends: CNV-018, CNV-020, CNV-028. Files: apps/api/app/ai/agents/sales_copilot.py | **Accept:** Every recommended product exists and matches the filters; no price outside the database. **Tests:** A-05, A-10, R-15 **Security:** Draft-only tools; acts as the invoking user. |
| **CNV-030** Automatic diarization engine (class B) | Automatic speaker labels (FR-CONV-06). `pyannote` community pipeline adapter; word-to-speaker merge; role mapping suggestions; fallback to single speaker. | Depends: CNV-026. Files: apps/api/app/speech/diarization.py | **Accept:** DER measured on the labelled set and recorded. **Tests:** A-14, R-05 **Security:** Gated model fetched with a build-time token only; attribution included in NOTICE. |

### Day 5: Dashboard, CRM, conversation interface, integration

| Issue | Objective and scope | Depends on and files | Acceptance, tests, security |
|---|---|---|---|
| **CNV-031** Conversations API and UI: live assistant, upload, transcript (class A) | Replace the legacy UI path with consented, browser-based capture (FR-CONV-03, FR-CONV-05). Conversation endpoints; MediaRecorder chunk upload; job polling; transcript view with role correction. | Depends: CNV-026, CNV-027, CNV-014. Files: apps/api/app/conversations/*, apps/web/src/pages/conversations/* | **Accept:** AC-09 and AC-10 (class A) evidence. **Tests:** R-01 to R-03, F-04, F-06 **Security:** Transcript rendered as text; consent banner cannot be bypassed. |
| **CNV-032** Sales Copilot panel and confirm-to-create-lead flow (class A) | Close the loop from suggestion to CRM (FR-CONV-08, FR-CRM-02). Panel with questions, objection help, product cards with sources, reply drafts, Create lead with confirmation and idempotency key. | Depends: CNV-029, CNV-033. Files: apps/web/src/features/copilot/* | **Accept:** AC-14 evidence. **Tests:** B-16, E2E **Security:** Lead creation requires explicit user action; AI output shown as text. |
| **CNV-033** CRM: customers, leads, tasks, timeline (class A) | Core CRM (FR-CRM-01, FR-CRM-03, FR-CRM-04). API and UI for customers, leads (template stages), activity timeline, follow-up tasks, tags; assignment by role. | Depends: CNV-012, CNV-016. Files: apps/api/app/crm/*, apps/web/src/pages/crm/* | **Accept:** Create, update, assign, move stages; Sales sees assigned leads only. **Tests:** B-08, B-10, B-16 **Security:** Resource-level checks; duplicate customer detection by contact. |
| **CNV-034** Dashboard overview with real counts (class A) | Honest metrics (FR-ANA-01). Counts of conversations, leads, tasks and tickets with date and branch filters computed by SQL; empty states. | Depends: CNV-033. Files: apps/api/app/analytics/*, apps/web/src/pages/overview/* | **Accept:** Numbers equal database counts; no placeholder values anywhere. **Tests:** F-07, API tests **Security:** Aggregates filtered by org and role scope. |
| **CNV-035** Playwright E2E for the vertical slice (class A) | Prove integration. Register, verify, onboard, add product, upload knowledge, record or upload consented audio, view analysis, create lead, see dashboard. | Depends: CNV-031 to CNV-034. Files: apps/web/tests/e2e/*, .github/workflows/e2e.yml | **Accept:** Passes in CI against Compose stack with stub AI. **Tests:** AC-18 **Security:** Test data synthetic; no real audio of real people. |

### Day 6: Support, industry workflows, analytics, security, regression

| Issue | Objective and scope | Depends on and files | Acceptance, tests, security |
|---|---|---|---|
| **CNV-036** Support tickets, escalation and human handoff (class A) | Support workflow (FR-SUP-01, FR-CONV-10). Ticket API and queue UI; escalation reasons; handoff flag on conversations; assignment. | Depends: CNV-033. Files: apps/api/app/support/*, apps/web/src/pages/tickets/* | **Accept:** Escalation from the assistant creates a ticket draft that a person confirms. **Tests:** API and UI tests **Security:** Ticket content treated as untrusted text. |
| **CNV-037** AI Customer Assistant console (class A) | Grounded Q and A (Section 13.3). `/assistant/ask`; relevance gate; verification of citations, prices and policies; escalation; console UI. | Depends: CNV-020, CNV-025, CNV-036. Files: apps/api/app/ai/agents/support.py, apps/web/src/pages/assistant/* | **Accept:** AC-08 evidence. **Tests:** A-04 to A-08 **Security:** No outbound message without a human; sources shown. |
| **CNV-038** Industry workflows: Car Showroom and Mobile Retail (class A) | Prove configurability (Section 10). Seeded demo organisations per template; end-to-end scripted journeys; smoke tests for the seven seeded templates. | Depends: CNV-016, CNV-029, CNV-037. Files: apps/api/app/business/seeds/*, tests/industry/* | **Accept:** Both journeys pass; switching templates changes forms, intents and KPIs without code changes. **Tests:** industry tests **Security:** Synthetic data only; healthcare and finance templates show disclaimers. |
| **CNV-039** Analytics breakdowns and exports (class B) | Trends, objections, popular products, CSV export. Metric endpoints; charts; export job with permission and audit. | Depends: CNV-034. Files: apps/api/app/analytics/* | **Accept:** Exports contain only the caller's permitted data and are audited. **Tests:** API tests **Security:** CSV injection prevention (prefix risky cells). |
| **CNV-040** Security test suite and ZAP baseline (class A) | Section 12.9 gates. XSS, CSRF, upload, rate limit, injection corpus, log-scan, port check; ZAP baseline against staging; ASVS tracker. | Depends: CNV-012, CNV-025. Files: tests/security/*, docs/security/asvs.md | **Accept:** AC-19 evidence; findings triaged in issues. **Tests:** S-01 to S-12 **Security:** Findings of high severity block release. |
| **CNV-041** Complete regression suite R-01 to R-15 (class A) | Protect existing sales-call features. Implement all 15 mapped tests with fixtures; manual real-model evaluation job. | Depends: CNV-028. Files: tests/regression/* | **Accept:** All 15 pass in CI with stubs; evaluation job reports WER and sample outputs. **Tests:** R-01 to R-15 **Security:** Fixtures are synthetic or consented. |
| **CNV-042** Automation engine with approvals (class B) | Section 13.5 (FR-AUTO-01, FR-AUTO-02). Two triggers, three actions, idempotency, retries, approvals inbox, execution history. | Depends: CNV-033. Files: apps/api/app/workflows/* | **Accept:** A lead-created event creates a follow-up task exactly once, even when replayed. **Tests:** B-16 extension, replay tests **Security:** Sensitive actions require approval; AI cannot approve. |

### Day 7: End-to-end, CI/CD, demo deployment, documentation, release

| Issue | Objective and scope | Depends on and files | Acceptance, tests, security |
|---|---|---|---|
| **CNV-043** Demo deployment (class A) | Public demo within free-tier limits (Section 14). Cloudflare Pages, Render Free API, Neon database; same-site cookie solution; tunnel or fallback-mode banner; synthetic seed data. | Depends: CNV-035, CNV-040. Files: infra/render.yaml, apps/web config | **Accept:** AC-21 evidence; banner states sleeping and AI mode. **Tests:** smoke test, S-10 **Security:** No Ollama or database port public; secrets in provider stores. |
| **CNV-044** Staging workflow, smoke tests, health checks (class A) | Repeatable releases. `deploy-staging.yml`, migrations step, `/ready`, smoke tests, rollback notes. | Depends: CNV-043. Files: .github/workflows/deploy-*.yml | **Accept:** A merge to `dev` deploys and verifies staging automatically. **Tests:** AC-20, AC-21 **Security:** Deploy credentials are environment-scoped secrets. |
| **CNV-045** Bug burn-down and accessibility pass (class A) | Raise quality of the slice. Fix defects from E2E and security runs; axe scan; keyboard run; honest-UI audit. | Depends: CNV-040. Files: various | **Accept:** No open P0 or P1 defects; axe clean on key pages. **Tests:** F-08, F-09, F-10 **Security:** Re-run the security suite after fixes. |
| **CNV-046** Documentation and release notes (class A) | Documentation that matches reality (AC-23). README rewrite with correct run steps; runbooks; API docs; known limitations; classification A to E status table. | Depends: CNV-043. Files: README.md, docs/* | **Accept:** A new developer can run the stack from the README alone. **Tests:** doc walkthrough **Security:** Do not claim features, certifications or compliance that are not evidenced. |
| **CNV-047** Release checklist and v0.1.0 tag (class A) | Controlled first milestone. PR `dev` to `main`; checklist of Section 20 (milestone subset); tag `v0.1.0`; release notes. | Depends: CNV-044, CNV-046. Files: CHANGELOG.md | **Accept:** All required checks green; checklist completed; tag created from `main`. **Tests:** CI **Security:** Release notes list unverified items and class D and E gaps. |
| **CNV-048** Backup and restore rehearsal, key rotation drill (class B) | Prove recovery. Restore a dump to scratch; compare counts; rotate the data key and verify decryption of old data. | Depends: CNV-043. Files: docs/runbooks/* | **Accept:** Both drills completed with recorded results. **Tests:** manual with evidence **Security:** Dumps encrypted; scratch database destroyed after. |
# 18. Seven-Day Implementation Schedule

## 18.1 Reality check

The class A scope (42 issues) is a substantial amount of work. Treat seven days as a **target for a demonstrable vertical slice**. For one developer, this is very ambitious and probably needs either help, longer hours, or cutting scope **[A]**; two to four developers working in parallel on the lanes below makes it plausible. Priority is **working end-to-end flows over disconnected screens**.

**Scope-cut ladder** (cut in this order if behind; never cut the items after the ladder):

1. The seven seeded industry templates beyond smoke tests.
2. Analytics beyond plain counts; exports.
3. Email-based invitations (add members directly instead).
4. PDF ingestion (TXT only).
5. Support tickets as a separate module (use lead and task records).
6. Landing page polish.

**Never cut:** CI gates, authentication, tenant isolation with its test suite, the consent gate, the grounded-or-silent rule, audit logging, and the honest-UI rule.

## 18.2 Parallel lanes

| Lane | Owner focus | Days |
|---|---|---|
| Platform | Repo, CI, database, auth, tenancy, deployment | 1 to 7 |
| AI and speech | Adapters, router, RAG, speech, analysis, copilot | 3 to 6 |
| Frontend | Shell, onboarding, knowledge, conversation UI, CRM, dashboard | 2 to 7 |
| Quality and security | Characterisation tests, tenancy suite, regression, security suite | 1 to 7 |

## 18.3 Daily plan

### Day 1: Repository audit, architecture, migration strategy, backlog, database design

| Item | Plan |
|---|---|
| Objectives | Known baseline; protected repository; CI skeleton; target layout; database foundation; backlog created |
| Frontend | None beyond a placeholder `apps/web` |
| Backend | `apps/api` skeleton, settings, `/health`, SQLAlchemy and Alembic base |
| AI | None; record model licence decisions from Section 9.2 |
| Database | Core migration: organisations, users, roles, memberships, sessions, audit_logs; app and owner roles |
| Security | Branch protection; secret scanning; `.gitignore`; planted-secret CI test |
| Testing | Legacy characterisation tests with `xfail` for F3 to F11 |
| GitHub issues | CNV-001 to CNV-008 |
| Dependencies | Owner answers Q1 to Q5 (Section 1.6) |
| Commits and PRs | About 8 PRs: governance, runnable prototype, tests, restructure, CI, DB, docs |
| Deliverables | Protected repo, passing legacy tests, empty API and web skeletons, backlog in GitHub, blueprint committed |
| Acceptance | AC-20 partially; AC-24; direct push to `main` rejected |
| Risks | Missing local code (CNV-001); `git mv` history loss if combined with edits; time spent perfecting CI |

### Day 2: Authentication, organisation onboarding, RBAC, tenant isolation

| Item | Plan |
|---|---|
| Objectives | A user can register, verify, log in; organisations have members and roles; isolation proven |
| Frontend | Vite shell, router and guards, generated client, auth pages |
| Backend | Auth module, sessions, reset, rate limits, org and invitations, permission matrix, audit service |
| AI | None |
| Database | RLS on all tenant tables; composite foreign keys; tenancy catalogue test |
| Security | Argon2id, cookie flags, CSRF, generic responses, rate limits, audit |
| Testing | B-01 to B-13, S-03, S-05, S-06 |
| GitHub issues | CNV-009 to CNV-014 (CNV-015 if time permits) |
| Dependencies | CNV-007 database foundation; email provider account or console sink |
| Commits and PRs | 6 to 8 PRs; tenancy PR gets a second reviewer |
| Deliverables | Working login and organisation model; tenancy suite in CI |
| Acceptance | AC-01 to AC-04, AC-17 (auth events) |
| Risks | RLS with connection pooling (use transaction-local settings); cookie behaviour across origins (decide on same-site approach now); underestimating email setup |

### Day 3: Industry configuration, products and services, knowledge base, RAG ingestion

| Item | Plan |
|---|---|
| Objectives | A configured organisation with a catalogue and an indexed knowledge base that can be searched |
| Frontend | Onboarding wizard, product tables, knowledge pages |
| Backend | Template schema and templates, products and offers, document upload, job queue, parsing, chunking |
| AI | Embedding adapter, pgvector index, hybrid retrieval, relevance threshold, first evaluation set |
| Database | Products, offers, knowledge documents, chunks, jobs, file objects migrations |
| Security | Upload validation, hidden-text stripping, injection flagging, parser limits, composite foreign keys |
| Testing | S-04, A-04, A-06, A-09; template validation tests |
| GitHub issues | CNV-016 to CNV-021 (CNV-022 if time permits) |
| Dependencies | CNV-012 tenancy; embedding model downloaded and licence checked |
| Commits and PRs | 6 to 8 PRs |
| Deliverables | Onboarded demo organisation; documents retrievable with scores and sources |
| Acceptance | AC-05 to AC-07; retrieval refuses unanswerable questions |
| Risks | PDF parsing edge cases; embedding speed on CPU; threshold calibration needs data |

### Day 4: AI adapter, Ollama, fallback, speech, conversation analysis, sales copilot

| Item | Plan |
|---|---|
| Objectives | Reliable AI path and an analysed conversation with grounded suggestions |
| Frontend | Minimal AI health badge; rest on Day 5 |
| Backend | Speech pipeline, consent API and gate, conversation endpoints, retention job |
| AI | Ollama HTTP adapter, router, circuit breaker, fallbacks, schemas, prompts, guards, analysis pipeline, copilot service (diarization only if time permits) |
| Database | Conversations, segments, analysis, consent, retention, model configs, usage logs |
| Security | Prompt-injection corpus, output validators, consent enforcement, temp audio TTL |
| Testing | A-01 to A-03, A-05, A-07, A-08, A-10, A-12; R-01, R-02, R-04, R-08 to R-15; B-17, B-18 |
| GitHub issues | CNV-023 to CNV-029 (CNV-030 if time permits) |
| Dependencies | Hardware answers (Q2); models pulled; `ffmpeg` installed |
| Commits and PRs | 7 to 9 PRs |
| Deliverables | Upload a consented audio file, get a transcript, analysis and sources; works in fallback mode when Ollama is stopped |
| Acceptance | AC-09, AC-11 to AC-13, AC-15, AC-16 |
| Risks | Model quality and speed on available hardware; Whisper accuracy on accents and noise; scope creep into diarization |

### Day 5: React dashboard, APIs, CRM, conversation interface, integration

| Item | Plan |
|---|---|
| Objectives | The full vertical slice works through the UI |
| Frontend | Live assistant with MediaRecorder, transcript and role correction, copilot panel, CRM pages, overview |
| Backend | CRM API, analytics counts, lead creation with idempotency |
| AI | Tune prompts with real samples; threshold checks |
| Database | Customers, leads, tasks, interactions, tags migrations |
| Security | Resource-level checks for Sales role; XSS-safe rendering |
| Testing | F-01 to F-07, F-04, F-06; B-16; E2E vertical slice |
| GitHub issues | CNV-031 to CNV-035 |
| Dependencies | Days 2 to 4 complete |
| Commits and PRs | 5 to 7 PRs |
| Deliverables | Playwright E2E green in CI; demonstrable flow from registration to lead and dashboard |
| Acceptance | AC-10 (class A), AC-14, AC-18, AC-22 |
| Risks | Integration surprises; browser audio format differences; UI time sink |

### Day 6: Industry workflows, support assistant, analytics, security testing, regression

| Item | Plan |
|---|---|
| Objectives | Prove multi-industry configurability and harden |
| Frontend | Tickets, assistant console, industry-specific forms through templates |
| Backend | Tickets, escalation, handoff, seeds, analytics breakdowns (B), automation engine (B) |
| AI | Support agent with citation and price verification; evaluation run on both main templates |
| Database | Tickets, workflows, executions, approvals migrations |
| Security | Full security suite; ZAP baseline on staging; ASVS tracker; fix findings |
| Testing | S-01 to S-12; R-01 to R-15 complete; A-04 to A-08 on assistant |
| GitHub issues | CNV-036 to CNV-041 (CNV-042 if time permits) |
| Dependencies | Staging environment from Day 7 plan started early if possible |
| Commits and PRs | 6 to 8 PRs |
| Deliverables | Two industries running from the same code; green regression and security suites |
| Acceptance | AC-08, AC-12, AC-19, AC-24 |
| Risks | Security findings needing rework; regression gaps; fatigue |

### Day 7: End-to-end tests, bug fixes, CI/CD, demo deployment, documentation, release checklist

| Item | Plan |
|---|---|
| Objectives | A tagged, deployed, documented milestone |
| Frontend | Accessibility pass, honest-UI audit, production build to Cloudflare Pages |
| Backend | Deploy API and worker; health checks; staging workflow |
| AI | Decide demo AI mode (tunnelled Ollama or fallback banner) |
| Database | Neon project, migrations applied, synthetic seed |
| Security | Port and header checks; secret review; known-gaps list |
| Testing | Full CI on `dev`; smoke on staging; F-08 to F-10 |
| GitHub issues | CNV-043 to CNV-047 (CNV-048 if time permits) |
| Dependencies | All earlier days; same-site cookie solution |
| Commits and PRs | 5 to 7 PRs, then release PR `dev` to `main` and tag `v0.1.0` |
| Deliverables | Demo URL, README, runbooks, release notes, class A to E status table |
| Acceptance | AC-20 to AC-24 |
| Risks | Free-tier cold starts during the demo; cookie issues across origins; unfinished items; documentation written last and rushed |

# 19. Risk Register

Likelihood and impact: L (low), M (medium), H (high).

| ID | Risk | L | I | Mitigation | Owner |
|---|---|---|---|---|---|
| R1 | Local code differs from the repository and the plan is built on the wrong baseline | H | H | CNV-001 first; decision recorded | Owner |
| R2 | Seven days is not enough for the class A scope | H | H | Scope-cut ladder; parallel lanes; honest status reporting | Owner |
| R3 | Cross-tenant data leak | M | H | RLS, scoped repositories, tenancy suite as a CI gate, second reviewer | Platform lead |
| R4 | Local models too slow or inaccurate on available hardware | H | M | Hardware profile per Q2; smaller models; fallback tier; benchmark before committing targets | AI lead |
| R5 | Prompt injection through transcripts or documents | M | H | Section 9.7; adversarial corpus; draft-only tools | AI lead |
| R6 | Hallucinated prices or policies reach customers | M | H | Grounded-or-silent; DB cross-check; human approval for outbound text | AI lead |
| R7 | Unlawful recording or insufficient consent | M | H | Consent gate; counsel review of wording (class E); no recording by default | Owner |
| R8 | Free-tier limits break the demo (sleep, storage, pause) | H | M | Demo script that tolerates cold start; fallback banner; separate staging; verify limits at deploy | Platform lead |
| R9 | Cookie authentication fails across different sites | M | M | Same-site design decided Day 2; test on staging early | Platform lead |
| R10 | Diarization model gating or accuracy blocks automation | M | L | Class B; manual role correction in class A | AI lead |
| R11 | Dependency vulnerability or malicious package | M | M | Pinned and hashed lockfiles; Dependabot; audits in CI | Platform lead |
| R12 | Licence misunderstanding for models | M | M | Section 9.2; confirm on model cards; keep NOTICE files | Owner |
| R13 | Secret committed to git | M | H | Push protection; gitleaks; rotate on exposure | All |
| R14 | Single point of failure in people or machine | H | M | Documented runbooks; backups; shared access | Owner |
| R15 | Scope creep (extra industries, features) | H | M | Backlog discipline; class labels | Owner |
| R16 | Inaccurate claims in docs or demo (fake metrics) | M | H | Honest-UI rule; release checklist item; review | Owner |
| R17 | Regulated industries used with real data before review | L | H | Template disclaimers; class E gate; no real data in demo | Owner |
| R18 | Agile documents and repository disagree, harming credibility | H | M | Section 2.5 resolution recorded in the repository | Owner |

# 20. Production Readiness Checklist

None of this is complete today. It is the gate between "demo milestone" and "real customers". **Do not onboard real customers until every item is evidenced.**

| Area | Item | Done |
|---|---|---|
| Security | Independent penetration test completed; findings closed | [ ] |
| Security | RLS policies and authorisation model independently reviewed | [ ] |
| Security | Secrets in a managed store; rotation drill done | [ ] |
| Security | Dependency, container and secret scanning green for 30 days | [ ] |
| Privacy | Legal review of consent wording, privacy notice, terms and retention defaults | [ ] |
| Privacy | Data protection impact assessment completed where required | [ ] |
| Privacy | Data export and deletion tested end to end, including files and vectors | [ ] |
| Privacy | Subprocessor list published; cloud inference remains off unless opted in | [ ] |
| Reliability | Paid always-on hosting for API and worker; database with point-in-time recovery | [ ] |
| Reliability | Backup restore rehearsed and timed | [ ] |
| Reliability | Load test at expected peak with results recorded | [ ] |
| Reliability | Inference host sized, private, monitored; model outage runbook tested | [ ] |
| Operations | Monitoring and alerting for auth failures, errors, queue depth, model health | [ ] |
| Operations | On-call and incident process; rollback rehearsed | [ ] |
| Operations | Support contact and abuse reporting channel | [ ] |
| Quality | All acceptance criteria in Section 16 evidenced for the shipped scope | [ ] |
| Quality | Accessibility audit against WCAG 2.2 AA | [ ] |
| Quality | AI evaluation on target-language data: WER, DER, RAG refusal rate recorded | [ ] |
| Quality | LLM red-team exercise completed | [ ] |
| Compliance | Industry-specific review for healthcare or financial use | [ ] |
| Product | Billing, quotas and account suspension tested | [ ] |
| Documentation | Public documentation matches the shipped product; known limitations listed | [ ] |

# 21. Future Roadmap

| Phase | Focus | Examples |
|---|---|---|
| Next (weeks 2 to 6) | Finish class B and harden | MFA, automatic diarization, DOCX and CSV, analytics breakdowns, automation builder, PDF reports, quality scoring and coaching, multilingual tuning |
| Then | Customer-facing channels (class C, D, E) | Embeddable web chat widget with abuse protection, WhatsApp and SMS, telephony integration with real-time streaming transcription |
| Then | Platform | SSO, public API keys and webhooks, billing, custom roles, dark mode, mobile apps, reranking, Vosk fallback |
| Later | Scale | Dedicated vector service if measured need, GPU inference service, regional hosting, per-tenant encryption keys, data warehouse export |
| Governance | Trust | SOC 2 or ISO 27001 readiness assessment, pen test cadence, published security page |

# Appendix A. Starter Scaffolds

These are illustrative starting points, not tested code. Pin versions and verify against current documentation when implementing.

## A.1 Model adapter contract

```python
from typing import Protocol, TypeVar
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

class LLMAdapter(Protocol):
    name: str
    async def health(self) -> bool: ...                       # tiny generation probe
    async def generate(self, *, system: str, user: str,
                       schema: type[T] | None, timeout_s: float,
                       num_ctx: int) -> T | str: ...          # raises AdapterTimeout, AdapterInvalidOutput
class EmbeddingAdapter(Protocol):
    model: str
    dim: int
    async def embed(self, texts: list[str]) -> list[list[float]]: ...

# Router order: primary -> secondary -> deterministic fallback -> escalate.
# Every call returns provenance (model, digest, tier, latency_ms) and is logged as metadata only.
```

## A.2 `infra/docker-compose.yml` (local development)

```yaml
services:
  db:
    image: pgvector/pgvector:pg16        # Postgres with the pgvector extension
    environment:
      POSTGRES_PASSWORD: change-me-local-only
      POSTGRES_DB: convora
    ports: ["127.0.0.1:5432:5432"]       # bound to localhost only
    volumes: ["dbdata:/var/lib/postgresql/data"]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 5s
      retries: 10
  api:
    build: ../apps/api
    env_file: ../.env                     # git-ignored; copy from .env.example
    depends_on: { db: { condition: service_healthy } }
    ports: ["127.0.0.1:8000:8000"]
  worker:
    build: ../apps/api
    command: python -m app.worker
    env_file: ../.env
    depends_on: { db: { condition: service_healthy } }
  # Ollama runs on the host (GPU access); API reaches it at OLLAMA_BASE_URL.
volumes: { dbdata: {} }
```

## A.3 CI skeleton (`.github/workflows/ci-api.yml`)

```yaml
name: ci-api
on:
  pull_request:
    paths: ["apps/api/**", ".github/workflows/ci-api.yml"]
permissions: { contents: read }
jobs:
  test:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: pgvector/pgvector:pg16
        env: { POSTGRES_PASSWORD: ci, POSTGRES_DB: convora_test }
        ports: ["5432:5432"]
        options: >-
          --health-cmd="pg_isready -U postgres" --health-interval=5s --health-retries=10
    defaults: { run: { working-directory: apps/api } }
    steps:
      - uses: actions/checkout@v4          # pin to a commit SHA in the real workflow
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - run: pip install -r requirements.lock
      - run: ruff check . && mypy app
      - run: alembic upgrade head && alembic check
      - run: pytest --cov=app --cov-fail-under=80
      - run: pip-audit -r requirements.lock
```

## A.4 First commands (same repository, history preserved)

```bash
git clone https://github.com/mitali2701/Real_time_sales_call_ai.git && cd Real_time_sales_call_ai
git checkout -b dev && git push -u origin dev                 # integration branch from main
# enable branch protection in GitHub settings (Section 17.2), then:
git checkout -b chore/CNV-003-runnable-prototype dev          # make prototype start, no logic change
# ... edit, test, commit, open PR into dev ...
git checkout -b chore/CNV-005-restructure dev
git mv codebase legacy/streamlit_prototype                    # move only; separate commit; keeps history
git log --follow legacy/streamlit_prototype/app.py            # verify history survived
```

## A.5 Creating the backlog in GitHub

`issues.json` and `create_issues.sh` (delivered with this blueprint) create the seven milestones, the labels and all 48 issues in the existing repository using the GitHub CLI after `gh auth login`. Read `issues.json` first and edit freely.

# Appendix B. Assumptions and Verification Status

## B.1 What was and was not verified

| Area | Status |
|---|---|
| Repository source, history, Agile spreadsheets | **Verified** by cloning and parsing (commit `7ccfd13`) |
| Static checks (unresolved imports, bare `except`, subprocess without timeout, `unsafe_allow_html`) | **Verified** by script and grep |
| GitHub Issues, PRs, Actions, other branches | **Not verified**: API rate-limited; Issues page showed no results; branches API listed only `main` |
| Running the application, Whisper, Ollama | **Not executed**; the app cannot start as committed |
| Hosting free tiers (Render, Neon, Supabase, Cloudflare Pages, Netlify) | **Researched** through web sources that mostly summarise the providers' pages; Neon's free storage figure conflicts between sources |
| Licences (Gemma 4, Gemma 3, Qwen3, Llama, pyannote community-1) | **Researched**; confirm on each model card |
| pgvector 0.8.0 iterative scans | **Researched** from the PostgreSQL announcement and an AWS article |
| FastAPI, React, PostgreSQL, Ollama, Whisper, GitHub Actions, OWASP, Argon2 parameters, library licences marked **[K]** | **Not re-fetched from official documentation this session.** Verify at pin time at the official sites: fastapi.tiangolo.com, react.dev, postgresql.org/docs, the Ollama repository and library, the Whisper and faster-whisper repositories, docs.github.com/actions, owasp.org |

## B.2 Assumptions made

Default retention of 180 days; upload limits of 50 MB and 45 minutes; session timeouts of 60 minutes idle and 12 hours absolute; target latencies; model size recommendations; the permission matrix; the choice of a shared-schema tenancy model; embeddings of 1,024 dimensions. All can be changed; each is tagged **[A]** where used.

## B.3 Things this document does not claim

No security certification, regulatory compliance, production readiness, model accuracy figures, hosting uptime guarantees, or test results. Statements about legal requirements are pointers for professional advice, not legal advice.

# Appendix C. Sources Consulted This Session

| Topic | Source |
|---|---|
| Repository | https://github.com/mitali2701/Real_time_sales_call_ai (cloned 2026-12-05) |
| Render free tier | Render, "How much does cloud application hosting cost for small businesses", render.com/articles; Render Free Tier 2026 summary citing render.com/docs/free (agentdeals.dev/vendor/render); temps.sh Render pricing 2026 |
| Neon and Supabase free plans | Neon guide "Neon vs Supabase Free Tier" (neon.com/guides/neon-vs-supabase-free-plan); Neon pgvector and scale-to-zero FAQ (neon.com/faqs); fastero.com free Postgres comparison; layerbase.com Neon vs Supabase |
| Cloudflare Pages and Netlify | developers.cloudflare.com/pages/platform/limits; flaviocopes.com/hosting-free-tiers; developer.puter.com hosting comparisons |
| Gemma licensing | Wikipedia "Gemma (language model)"; csuite.so "Run Gemma 4 locally"; noze.it Gemma 4 licence article |
| Qwen, Llama licences | beri.net "Compare Llama 4, Gemma 4, Qwen3 and gpt-oss Licenses for SaaS" (2026-11-24); intuitionlabs.ai open-weight licences |
| pyannote | huggingface.co/pyannote/speaker-diarization-community-1 |
| pgvector 0.8.0 | postgresql.org/about/news/pgvector-0.8.0-released-2952; AWS Database Blog on pgvector 0.8.0 |

# Appendix D. Deliverables Map and Diagram Index

## D.1 Requested deliverables

| # | Deliverable | Where |
|---|---|---|
| 1 | Complete detailed PDF | `CONVORA_AI_Blueprint.pdf` |
| 2 | Editable Markdown source | `CONVORA_AI_Blueprint.md` |
| 3 | Executive summary | Section 1 |
| 4 | Existing-vs-target feature audit | Section 2, with Section 3.3 |
| 5 | Functional requirements | Section 3.4 |
| 6 | Non-functional requirements | Section 4 |
| 7 | System architecture | Section 5 |
| 8 | Frontend architecture | Section 7 |
| 9 | Backend architecture | Section 6 |
| 10 | AI and agent architecture | Sections 8 and 9 |
| 11 | Database schema | Section 11 |
| 12 | ER diagram | Figures 7a and 7b |
| 13 | API catalogue | Section 6.4 |
| 14 | Security threat model | Section 12.5 |
| 15 | Privacy and consent design | Section 12.6 |
| 16 | Industry feature matrix | Section 10 |
| 17 | GitHub issue backlog | Section 17.5, `issues.json`, `create_issues.sh` |
| 18 | Seven-day schedule | Section 18 |
| 19 | Testing plan | Section 15 |
| 20 | Deployment plan | Section 14 |
| 21 | Risk register | Section 19 |
| 22 | Production readiness checklist | Section 20 |
| 23 | Future roadmap | Section 21 |

## D.2 Diagrams

| Requested diagram | Figure |
|---|---|
| Overall system architecture | 1 |
| Frontend-backend architecture | 2 |
| Speech processing | 3 |
| RAG architecture | 4 |
| AI model routing and fallback | 5 |
| Agent architecture | 6 |
| ER diagram | 7a, 7b |
| Security architecture | 8 |
| Authentication | 9 |
| Multi-tenant isolation | 10 |
| Organisation onboarding | 11 |
| Customer assistant | 12 |
| Sales copilot | 13 |
| CRM workflow | 14 |
| Automation | 15 |
| CI/CD pipeline | 16 |
| Deployment architecture | 17 |

Sources for every diagram are Mermaid files in `diagrams/`, so they can be edited and re-rendered.
