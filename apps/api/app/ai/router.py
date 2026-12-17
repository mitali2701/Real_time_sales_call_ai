"""Resilient AI Model Router: primary/secondary routing, circuit breaker, org queues & quotas."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal, Protocol

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.adapters.base import (
    LLMAdapter,
    LLMAdapterError,
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMGenerateRequest,
    LLMGenerateResult,
    LLMInvalidRequestError,
    LLMQuotaExhaustedError,
    LLMStructuredOutputError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.ai.adapters.repository import (
    ModelConfigRecord,
    ModelConfigRepository,
    StaticModelConfigRepository,
    normalize_llm_provider,
    resolve_effective_task_model_config,
    resolve_ollama_fallback_model,
)
from app.config import Settings
from app.core.db import session_scope, set_tenant_context
from app.core.models import AiQuota, AiUsageLog
from app.core.tenancy import TenantScopedRepository
from app.errors import ProblemError

logger = logging.getLogger(__name__)

RouteTier = Literal["primary", "secondary", "fallback", "escalation"]
RouteStatus = Literal["succeeded", "fallback", "escalated", "quota_denied", "failed"]


class QuotaExceededError(ProblemError):
    """Raised before model invocation when an organization exhausts its daily AI quota (A-12)."""

    def __init__(self, detail: str = "Daily AI usage quota reached for organization.") -> None:
        super().__init__(
            status=429,
            title="AI quota exceeded",
            detail=detail,
            problem_type="ai/quota-exceeded",
        )


class AIProviderUnavailableError(ProblemError):
    """Raised when every configured real AI provider fails or is unreachable."""

    def __init__(
        self,
        detail: str = (
            "All configured AI providers are temporarily unavailable. No fabricated AI response "
            "was generated. Please try again later or explore the read-only Demo."
        ),
    ) -> None:
        super().__init__(
            status=503,
            title="AI service unavailable",
            detail=detail,
            problem_type="ai/provider-unavailable",
        )


@dataclass(frozen=True, slots=True)
class ProviderChainStep:
    """Single ordered real LLM provider attempt in ModelRouter."""

    tier: Literal["primary", "secondary"]
    adapter: LLMAdapter
    model_name: str
    digest: str = ""


@dataclass(frozen=True, slots=True)
class AiUsageLogRecord:
    """Metadata-only AI usage log entry (strictly no prompts, transcripts, or PII)."""

    id: uuid.UUID
    org_id: uuid.UUID
    actor_user_id: uuid.UUID | None
    task_type: str
    model_name: str
    model_digest: str
    tier: RouteTier
    status: RouteStatus
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    request_id: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class AiQuotaRecord:
    """Organization daily request/token quota snapshot."""

    org_id: uuid.UUID
    daily_request_limit: int
    daily_token_limit: int
    requests_used_today: int
    tokens_used_today: int
    usage_date: date


@dataclass(frozen=True, slots=True)
class RoutedAiResult:
    """Structured outcome from an actual LLMAdapter invocation."""

    tier: RouteTier
    status: RouteStatus
    model_name: str
    model_digest: str
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int
    text: str
    payload: dict[str, Any] | list[Any] | None
    provider: str = ""
    escalated: bool = False
    escalation_reason: str = ""


class AiUsageRepository(Protocol):
    """Tenant-scoped persistence for daily quotas and metadata-only AI usage logs."""

    async def check_and_reserve_quota(
        self,
        *,
        org_id: uuid.UUID,
        default_request_limit: int,
        default_token_limit: int,
        now: datetime,
    ) -> tuple[bool, AiQuotaRecord]:
        """Verify daily quota before model call; atomically reset on UTC day rollover."""

    async def record_usage(
        self,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        task_type: str,
        model_name: str,
        model_digest: str,
        tier: RouteTier,
        status: RouteStatus,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
        request_id: str,
        now: datetime,
        consume_quota: bool,
    ) -> AiUsageLogRecord:
        """Persist metadata-only `ai_usage_logs` entry and increment daily token/request totals."""

    async def commit(self) -> None:
        """Commit pending quota and AI usage log writes in the active transaction."""


def _to_quota_record(row: AiQuota) -> AiQuotaRecord:
    return AiQuotaRecord(
        org_id=row.org_id,
        daily_request_limit=int(row.daily_request_limit),
        daily_token_limit=int(row.daily_token_limit),
        requests_used_today=int(row.requests_used_today),
        tokens_used_today=int(row.tokens_used_today),
        usage_date=row.usage_date,
    )


def _to_usage_record(row: AiUsageLog) -> AiUsageLogRecord:
    return AiUsageLogRecord(
        id=row.id,
        org_id=row.org_id,
        actor_user_id=row.actor_user_id,
        task_type=row.task_type,
        model_name=row.model_name,
        model_digest=row.model_digest,
        tier=row.tier,  # type: ignore[arg-type]
        status=row.status,  # type: ignore[arg-type]
        prompt_tokens=int(row.prompt_tokens),
        completion_tokens=int(row.completion_tokens),
        latency_ms=int(row.latency_ms),
        request_id=row.request_id,
        created_at=row.created_at,
    )


class SqlAiUsageRepository:
    """PostgreSQL tenant-scoped repository for `ai_quotas` and `ai_usage_logs`."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._session = session
        self._session_factory = session_factory

    async def _ensure_quota_row(
        self,
        *,
        session: AsyncSession,
        org_id: uuid.UUID,
        default_request_limit: int,
        default_token_limit: int,
        today: date,
        now: datetime,
        for_update: bool = False,
    ) -> AiQuota:
        await set_tenant_context(session, org_id)
        stmt = select(AiQuota).where(AiQuota.org_id == org_id)
        if for_update:
            stmt = stmt.with_for_update()
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            # Race-free PostgreSQL upsert so concurrent first-time org requests never hit 23505
            await session.execute(
                pg_insert(AiQuota)
                .values(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    daily_request_limit=default_request_limit,
                    daily_token_limit=default_token_limit,
                    requests_used_today=0,
                    tokens_used_today=0,
                    usage_date=today,
                    updated_at=now,
                )
                .on_conflict_do_nothing(index_elements=[AiQuota.org_id])
            )
            row = (await session.execute(stmt)).scalar_one()
        elif row.usage_date != today:
            row.usage_date = today
            row.requests_used_today = 0
            row.tokens_used_today = 0
            row.updated_at = now
            await session.flush()
        return row

    async def _check_and_reserve_in_session(
        self,
        *,
        session: AsyncSession,
        org_id: uuid.UUID,
        default_request_limit: int,
        default_token_limit: int,
        today: date,
        now: datetime,
    ) -> tuple[bool, AiQuotaRecord]:
        row = await self._ensure_quota_row(
            session=session,
            org_id=org_id,
            default_request_limit=default_request_limit,
            default_token_limit=default_token_limit,
            today=today,
            now=now,
            for_update=True,
        )
        allowed = (
            row.requests_used_today < row.daily_request_limit
            and row.tokens_used_today < row.daily_token_limit
        )
        if allowed:
            # Atomically reserve the request slot under row lock to prevent concurrent bypass
            row.requests_used_today += 1
            row.updated_at = now
            await session.flush()
        return allowed, _to_quota_record(row)

    async def check_and_reserve_quota(
        self,
        *,
        org_id: uuid.UUID,
        default_request_limit: int,
        default_token_limit: int,
        now: datetime,
    ) -> tuple[bool, AiQuotaRecord]:
        today = now.astimezone(UTC).date()
        if self._session_factory is not None:
            # Commit immediately so FOR UPDATE row lock is NOT held during slow LLM HTTP streams
            async with session_scope(self._session_factory) as iso_session:
                res = await self._check_and_reserve_in_session(
                    session=iso_session,
                    org_id=org_id,
                    default_request_limit=default_request_limit,
                    default_token_limit=default_token_limit,
                    today=today,
                    now=now,
                )
                await iso_session.commit()
                return res
        return await self._check_and_reserve_in_session(
            session=self._session,
            org_id=org_id,
            default_request_limit=default_request_limit,
            default_token_limit=default_token_limit,
            today=today,
            now=now,
        )

    async def _record_usage_in_session(
        self,
        *,
        session: AsyncSession,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        task_type: str,
        model_name: str,
        model_digest: str,
        tier: RouteTier,
        status: RouteStatus,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
        request_id: str,
        now: datetime,
        consume_quota: bool,
    ) -> AiUsageLogRecord:
        await set_tenant_context(session, org_id)
        today = now.astimezone(UTC).date()
        if consume_quota:
            quota_row = await self._ensure_quota_row(
                session=session,
                org_id=org_id,
                default_request_limit=500,
                default_token_limit=500_000,
                today=today,
                now=now,
                for_update=True,
            )
            # Request slot was already atomically reserved in check_and_reserve_quota
            quota_row.tokens_used_today += max(0, prompt_tokens) + max(0, completion_tokens)
            quota_row.updated_at = now
        elif status in {"escalated", "failed"}:
            # Release the reserved request slot if no real AI provider succeeded
            quota_row = await self._ensure_quota_row(
                session=session,
                org_id=org_id,
                default_request_limit=500,
                default_token_limit=500_000,
                today=today,
                now=now,
                for_update=True,
            )
            quota_row.requests_used_today = max(0, quota_row.requests_used_today - 1)
            quota_row.updated_at = now

        log_row = AiUsageLog(
            org_id=org_id,
            actor_user_id=actor_user_id,
            task_type=task_type[:64],
            model_name=model_name[:120],
            model_digest=model_digest[:128],
            tier=tier,
            status=status,
            prompt_tokens=max(0, prompt_tokens),
            completion_tokens=max(0, completion_tokens),
            latency_ms=max(0, latency_ms),
            request_id=request_id[:128],
            created_at=now,
        )
        scoped = TenantScopedRepository[AiUsageLog](session, org_id)
        await scoped.add_scoped(log_row)
        return _to_usage_record(log_row)

    async def record_usage(
        self,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        task_type: str,
        model_name: str,
        model_digest: str,
        tier: RouteTier,
        status: RouteStatus,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
        request_id: str,
        now: datetime,
        consume_quota: bool,
    ) -> AiUsageLogRecord:
        if self._session_factory is not None:
            # Persist usage & quota_denied telemetry durably even when caller raises 429
            async with session_scope(self._session_factory) as iso_session:
                rec = await self._record_usage_in_session(
                    session=iso_session,
                    org_id=org_id,
                    actor_user_id=actor_user_id,
                    task_type=task_type,
                    model_name=model_name,
                    model_digest=model_digest,
                    tier=tier,
                    status=status,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=latency_ms,
                    request_id=request_id,
                    now=now,
                    consume_quota=consume_quota,
                )
                await iso_session.commit()
                return rec
        return await self._record_usage_in_session(
            session=self._session,
            org_id=org_id,
            actor_user_id=actor_user_id,
            task_type=task_type,
            model_name=model_name,
            model_digest=model_digest,
            tier=tier,
            status=status,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
            request_id=request_id,
            now=now,
            consume_quota=consume_quota,
        )

    async def commit(self) -> None:
        """Commit pending quota & usage log changes."""
        await self._session.commit()


