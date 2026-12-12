# Operational Runbooks (`docs/runbooks/`)

Verified operational procedures for CONVORA AI `0.1.0`:

| Runbook | Purpose |
|---|---|
| [`deploy.md`](deploy.md) | Free-tier / staging deployment flow (Neon + Render API + Cloudflare Pages same-site proxy) |
| [`rollback.md`](rollback.md) | Safe Render/Cloudflare rollback and Alembic expand-then-contract DB recovery |
| [`restore.md`](restore.md) | Encrypted PostgreSQL dump creation, scratch-database restore rehearsal & count check, scratch cleanup |
| [`key_rotation.md`](key_rotation.md) | Zero-downtime `DATA_ENCRYPTION_KEY` rotation (`DATA_ENCRYPTION_PREVIOUS_KEYS`) and `SECRET_KEY` guidance |
| [`suspend_tenant.md`](suspend_tenant.md) | Organization suspension & session quarantine procedure |
| [`model_outage.md`](model_outage.md) | Local/tunneled Ollama outage diagnosis, circuit-breaker recovery & deterministic fallback verification |
