# CNV-048 Drill Evidence — Scratch Restore & DEK Rotation

## Executed Automated Drills (PostgreSQL 16 + Unit Suite)

1. **Key Rotation Drill (`apps/api/tests/unit/test_cnv048_key_rotation.py` & `apps/api/tests/integration/test_cnv048_postgres.py`):**
   - Verified TOTP secret encrypted under `dek-v1` remains decryptable after rotating `DATA_ENCRYPTION_KEY` to `dek-v2` with `DATA_ENCRYPTION_PREVIOUS_KEYS` set.
   - Executed `rotate_mfa_ciphertexts()` against PostgreSQL 16 `mfa_credentials`, confirming ciphertext re-encryption to `v1:dek-v2:*`, updated `key_id = 'dek-v2'`, decryption with `dek-v2` alone (no fallback keys), and authentication failure under retired `dek-v1`.
2. **Scratch Database Restore & Destroy Drill (`apps/api/tests/integration/test_cnv048_postgres.py`):**
   - Created isolated scratch PostgreSQL 16 database (`convora_drill_<hex>`), ran `alembic upgrade head` (`0001`–`0021`), restored test organization/user/MFA records, asserted row-count parity, and executed `DROP DATABASE ... WITH (FORCE)` cleanup cleanly in `finally`.

## Manual / External Neon Cloud Verification Pending Operator Secrets

- External cloud `pg_dump` -> OpenSSL AES-256 encrypted file -> `pg_restore` against live hosted Neon staging/production databases (`docs/runbooks/restore.md`) remains `NOT VERIFIED` locally because Neon credentials and Docker CLI are not configured in this environment. Follow [`docs/runbooks/restore.md`](../runbooks/restore.md) once staging/Neon credentials are active.