@dataclass
class InMemoryAiUsageRepository:
    """In-memory tenant-scoped usage & quota store for fast offline tests."""

    quotas: dict[uuid.UUID, AiQuotaRecord] = field(default_factory=dict)
    logs: list[AiUsageLogRecord] = field(default_factory=list)
    commits: int = 0
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    def set_quota(
        self,
        *,
        org_id: uuid.UUID,
        daily_request_limit: int,
        daily_token_limit: int,
        requests_used_today: int = 0,
        tokens_used_today: int = 0,
        usage_date: date | None = None,
    ) -> None:
        self.quotas[org_id] = AiQuotaRecord(
            org_id=org_id,
            daily_request_limit=daily_request_limit,
            daily_token_limit=daily_token_limit,
            requests_used_today=requests_used_today,
            tokens_used_today=tokens_used_today,
            usage_date=usage_date or datetime.now(UTC).date(),
        )

    async def check_and_reserve_quota(
        self,
        *,
        org_id: uuid.UUID,
        default_request_limit: int,
        default_token_limit: int,
        now: datetime,
    ) -> tuple[bool, AiQuotaRecord]:
        async with self._lock:
            today = now.astimezone(UTC).date()
            current = self.quotas.get(org_id)
            if current is None:
                current = AiQuotaRecord(
                    org_id=org_id,
                    daily_request_limit=default_request_limit,
                    daily_token_limit=default_token_limit,
                    requests_used_today=0,
                    tokens_used_today=0,
                    usage_date=today,
                )
                self.quotas[org_id] = current
            elif current.usage_date != today:
                current = AiQuotaRecord(
                    org_id=org_id,
                    daily_request_limit=current.daily_request_limit,
                    daily_token_limit=current.daily_token_limit,
                    requests_used_today=0,
                    tokens_used_today=0,
                    usage_date=today,
                )
                self.quotas[org_id] = current
            allowed = (
                current.requests_used_today < current.daily_request_limit
                and current.tokens_used_today < current.daily_token_limit
            )
            if allowed:
                current = AiQuotaRecord(
                    org_id=org_id,
                    daily_request_limit=current.daily_request_limit,
                    daily_token_limit=current.daily_token_limit,
                    requests_used_today=current.requests_used_today + 1,
                    tokens_used_today=current.tokens_used_today,
                    usage_date=today,
                )
                self.quotas[org_id] = current
            return allowed, current

    async def record_usage(
        self,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        task_type: str,
        model_name: str,
        model_digest: str,
        tier: RouteTier,
        status: RouteStatus,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
        request_id: str,
        now: datetime,
        consume_quota: bool,
    ) -> AiUsageLogRecord:
        async with self._lock:
            today = now.astimezone(UTC).date()
            cur = self.quotas.get(org_id)
            if consume_quota and cur is not None:
                self.quotas[org_id] = AiQuotaRecord(
                    org_id=org_id,
                    daily_request_limit=cur.daily_request_limit,
                    daily_token_limit=cur.daily_token_limit,
                    requests_used_today=cur.requests_used_today,
                    tokens_used_today=cur.tokens_used_today
                    + max(0, prompt_tokens)
                    + max(0, completion_tokens),
                    usage_date=today,
                )
            elif status in {"escalated", "failed"} and not consume_quota and cur is not None:
                self.quotas[org_id] = AiQuotaRecord(
                    org_id=org_id,
                    daily_request_limit=cur.daily_request_limit,
                    daily_token_limit=cur.daily_token_limit,
                    requests_used_today=max(0, cur.requests_used_today - 1),
                    tokens_used_today=cur.tokens_used_today,
                    usage_date=today,
                )
        rec = AiUsageLogRecord(
            id=uuid.uuid4(),
            org_id=org_id,
            actor_user_id=actor_user_id,
            task_type=task_type,
            model_name=model_name,
            model_digest=model_digest,
            tier=tier,
            status=status,
            prompt_tokens=max(0, prompt_tokens),
            completion_tokens=max(0, completion_tokens),
            latency_ms=max(0, latency_ms),
            request_id=request_id,
            created_at=now,
        )
        self.logs.append(rec)
        return rec

    async def commit(self) -> None:
        """Record commit call for transaction durability assertions."""
        self.commits += 1


