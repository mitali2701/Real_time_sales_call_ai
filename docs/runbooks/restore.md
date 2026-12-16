# Backup & Scratch Restore Rehearsal Runbook (CNV-048)

## Security Invariants

- Backups **must** be encrypted at rest before hitting shared or offline disk storage (`age` or AES-256 OpenSSL).
- Never commit database dumps or restore artifacts into the Git repository.
- Scratch databases **must be destroyed immediately** after verification (`DROP DATABASE ...`).

## 1. Create Encrypted Logical Backup

```bash
pg_dump "$DATABASE_URL_MIGRATIONS" --format=custom --no-owner --no-acl \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass env:BACKUP_PASSPHRASE \
  > "convora-backup-$(date -u +%Y%m%dT%H%M%SZ).dump.enc"
```

*(Strip `+asyncpg` scheme -> `postgresql://...` when invoking `pg_dump` / `psql`.)*

## 2. Restore into an Isolated Scratch Database

```bash
export SCRATCH_DB="convora_scratch_verify_$(date -u +%s)"
psql "$ADMIN_POSTGRES_URL" -c "CREATE DATABASE \"$SCRATCH_DB\";"

openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass env:BACKUP_PASSPHRASE \
  -in convora-backup-<timestamp>.dump.enc \
  | pg_restore --dbname="${ADMIN_POSTGRES_BASE}/${SCRATCH_DB}" --no-owner --no-acl --exit-on-error
```

## 3. Verify Row Counts & Schema Parity

Compare row counts between source and scratch across core tables:

```sql
SELECT 'organizations' AS tbl, COUNT(*) FROM organizations
UNION ALL SELECT 'users', COUNT(*) FROM users
UNION ALL SELECT 'mfa_credentials', COUNT(*) FROM mfa_credentials
UNION ALL SELECT 'products', COUNT(*) FROM products
UNION ALL SELECT 'knowledge_documents', COUNT(*) FROM knowledge_documents
UNION ALL SELECT 'conversations', COUNT(*) FROM conversations
UNION ALL SELECT 'leads', COUNT(*) FROM leads
UNION ALL SELECT 'audit_logs', COUNT(*) FROM audit_logs;
```

Confirm zero count drift and run `alembic current` against the scratch URL.

## 4. Destroy Scratch Database

```bash
psql "$ADMIN_POSTGRES_URL" -c "DROP DATABASE \"$SCRATCH_DB\" WITH (FORCE);"
```

## 5. Neon Point-in-Time Recovery (PITR) Branch Drill (Staging)

When operating on Neon PostgreSQL 16 (where `CREATE DATABASE` requires the direct non-pooled owner endpoint with `sslmode=require&channel_binding=require`), operators can additionally verify recovery via Neon's instant copy-on-write PITR branch:

1. Create an isolated branch from the staging project's `main` branch (e.g. `restore-drill-cnv048`) in Neon Console or Neon API.
2. Verify against the isolated branch: PostgreSQL `16.x`, `pgcrypto` + `vector` extensions, `alembic current` (`0022_audit_fk_indexes_hardening`), `convora_app` (`rolsuper=false`, `rolbypassrls=false`), 31 forced-RLS tables, and core table row-count parity.
3. Delete the temporary PITR branch immediately after verification so zero stray compute or data persists.
