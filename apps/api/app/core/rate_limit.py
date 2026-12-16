"""PostgreSQL-backed atomic rate limiter and login back-off service (CNV-010)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import math
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from fastapi import Depends, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import extract_client_ip
from app.config import Settings
from app.core.db import session_scope
from app.deps import get_app_settings, get_db_session
from app.errors import ProblemError

logger = logging.getLogger("convora.rate_limit")


class RateLimitUnavailableError(ProblemError):
    """Raised when the shared rate-limit store fails (fail-closed on sensitive endpoints)."""

    def __init__(self) -> None:
        super().__init__(
            status=503,
            title="Rate-limit service unavailable",
            detail="Rate-limiting checks are temporarily unavailable; please retry shortly.",
            problem_type="rate-limit-unavailable",
        )


@dataclass(frozen=True, slots=True)
class RateLimitPolicy:
    """Configurable rate-limit and progressive login-backoff policy."""

    name: str
    limit: int
    window_seconds: int
    max_failures: int = 0
    lockout_seconds: int = 0
    delay_base_seconds: float = 0.0
    delay_max_seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Computed rate-limit or lockout result used for HTTP enforcement and headers."""

    allowed: bool
    limit: int
    remaining: int
    reset_at: datetime
    retry_after: int
    failure_count: int = 0
    delay_seconds: float = 0.0
    reason: str = "ok"


class RateLimitBackend(Protocol):
    """Shared atomic persistence backend for rate-limit and backoff buckets."""

    async def consume_quota(
        self,
        *,
        bucket_key: str,
        policy: RateLimitPolicy,
        now: datetime,
    ) -> RateLimitDecision:
        """Atomically increment fixed-window request quota or report active lockout/limit."""

    async def inspect_lockout(
        self,
        *,
        bucket_key: str,
        policy: RateLimitPolicy,
        now: datetime,
    ) -> RateLimitDecision | None:
        """Check whether an identifier is currently locked out without incrementing counts."""

    async def record_failure(
        self,
        *,
        bucket_key: str,
        policy: RateLimitPolicy,
        now: datetime,
    ) -> RateLimitDecision:
        """Atomically increment failure counter and apply progressive backoff / lockout."""

    async def reset_bucket(self, *, bucket_key: str) -> None:
        """Clear failure count and lockout after successful authentication."""

    async def purge_expired(self, *, now: datetime, batch_limit: int = 500) -> int:
        """Delete bounded batch of expired buckets to keep storage bounded."""


def build_rate_limit_key(
    *,
    policy_name: str,
    dimension: str,
    identifier: str,
    secret_key: str,
) -> str:
    """Compute keyed HMAC-SHA256 bucket key so raw emails/IPs/tokens never hit PostgreSQL."""
    message = f"{policy_name}:{dimension}:{identifier}".encode()
    return hmac.new(secret_key.encode(), message, hashlib.sha256).hexdigest()


def rate_limit_headers(
    decision: RateLimitDecision,
    *,
    include_retry_after: bool = False,
) -> dict[str, str]:
    """Build standard rate-limit headers matching computed quota/lockout state."""
    headers: dict[str, str] = {
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": str(max(0, decision.remaining)),
        "X-RateLimit-Reset": str(int(decision.reset_at.timestamp())),
    }
    if include_retry_after:
        headers["Retry-After"] = str(max(1, decision.retry_after))
    return headers


def apply_rate_limit_headers(response: Response, decision: RateLimitDecision) -> None:
    """Attach X-RateLimit-* headers to an allowed FastAPI Response."""
    headers = rate_limit_headers(decision, include_retry_after=False)
    for header_name, header_value in headers.items():
        response.headers[header_name] = header_value


def _seconds_until(target: datetime, now: datetime) -> int:
    delta = (target - now).total_seconds()
    return max(1, math.ceil(delta)) if delta > 0 else 1


def _compute_progressive_delay(failure_count: int, policy: RateLimitPolicy) -> float:
    if failure_count < 2 or policy.delay_base_seconds <= 0:
        return 0.0
    exponent = failure_count - 2
    delay = policy.delay_base_seconds * (2**exponent)
    if policy.delay_max_seconds > 0:
        return float(min(delay, policy.delay_max_seconds))
    return float(delay)


