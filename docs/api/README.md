# API Documentation (`docs/api/`)

Interactive OpenAPI schema documentation for implemented endpoints is served at `/docs` and `/openapi.json`.

---

## System & Readiness Endpoints (`CNV-001`, `CNV-043`, `CNV-044`)

| Method | Path (Alias) | Auth / Guards | Success | Notes |
|---|---|---|---|---|
| `GET` | `/health` (`/api/v1/health`) | Public | `200` | Liveness probe returning `service`, `version`, and `environment` (`Cache-Control: no-store`). |
| `GET` | `/ready` (`/api/v1/ready`) | Public | `200` / `503` | Verifies PostgreSQL `SELECT 1` (`503` if unconfigured/unavailable) and probes LLM adapter (`gemini_primary`, `gemini_secondary`, `ollama_fallback`, `ollama_primary`, `ollama_secondary`, `openai_compatible_*`, or `unavailable`) with `Cache-Control: no-store`. |

## Implemented Authentication Endpoints (`CNV-009` + `CNV-010`)

| Method | Path (Alias) | Auth / Guards | Success | Notes |
|---|---|---|---|---|
| `POST` | `/api/v1/auth/register` | Public + `auth_register` rate limit | `202 MessageOut` | Creates org, owner user, `verify_email` token (24 h TTL), audit event; non-enumerating on duplicates (`B-01`, `B-02`). |
| `GET` | `/api/v1/auth/verify` | Public + `auth_verify` rate limit + single-use query `token` | `204` | Marks `email_verified_at`, rejects expired/reused/wrong-purpose tokens (`400`). |
| `POST` | `/api/v1/auth/verify/resend` | Public + `auth_verify_resend_ip` & `auth_verify_resend_account` | `202 MessageOut` | Issues replacement `verify_email` token (invalidates prior unused tokens) for unverified accounts; non-enumerating `202` regardless. |
| `POST` | `/api/v1/auth/login` | Public + `auth_login_ip` & `auth_login_account` limits/backoff | `200 SessionOut` | Argon2id check, generic `401`, session rotation (`S-06`), sets `__Host-convora_sid` cookie. |
| `POST` | `/api/v1/auth/password-reset/request` (`/api/v1/auth/forgot-password`) | Public + `auth_reset_request_ip` & `auth_reset_request_account` | `202 MessageOut` | Issues 15 min single-use `password_reset` token if user exists; identical `202` response regardless (`FR-AUTH-04`). |
| `POST` | `/api/v1/auth/password-reset/confirm` (`/api/v1/auth/reset-password`) | Public + `auth_reset_confirm_ip` & `auth_reset_confirm_token` | `204` | Atomically consumes token, sets Argon2id hash, revokes **all** user sessions, clears cookie (`B-06`). |
| `POST` | `/api/v1/auth/logout` | Cookie session + CSRF/Origin | `204` | Immediately revokes current session (`B-05`) and clears cookie. |
| `POST` | `/api/v1/auth/logout-all` | Cookie session + CSRF/Origin | `204` | Revokes all active sessions for caller's `user_id` (`auth.logout_all`) and clears cookie. |
| `GET` | `/api/v1/auth/providers` | Public | `200 AuthProvidersOut` | Non-secret auth capabilities (`github_oauth_enabled`, `max_orgs_per_user`, `invite_links_enabled`). |
| `GET` | `/api/v1/auth/github/start` | Public (or Cookie session for `mode=link`) + `auth_oauth_start` limit | `302` | Starts GitHub OAuth 2.0 + PKCE `S256` flow with AES-GCM encrypted `HttpOnly` state cookie. |
| `GET` | `/api/v1/auth/github/callback` | Public + `auth_oauth_callback` limit | `302` | Verifies state/PKCE, GitHub primary verified email, prevents silent password-account takeover, enforces MFA, sets session cookie. |
| `GET` | `/api/v1/me` | Cookie session | `200 MeOut` | Returns user, active org, role, CSRF token (`B-07`). |
| `GET` | `/api/v1/me/oauth` | Cookie session | `200 MeOAuthOut` | Lists linked external OAuth identities and `has_password` flag without exposing OAuth tokens. |
| `POST` | `/api/v1/me/password` | Cookie session + CSRF | `200 MessageOut` | Verifies current password, enforces policy, updates Argon2id hash, and revokes all user sessions. |
| `GET` | `/api/v1/me/export` | Cookie session | `200 MeExportOut` | Exports authenticated user profile & org memberships without hashes, tokens, or MFA secrets. |