@dataclass
class _CircuitState:
    consecutive_failures: int = 0
    open_until_monotonic: float = 0.0


class CircuitBreaker:
    """Per-model circuit breaker opening after N consecutive failures for cooldown seconds."""

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        open_seconds: int = 60,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._threshold = max(1, failure_threshold)
        self._open_seconds = max(1, open_seconds)
        self._clock = clock or time.monotonic
        self._states: dict[str, _CircuitState] = {}

    def is_open(self, key: str) -> bool:
        """Return True if circuit is currently open and cooldown has not elapsed."""
        state = self._states.get(key)
        if state is None:
            return False
        return state.open_until_monotonic > self._clock()

    def record_success(self, key: str) -> None:
        """Close circuit cleanly after a successful invocation."""
        self._states[key] = _CircuitState()

    def record_failure(self, key: str) -> bool:
        """Increment failure streak and open circuit if threshold is met. Returns True if open."""
        state = self._states.setdefault(key, _CircuitState())
        state.consecutive_failures += 1
        if state.consecutive_failures >= self._threshold:
            state.open_until_monotonic = self._clock() + float(self._open_seconds)
            return True
        return False


class PerOrgFairScheduler:
    """Enforces bounded per-model concurrency and per-organization fair semaphore limits."""

    def __init__(self, *, max_per_model: int = 4, max_per_org: int = 2) -> None:
        self._max_per_model = max(1, max_per_model)
        self._max_per_org = max(1, max_per_org)
        self._model_sems: dict[str, asyncio.Semaphore] = {}
        self._org_sems: dict[uuid.UUID, asyncio.Semaphore] = {}

    @asynccontextmanager
    async def slot(self, *, org_id: uuid.UUID, model_name: str) -> Any:
        org_sem = self._org_sems.setdefault(org_id, asyncio.Semaphore(self._max_per_org))
        model_sem = self._model_sems.setdefault(
            model_name, asyncio.Semaphore(self._max_per_model)
        )
        async with org_sem, model_sem:
            yield