_CONSUME_QUOTA_SQL = text(
    """
    INSERT INTO rate_limit_buckets (
        bucket_key,
        policy_name,
        request_count,
        window_expires_at,
        failure_count,
        locked_until,
        updated_at
    )
    VALUES (
        :bucket_key,
        :policy_name,
        1,
        CAST(:next_window_expires_at AS timestamptz),
        0,
        CAST(NULL AS timestamptz),
        CAST(:now AS timestamptz)
    )
    ON CONFLICT (bucket_key) DO UPDATE SET
        policy_name = EXCLUDED.policy_name,
        request_count = CASE
            WHEN rate_limit_buckets.locked_until IS NOT NULL
                 AND rate_limit_buckets.locked_until > CAST(:now AS timestamptz)
                THEN rate_limit_buckets.request_count
            WHEN rate_limit_buckets.locked_until IS NOT NULL
                 AND rate_limit_buckets.locked_until <= CAST(:now AS timestamptz)
                THEN 1
            WHEN rate_limit_buckets.window_expires_at <= CAST(:now AS timestamptz)
                THEN 1
            ELSE LEAST(rate_limit_buckets.request_count + 1, CAST(:cap AS integer))
        END,
        window_expires_at = CASE
            WHEN rate_limit_buckets.locked_until IS NOT NULL
                 AND rate_limit_buckets.locked_until > CAST(:now AS timestamptz)
                THEN rate_limit_buckets.window_expires_at
            WHEN rate_limit_buckets.locked_until IS NOT NULL
                 AND rate_limit_buckets.locked_until <= CAST(:now AS timestamptz)
                THEN CAST(:next_window_expires_at AS timestamptz)
            WHEN rate_limit_buckets.window_expires_at <= CAST(:now AS timestamptz)
                THEN CAST(:next_window_expires_at AS timestamptz)
            ELSE rate_limit_buckets.window_expires_at
        END,
        failure_count = CASE
            WHEN rate_limit_buckets.locked_until IS NOT NULL
                 AND rate_limit_buckets.locked_until <= CAST(:now AS timestamptz)
                THEN 0
            WHEN rate_limit_buckets.window_expires_at <= CAST(:now AS timestamptz)
                 AND rate_limit_buckets.locked_until IS NULL
                THEN 0
            ELSE rate_limit_buckets.failure_count
        END,
        locked_until = CASE
            WHEN rate_limit_buckets.locked_until IS NOT NULL
                 AND rate_limit_buckets.locked_until <= CAST(:now AS timestamptz)
                THEN CAST(NULL AS timestamptz)
            ELSE rate_limit_buckets.locked_until
        END,
        updated_at = CAST(:now AS timestamptz)
    RETURNING request_count, window_expires_at, failure_count, locked_until
    """
)

_RECORD_FAILURE_SQL = text(
    """
    INSERT INTO rate_limit_buckets (
        bucket_key,
        policy_name,
        request_count,
        window_expires_at,
        failure_count,
        locked_until,
        updated_at
    )
    VALUES (
        :bucket_key,
        :policy_name,
        0,
        CAST(:next_window_expires_at AS timestamptz),
        1,
        CASE
            WHEN CAST(:max_failures AS integer) <= 1
                THEN CAST(:next_locked_until AS timestamptz)
            ELSE CAST(NULL AS timestamptz)
        END,
        CAST(:now AS timestamptz)
    )
    ON CONFLICT (bucket_key) DO UPDATE SET
        policy_name = EXCLUDED.policy_name,
        window_expires_at = CASE
            WHEN rate_limit_buckets.window_expires_at <= CAST(:now AS timestamptz)
                 AND (rate_limit_buckets.locked_until IS NULL
                      OR rate_limit_buckets.locked_until <= CAST(:now AS timestamptz))
                THEN CAST(:next_window_expires_at AS timestamptz)
            WHEN rate_limit_buckets.locked_until IS NOT NULL
                 AND rate_limit_buckets.locked_until <= CAST(:now AS timestamptz)
                THEN CAST(:next_window_expires_at AS timestamptz)
            ELSE rate_limit_buckets.window_expires_at
        END,
        failure_count = CASE
            WHEN (rate_limit_buckets.locked_until IS NOT NULL
                  AND rate_limit_buckets.locked_until <= CAST(:now AS timestamptz))
                 OR rate_limit_buckets.window_expires_at <= CAST(:now AS timestamptz)
                THEN 1
            ELSE rate_limit_buckets.failure_count + 1
        END,
        locked_until = CASE
            WHEN (
                CASE
                    WHEN (rate_limit_buckets.locked_until IS NOT NULL
                          AND rate_limit_buckets.locked_until <= CAST(:now AS timestamptz))
                         OR rate_limit_buckets.window_expires_at <= CAST(:now AS timestamptz)
                        THEN 1
                    ELSE rate_limit_buckets.failure_count + 1
                END
            ) >= CAST(:max_failures AS integer)
                THEN CAST(:next_locked_until AS timestamptz)
            WHEN rate_limit_buckets.locked_until IS NOT NULL
                 AND rate_limit_buckets.locked_until <= CAST(:now AS timestamptz)
                THEN CAST(NULL AS timestamptz)
            ELSE rate_limit_buckets.locked_until
        END,
        updated_at = CAST(:now AS timestamptz)
    RETURNING request_count, window_expires_at, failure_count, locked_until
    """
)