### Error & Rate-Limit Response Contract (`RFC 9457 application/problem+json`)
Rate-limited endpoints include `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset` (UNIX epoch seconds). Blocked requests return HTTP `429` with `Retry-After` and no internal keys, account indicators, or stack traces:

```json
{
  "type": "https://api.convora.example/problems/rate-limited",
  "title": "Too many requests",
  "status": 429,
  "detail": "Rate limit exceeded. Please retry later.",
  "request_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

Database errors on `rate_limit_buckets` fail closed with HTTP `503` (`rate-limit-unavailable`).

---

## PostgreSQL Rate Limiting & Trusted Proxies (`CNV-010`)

- **Shared Persistence & Algorithm:** [`apps/api/app/core/rate_limit.py`](../../apps/api/app/core/rate_limit.py) stores buckets in PostgreSQL `rate_limit_buckets` (`0003_auth_rate_limits`), keyed exclusively by `HMAC-SHA256(SECRET_KEY, policy:dimension:identifier)` so raw emails, IPs, and tokens are never stored. Quota increments and failure lockouts use single-statement atomic `INSERT ... ON CONFLICT (bucket_key) DO UPDATE ... RETURNING` row-locked operations, avoiding race conditions across multiple API workers.
- **Trusted Proxy Boundary (`TRUSTED_PROXIES`):** Comma-separated CIDRs/IPs (empty by default). When empty or when the TCP peer is outside `TRUSTED_PROXIES`, `X-Forwarded-For` is ignored cleanly (`extract_client_ip`). When the immediate peer is trusted, hops are walked right-to-left until the first untrusted client IP.
- **Upload & AI Route Integration (`S-05`):** Reusable dependency `rate_limit_dependency("upload" | "ai", scope="org_or_ip")` enforces PostgreSQL limits for upload and AI endpoints when those routes are added in Milestones `M2`/`M3`.

### Configurable Rate-Limit Defaults (`apps/api/app/config.py`)
*(Configurable via env vars; explicit practical defaults because the Blueprint leaves exact per-window numeric counts open except progressive login delay & 5-failure lockout `B-04` and 15 min reset TTL.)*

| Policy | Setting Prefix | Default Limit | Window / Lockout | Dimensions |
|---|---|---|---|---|
| `auth_register` | `RATE_LIMIT_REGISTER_*` | `5` | `300 s` | IP |
| `auth_login_ip` | `RATE_LIMIT_LOGIN_IP_*` | `20` | `300 s` | IP |
| `auth_login_account` | `RATE_LIMIT_LOGIN_FAILURE_*`, `RATE_LIMIT_LOGIN_LOCKOUT_SECONDS`, `RATE_LIMIT_LOGIN_DELAY_*` | `5` failures (`0, 0.25, 0.5, 1.0, 2.0 s` progressive delay) | `900 s` window / `60 s` lockout | Normalized account email HMAC |
| `auth_reset_request_*` | `RATE_LIMIT_RESET_REQUEST_*` | `3` | `900 s` | IP + account email HMAC |
| `auth_verify_resend_*` | `RATE_LIMIT_VERIFY_RESEND_*` | `3` | `900 s` | IP + account email HMAC |
| `auth_reset_confirm_*` | `RATE_LIMIT_RESET_CONFIRM_*` | `5` | `900 s` | IP + token hash HMAC |
| `upload` | `RATE_LIMIT_UPLOAD_*` | `20` | `60 s` | IP + org (when authenticated) |
| `ai` | `RATE_LIMIT_AI_*` | `30` | `60 s` | IP + org (when authenticated) |

## Implemented Organization & RBAC Endpoints (`CNV-011`)

Canonical system roles (`roles` table & [`apps/api/app/core/permissions.py`](../../apps/api/app/core/permissions.py)): `owner`, `admin`, `manager`, `sales`, `support`, `analyst`, `read_only`. Every non-public endpoint requires explicit session auth or `require_permission(...)` (verified by CI route introspection guard).

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/orgs` | Cookie session | `200 OrgMembershipSummaryOut[]` | Lists organizations where caller has an active membership. |
| `POST` | `/api/v1/orgs` | Cookie session + CSRF/Origin | `201 OrgOut` | Creates organization with caller as active `owner`. |
| `POST` | `/api/v1/auth/switch-org` | Cookie session + CSRF/Origin | `200 SessionOut` | Re-verifies active membership & active org; rotates session ID (`404` otherwise). |
| `GET` | `/api/v1/org` | `org:read` (`owner`/`admin`/`manager`) | `200 OrgOut` | Reads active organization profile. |
| `PUT` | `/api/v1/org` | `org:write` (`owner`/`admin`; `status` requires `owner`) + CSRF | `200 OrgOut` | Updates name, industry, or owner-controlled status. |
| `GET` | `/api/v1/org/members` | `users:read` (`owner`/`admin`/`manager`) | `200 MemberOut[]` | Lists memberships scoped strictly to active org. |
| `PATCH` | `/api/v1/org/members/{member_id}` | `users:write` (`owner`/`admin`) + CSRF | `200 MemberOut` | Updates role/status; prevents non-owner `owner` escalation & last-owner demotion/disable (`409`). |
| `DELETE` | `/api/v1/org/members/{member_id}` | `users:write` (`owner`/`admin`) + CSRF | `204` | Removes member & detaches active org sessions; blocks removing last owner (`409`). |
| `GET` | `/api/v1/org/invitations` | `users:write` (`owner`/`admin`) | `200 InvitationOut[]` | Lists invitations scoped to active org (never returns raw tokens). |
| `POST` | `/api/v1/org/invitations` | `users:write` + CSRF | `201 InvitationOut` | Emails hashed 7-day invitation link; prevents duplicate members/pending invites (`409`). |
| `DELETE` | `/api/v1/org/invitations/{invitation_id}` | `users:write` + CSRF | `204` | Revokes pending invitation within active org. |
| `POST` | `/api/v1/invitations/accept` | Public + single-use token + `org_invite_accept` rate limit | `200 SessionOut` | Atomically consumes token, creates/verifies/activates membership, sets session cookie. |
| `POST` | `/api/v1/invitations/reject` | Public + single-use token + `org_invite_accept` rate limit | `204` | Atomically marks pending invitation rejected (`403` if signed in as mismatched user). |