class ModelRouter:
    """Real AI provider chain router (Gemini primary -> Gemini secondary -> Ollama final -> 503)."""

    def __init__(
        self,
        *,
        settings: Settings,
        primary_adapter: LLMAdapter,
        secondary_adapter: LLMAdapter | None = None,
        ollama_adapter: LLMAdapter | None = None,
        provider_chain: Sequence[ProviderChainStep] | None = None,
        config_repo: ModelConfigRepository | None = None,
        usage_repo: AiUsageRepository | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        scheduler: PerOrgFairScheduler | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._primary_adapter = primary_adapter
        self._secondary_adapter = secondary_adapter or primary_adapter
        self._ollama_adapter = ollama_adapter
        self._provider_chain = list(provider_chain) if provider_chain is not None else None
        self._config_repo = config_repo or StaticModelConfigRepository(settings=settings)
        self._usage_repo = usage_repo
        self._breaker = circuit_breaker or CircuitBreaker(
            failure_threshold=settings.ai_circuit_failure_threshold,
            open_seconds=settings.ai_circuit_open_seconds,
        )
        self._scheduler = scheduler or PerOrgFairScheduler(
            max_per_model=settings.ai_max_concurrent_per_model,
            max_per_org=settings.ai_max_concurrent_per_org,
        )
        self._clock = clock or (lambda: datetime.now(UTC))

    async def commit_usage(self) -> None:
        """Commit pending quota & usage log rows when backed by a SQL repository."""
        if self._usage_repo is not None:
            await self._usage_repo.commit()

    async def _generate_with_bounded_transient_retry(
        self,
        *,
        adapter: LLMAdapter,
        org_id: uuid.UUID,
        request: LLMGenerateRequest,
        deadline_monotonic: float | None = None,
        per_attempt_cap_seconds: float | None = None,
    ) -> LLMGenerateResult:
        """Run adapter.generate with at most one short retry within overall timeout budget."""
        for attempt_idx in range(2):
            remaining = (
                deadline_monotonic - time.monotonic()
                if deadline_monotonic is not None
                else float(request.total_timeout_seconds)
            )
            if remaining <= 0.5:
                raise LLMTimeoutError("Overall AI request timeout budget exhausted.")
            effective_total = min(float(request.total_timeout_seconds), remaining)
            if per_attempt_cap_seconds is not None and per_attempt_cap_seconds > 0:
                effective_total = min(effective_total, per_attempt_cap_seconds)
            attempt_request = LLMGenerateRequest(
                task_type=request.task_type,
                model=request.model,
                system_prompt=request.system_prompt,
                user_prompt=request.user_prompt,
                num_ctx=request.num_ctx,
                temperature=request.temperature,
                response_schema=request.response_schema,
                connect_timeout_seconds=min(request.connect_timeout_seconds, effective_total),
                first_token_timeout_seconds=min(
                    request.first_token_timeout_seconds, effective_total
                ),
                total_timeout_seconds=effective_total,
                max_tokens=request.max_tokens,
            )
            attempt_started = time.monotonic()
            try:
                async with self._scheduler.slot(org_id=org_id, model_name=request.model):
                    return await adapter.generate(attempt_request)
            except (LLMQuotaExhaustedError, LLMAuthenticationError, LLMInvalidRequestError):
                raise
            except LLMTimeoutError:
                attempt_elapsed = time.monotonic() - attempt_started
                remaining_after = (
                    deadline_monotonic - time.monotonic()
                    if deadline_monotonic is not None
                    else float(request.total_timeout_seconds)
                )
                # Do not spend another 20-30s retrying the exact same stalled model when a long
                # timeout occurred or when remaining deadline must be preserved for fallback tiers.
                if attempt_idx == 1 or attempt_elapsed >= 5.0 or remaining_after < 3.0:
                    raise
                await asyncio.sleep(0.1)
            except LLMUnavailableError:
                remaining_after = (
                    deadline_monotonic - time.monotonic()
                    if deadline_monotonic is not None
                    else float(request.total_timeout_seconds)
                )
                if attempt_idx == 1 or remaining_after < 3.0:
                    raise
                await asyncio.sleep(0.1)
        raise LLMUnavailableError("Provider invocation failed.")

    async def _invoke_with_optional_repair(
        self,
        *,
        adapter: LLMAdapter,
        org_id: uuid.UUID,
        base_request: LLMGenerateRequest,
        validator: Callable[[LLMGenerateResult], dict[str, Any] | list[Any]] | None,
        deadline_monotonic: float | None = None,
        per_attempt_cap_seconds: float | None = None,
    ) -> tuple[LLMGenerateResult, dict[str, Any] | list[Any] | None]:
        """Call model once and perform at most one bounded repair retry on schema failure (A-01)."""
        first_res = await self._generate_with_bounded_transient_retry(
            adapter=adapter,
            org_id=org_id,
            request=base_request,
            deadline_monotonic=deadline_monotonic,
            per_attempt_cap_seconds=per_attempt_cap_seconds,
        )
        if validator is None:
            return first_res, first_res.parsed_json

        try:
            validated = validator(first_res)
            return first_res, validated
        except (ValueError, LLMStructuredOutputError) as exc:
            remaining = (
                deadline_monotonic - time.monotonic()
                if deadline_monotonic is not None
                else float(base_request.total_timeout_seconds)
            )
            if remaining < 3.0:
                raise LLMStructuredOutputError(
                    "Insufficient timeout budget remaining for schema repair retry."
                ) from exc
            repair_prompt = (
                f"{base_request.user_prompt}\n\n"
                f"Previous response failed schema validation ({str(exc)[:180]}). "
                "Return ONLY valid JSON matching the required schema."
            )
            repair_req = LLMGenerateRequest(
                task_type=base_request.task_type,
                model=base_request.model,
                system_prompt=base_request.system_prompt,
                user_prompt=repair_prompt,
                num_ctx=base_request.num_ctx,
                temperature=0.0,
                response_schema=base_request.response_schema,
                connect_timeout_seconds=min(base_request.connect_timeout_seconds, remaining),
                first_token_timeout_seconds=min(
                    base_request.first_token_timeout_seconds, remaining
                ),
                total_timeout_seconds=min(base_request.total_timeout_seconds, remaining),
                max_tokens=base_request.max_tokens,
            )
            repaired_res = await self._generate_with_bounded_transient_retry(
                adapter=adapter,
                org_id=org_id,
                request=repair_req,
                deadline_monotonic=deadline_monotonic,
                per_attempt_cap_seconds=per_attempt_cap_seconds,
            )
            validated_repaired = validator(repaired_res)
            return repaired_res, validated_repaired

    async def execute(
        self,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        task_type: str,
        system_prompt: str,
        user_prompt: str,
        request_id: str = "internal",
        response_schema: dict[str, Any] | None = None,
        validator: Callable[[LLMGenerateResult], dict[str, Any] | list[Any]] | None = None,
    ) -> RoutedAiResult:
        """Route an AI request through quotas and actual LLM providers; never fabricate fallback."""
        now = self._clock()
        slot_reserved = False
        if self._usage_repo is not None:
            allowed, _quota = await self._usage_repo.check_and_reserve_quota(
                org_id=org_id,
                default_request_limit=self._settings.ai_daily_request_limit,
                default_token_limit=self._settings.ai_daily_token_limit,
                now=now,
            )
            if not allowed:
                await self._usage_repo.record_usage(
                    org_id=org_id,
                    actor_user_id=actor_user_id,
                    task_type=task_type,
                    model_name="quota_gate",
                    model_digest="",
                    tier="escalation",
                    status="quota_denied",
                    prompt_tokens=0,
                    completion_tokens=0,
                    latency_ms=0,
                    request_id=request_id,
                    now=now,
                    consume_quota=False,
                )
                raise QuotaExceededError()
            slot_reserved = True

        try:
            return await self._execute_after_quota(
                org_id=org_id,
                actor_user_id=actor_user_id,
                task_type=task_type,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                request_id=request_id,
                response_schema=response_schema,
                validator=validator,
                now=now,
            )
        except BaseException:
            if slot_reserved and self._usage_repo is not None:
                await self._usage_repo.record_usage(
                    org_id=org_id,
                    actor_user_id=actor_user_id,
                    task_type=task_type,
                    model_name="unavailable",
                    model_digest="",
                    tier="escalation",
                    status="failed",
                    prompt_tokens=0,
                    completion_tokens=0,
                    latency_ms=0,
                    request_id=request_id,
                    now=now,
                    consume_quota=False,
                )
            raise

    async def _execute_after_quota(
        self,
        *,
        org_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        task_type: str,
        system_prompt: str,
        user_prompt: str,
        request_id: str,
        response_schema: dict[str, Any] | None,
        validator: Callable[[LLMGenerateResult], dict[str, Any] | list[Any]] | None,
        now: datetime,
    ) -> RoutedAiResult:
        cfg: ModelConfigRecord | None = None
        attempts: list[ProviderChainStep] = []
        try:
            cfg = await resolve_effective_task_model_config(
                repo=self._config_repo,
                settings=self._settings,
                task_type=task_type,
                fallback_to_conversation_analysis=False,
            )
            if self._provider_chain is not None:
                attempts = list(self._provider_chain)
            else:
                attempts.append(
                    ProviderChainStep(
                        tier="primary",
                        adapter=self._primary_adapter,
                        model_name=cfg.primary_model,
                        digest=cfg.primary_digest,
                    )
                )
                if (
                    cfg.secondary_model != cfg.primary_model
                    or self._secondary_adapter is not self._primary_adapter
                ):
                    attempts.append(
                        ProviderChainStep(
                            tier="secondary",
                            adapter=self._secondary_adapter,
                            model_name=cfg.secondary_model,
                            digest=cfg.secondary_digest,
                        )
                    )
                if self._ollama_adapter is not None and self._settings.ollama_enabled:
                    ollama_model = resolve_ollama_fallback_model(self._settings)
                    if ollama_model and not any(
                        step.adapter is self._ollama_adapter and step.model_name == ollama_model
                        for step in attempts
                    ):
                        attempts.append(
                            ProviderChainStep(
                                tier="secondary",
                                adapter=self._ollama_adapter,
                                model_name=ollama_model,
                                digest="",
                            )
                        )
        except LLMAdapterError as exc:
            logger.warning(
                "ai.router.config_failed task=%s err_type=%s",
                task_type,
                type(exc).__name__,
            )
            if (
                normalize_llm_provider(self._settings) == "gemini"
                and self._ollama_adapter is not None
                and self._settings.ollama_enabled
            ):
                ollama_model = resolve_ollama_fallback_model(self._settings)
                if ollama_model:
                    attempts.append(
                        ProviderChainStep(
                            tier="secondary",
                            adapter=self._ollama_adapter,
                            model_name=ollama_model,
                            digest="",
                        )
                    )

        num_ctx = cfg.num_ctx if cfg is not None else self._settings.llm_num_ctx
        connect_to = (
            cfg.connect_timeout_seconds
            if cfg is not None
            else self._settings.llm_connect_timeout_seconds
        )
        first_token_to = (
            cfg.first_token_timeout_seconds
            if cfg is not None
            else self._settings.llm_first_token_timeout_seconds
        )
        total_to = (
            cfg.total_timeout_seconds
            if cfg is not None
            else self._settings.llm_total_timeout_seconds
        )

        overall_budget = max(5.0, float(self._settings.llm_overall_timeout_seconds))
        deadline_monotonic = time.monotonic() + overall_budget

        blocked_providers: set[str] = set()
        for idx, step in enumerate(attempts):
            provider_key = getattr(step.adapter, "provider_name", None) or "unknown"
            if provider_key in blocked_providers:
                continue
            circuit_key = f"{provider_key}:{step.tier}:{step.model_name}"
            if self._breaker.is_open(circuit_key):
                continue
            remaining_budget = deadline_monotonic - time.monotonic()
            if remaining_budget <= 0.5:
                logger.warning(
                    "ai.router.budget_exhausted task=%s provider=%s tier=%s",
                    task_type,
                    provider_key,
                    step.tier,
                )
                break
            has_fallback_step = any(
                (s_prov := getattr(s.adapter, "provider_name", None) or "unknown")
                not in blocked_providers
                and not self._breaker.is_open(f"{s_prov}:{s.tier}:{s.model_name}")
                for s in attempts[idx + 1 :]
            )
            # Reserve at least ~45% of the overall budget when a fallback tier is available so
            # primary hangs fail over cleanly well before Cloudflare Pages' 55s proxy timeout.
            per_attempt_cap = (
                min(float(total_to), max(10.0, overall_budget * 0.43))
                if has_fallback_step
                else min(float(total_to), remaining_budget)
            )

            req = LLMGenerateRequest(
                task_type=task_type,
                model=step.model_name,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                num_ctx=num_ctx,
                response_schema=response_schema,
                connect_timeout_seconds=connect_to,
                first_token_timeout_seconds=first_token_to,
                total_timeout_seconds=total_to,
            )
            try:
                res, validated_payload = await self._invoke_with_optional_repair(
                    adapter=step.adapter,
                    org_id=org_id,
                    base_request=req,
                    validator=validator,
                    deadline_monotonic=deadline_monotonic,
                    per_attempt_cap_seconds=per_attempt_cap,
                )
                self._breaker.record_success(circuit_key)
                digest_used = res.digest or step.digest
                resolved_provider = res.provider or provider_key
                if self._usage_repo is not None:
                    await self._usage_repo.record_usage(
                        org_id=org_id,
                        actor_user_id=actor_user_id,
                        task_type=task_type,
                        model_name=res.model,
                        model_digest=digest_used,
                        tier=step.tier,
                        status="succeeded",
                        prompt_tokens=res.prompt_tokens,
                        completion_tokens=res.completion_tokens,
                        latency_ms=res.latency_ms,
                        request_id=request_id,
                        now=now,
                        consume_quota=True,
                    )
                return RoutedAiResult(
                    tier=step.tier,
                    status="succeeded",
                    model_name=res.model,
                    provider=resolved_provider,
                    model_digest=digest_used,
                    latency_ms=res.latency_ms,
                    prompt_tokens=res.prompt_tokens,
                    completion_tokens=res.completion_tokens,
                    text=res.text,
                    payload=validated_payload,
                )
            except LLMInvalidRequestError as exc:
                logger.warning(
                    "ai.router.invalid_request task=%s provider=%s",
                    task_type,
                    provider_key,
                )
                raise ProblemError(
                    status=400,
                    title="Invalid AI request",
                    detail=str(exc),
                    problem_type="ai/invalid-request",
                ) from exc
            except LLMAuthenticationError:
                self._breaker.record_failure(circuit_key)
                blocked_providers.add(provider_key)
                logger.warning(
                    "ai.router.auth_failed task=%s provider=%s",
                    task_type,
                    provider_key,
                )
            except (LLMAdapterError, ValueError) as exc:
                self._breaker.record_failure(circuit_key)
                logger.warning(
                    "ai.router.tier_failed task=%s provider=%s tier=%s err_type=%s",
                    task_type,
                    provider_key,
                    step.tier,
                    type(exc).__name__,
                )
                if (
                    isinstance(exc, LLMConfigurationError)
                    and len({s.adapter for s in attempts}) == 1
                    and self._ollama_adapter is None
                ):
                    break

        raise AIProviderUnavailableError()
