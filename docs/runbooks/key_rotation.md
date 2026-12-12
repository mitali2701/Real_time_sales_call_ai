# Envelope & Session Key Rotation Runbook (CNV-048)

## 1. `DATA_ENCRYPTION_KEY` Zero-Downtime Rotation (TOTP MFA Secrets)

`apps/api/app/auth/mfa.py` tags every encrypted TOTP payload with its `key_id` (`v1:<key_id>:<base64>`) and supports fallback decryption through `DATA_ENCRYPTION_PREVIOUS_KEYS`.

### Step A — Dual-Key Window (Zero Downtime)
1. Generate a new 32+ char key (`NEW_DEK`):
   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   ```
2. Update environment secret store:
   - Set `DATA_ENCRYPTION_PREVIOUS_KEYS=<OLD_DEK>`
   - Set `DATA_ENCRYPTION_KEY=<NEW_DEK>`
   - Set `DATA_ENCRYPTION_KEY_ID=dek-v2`
3. Restart / redeploy `convora-api`. Existing users encrypted under `dek-v1` authenticate transparently; new enrollments encrypt under `dek-v2`.

### Step B — Re-Encrypt Stored Ciphertexts
Execute `rotate_mfa_ciphertexts(session, settings=get_settings())` inside an async maintenance transaction (verified by `test_cnv048_postgres.py`):

```bash
cd apps/api
python -c "
import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from app.auth.mfa import rotate_mfa_ciphertexts
from app.config import get_settings
from app.core.db import create_session_factory, session_scope

async def main():
    s = get_settings()
    eng = create_async_engine(s.database_url_migrations)
    fac = create_session_factory(eng)
    async with session_scope(fac) as db:
        count = await rotate_mfa_ciphertexts(db, settings=s)
        await db.commit()
    await eng.dispose()
    print('Rotated credentials:', count)

asyncio.run(main())
"
```

### Step C — Retire Previous Key
1. Verify `SELECT DISTINCT key_id FROM mfa_credentials;` returns only `dek-v2`.
2. Remove `DATA_ENCRYPTION_PREVIOUS_KEYS` from the secret store and restart `convora-api`.

## 2. `SECRET_KEY` Rotation Impact

- Rotating `SECRET_KEY` immediately invalidates active HMAC rate-limit bucket mappings (which expire safely on window rollover) and active MFA recovery-code verification hashes if changed without re-issuing recovery codes.
- Plan `SECRET_KEY` rotation only during scheduled maintenance or active compromise response, clearing active sessions cleanly via `DELETE FROM sessions;` afterwards.