## Tenant Isolation Guarantees (`CNV-012` + `CNV-016`)

- [`apps/api/app/core/tenancy.py`](../../apps/api/app/core/tenancy.py) enforces server-derived `TenantContext` strictly from authenticated session memberships (`TenantContextMiddleware`, `resolve_tenant_context`, `require_tenant_context`) and rejects conflicting client `X-Org-Id`, `X-Tenant-Id`, or `?org_id=` overrides with `403 tenant-context-invalid`.
- All `31` tenant tables carrying `org_id` are registered in `TENANT_TABLE_CATALOGUE` (`apps/api/app/core/tenancy.py`), enforce `ENABLE` + `FORCE ROW LEVEL SECURITY` in PostgreSQL across migrations `0001`–`0022`, and return 0 rows when `app.org_id` is unset.
- `TenantScopedRepository` and AST check `find_raw_tenant_text_queries()` ban un-scoped queries and raw SQL `text()` calls on tenant tables.

## Audit Logging Endpoints (`CNV-013`)

[`apps/api/app/core/audit.py`](../../apps/api/app/core/audit.py) provides `AuditService` (sanitizing PII, tokens, secrets, and raw transcripts from `diff_summary`, attaching `X-Request-ID`, and failing closed with `503 audit-write-failed` on security-critical write failures).

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/audit-logs` | `audit:read` (`owner`/`admin`) | `200 AuditPageOut` | Lists newest-first tenant-scoped append-only audit logs with `before_id` cursor and `limit <= 100`. |

## Multi-Factor Authentication Endpoints (`CNV-015`)

TOTP secrets are envelope-encrypted at rest (`AES-256-GCM` with `DATA_ENCRYPTION_KEY` + user-bound AAD in [`apps/api/app/auth/mfa.py`](../../apps/api/app/auth/mfa.py)). Challenges enforce TOTP time-step replay prevention and `auth_mfa_verify` rate limits (`5 / 300s`).

| Method | Path | Auth | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/auth/mfa/session` | MFA-pending or active cookie session | `200 SessionOut` | Returns derived CSRF token and session metadata for OAuth MFA challenges. |
| `POST` | `/api/v1/auth/mfa/verify` | MFA-pending cookie + CSRF | `200 SessionOut` | Verifies TOTP or single-use recovery code; rotates session ID & CSRF. |
| `GET` | `/api/v1/me/mfa` | Cookie session | `200 MfaStatusOut` | Returns enrollment state, recovery count, and step-up freshness. |
| `POST` | `/api/v1/me/mfa/enroll` | Cookie session + CSRF | `200 MfaEnrollOut` | Generates encrypted pending TOTP secret + `otpauth://` URI. |
| `POST` | `/api/v1/me/mfa/confirm` | Cookie session + CSRF + rate limit | `200 MfaRecoveryCodesOut` | Confirms TOTP, activates MFA, returns 10 single-use recovery codes once. |
| `POST` | `/api/v1/me/mfa/step-up` | Cookie session + CSRF + rate limit | `200 MessageOut` | Refreshes `mfa_verified_at` for step-up operations (e.g., org suspension). |
| `POST` | `/api/v1/me/mfa/recovery-codes/regenerate` | Cookie session + CSRF + fresh step-up | `200 MfaRecoveryCodesOut` | Atomically rotates all 10 single-use recovery codes. |
| `POST` | `/api/v1/me/mfa/disable` | Cookie session + CSRF + fresh step-up | `200 MessageOut` | Removes TOTP MFA credential cleanly. |

