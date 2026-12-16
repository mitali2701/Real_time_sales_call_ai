"""TOTP Multi-Factor Authentication, AES-GCM envelope encryption, recovery codes, and routes."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import pyotp
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.csrf import verify_csrf_and_origin
from app.auth.repository import AuditEventInput, AuthRepository
from app.auth.router import (
    _enforce_or_audit,
    _resolved_ip,
    _set_session_cookie,
    get_auth_repository,
    get_current_session,
    get_mfa_pending_or_active_session,
)
from app.auth.schemas import MessageOut, SessionOut
from app.auth.security import (
    derive_session_csrf_token,
    generate_opaque_token,
    hash_metadata,
    hash_token,
)
from app.auth.service import AuthenticatedSession
from app.config import Settings
from app.core.audit import AuditService, RepositoryAuditAdapter
from app.core.models import MfaCredential, Session
from app.core.rate_limit import (
    RateLimitService,
    apply_rate_limit_headers,
    get_rate_limit_service,
)
from app.deps import get_app_settings, get_db_session, get_request_id
from app.errors import ProblemError

_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_HKDF_SALT = b"convora-mfa-totp-salt-v1"
_HKDF_INFO = b"convora-mfa-totp-aes256gcm-v1"
_CIPHER_VERSION = "v1"


class MfaChallengeError(ProblemError):
    """Raised on invalid/replayed TOTP code or recovery code."""

    def __init__(self, detail: str = "Invalid multi-factor authentication code.") -> None:
        super().__init__(
            status=401,
            title="MFA verification failed",
            detail=detail,
            problem_type="invalid-mfa-code",
        )


class MfaStepUpRequiredError(ProblemError):
    """Raised when a sensitive action requires fresh MFA step-up verification."""

    def __init__(self) -> None:
        super().__init__(
            status=403,
            title="MFA step-up required",
            detail="Verify a fresh multi-factor authentication code to perform this action.",
            problem_type="mfa-step-up-required",
        )


class MfaCryptoError(RuntimeError):
    """Raised when envelope encryption or decryption of TOTP secret fails."""


def _derive_aes_key(key_material: str) -> bytes:
    if len(key_material.strip()) < 32:
        raise MfaCryptoError("Envelope key material must be at least 32 characters.")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_HKDF_SALT,
        info=_HKDF_INFO,
    )
    return hkdf.derive(key_material.encode("utf-8"))


def encrypt_totp_secret(
    plaintext_b32: str,
    *,
    user_id: uuid.UUID,
    key_material: str,
    key_id: str = "dek-v1",
) -> str:
    """Encrypt a Base32 TOTP secret using AES-256-GCM authenticated with user_id + key_id."""
    aes_key = _derive_aes_key(key_material)
    nonce = os.urandom(12)
    aad = f"mfa:{user_id}:{key_id}".encode()
    ciphertext = AESGCM(aes_key).encrypt(nonce, plaintext_b32.encode("utf-8"), aad)
    encoded = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
    return f"{_CIPHER_VERSION}:{key_id}:{encoded}"


def decrypt_totp_secret(
    ciphertext: str,
    *,
    user_id: uuid.UUID,
    key_material: str,
    previous_keys: Iterable[str] | None = None,
) -> str:
    """Decrypt a stored AES-256-GCM TOTP envelope bound to `user_id`, supporting rotated keys."""
    parts = ciphertext.split(":", 2)
    if len(parts) != 3 or parts[0] != _CIPHER_VERSION:
        raise MfaCryptoError("Unsupported TOTP ciphertext envelope format.")
    key_id, payload_b64 = parts[1], parts[2]
    try:
        raw = base64.urlsafe_b64decode(payload_b64.encode("ascii"))
    except Exception as exc:
        raise MfaCryptoError("Malformed TOTP ciphertext payload.") from exc
    if len(raw) < 28:
        raise MfaCryptoError("Truncated TOTP ciphertext payload.")
    nonce, ct_bytes = raw[:12], raw[12:]
    aad = f"mfa:{user_id}:{key_id}".encode()

    candidates: list[str] = [key_material]
    if previous_keys is not None:
        candidates.extend(k for k in previous_keys if k and k != key_material)

    for candidate in candidates:
        aes_key = _derive_aes_key(candidate)
        try:
            plain = AESGCM(aes_key).decrypt(nonce, ct_bytes, aad)
            return plain.decode("utf-8")
        except InvalidTag:
            continue
    raise MfaCryptoError("TOTP ciphertext failed authentication check.")


def reencrypt_totp_secret(
    ciphertext: str,
    *,
    user_id: uuid.UUID,
    current_key_material: str,
    current_key_id: str,
    previous_keys: Iterable[str] | None = None,
) -> tuple[str, bool]:
    """Re-encrypt an existing TOTP secret onto `current_key_id` when encrypted by an older key."""
    parts = ciphertext.split(":", 2)
    if len(parts) == 3 and parts[0] == _CIPHER_VERSION and parts[1] == current_key_id:
        try:
            _ = decrypt_totp_secret(
                ciphertext,
                user_id=user_id,
                key_material=current_key_material,
            )
            return ciphertext, False
        except MfaCryptoError:
            # Key rotated under same key_id: fall through and re-encrypt using previous_keys.
            pass

    plain = decrypt_totp_secret(
        ciphertext,
        user_id=user_id,
        key_material=current_key_material,
        previous_keys=previous_keys,
    )
    rotated = encrypt_totp_secret(
        plain,
        user_id=user_id,
        key_material=current_key_material,
        key_id=current_key_id,
    )
    return rotated, True


async def rotate_mfa_ciphertexts(
    session: AsyncSession,
    *,
    settings: Settings,
) -> int:
    """Re-encrypt stored MFA credentials onto settings.data_encryption_key_id."""
    rows = (await session.execute(select(MfaCredential))).scalars().all()
    rotated_count = 0
    for cred in rows:
        new_ct, changed = reencrypt_totp_secret(
            cred.secret_ciphertext,
            user_id=cred.user_id,
            current_key_material=settings.validated_data_encryption_key,
            current_key_id=settings.data_encryption_key_id,
            previous_keys=settings.parsed_previous_data_encryption_keys,
        )
        if changed:
            cred.secret_ciphertext = new_ct
            cred.key_id = settings.data_encryption_key_id
            rotated_count += 1
    if rotated_count:
        await session.flush()
    return rotated_count


def normalize_recovery_code(raw_code: str) -> str:
    """Normalize recovery codes cleanly for case- and dash-insensitive comparison."""
    return "".join(ch for ch in raw_code.strip().upper() if ch.isalnum())


def generate_recovery_codes(count: int = 10) -> list[str]:
    """Generate `count` cryptographically random single-use recovery codes (XXXX-XXXX)."""
    codes: list[str] = []
    for _ in range(count):
        left = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(4))
        right = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(4))
        codes.append(f"{left}-{right}")
    return codes


def hash_recovery_code(raw_code: str, secret_key: str) -> str:
    """Compute keyed HMAC-SHA256 digest of a normalized single-use recovery code."""
    normalized = normalize_recovery_code(raw_code)
    return hmac.new(
        secret_key.encode("utf-8"),
        f"mfa-recovery:{normalized}".encode(),
        hashlib.sha256,
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class MfaCredentialRecord:
    """Persistence projection for a user's TOTP credential and hashed recovery codes."""

    id: uuid.UUID
    user_id: uuid.UUID
    secret_ciphertext: str
    key_id: str
    recovery_code_hashes: tuple[str, ...]
    last_totp_step: int | None
    enabled_at: datetime | None
    created_at: datetime
    updated_at: datetime


