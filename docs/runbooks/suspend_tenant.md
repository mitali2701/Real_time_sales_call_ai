# Tenant Suspension Runbook

## Purpose
Quarantine an abusive or offboarded tenant organization (`status = 'suspended'`) cleanly without exposing other tenants' data.

## Procedure

1. **Authorized API Path (Organization Owner + Fresh MFA Step-Up):**
   - Authenticate as an active `owner` and complete `/api/v1/me/mfa/step-up` (when MFA is enrolled).
   - Submit `PUT /api/v1/org` with `{ "status": "suspended" }` and valid CSRF token.
2. **Emergency Operator SQL Path (Security Incident Only):**
   ```sql
   BEGIN;
   UPDATE organizations SET status = 'suspended', updated_at = NOW() WHERE id = '<ORG_UUID>';
   UPDATE sessions SET revoked_at = NOW() WHERE active_org_id = '<ORG_UUID>' AND revoked_at IS NULL;
   COMMIT;
   ```
3. **Verification:**
   - Confirm subsequent authenticated calls scoped to `<ORG_UUID>` are denied (`403` / `401`) and `audit_logs` records the suspension event without customer PII.