## Industry Templates & Tenant Snapshot Settings (`CNV-016`)

Global versioned template definitions live in `industry_templates` ([`apps/api/app/business/templates/`](../../apps/api/app/business/templates/)), while each tenant stores an isolated snapshot + `custom_overrides` inside RLS-protected `organization_settings`. Updating a global template version never mutates existing organizations until explicitly applied.

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/industry-templates` | Cookie session (`USER_SESSION_ROUTES`) | `200 IndustryTemplateSummaryOut[]` | Lists all 10 active industry templates (3 Class A full + 7 Class B seeded). |
| `GET` | `/api/v1/industry-templates/{slug}` | Cookie session (`USER_SESSION_ROUTES`) | `200 IndustryTemplateDetailOut` | Returns complete validated definition across all 12 Section 10.1 keys plus JSON Schema (`version` query optional). |
| `GET` | `/api/v1/org/template` | `org:read` (`owner`/`admin`/`manager`) | `200 OrgTemplateStateOut` | Returns tenant snapshot, merged effective template & `product_schema`, `custom_overrides`, and `upgrade_available`. |
| `POST` | `/api/v1/org/template/apply` | `org:write` (`owner`/`admin`) + CSRF | `200 OrgTemplateStateOut` | Copies validated global snapshot into `organization_settings`, optionally preserves `custom_overrides`, and logs `org.template.applied` / `org.template.upgraded`. |

## Products, Services & Offers Endpoints (`CNV-018`)

Authoritative pricing and structured attributes ([`apps/api/app/business/products.py`](../../apps/api/app/business/products.py)) with per-organization `(org_id, sku)` uniqueness, template `effective_product_schema` validation, composite FK `(org_id, product_id)` tenant safety on `offers`, and audit logging.

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/products` | `catalog:read` | `200 ProductPageOut` | Supports `q` search, `kind`, `status`, `sort`, `limit`, `offset`. |
| `POST` | `/api/v1/products` | `catalog:write` + CSRF | `201 ProductOut` | Validates `attributes` against active org template schema; `409` on duplicate SKU within org. |
| `GET` | `/api/v1/products/{product_id}` | `catalog:read` | `200 ProductOut` | Strictly tenant-scoped (`404` across orgs). |
| `PATCH` | `/api/v1/products/{product_id}` | `catalog:write` + CSRF | `200 ProductOut` | Partial update re-validating updated attributes cleanly. |
| `DELETE` | `/api/v1/products/{product_id}` | `catalog:write` + CSRF | `204` | Deletes product & cascades offers within org. |
| `GET` | `/api/v1/offers` | `catalog:read` | `200 OfferOut[]` | Filterable by `product_id` and `active_only` (`is_currently_valid`). |
| `POST` | `/api/v1/offers` | `catalog:write` + CSRF | `201 OfferOut` | Validates `valid_until > valid_from`, `% <= 100`, and same-org `product_id`. |
| `PATCH` | `/api/v1/offers/{offer_id}` | `catalog:write` + CSRF | `200 OfferOut` | Updates offer validity window, value, or active flag. |
| `DELETE` | `/api/v1/offers/{offer_id}` | `catalog:write` + CSRF | `204` | Deletes offer within org. |