class MfaRepository(Protocol):
    """Repository contract for TOTP secrets, single-use recovery codes, and MFA sessions."""

    async def get_credential_by_user(self, user_id: uuid.UUID) -> MfaCredentialRecord | None:
        """Fetch MFA credential record for `user_id`, if any."""

    async def upsert_pending_credential(
        self,
        *,
        user_id: uuid.UUID,
        secret_ciphertext: str,
        key_id: str,
        now: datetime,
    ) -> MfaCredentialRecord:
        """Insert or replace unconfirmed MFA enrollment for `user_id`."""

    async def confirm_credential(
        self,
        *,
        user_id: uuid.UUID,
        recovery_code_hashes: list[str],
        last_totp_step: int,
        now: datetime,
    ) -> MfaCredentialRecord:
        """Activate MFA credential and persist hashed recovery codes."""

    async def consume_totp_step(
        self,
        *,
        user_id: uuid.UUID,
        totp_step: int,
        now: datetime,
    ) -> bool:
        """Atomically record TOTP time-step only if strictly newer than `last_totp_step`."""

    async def consume_recovery_code(
        self,
        *,
        user_id: uuid.UUID,
        code_hash: str,
        now: datetime,
    ) -> bool:
        """Atomically verify and remove a single-use hashed recovery code."""

    async def replace_recovery_codes(
        self,
        *,
        user_id: uuid.UUID,
        recovery_code_hashes: list[str],
        now: datetime,
    ) -> None:
        """Replace active recovery code hashes atomically."""

    async def delete_credential(self, user_id: uuid.UUID) -> None:
        """Remove MFA credential for `user_id`."""

    async def complete_session_mfa(
        self,
        *,
        session_id: uuid.UUID,
        new_token_hash: str,
        new_csrf_token_hash: str,
        now: datetime,
    ) -> None:
        """Clear `mfa_pending`, set `mfa_verified_at`, and rotate session/CSRF hashes."""

    async def mark_session_step_up(self, *, session_id: uuid.UUID, now: datetime) -> None:
        """Update `mfa_verified_at` for an already active authenticated session."""


