"""CNV-024 tests for ModelRouter, secondary failover, circuit breaker, quotas & fallbacks."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.ai.adapters import (
    DeterministicStubLLMAdapter,
    LLMGenerateRequest,
    LLMGenerateResult,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.ai.fallback import (
    FallbackUnavailableError,
    build_template_fallback,
    classify_sentiment_rules,
)
from app.ai.router import (
    CircuitBreaker,
    InMemoryAiUsageRepository,
    ModelRouter,
    PerOrgFairScheduler,
    QuotaExceededError,
)
from app.config import Settings
from app.core.models import AiUsageLog


@pytest.mark.anyio
async def test_a01_invalid_json_repair_retry_then_secondary_and_fallback() -> None:
    """A-01 / AC-13: Repair retry recovers bad JSON; persistent failure falls back cleanly."""
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    attempts = 0

    def _repairable_handler(req: LLMGenerateRequest) -> LLMGenerateResult:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return LLMGenerateResult(text="{broken", model=req.model, digest="d1")
        return LLMGenerateResult(
            text=json.dumps({"label": "positive", "score": 0.9}),
            model=req.model,
            digest="d1",
            prompt_tokens=20,
            completion_tokens=5,
            latency_ms=12,
            parsed_json={"label": "positive", "score": 0.9},
        )

    def _validate(res: LLMGenerateResult) -> dict[str, object]:
        obj = json.loads(res.text)
        if not isinstance(obj, dict) or "label" not in obj:
            raise ValueError("Missing label")
        return obj

    usage = InMemoryAiUsageRepository()
    router = ModelRouter(
        settings=Settings(app_env="test"),
        primary_adapter=DeterministicStubLLMAdapter(handler=_repairable_handler),
        secondary_adapter=DeterministicStubLLMAdapter(healthy=False),
        usage_repo=usage,
    )
    res = await router.execute(
        org_id=org_id,
        actor_user_id=user_id,
        task_type="sentiment",
        system_prompt="Secret prompt payload",
        user_prompt="Customer loved it!",
        request_id="req-a01-1",
        validator=_validate,
        fallback_fn=lambda: classify_sentiment_rules("Customer loved it!"),
    )
    assert attempts == 2
    assert res.tier == "primary"
    assert res.payload == {"label": "positive", "score": 0.9}
    assert len(usage.logs) == 1
    assert usage.logs[0].tier == "primary"
    assert usage.logs[0].status == "succeeded"

    # Both primary and secondary always return broken JSON -> bounded repair + fallback
    always_bad = DeterministicStubLLMAdapter(
        handler=lambda r: LLMGenerateResult(text="not-json", model=r.model)
    )
    router_fb = ModelRouter(
        settings=Settings(app_env="test"),
        primary_adapter=always_bad,
        secondary_adapter=always_bad,
        usage_repo=usage,
    )
    res_fb = await router_fb.execute(
        org_id=org_id,
        actor_user_id=user_id,
        task_type="sentiment",
        system_prompt="Prompt never logged",
        user_prompt="Customer complained it is too expensive and slow",
        request_id="req-a01-2",
        validator=_validate,
        fallback_fn=lambda: classify_sentiment_rules(
            "Customer complained it is too expensive and slow"
        ),
    )
    assert res_fb.tier == "fallback"
    assert res_fb.status == "fallback"
    assert res_fb.payload is not None and res_fb.payload["label"] == "negative"


@pytest.mark.anyio
async def test_a02_a03_timeout_failover_circuit_breaker_and_escalation() -> None:
    """A-02 / A-03: Primary timeout trips to secondary, circuit opens at 3 failures, escalates."""
    org_id = uuid.uuid4()

    def _timeout_handler(_req: LLMGenerateRequest) -> LLMGenerateResult:
        raise LLMTimeoutError("Simulated primary timeout")

    primary_timeout = DeterministicStubLLMAdapter(handler=_timeout_handler)
    secondary_ok = DeterministicStubLLMAdapter(
        handler=lambda r: LLMGenerateResult(
            text=json.dumps({"summary": "secondary ok"}),
            model=r.model,
            digest="sha256:sec",
            parsed_json={"summary": "secondary ok"},
        )
    )
    breaker = CircuitBreaker(failure_threshold=3, open_seconds=60)
    router = ModelRouter(
        settings=Settings(app_env="test"),
        primary_adapter=primary_timeout,
        secondary_adapter=secondary_ok,
        circuit_breaker=breaker,
    )
    for _ in range(3):
        out = await router.execute(
            org_id=org_id,
            actor_user_id=None,
            task_type="summary",
            system_prompt="s",
            user_prompt="Need help with my vehicle booking.",
            fallback_fn=lambda: build_template_fallback(
                "summary", text="Need help with my vehicle booking."
            ),
        )
        assert out.tier == "secondary"

    # Circuit for primary is now open -> 4th call bypasses primary completely!
    calls_before = len(primary_timeout.calls)
    out4 = await router.execute(
        org_id=org_id,
        actor_user_id=None,
        task_type="summary",
        system_prompt="s",
        user_prompt="Need help with my vehicle booking.",
    )
    assert out4.tier == "secondary"
    assert len(primary_timeout.calls) == calls_before

    # When both offline AND fallback refuses -> explicit escalation without crash
    offline = DeterministicStubLLMAdapter(
        handler=lambda _r: (_ for _ in ()).throw(LLMUnavailableError("Ollama stopped"))
    )
    usage = InMemoryAiUsageRepository()
    router_esc = ModelRouter(
        settings=Settings(app_env="test"),
        primary_adapter=offline,
        secondary_adapter=offline,
        usage_repo=usage,
    )

    def _no_fallback() -> dict[str, object] | None:
        raise FallbackUnavailableError("Cannot answer safely without model.")

    esc_out = await router_esc.execute(
        org_id=org_id,
        actor_user_id=None,
        task_type="custom_unsafe_task",
        system_prompt="s",
        user_prompt="u",
        fallback_fn=_no_fallback,
    )
    assert esc_out.tier == "escalation"
    assert esc_out.status == "escalated"
    assert esc_out.escalated is True
    assert usage.logs[-1].status == "escalated"


@pytest.mark.anyio
async def test_a12_quota_enforced_before_model_call_and_metadata_only_logs() -> None:
    """A-12: Exceeded daily request or token quota returns 429 before invoking adapter."""
    org_id = uuid.uuid4()
    usage = InMemoryAiUsageRepository()
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    usage.set_quota(
        org_id=org_id,
        daily_request_limit=1,
        daily_token_limit=1000,
        requests_used_today=0,
        tokens_used_today=0,
        usage_date=now.date(),
    )
    stub = DeterministicStubLLMAdapter()
    router = ModelRouter(
        settings=Settings(app_env="test"),
        primary_adapter=stub,
        usage_repo=usage,
        clock=lambda: now,
    )
    await router.execute(
        org_id=org_id,
        actor_user_id=None,
        task_type="intent",
        system_prompt="TOP_SECRET_PROMPT_MARKER",
        user_prompt="SECRET_TRANSCRIPT_MARKER",
        fallback_fn=lambda: {"label": "general_inquiry", "confidence": 0.5},
    )
    assert len(stub.calls) == 1

    # Second call denied with HTTP 429 BEFORE adapter executes
    with pytest.raises(QuotaExceededError) as exc_info:
        await router.execute(
            org_id=org_id,
            actor_user_id=None,
            task_type="intent",
            system_prompt="s",
            user_prompt="u",
        )
    assert exc_info.value.status == 429
    assert len(stub.calls) == 1
    assert usage.logs[-1].status == "quota_denied"

    # AiUsageLog ORM schema guarantees zero prompt/transcript/payload columns exist
    cols = {c.name for c in AiUsageLog.__table__.columns}
    assert "prompt" not in cols
    assert "transcript" not in cols
    assert "payload" not in cols

    # Day rollover resets quota cleanly
    tomorrow = now + timedelta(days=1)
    router_next = ModelRouter(
        settings=Settings(app_env="test"),
        primary_adapter=stub,
        usage_repo=usage,
        clock=lambda: tomorrow,
    )
    await router_next.execute(
        org_id=org_id,
        actor_user_id=None,
        task_type="intent",
        system_prompt="s",
        user_prompt="u",
    )
    assert len(stub.calls) == 2


@pytest.mark.anyio
async def test_per_org_fair_scheduler_bounds_concurrency() -> None:
    """PerOrgFairScheduler enforces org concurrency fairness while allowing parallel orgs."""
    scheduler = PerOrgFairScheduler(max_per_model=4, max_per_org=1)
    org_a = uuid.uuid4()
    org_b = uuid.uuid4()
    active_a = 0
    max_seen_a = 0

    async def _work(oid: uuid.UUID) -> None:
        nonlocal active_a, max_seen_a
        async with scheduler.slot(org_id=oid, model_name="qwen3:8b"):
            if oid == org_a:
                active_a += 1
                max_seen_a = max(max_seen_a, active_a)
            await asyncio.sleep(0.02)
            if oid == org_a:
                active_a -= 1

    await asyncio.gather(_work(org_a), _work(org_a), _work(org_b))
    assert max_seen_a == 1


@pytest.mark.anyio
async def test_def_m3_02_concurrent_requests_cannot_exceed_daily_quota() -> None:
    """DEF-M3-02: Atomic quota reservation blocks concurrent requests from exceeding limit."""
    usage = InMemoryAiUsageRepository()
    org_id = uuid.uuid4()
    now = datetime(2026, 4, 18, 12, 0, tzinfo=UTC)
    usage.set_quota(
        org_id=org_id,
        daily_request_limit=2,
        daily_token_limit=500_000,
        usage_date=now.date(),
    )

    async def _slow_handler(req: LLMGenerateRequest) -> LLMGenerateResult:
        await asyncio.sleep(0.03)
        return LLMGenerateResult(
            text='{"label":"positive","score":0.9}',
            model=req.model,
            digest="sha256:slow",
            prompt_tokens=10,
            completion_tokens=5,
            latency_ms=30,
        )

    adapter = DeterministicStubLLMAdapter(handler=_slow_handler)
    router = ModelRouter(
        settings=Settings(app_env="test"),
        primary_adapter=adapter,
        usage_repo=usage,
        clock=lambda: now,
    )

    outcomes = await asyncio.gather(
        *[
            router.execute(
                org_id=org_id,
                actor_user_id=None,
                task_type="sentiment",
                system_prompt="s",
                user_prompt="u",
            )
            for _ in range(5)
        ],
        return_exceptions=True,
    )
    succeeded = [o for o in outcomes if not isinstance(o, Exception)]
    denied = [o for o in outcomes if isinstance(o, QuotaExceededError)]
    assert len(succeeded) == 2
    assert len(denied) == 3
    assert len(adapter.calls) == 2
    assert usage.quotas[org_id].requests_used_today == 2


@pytest.mark.anyio
async def test_def_m3_final_01_cancelled_request_releases_reserved_quota_slot() -> None:
    """DEF-M3-FINAL-01: Cancelled or crashed execution releases its reserved quota slot."""
    usage = InMemoryAiUsageRepository()
    org_id = uuid.uuid4()
    now = datetime(2026, 4, 18, 12, 0, tzinfo=UTC)
    usage.set_quota(
        org_id=org_id,
        daily_request_limit=1,
        daily_token_limit=500_000,
        usage_date=now.date(),
    )

    async def _cancellable_handler(req: LLMGenerateRequest) -> LLMGenerateResult:
        del req
        raise asyncio.CancelledError()

    router = ModelRouter(
        settings=Settings(app_env="test"),
        primary_adapter=DeterministicStubLLMAdapter(handler=_cancellable_handler),
        usage_repo=usage,
        clock=lambda: now,
    )
    with pytest.raises(asyncio.CancelledError):
        await router.execute(
            org_id=org_id,
            actor_user_id=None,
            task_type="sentiment",
            system_prompt="s",
            user_prompt="u",
        )
    # Slot must be released back to 0 so subsequent legitimate calls are not permanently blocked
    assert usage.quotas[org_id].requests_used_today == 0
    await router.commit_usage()
    assert usage.commits == 1