## Knowledge Ingestion & Background Jobs Endpoints (`CNV-019` + `CNV-020` + `CNV-022`)

Tenant-isolated private file uploads (`file_objects`, `knowledge_documents`, `document_versions`, `document_chunks`) and PostgreSQL `FOR UPDATE SKIP LOCKED` job queue (`jobs`, `convora_claim_next_jobs`). Supports `.txt`, `.pdf`, `.docx`, and `.csv` uploads with magic-byte verification, OOXML macro/XXE/zip-bomb rejection, external link stripping, CSV formula neutralization, invisible/micro-font text stripping, prompt-injection flagging, heading/table-preserving chunking, and atomic active version switching.

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/knowledge/documents` | `kb:read` | `200 KnowledgeDocumentOut[]` | Lists knowledge documents owned by active org. |
| `POST` | `/api/v1/knowledge/documents` | `kb:write` + CSRF + `upload` rate limit | `201 KnowledgeUploadOut` | Validates filename/signature/size (`400`/`413`/`415`/`429`), persists private blob, queues `knowledge.ingest_version`. |
| `GET` | `/api/v1/knowledge/documents/{document_id}` | `kb:read` | `200 KnowledgeDocumentDetailOut` | Returns document metadata plus ordered version history (`404` across orgs). |
| `POST` | `/api/v1/knowledge/documents/{document_id}/reindex` | `kb:write` + CSRF | `202 JobOut` | Enqueues background re-chunking/reindexing of the target version. |
| `DELETE` | `/api/v1/knowledge/documents/{document_id}` | `kb:write` + CSRF | `204` | Deletes document, versions, chunks, and private stored blobs. |
| `POST` | `/api/v1/knowledge/search` | `kb:read` + CSRF + `ai` rate limit | `200 KnowledgeSearchOut` | Hybrid pgvector HNSW + GIN `tsvector` RRF search with calibrated abstention (`422` if client sends `org_id`). |
| `GET` | `/api/v1/jobs/{job_id}` | `kb:read` | `200 JobOut` | Polls queued/running/succeeded/failed/dead_letter status scoped to active org. |

See [`docs/ai/EMBEDDING_MODELS.md`](../ai/EMBEDDING_MODELS.md) for `bge-m3` licence, RRF fusion, and evaluation calibration details.

## 7-Step Onboarding Wizard, Branches & Privacy Setup (`CNV-017`)

Persisted resumable 7-step setup ([`apps/api/app/orgs/setup.py`](../../apps/api/app/orgs/setup.py)) integrating industry template selection, business profile & branch management (`branches`), catalogue readiness, KB uploads, team invites, AI configuration (defaulting `cloud_opt_in = false` and requiring exact `"ENABLE CLOUD INFERENCE"` phrase confirmation), and owner-gated privacy retention (`retention_policies`).

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/org/setup` | `org:read` | `200 OrgSetupStateOut` | Returns completed steps, next step, settings, and live resource counts. |
| `PUT` | `/api/v1/org/setup` | `org:write` (`privacy` step requires `privacy:manage`) + CSRF | `200 OrgSetupStateOut` | Server-validates & persists step idempotently with audit logging. |
| `GET` | `/api/v1/org/branches` | `org:read` | `200 BranchOut[]` | Lists active organization branches. |
| `POST` | `/api/v1/org/branches` | `org:write` + CSRF | `201 BranchOut` | Creates branch with `(org_id, name)` uniqueness (`409` duplicate). |
| `GET` | `/api/v1/org/ai-settings` | `org:read` | `200 AiSettingsOut` | Returns tone, escalation rules, and `cloud_opt_in`. |
| `PUT` | `/api/v1/org/ai-settings` | `org:write` + CSRF | `200 AiSettingsOut` | Enforces exact typed confirmation phrase when enabling cloud opt-in (`422` otherwise). |
| `GET` | `/api/v1/org/retention` | `org:read` | `200 RetentionPolicyOut` | Reads tenant retention bounds and caller disclosure copy. |
| `PUT` | `/api/v1/org/retention` | `privacy:manage` (`owner`) + CSRF | `200 RetentionPolicyOut` | Updates transcript/audit/audio retention days within bounds (`403` for admin/manager). |
| `POST` | `/api/v1/org/retention/purge` | `privacy:manage` (`owner`) + CSRF | `200 RetentionPurgeOut` | Owner-only immediate trigger for tenant retention cleanup of expired conversations and temp audio blobs. |