def _to_mfa_record(row: MfaCredential) -> MfaCredentialRecord:
    return MfaCredentialRecord(
        id=row.id,
        user_id=row.user_id,
        secret_ciphertext=row.secret_ciphertext,
        key_id=row.key_id,
        recovery_code_hashes=tuple(row.recovery_code_hashes or ()),
        last_totp_step=row.last_totp_step,
        enabled_at=row.enabled_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlMfaRepository:
    """PostgreSQL implementation of MfaRepository using atomic row locks & upserts."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_credential_by_user(self, user_id: uuid.UUID) -> MfaCredentialRecord | None:
        row = (
            await self._session.execute(
                select(MfaCredential).where(MfaCredential.user_id == user_id)
            )
        ).scalar_one_or_none()
        return _to_mfa_record(row) if row is not None else None

    async def upsert_pending_credential(
        self,
        *,
        user_id: uuid.UUID,
        secret_ciphertext: str,
        key_id: str,
        now: datetime,
    ) -> MfaCredentialRecord:
        stmt = (
            pg_insert(MfaCredential)
            .values(
                user_id=user_id,
                secret_ciphertext=secret_ciphertext,
                key_id=key_id,
                recovery_code_hashes=[],
                last_totp_step=None,
                enabled_at=None,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=[MfaCredential.user_id],
                set_={
                    "secret_ciphertext": secret_ciphertext,
                    "key_id": key_id,
                    "recovery_code_hashes": [],
                    "last_totp_step": None,
                    "enabled_at": None,
                    "updated_at": now,
                },
            )
            .returning(MfaCredential)
        )
        row = (await self._session.execute(stmt)).scalar_one()
        return _to_mfa_record(row)

    async def confirm_credential(
        self,
        *,
        user_id: uuid.UUID,
        recovery_code_hashes: list[str],
        last_totp_step: int,
        now: datetime,
    ) -> MfaCredentialRecord:
        stmt = (
            update(MfaCredential)
            .where(MfaCredential.user_id == user_id)
            .values(
                recovery_code_hashes=list(recovery_code_hashes),
                last_totp_step=last_totp_step,
                enabled_at=now,
                updated_at=now,
            )
            .returning(MfaCredential)
        )
        row = (await self._session.execute(stmt)).scalar_one()
        return _to_mfa_record(row)

    async def consume_totp_step(
        self,
        *,
        user_id: uuid.UUID,
        totp_step: int,
        now: datetime,
    ) -> bool:
        stmt = (
            update(MfaCredential)
            .where(
                MfaCredential.user_id == user_id,
                MfaCredential.enabled_at.is_not(None),
                (MfaCredential.last_totp_step.is_(None))
                | (MfaCredential.last_totp_step < totp_step),
            )
            .values(last_totp_step=totp_step, updated_at=now)
            .returning(MfaCredential.id)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None

    async def consume_recovery_code(
        self,
        *,
        user_id: uuid.UUID,
        code_hash: str,
        now: datetime,
    ) -> bool:
        row = (
            await self._session.execute(
                select(MfaCredential)
                .where(
                    MfaCredential.user_id == user_id,
                    MfaCredential.enabled_at.is_not(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None:
            return False

        matched_index: int | None = None
        hashes_list = list(row.recovery_code_hashes or ())
        for idx, candidate in enumerate(hashes_list):
            if hmac.compare_digest(candidate, code_hash):
                matched_index = idx
                break
        if matched_index is None:
            return False

        hashes_list.pop(matched_index)
        row.recovery_code_hashes = hashes_list
        row.updated_at = now
        await self._session.flush()
        return True

    async def replace_recovery_codes(
        self,
        *,
        user_id: uuid.UUID,
        recovery_code_hashes: list[str],
        now: datetime,
    ) -> None:
        await self._session.execute(
            update(MfaCredential)
            .where(MfaCredential.user_id == user_id, MfaCredential.enabled_at.is_not(None))
            .values(recovery_code_hashes=list(recovery_code_hashes), updated_at=now)
        )

    async def delete_credential(self, user_id: uuid.UUID) -> None:
        await self._session.execute(delete(MfaCredential).where(MfaCredential.user_id == user_id))

    async def complete_session_mfa(
        self,
        *,
        session_id: uuid.UUID,
        new_token_hash: str,
        new_csrf_token_hash: str,
        now: datetime,
    ) -> None:
        await self._session.execute(
            update(Session)
            .where(Session.id == session_id)
            .values(
                token_hash=new_token_hash,
                csrf_token_hash=new_csrf_token_hash,
                mfa_pending=False,
                mfa_verified_at=now,
                last_seen_at=now,
            )
        )

    async def mark_session_step_up(self, *, session_id: uuid.UUID, now: datetime) -> None:
        await self._session.execute(
            update(Session)
            .where(Session.id == session_id)
            .values(mfa_verified_at=now, last_seen_at=now)
        )


class _StrictMfaModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MfaStatusOut(_StrictMfaModel):
    enabled: bool
    recovery_codes_remaining: int
    step_up_verified: bool


class MfaEnrollOut(_StrictMfaModel):
    secret: str
    otpauth_uri: str
    key_id: str


class MfaCodeIn(_StrictMfaModel):
    code: str = Field(min_length=4, max_length=32)


class MfaRecoveryCodesOut(_StrictMfaModel):
    recovery_codes: list[str]


def _matching_totp_step(secret: str, code: str, *, now: datetime) -> int | None:
    cleaned = "".join(ch for ch in code.strip() if ch.isdigit())
    if len(cleaned) != 6:
        return None
    totp = pyotp.TOTP(secret)
    base_step = int(now.timestamp()) // totp.interval
    for offset in (0, -1, 1):
        step_ts = datetime.fromtimestamp((base_step + offset) * totp.interval, tz=UTC)
        expected = totp.at(step_ts)
        if hmac.compare_digest(expected, cleaned):
            return base_step + offset
    return None


def is_step_up_fresh(
    auth: AuthenticatedSession,
    *,
    settings: Settings,
    now: datetime | None = None,
) -> bool:
    """Return True when session has a recent `mfa_verified_at` inside `mfa_step_up_ttl_seconds`."""
    verified_at = auth.session.mfa_verified_at
    if verified_at is None:
        return False
    cur = now or datetime.now(UTC)
    return (cur - verified_at) <= timedelta(seconds=settings.mfa_step_up_ttl_seconds)


async def require_step_up_if_mfa_enabled(
    *,
    auth: AuthenticatedSession,
    auth_repo: AuthRepository,
    settings: Settings,
    now: datetime | None = None,
) -> None:
    """Fail closed with 403 if caller has MFA enabled without recent step-up."""
    if not await auth_repo.has_enabled_mfa(auth.user.id):
        return
    if not is_step_up_fresh(auth, settings=settings, now=now):
        raise MfaStepUpRequiredError()


class MfaService:
    """Coordinated TOTP enrollment, challenge verification, replay prevention, and step-up."""

    def __init__(self, *, settings: Settings) -> None:
        self._settings = settings
        self._audit = AuditService(settings=settings)

    async def _record_audit(self, auth_repo: AuthRepository, event: AuditEventInput) -> None:
        await self._audit.record(RepositoryAuditAdapter(auth_repo), event)

    async def get_status(
        self,
        *,
        mfa_repo: MfaRepository,
        auth: AuthenticatedSession,
    ) -> MfaStatusOut:
        now = datetime.now(UTC)
        cred = await mfa_repo.get_credential_by_user(auth.user.id)
        enabled = cred is not None and cred.enabled_at is not None
        return MfaStatusOut(
            enabled=enabled,
            recovery_codes_remaining=len(cred.recovery_code_hashes) if enabled and cred else 0,
            step_up_verified=enabled and is_step_up_fresh(auth, settings=self._settings, now=now),
        )

    async def start_enrollment(
        self,
        *,
        mfa_repo: MfaRepository,
        auth_repo: AuthRepository,
        auth: AuthenticatedSession,
        request_id: str,
        client_ip: str,
    ) -> tuple[str, str, str]:
        now = datetime.now(UTC)
        existing = await mfa_repo.get_credential_by_user(auth.user.id)
        if existing is not None and existing.enabled_at is not None:
            raise ProblemError(
                status=409,
                title="MFA already enabled",
                detail="Multi-factor authentication is already active for this account.",
                problem_type="mfa-already-enabled",
            )
        raw_secret = pyotp.random_base32()
        key_id = self._settings.data_encryption_key_id
        ciphertext = encrypt_totp_secret(
            raw_secret,
            user_id=auth.user.id,
            key_material=self._settings.validated_data_encryption_key,
            key_id=key_id,
        )
        await mfa_repo.upsert_pending_credential(
            user_id=auth.user.id,
            secret_ciphertext=ciphertext,
            key_id=key_id,
            now=now,
        )
        await self._record_audit(
            auth_repo,
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="auth.mfa.enroll_started",
                target_type="user",
                target_id=str(auth.user.id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={"key_id": key_id},
            ),
        )
        await auth_repo.commit()
        uri = pyotp.TOTP(raw_secret).provisioning_uri(
            name=auth.user.email,
            issuer_name=self._settings.mfa_issuer,
        )
        return raw_secret, uri, key_id

    async def confirm_enrollment(
        self,
        *,
        mfa_repo: MfaRepository,
        auth_repo: AuthRepository,
        auth: AuthenticatedSession,
        code: str,
        request_id: str,
        client_ip: str,
    ) -> list[str]:
        now = datetime.now(UTC)
        cred = await mfa_repo.get_credential_by_user(auth.user.id)
        if cred is None:
            raise ProblemError(
                status=400,
                title="MFA enrollment missing",
                detail="Start TOTP MFA enrollment before confirming a code.",
                problem_type="mfa-not-enrolled",
            )
        if cred.enabled_at is not None:
            raise ProblemError(
                status=409,
                title="MFA already enabled",
                detail="Multi-factor authentication is already enabled.",
                problem_type="mfa-already-enabled",
            )

        secret = decrypt_totp_secret(
            cred.secret_ciphertext,
            user_id=auth.user.id,
            key_material=self._settings.validated_data_encryption_key,
            previous_keys=self._settings.parsed_previous_data_encryption_keys,
        )
        step = _matching_totp_step(secret, code, now=now)
        if step is None:
            await self._record_audit(
                auth_repo,
                AuditEventInput(
                    org_id=auth.active_org_id,
                    actor_user_id=auth.user.id,
                    action="auth.mfa.confirm",
                    target_type="user",
                    target_id=str(auth.user.id),
                    result="failure",
                    request_id=request_id,
                    ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                    diff_summary={},
                ),
            )
            await auth_repo.commit()
            raise MfaChallengeError("Invalid 6-digit verification code for enrollment.")

        recovery_codes = generate_recovery_codes(10)
        hashed_codes = [
            hash_recovery_code(c, self._settings.validated_secret_key) for c in recovery_codes
        ]
        await mfa_repo.confirm_credential(
            user_id=auth.user.id,
            recovery_code_hashes=hashed_codes,
            last_totp_step=step,
            now=now,
        )
        await mfa_repo.mark_session_step_up(session_id=auth.session.id, now=now)
        await self._record_audit(
            auth_repo,
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="auth.mfa.enabled",
                target_type="user",
                target_id=str(auth.user.id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={"recovery_codes_issued": len(recovery_codes)},
            ),
        )
        await auth_repo.commit()
        return recovery_codes

    async def _verify_second_factor(
        self,
        *,
        mfa_repo: MfaRepository,
        user_id: uuid.UUID,
        code: str,
        now: datetime,
    ) -> str:
        cred = await mfa_repo.get_credential_by_user(user_id)
        if cred is None or cred.enabled_at is None:
            raise MfaChallengeError("MFA is not configured on this account.")

        secret = decrypt_totp_secret(
            cred.secret_ciphertext,
            user_id=user_id,
            key_material=self._settings.validated_data_encryption_key,
            previous_keys=self._settings.parsed_previous_data_encryption_keys,
        )
        step = _matching_totp_step(secret, code, now=now)
        if step is not None:
            consumed = await mfa_repo.consume_totp_step(user_id=user_id, totp_step=step, now=now)
            if not consumed:
                raise MfaChallengeError("TOTP code already used; wait for the next code.")
            return "totp"

        code_hash = hash_recovery_code(code, self._settings.validated_secret_key)
        if await mfa_repo.consume_recovery_code(user_id=user_id, code_hash=code_hash, now=now):
            return "recovery_code"

        raise MfaChallengeError()

    async def verify_login_challenge(
        self,
        *,
        mfa_repo: MfaRepository,
        auth_repo: AuthRepository,
        auth: AuthenticatedSession,
        code: str,
        request_id: str,
        client_ip: str,
    ) -> tuple[str, str]:
        now = datetime.now(UTC)
        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        try:
            method = await self._verify_second_factor(
                mfa_repo=mfa_repo,
                user_id=auth.user.id,
                code=code,
                now=now,
            )
        except MfaChallengeError:
            await self._record_audit(
                auth_repo,
                AuditEventInput(
                    org_id=auth.active_org_id,
                    actor_user_id=auth.user.id,
                    action="auth.mfa.verify",
                    target_type="session",
                    target_id=str(auth.session.id),
                    result="failure",
                    request_id=request_id,
                    ip_hash=ip_hash,
                    diff_summary={},
                ),
            )
            await auth_repo.commit()
            raise

        new_raw_sid = generate_opaque_token()
        new_csrf = derive_session_csrf_token(new_raw_sid, self._settings.validated_secret_key)
        await mfa_repo.complete_session_mfa(
            session_id=auth.session.id,
            new_token_hash=hash_token(new_raw_sid),
            new_csrf_token_hash=hash_token(new_csrf),
            now=now,
        )
        await self._record_audit(
            auth_repo,
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="auth.mfa.verify",
                target_type="session",
                target_id=str(auth.session.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"method": method},
            ),
        )
        await auth_repo.commit()
        return new_raw_sid, new_csrf

    async def step_up(
        self,
        *,
        mfa_repo: MfaRepository,
        auth_repo: AuthRepository,
        auth: AuthenticatedSession,
        code: str,
        request_id: str,
        client_ip: str,
    ) -> None:
        now = datetime.now(UTC)
        ip_hash = hash_metadata(client_ip, self._settings.validated_secret_key)
        try:
            method = await self._verify_second_factor(
                mfa_repo=mfa_repo,
                user_id=auth.user.id,
                code=code,
                now=now,
            )
        except MfaChallengeError:
            await self._record_audit(
                auth_repo,
                AuditEventInput(
                    org_id=auth.active_org_id,
                    actor_user_id=auth.user.id,
                    action="auth.mfa.step_up",
                    target_type="session",
                    target_id=str(auth.session.id),
                    result="failure",
                    request_id=request_id,
                    ip_hash=ip_hash,
                    diff_summary={},
                ),
            )
            await auth_repo.commit()
            raise
        await mfa_repo.mark_session_step_up(session_id=auth.session.id, now=now)
        await self._record_audit(
            auth_repo,
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="auth.mfa.step_up",
                target_type="session",
                target_id=str(auth.session.id),
                result="success",
                request_id=request_id,
                ip_hash=ip_hash,
                diff_summary={"method": method},
            ),
        )
        await auth_repo.commit()

    async def regenerate_recovery_codes(
        self,
        *,
        mfa_repo: MfaRepository,
        auth_repo: AuthRepository,
        auth: AuthenticatedSession,
        request_id: str,
        client_ip: str,
    ) -> list[str]:
        now = datetime.now(UTC)
        await require_step_up_if_mfa_enabled(
            auth=auth, auth_repo=auth_repo, settings=self._settings, now=now
        )
        cred = await mfa_repo.get_credential_by_user(auth.user.id)
        if cred is None or cred.enabled_at is None:
            raise ProblemError(
                status=400,
                title="MFA not enabled",
                detail="Enable MFA before regenerating recovery codes.",
                problem_type="mfa-not-enrolled",
            )
        codes = generate_recovery_codes(10)
        hashes_list = [hash_recovery_code(c, self._settings.validated_secret_key) for c in codes]
        await mfa_repo.replace_recovery_codes(
            user_id=auth.user.id,
            recovery_code_hashes=hashes_list,
            now=now,
        )
        await self._record_audit(
            auth_repo,
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="auth.mfa.recovery_regenerated",
                target_type="user",
                target_id=str(auth.user.id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={"recovery_codes_issued": len(codes)},
            ),
        )
        await auth_repo.commit()
        return codes

    async def disable_mfa(
        self,
        *,
        mfa_repo: MfaRepository,
        auth_repo: AuthRepository,
        auth: AuthenticatedSession,
        request_id: str,
        client_ip: str,
    ) -> None:
        now = datetime.now(UTC)
        await require_step_up_if_mfa_enabled(
            auth=auth, auth_repo=auth_repo, settings=self._settings, now=now
        )
        await mfa_repo.delete_credential(auth.user.id)
        await self._record_audit(
            auth_repo,
            AuditEventInput(
                org_id=auth.active_org_id,
                actor_user_id=auth.user.id,
                action="auth.mfa.disabled",
                target_type="user",
                target_id=str(auth.user.id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={},
            ),
        )
        await auth_repo.commit()


def get_mfa_repository(session: AsyncSession = Depends(get_db_session)) -> MfaRepository:
    """Provide SQL-backed MfaRepository scoped to the active DB session."""
    return SqlMfaRepository(session)


def get_mfa_service(settings: Settings = Depends(get_app_settings)) -> MfaService:
    """Build MfaService configured with runtime settings."""
    return MfaService(settings=settings)


mfa_auth_router = APIRouter(prefix="/auth/mfa", tags=["auth", "mfa"])
me_mfa_router = APIRouter(prefix="/me/mfa", tags=["auth", "mfa"])


@mfa_auth_router.get("/session", response_model=SessionOut)
async def read_mfa_pending_session(
    request: Request,
    response: Response,
    auth: AuthenticatedSession = Depends(get_mfa_pending_or_active_session),
    settings: Settings = Depends(get_app_settings),
) -> SessionOut:
    """Return session metadata and derived CSRF token for an MFA-pending session cookie."""
    raw_sid = (request.cookies.get(settings.session_cookie_name) or "").strip()
    csrf_tok = derive_session_csrf_token(raw_sid, settings.validated_secret_key)
    response.headers["Cache-Control"] = "no-store"
    return SessionOut(
        user_id=auth.user.id,
        email=auth.user.email,
        active_org_id=auth.active_org_id,
        role=auth.role,
        csrf_token=csrf_tok,
        expires_at=auth.session.expires_at,
        mfa_required=auth.session.mfa_pending,
        mfa_verified=auth.session.mfa_verified_at is not None,
    )


@mfa_auth_router.post("/verify", response_model=SessionOut)
async def verify_mfa_challenge(
    payload: MfaCodeIn,
    request: Request,
    response: Response,
    auth: AuthenticatedSession = Depends(get_mfa_pending_or_active_session),
    mfa_repo: MfaRepository = Depends(get_mfa_repository),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    mfa_service: MfaService = Depends(get_mfa_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> SessionOut:
    """Verify TOTP or single-use recovery code for an MFA-pending session."""
    verify_csrf_and_origin(
        request, expected_csrf_hash=auth.session.csrf_token_hash, settings=settings
    )
    client_ip = _resolved_ip(request, settings)
    decision = await _enforce_or_audit(
        checks=[
            ("auth_mfa_verify", "ip", client_ip),
            ("auth_mfa_verify", "user", str(auth.user.id)),
        ],
        policy_group="auth_mfa_verify",
        request=request,
        settings=settings,
        limiter=limiter,
        repo=auth_repo,
        client_ip=client_ip,
    )
    raw_sid, csrf_tok = await mfa_service.verify_login_challenge(
        mfa_repo=mfa_repo,
        auth_repo=auth_repo,
        auth=auth,
        code=payload.code,
        request_id=get_request_id(request),
        client_ip=client_ip,
    )
    _set_session_cookie(response, raw_session_id=raw_sid, settings=settings)
    apply_rate_limit_headers(response, decision)
    return SessionOut(
        user_id=auth.user.id,
        email=auth.user.email,
        active_org_id=auth.active_org_id,
        role=auth.role,
        csrf_token=csrf_tok,
        expires_at=auth.session.expires_at,
        mfa_required=False,
        mfa_verified=True,
    )


@me_mfa_router.get("", response_model=MfaStatusOut)
async def get_my_mfa_status(
    auth: AuthenticatedSession = Depends(get_current_session),
    mfa_repo: MfaRepository = Depends(get_mfa_repository),
    mfa_service: MfaService = Depends(get_mfa_service),
) -> MfaStatusOut:
    """Inspect MFA enrollment and recovery code count for current user."""
    return await mfa_service.get_status(mfa_repo=mfa_repo, auth=auth)


@me_mfa_router.post("/enroll", response_model=MfaEnrollOut)
async def enroll_my_mfa(
    request: Request,
    auth: AuthenticatedSession = Depends(get_current_session),
    mfa_repo: MfaRepository = Depends(get_mfa_repository),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    mfa_service: MfaService = Depends(get_mfa_service),
    settings: Settings = Depends(get_app_settings),
) -> MfaEnrollOut:
    """Begin TOTP enrollment and return Base32 setup secret + otpauth URI."""
    verify_csrf_and_origin(
        request, expected_csrf_hash=auth.session.csrf_token_hash, settings=settings
    )
    secret, uri, key_id = await mfa_service.start_enrollment(
        mfa_repo=mfa_repo,
        auth_repo=auth_repo,
        auth=auth,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return MfaEnrollOut(secret=secret, otpauth_uri=uri, key_id=key_id)


@me_mfa_router.post("/confirm", response_model=MfaRecoveryCodesOut)
async def confirm_my_mfa(
    payload: MfaCodeIn,
    request: Request,
    response: Response,
    auth: AuthenticatedSession = Depends(get_current_session),
    mfa_repo: MfaRepository = Depends(get_mfa_repository),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    mfa_service: MfaService = Depends(get_mfa_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> MfaRecoveryCodesOut:
    """Verify initial TOTP code, activate MFA, and issue 10 single-use recovery codes."""
    verify_csrf_and_origin(
        request, expected_csrf_hash=auth.session.csrf_token_hash, settings=settings
    )
    client_ip = _resolved_ip(request, settings)
    decision = await _enforce_or_audit(
        checks=[
            ("auth_mfa_verify", "ip", client_ip),
            ("auth_mfa_verify", "user", str(auth.user.id)),
        ],
        policy_group="auth_mfa_verify",
        request=request,
        settings=settings,
        limiter=limiter,
        repo=auth_repo,
        client_ip=client_ip,
    )
    codes = await mfa_service.confirm_enrollment(
        mfa_repo=mfa_repo,
        auth_repo=auth_repo,
        auth=auth,
        code=payload.code,
        request_id=get_request_id(request),
        client_ip=client_ip,
    )
    apply_rate_limit_headers(response, decision)
    return MfaRecoveryCodesOut(recovery_codes=codes)


@me_mfa_router.post("/step-up", response_model=MessageOut)
async def step_up_my_mfa(
    payload: MfaCodeIn,
    request: Request,
    response: Response,
    auth: AuthenticatedSession = Depends(get_current_session),
    mfa_repo: MfaRepository = Depends(get_mfa_repository),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    mfa_service: MfaService = Depends(get_mfa_service),
    limiter: RateLimitService = Depends(get_rate_limit_service),
    settings: Settings = Depends(get_app_settings),
) -> MessageOut:
    """Verify fresh TOTP or recovery code for step-up sensitive operations."""
    verify_csrf_and_origin(
        request, expected_csrf_hash=auth.session.csrf_token_hash, settings=settings
    )
    client_ip = _resolved_ip(request, settings)
    decision = await _enforce_or_audit(
        checks=[
            ("auth_mfa_verify", "ip", client_ip),
            ("auth_mfa_verify", "user", str(auth.user.id)),
        ],
        policy_group="auth_mfa_verify",
        request=request,
        settings=settings,
        limiter=limiter,
        repo=auth_repo,
        client_ip=client_ip,
    )
    await mfa_service.step_up(
        mfa_repo=mfa_repo,
        auth_repo=auth_repo,
        auth=auth,
        code=payload.code,
        request_id=get_request_id(request),
        client_ip=client_ip,
    )
    apply_rate_limit_headers(response, decision)
    return MessageOut(message="Step-up verification succeeded.")


@me_mfa_router.post("/recovery-codes/regenerate", response_model=MfaRecoveryCodesOut)
async def regenerate_my_recovery_codes(
    request: Request,
    auth: AuthenticatedSession = Depends(get_current_session),
    mfa_repo: MfaRepository = Depends(get_mfa_repository),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    mfa_service: MfaService = Depends(get_mfa_service),
    settings: Settings = Depends(get_app_settings),
) -> MfaRecoveryCodesOut:
    """Regenerate 10 single-use recovery codes (requires fresh MFA step-up)."""
    verify_csrf_and_origin(
        request, expected_csrf_hash=auth.session.csrf_token_hash, settings=settings
    )
    codes = await mfa_service.regenerate_recovery_codes(
        mfa_repo=mfa_repo,
        auth_repo=auth_repo,
        auth=auth,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return MfaRecoveryCodesOut(recovery_codes=codes)


@me_mfa_router.post("/disable", response_model=MessageOut)
async def disable_my_mfa(
    request: Request,
    auth: AuthenticatedSession = Depends(get_current_session),
    mfa_repo: MfaRepository = Depends(get_mfa_repository),
    auth_repo: AuthRepository = Depends(get_auth_repository),
    mfa_service: MfaService = Depends(get_mfa_service),
    settings: Settings = Depends(get_app_settings),
) -> MessageOut:
    """Disable TOTP MFA for current account (requires fresh MFA step-up)."""
    verify_csrf_and_origin(
        request, expected_csrf_hash=auth.session.csrf_token_hash, settings=settings
    )
    await mfa_service.disable_mfa(
        mfa_repo=mfa_repo,
        auth_repo=auth_repo,
        auth=auth,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return MessageOut(message="Multi-factor authentication disabled.")
