# CNV-048 Drill Evidence — Scratch Restore & DEK Rotation

## Executed Automated Drills (PostgreSQL 16 + Unit Suite)

1. **Key Rotation Drill (`apps/api/tests/unit/test_cnv048_key_rotation.py` & `apps/api/tests/integration/test_cnv048_postgres.py`):**
   - Verified TOTP secret encrypted under `dek-v1` remains decryptable after rotating `DATA_ENCRYPTION_KEY` to `dek-v2` with `DATA_ENCRYPTION_PREVIOUS_KEYS` set.
   - Executed `rotate_mfa_ciphertexts()` against PostgreSQL 16 `mfa_credentials`, confirming ciphertext re-encryption to `v1:dek-v2:*`, updated `key_id = 'dek-v2'`, decryption with `dek-v2` alone (no fallback keys), and authentication failure under retired `dek-v1`.
2. **Scratch Database Restore & Destroy Drill (`apps/api/tests/integration/test_cnv048_postgres.py`):**
   - Created isolated scratch PostgreSQL 16 database (`convora_drill_<hex>`), ran `alembic upgrade head` (`0001`–`0022`), restored test organization/user/MFA records, asserted row-count parity, and executed `DROP DATABASE ... WITH (FORCE)` cleanup cleanly in `finally`.
3. **Neon Staging PITR Branch Restore Rehearsal (`convora-staging-ci`):**
   - Created temporary Neon PITR branch (`restore-drill-cnv048`) from staging `main`, verified PostgreSQL `16.16`, `pgcrypto` + `vector` extensions, Alembic head `0022_audit_fk_indexes_hardening`, `convora_app` (`rolsuper=false`, `rolbypassrls=false`), 31 forced-RLS tables, and core row counts, then cleanly destroyed the temporary branch.

## Manual / External Encrypted Archive Verification Pending Operator Storage

- Offline `pg_dump` -> OpenSSL AES-256 encrypted file -> `pg_restore` archive testing (`docs/runbooks/restore.md`) remains `NOT VERIFIED` and awaits operator archival storage credentials.