## AI Adapters & Model Health (`CNV-023`)

Provider-neutral [`LLMAdapter`](../../apps/api/app/ai/adapters/base.py) protocol supporting Google Gemini free-tier primary/secondary chain ([`GeminiLLMAdapter`](../../apps/api/app/ai/adapters/gemini.py)), private/tunneled [`OllamaHttpLLMAdapter`](../../apps/api/app/ai/adapters/ollama.py) (optional final fallback), and opt-in [`OpenAICompatibleLLMAdapter`](../../apps/api/app/ai/adapters/openai_compat.py) behind `ALLOW_CLOUD_INFERENCE=true`, failing closed with HTTP `503` when every configured provider is unavailable.

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/ai/health` | `org:read` | `200 AiHealthOut` | Probes primary, secondary, and optional Ollama fallback models; reports real availability without fabricating AI responses. |

## Consent, Speech, Conversation Analysis, Copilot & Diarization (`CNV-026`–`CNV-030`)

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `POST` | `/api/v1/conversations` | `conv:write` + CSRF | `201 ConversationOut` | Creates tenant-scoped conversation record. |
| `GET` | `/api/v1/conversations` | `conv:read` | `200 ConversationOut[]` | Lists tenant-scoped conversations with optional `status`, `q` (title search), `limit`, `offset` (`CNV-031`). |
| `POST` | `/api/v1/conversations/{conversation_id}/handoff` | `conv:write` + CSRF | `200 ConversationOut` | Flags conversation for human handoff and records audit log (`CNV-031`). |
| `GET` | `/api/v1/jobs/{job_id}` | `conv:read` (conversation jobs) or `kb:read` (KB jobs) | `200 JobOut` | Polls background job status within active organization (`CNV-019`, `CNV-031`). |
| `GET` | `/api/v1/conversations/{conversation_id}` | `conv:read` | `200 ConversationDetailOut` | Returns conversation, transcript segments, and latest v1 structured analysis (`CNV-028`). |
| `DELETE` | `/api/v1/conversations/{conversation_id}` | `conv:delete` + CSRF | `204` | Deletes conversation and cascades segments/analysis/consent/temp audio (`CNV-027`). |
| `POST` | `/api/v1/conversations/{conversation_id}/consent` | `conv:write` + CSRF | `201 ConsentRecordOut` | Appends immutable consent record; withdrawal cascades audio/transcript deletion. |
| `GET` | `/api/v1/conversations/{conversation_id}/consent` | `conv:read` | `200 ConsentRecordOut[]` | Lists append-only consent history for the conversation. |
| `POST` | `/api/v1/conversations/{conversation_id}/live-gate` | `conv:write` + CSRF | `200 LiveGateOut` | Verifies active consent before starting live capture (`409` if missing). |
| `GET` | `/api/v1/privacy/export` | `privacy:manage` | `200 PrivacyExportOut` | Owner-only audited GDPR customer data export (profile, consent trail, segments). |
| `POST` | `/api/v1/privacy/delete` | `privacy:manage` + CSRF | `200 PrivacyDeleteOut` | Purges customer conversations, audio, and transcript data within active org. |
| `POST` | `/api/v1/conversations/{conversation_id}/audio` | `conv:write` + CSRF + `upload` rate limit | `202 AudioUploadOut` | Consent-gated magic-byte validated audio upload/chunk transcription (`CNV-026`). |
| `GET` | `/api/v1/conversations/{conversation_id}/segments` | `conv:read` | `200 TranscriptSegmentOut[]` | Returns ordered timestamped transcript segments. |
| `GET` | `/api/v1/speech/health` | `conv:read` | `200 SttHealthOut` | Reports configured STT backend (`stub`, `faster_whisper`, or `http_whisper`), readiness, `ffmpeg_available`, and audio limits without loading Whisper weights. |
| `POST` | `/api/v1/conversations/{conversation_id}/analyze` | `conv:write` + CSRF + `ai` rate limit | `200 ConversationAnalysisV1Out` | Runs template-constrained, PII-masked v1 analysis failing closed with `503` when providers are unavailable (`CNV-028`). |
| `GET` | `/api/v1/conversations/{conversation_id}/suggestions` | `conv:read` + `catalog:read` + `kb:read` | `200 SalesCopilotOut` | Returns SQL-grounded, KB-cited, draft-only Sales Copilot suggestions (`CNV-029`). |
| `GET` | `/api/v1/conversations/{conversation_id}/speakers` | `conv:read` | `200 SpeakersResponseOut` | Lists diarized speaker labels and roles (`CNV-030`). |
| `PATCH` | `/api/v1/conversations/{conversation_id}/speakers` | `conv:write` + CSRF | `200 SpeakersResponseOut` | Confirms or reassigns speaker roles (`salesperson`/`customer`) and syncs segments (`CNV-030`). |

## CRM, Pipeline, Tasks & Tags (`CNV-033`, `CNV-034`)

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/crm/stages` | `crm:read` | `200` | Returns tenant template pipeline stages and transition metadata. |
| `GET` | `/api/v1/customers` | `crm:read` | `200` | Searches/paginates tenant-scoped customers. |
| `POST` | `/api/v1/customers` | `crm:write` + CSRF | `201` | Creates customer record with email/phone validation. |
| `GET` | `/api/v1/customers/{customer_id}` | `crm:read` | `200` | Retrieves customer timeline, conversations, leads, tasks, and tags. |
| `PATCH` | `/api/v1/customers/{customer_id}` | `crm:write` + CSRF | `200` | Updates customer details and preferences. |
| `GET` | `/api/v1/leads` | `crm:read` | `200` | Lists leads filtered by stage, assignee, or query. |
| `POST` | `/api/v1/leads` | `crm:write` + CSRF | `201` | Creates lead (supports `idempotency_key` for duplicate-safe creation). |
| `PATCH` | `/api/v1/leads/{lead_id}` | `crm:write` + CSRF | `200` | Updates lead stage/score/assignee; dispatches workflow triggers where applicable. |
| `GET` | `/api/v1/tasks` | `crm:read` | `200` | Lists follow-up tasks within active org. |
| `POST` | `/api/v1/tasks` | `crm:write` + CSRF | `201` | Creates follow-up task linked to customer/lead. |
| `PATCH` | `/api/v1/tasks/{task_id}` | `crm:write` + CSRF | `200` | Updates task status, assignee, or due date. |
| `GET` | `/api/v1/tags` | `crm:read` | `200` | Lists tenant tags. |
| `POST` | `/api/v1/tags` | `crm:write` + CSRF | `201` | Creates tag within active org. |
| `POST` | `/api/v1/tags/attach` | `crm:write` + CSRF | `204` | Attaches tag to a same-org customer/lead/conversation. |