class PostgresRateLimitBackend:
    """PostgreSQL UPSERT-based atomic rate limiter and lockout backend."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def consume_quota(
        self,
        *,
        bucket_key: str,
        policy: RateLimitPolicy,
        now: datetime,
    ) -> RateLimitDecision:
        """Atomically consume one slot in PostgreSQL and commit immediately."""
        next_expires = now + timedelta(seconds=policy.window_seconds)
        cap = policy.limit + 1
        try:
            row = (
                await self._session.execute(
                    _CONSUME_QUOTA_SQL,
                    {
                        "bucket_key": bucket_key,
                        "policy_name": policy.name,
                        "next_window_expires_at": next_expires,
                        "now": now,
                        "cap": cap,
                    },
                )
            ).one()
            await self._session.commit()
        except SQLAlchemyError as exc:
            await self._session.rollback()
            raise RateLimitUnavailableError() from exc

        req_count = int(row[0])
        window_expires_at: datetime = row[1]
        failure_count = int(row[2])
        locked_until: datetime | None = row[3]

        if locked_until is not None and locked_until > now:
            return RateLimitDecision(
                allowed=False,
                limit=policy.max_failures or policy.limit,
                remaining=0,
                reset_at=locked_until,
                retry_after=_seconds_until(locked_until, now),
                failure_count=failure_count,
                reason="locked_out",
            )

        allowed = req_count <= policy.limit
        remaining = max(0, policy.limit - req_count)
        return RateLimitDecision(
            allowed=allowed,
            limit=policy.limit,
            remaining=remaining,
            reset_at=window_expires_at,
            retry_after=0 if allowed else _seconds_until(window_expires_at, now),
            failure_count=failure_count,
            reason="ok" if allowed else "quota_exceeded",
        )

    async def inspect_lockout(
        self,
        *,
        bucket_key: str,
        policy: RateLimitPolicy,
        now: datetime,
    ) -> RateLimitDecision | None:
        """Inspect whether an account lockout is active without incrementing counts."""
        try:
            row = (
                await self._session.execute(
                    text(
                        "SELECT window_expires_at, failure_count, locked_until "
                        "FROM rate_limit_buckets WHERE bucket_key = :bucket_key"
                    ),
                    {"bucket_key": bucket_key},
                )
            ).one_or_none()
        except SQLAlchemyError as exc:
            await self._session.rollback()
            raise RateLimitUnavailableError() from exc

        if row is None:
            return None
        window_expires_at: datetime = row[0]
        failure_count = int(row[1])
        locked_until: datetime | None = row[2]
        if locked_until is not None and locked_until > now:
            return RateLimitDecision(
                allowed=False,
                limit=policy.max_failures or policy.limit,
                remaining=0,
                reset_at=locked_until,
                retry_after=_seconds_until(locked_until, now),
                failure_count=failure_count,
                reason="locked_out",
            )
        if window_expires_at <= now or (locked_until is not None and locked_until <= now):
            return None
        remaining_failures = max(0, policy.max_failures - failure_count)
        return RateLimitDecision(
            allowed=True,
            limit=policy.max_failures,
            remaining=remaining_failures,
            reset_at=window_expires_at,
            retry_after=0,
            failure_count=failure_count,
        )

    async def record_failure(
        self,
        *,
        bucket_key: str,
        policy: RateLimitPolicy,
        now: datetime,
    ) -> RateLimitDecision:
        """Atomically record a failed authentication attempt and compute progressive delay."""
        next_expires = now + timedelta(seconds=policy.window_seconds)
        next_locked = now + timedelta(seconds=policy.lockout_seconds)
        try:
            row = (
                await self._session.execute(
                    _RECORD_FAILURE_SQL,
                    {
                        "bucket_key": bucket_key,
                        "policy_name": policy.name,
                        "next_window_expires_at": next_expires,
                        "next_locked_until": next_locked,
                        "max_failures": max(1, policy.max_failures),
                        "now": now,
                    },
                )
            ).one()
            await self._session.commit()
        except SQLAlchemyError as exc:
            await self._session.rollback()
            raise RateLimitUnavailableError() from exc

        window_expires_at: datetime = row[1]
        failure_count = int(row[2])
        locked_until: datetime | None = row[3]

        delay = _compute_progressive_delay(failure_count, policy)
        if locked_until is not None and locked_until > now:
            return RateLimitDecision(
                allowed=False,
                limit=policy.max_failures,
                remaining=0,
                reset_at=locked_until,
                retry_after=_seconds_until(locked_until, now),
                failure_count=failure_count,
                delay_seconds=delay,
                reason="locked_out",
            )

        remaining = max(0, policy.max_failures - failure_count)
        return RateLimitDecision(
            allowed=True,
            limit=policy.max_failures,
            remaining=remaining,
            reset_at=window_expires_at,
            retry_after=0,
            failure_count=failure_count,
            delay_seconds=delay,
            reason="failure_recorded",
        )

    async def reset_bucket(self, *, bucket_key: str) -> None:
        """Clear a failure/lockout bucket after valid credential verification."""
        try:
            await self._session.execute(
                text(
                    "UPDATE rate_limit_buckets "
                    "SET failure_count = 0, locked_until = NULL "
                    "WHERE bucket_key = :bucket_key"
                ),
                {"bucket_key": bucket_key},
            )
            await self._session.commit()
        except SQLAlchemyError as exc:
            await self._session.rollback()
            raise RateLimitUnavailableError() from exc

    async def purge_expired(self, *, now: datetime, batch_limit: int = 500) -> int:
        """Remove a bounded batch of expired buckets so PostgreSQL storage stays bounded."""
        try:
            result = await self._session.execute(
                text(
                    "DELETE FROM rate_limit_buckets "
                    "WHERE bucket_key IN ("
                    "    SELECT bucket_key FROM rate_limit_buckets "
                    "    WHERE window_expires_at < CAST(:now AS timestamptz) "
                    "      AND (locked_until IS NULL OR locked_until < CAST(:now AS timestamptz)) "
                    "    ORDER BY window_expires_at ASC "
                    "    LIMIT CAST(:batch_limit AS integer)"
                    ")"
                ),
                {"now": now, "batch_limit": batch_limit},
            )
            await self._session.commit()
            return int(getattr(result, "rowcount", 0) or 0)
        except SQLAlchemyError as exc:
            await self._session.rollback()
            raise RateLimitUnavailableError() from exc


def policy_for(name: str, settings: Settings) -> RateLimitPolicy:
    """Resolve a named rate-limit policy from typed application Settings."""
    policies: dict[str, RateLimitPolicy] = {
        "auth_register": RateLimitPolicy(
            name="auth_register",
            limit=settings.rate_limit_register_limit,
            window_seconds=settings.rate_limit_register_window_seconds,
        ),
        "auth_login_ip": RateLimitPolicy(
            name="auth_login_ip",
            limit=settings.rate_limit_login_ip_limit,
            window_seconds=settings.rate_limit_login_ip_window_seconds,
        ),
        "auth_login_account": RateLimitPolicy(
            name="auth_login_account",
            limit=settings.rate_limit_login_failure_threshold,
            window_seconds=settings.rate_limit_login_failure_window_seconds,
            max_failures=settings.rate_limit_login_failure_threshold,
            lockout_seconds=settings.rate_limit_login_lockout_seconds,
            delay_base_seconds=settings.rate_limit_login_delay_base_seconds,
            delay_max_seconds=settings.rate_limit_login_delay_max_seconds,
        ),
        "auth_reset_request_ip": RateLimitPolicy(
            name="auth_reset_request_ip",
            limit=settings.rate_limit_reset_request_limit,
            window_seconds=settings.rate_limit_reset_request_window_seconds,
        ),
        "auth_reset_request_account": RateLimitPolicy(
            name="auth_reset_request_account",
            limit=settings.rate_limit_reset_request_limit,
            window_seconds=settings.rate_limit_reset_request_window_seconds,
        ),
        "auth_reset_confirm_ip": RateLimitPolicy(
            name="auth_reset_confirm_ip",
            limit=settings.rate_limit_reset_confirm_limit,
            window_seconds=settings.rate_limit_reset_confirm_window_seconds,
        ),
        "auth_reset_confirm_token": RateLimitPolicy(
            name="auth_reset_confirm_token",
            limit=settings.rate_limit_reset_confirm_limit,
            window_seconds=settings.rate_limit_reset_confirm_window_seconds,
        ),
        "org_invite_accept": RateLimitPolicy(
            name="org_invite_accept",
            limit=settings.rate_limit_login_ip_limit,
            window_seconds=settings.rate_limit_login_ip_window_seconds,
        ),
        "org_invite_accept_token": RateLimitPolicy(
            name="org_invite_accept_token",
            limit=settings.rate_limit_reset_confirm_limit,
            window_seconds=settings.rate_limit_reset_confirm_window_seconds,
        ),
        "auth_mfa_verify": RateLimitPolicy(
            name="auth_mfa_verify",
            limit=settings.rate_limit_mfa_limit,
            window_seconds=settings.rate_limit_mfa_window_seconds,
        ),
        "upload": RateLimitPolicy(
            name="upload",
            limit=settings.rate_limit_upload_limit,
            window_seconds=settings.rate_limit_upload_window_seconds,
        ),
        "export": RateLimitPolicy(
            name="export",
            limit=settings.rate_limit_upload_limit,
            window_seconds=settings.rate_limit_upload_window_seconds,
        ),
        "auth_verify": RateLimitPolicy(
            name="auth_verify",
            limit=30,
            window_seconds=60,
        ),
        "auth_verify_resend_ip": RateLimitPolicy(
            name="auth_verify_resend_ip",
            limit=settings.rate_limit_verify_resend_limit,
            window_seconds=settings.rate_limit_verify_resend_window_seconds,
        ),
        "auth_verify_resend_account": RateLimitPolicy(
            name="auth_verify_resend_account",
            limit=settings.rate_limit_verify_resend_limit,
            window_seconds=settings.rate_limit_verify_resend_window_seconds,
        ),
        "ai": RateLimitPolicy(
            name="ai",
            limit=settings.rate_limit_ai_limit,
            window_seconds=settings.rate_limit_ai_window_seconds,
        ),
        "auth_oauth_start": RateLimitPolicy(
            name="auth_oauth_start",
            limit=settings.rate_limit_oauth_limit,
            window_seconds=settings.rate_limit_oauth_window_seconds,
        ),
        "auth_oauth_callback": RateLimitPolicy(
            name="auth_oauth_callback",
            limit=settings.rate_limit_oauth_limit,
            window_seconds=settings.rate_limit_oauth_window_seconds,
        ),
        "org_create": RateLimitPolicy(
            name="org_create",
            limit=settings.rate_limit_org_create_limit,
            window_seconds=settings.rate_limit_org_create_window_seconds,
        ),
    }
    if name not in policies:
        raise ValueError(f"Unknown rate-limit policy '{name}'.")
    return policies[name]


def _default_utc_now() -> datetime:
    return datetime.now(UTC)


async def _default_delay(seconds: float) -> None:
    if seconds > 0:
        await asyncio.sleep(seconds)


class RateLimitService:
    """High-level rate-limit enforcement, login backoff, and header coordination."""

    def __init__(
        self,
        *,
        settings: Settings,
        backend: RateLimitBackend,
        clock: Callable[[], datetime] | None = None,
        delay_fn: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self._settings = settings
        self._backend = backend
        self._clock = clock or _default_utc_now
        self._delay_fn = delay_fn or _default_delay

    def now(self) -> datetime:
        """Return current UTC timestamp from injectable clock."""
        return self._clock()

    def bucket_key(self, *, policy_name: str, dimension: str, identifier: str) -> str:
        """Build HMAC-protected bucket identifier using validated secret key."""
        return build_rate_limit_key(
            policy_name=policy_name,
            dimension=dimension,
            identifier=identifier,
            secret_key=self._settings.validated_secret_key,
        )

    async def enforce(
        self,
        checks: list[tuple[str, str, str]],
    ) -> RateLimitDecision:
        """Check one or more `(policy_name, dimension, identifier)` quotas atomically."""
        now = self.now()
        decisions: list[RateLimitDecision] = []
        for policy_name, dimension, identifier in checks:
            policy = policy_for(policy_name, self._settings)
            key = self.bucket_key(
                policy_name=policy_name,
                dimension=dimension,
                identifier=identifier,
            )
            decision = await self._backend.consume_quota(bucket_key=key, policy=policy, now=now)
            if not decision.allowed:
                logger.warning(
                    "rate_limit.exceeded policy=%s dimension=%s retry_after=%s",
                    policy_name,
                    dimension,
                    decision.retry_after,
                )
                raise ProblemError(
                    status=429,
                    title="Too many requests",
                    detail="Rate limit exceeded. Please retry later.",
                    problem_type="rate-limited",
                    headers=rate_limit_headers(decision, include_retry_after=True),
                )
            decisions.append(decision)
        return min(decisions, key=lambda item: item.remaining)

    async def check_login_preconditions(
        self,
        *,
        client_ip: str,
        normalized_email: str,
    ) -> RateLimitDecision:
        """Enforce IP login quota and inspect account lockout before running Argon2id."""
        now = self.now()
        acct_policy = policy_for("auth_login_account", self._settings)
        acct_key = self.bucket_key(
            policy_name=acct_policy.name,
            dimension="account",
            identifier=normalized_email,
        )
        lockout = await self._backend.inspect_lockout(
            bucket_key=acct_key,
            policy=acct_policy,
            now=now,
        )
        if lockout is not None and not lockout.allowed:
            logger.warning(
                "rate_limit.exceeded policy=%s dimension=account retry_after=%s",
                acct_policy.name,
                lockout.retry_after,
            )
            raise ProblemError(
                status=429,
                title="Too many requests",
                detail="Too many authentication attempts. Please retry later.",
                problem_type="rate-limited",
                headers=rate_limit_headers(lockout, include_retry_after=True),
            )

        ip_decision = await self.enforce([("auth_login_ip", "ip", client_ip)])
        if lockout is not None and lockout.remaining < ip_decision.remaining:
            return lockout
        return ip_decision

    async def record_login_failure(self, *, normalized_email: str) -> RateLimitDecision:
        """Record failed login attempt, apply deterministic backoff delay, and lock on threshold."""
        now = self.now()
        acct_policy = policy_for("auth_login_account", self._settings)
        acct_key = self.bucket_key(
            policy_name=acct_policy.name,
            dimension="account",
            identifier=normalized_email,
        )
        decision = await self._backend.record_failure(
            bucket_key=acct_key,
            policy=acct_policy,
            now=now,
        )
        await self._delay_fn(decision.delay_seconds)
        return decision

    async def clear_login_failures(self, *, normalized_email: str) -> None:
        """Reset failure tracking on successful verified login."""
        acct_key = self.bucket_key(
            policy_name="auth_login_account",
            dimension="account",
            identifier=normalized_email,
        )
        await self._backend.reset_bucket(bucket_key=acct_key)


async def get_rate_limit_backend(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> AsyncIterator[RateLimitBackend]:
    """Provide PostgreSQL-backed atomic rate-limit storage on an isolated DB session."""
    factory = getattr(request.app.state, "db_session_factory", None)
    if factory is not None:
        async with session_scope(factory) as iso_session:
            yield PostgresRateLimitBackend(iso_session)
        return
    yield PostgresRateLimitBackend(session)


def get_rate_limit_service(
    request: Request,
    settings: Settings = Depends(get_app_settings),
    backend: RateLimitBackend = Depends(get_rate_limit_backend),
) -> RateLimitService:
    """Build RateLimitService respecting optional test clock/delay hooks on app.state."""
    clock = getattr(request.app.state, "rate_limit_clock", None)
    delay_fn = getattr(request.app.state, "rate_limit_delay_fn", None)
    return RateLimitService(
        settings=settings,
        backend=backend,
        clock=clock,
        delay_fn=delay_fn,
    )


def rate_limit_dependency(
    policy_name: str,
    *,
    scope: Literal["ip", "org_or_ip"] = "ip",
) -> Callable[..., Awaitable[RateLimitDecision]]:
    """Reusable FastAPI dependency applying named PostgreSQL rate limits (upload, AI, etc.)."""

    async def _enforce_limit(
        request: Request,
        response: Response,
        settings: Settings = Depends(get_app_settings),
        limiter: RateLimitService = Depends(get_rate_limit_service),
    ) -> RateLimitDecision:
        client_ip = extract_client_ip(request, settings.trusted_proxy_networks) or "unknown"
        checks: list[tuple[str, str, str]] = [(policy_name, "ip", client_ip)]
        if scope == "org_or_ip":
            org_id = getattr(request.state, "active_org_id", None)
            if org_id is not None:
                checks.append((policy_name, "org", str(org_id)))
        decision = await limiter.enforce(checks)
        apply_rate_limit_headers(response, decision)
        return decision

    return _enforce_limit