## Analytics & Exports (`CNV-034`, `CNV-039`)

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/analytics/summary` | `analytics:read` | `200` | Computes live PostgreSQL counts (`conversations`, `leads`, `open_tickets`, `follow_up_tasks`) filtered by date/branch. |
| `GET` | `/api/v1/analytics/{metric}` | `analytics:read` | `200` | Returns time-series/breakdown data for `conversations`, `leads`, `tickets`, `intents`, `objections`, `popular_products`. |
| `POST` | `/api/v1/exports` | `export:run` + CSRF | `202` | Queues/generates metadata-audited CSV analytics export. |
| `GET` | `/api/v1/exports/{export_id}` | `export:run` | `200` | Checks export job metadata within active org. |
| `GET` | `/api/v1/exports/{export_id}/download` | `export:run` | `200 text/csv` | Downloads formula-neutralized CSV export (`sanitize_csv_cell`). |

## Support Tickets & AI Customer Assistant (`CNV-036`, `CNV-037`)

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/tickets` | `support:read` | `200` | Lists tenant support tickets filtered by status/priority/search. |
| `POST` | `/api/v1/tickets` | `support:write` + CSRF | `201` | Creates support ticket; dispatches `ticket.escalated` workflow hook on escalation. |
| `GET` | `/api/v1/tickets/{ticket_id}` | `support:read` | `200` | Reads support ticket detail and SLA fields. |
| `PATCH` | `/api/v1/tickets/{ticket_id}` | `support:write` + CSRF | `200` | Updates status, assignee, priority, or resolution notes. |
| `POST` | `/api/v1/tickets/{ticket_id}/confirm` | `support:write` + CSRF | `200` | Confirms/edits AI-drafted reply before customer release (`human-in-the-loop`). |
| `POST` | `/api/v1/assistant/ask` | `assistant:use` + CSRF + `ai` rate limit | `200` | Answers customer question grounded in KB + catalogue with citations & refusal-to-draft escalation. |

## Automation Workflows, Approvals & Notifications (`CNV-042`)

| Method | Path | Auth / Permission | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/workflows` | `wf:read` | `200` | Lists tenant automation workflow rules. |
| `POST` | `/api/v1/workflows` | `wf:write` + CSRF | `201` | Creates automation rule (`lead.created`, `ticket.escalated`). |
| `PATCH` | `/api/v1/workflows/{workflow_id}` | `wf:write` + CSRF | `200` | Enables/disables rule or updates retry budget. |
| `GET` | `/api/v1/workflows/{workflow_id}/executions` | `wf:read` | `200` | Lists idempotent workflow execution history and retry counts. |
| `POST` | `/api/v1/workflows/events/dispatch` | `wf:write` + CSRF | `200` | Dispatches trigger event with unique `(org_id, workflow_id, idempotency_key)` replay guard. |
| `GET` | `/api/v1/approvals` | `wf:read` | `200` | Lists pending/decided human approval requests. |
| `POST` | `/api/v1/approvals/{approval_id}/decision` | `wf:approve` + CSRF | `200` | Approves or rejects sensitive workflow action (non-human AI callers rejected `403`). |
| `GET` | `/api/v1/notifications` | Cookie session | `200` | Lists operator notifications scoped to active user & org. |
| `POST` | `/api/v1/notifications/{notification_id}/read` | Cookie session + CSRF | `200` | Marks notification read cleanly within tenant boundary. |

## Migrations (`apps/api/`)
```powershell
alembic upgrade head   # applies 0001 -> 0002 -> ... -> 0022
alembic check          # verifies zero ORM/schema drift
```
