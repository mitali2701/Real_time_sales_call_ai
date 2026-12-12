"""Signed webhook verification with 5-minute timestamp window & nonce replay protection."""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime
from typing import Protocol


class WebhookVerificationError(ValueError):
    """Raised when webhook timestamp, nonce, or HMAC signature fails validation."""


class NonceStore(Protocol):
    """Protocol for recording single-use nonces within the replay window."""

    def claim_nonce(self, nonce: str, *, now: datetime, ttl_seconds: int) -> bool:
        """Return True if nonce is unused and now claimed; False if already seen (replay)."""


class InMemoryNonceStore:
    """Thread-local / unit-test nonce store with automatic expiry pruning."""

    def __init__(self) -> None:
        self._seen: dict[str, datetime] = {}

    def claim_nonce(self, nonce: str, *, now: datetime, ttl_seconds: int) -> bool:
        cleaned = nonce.strip()
        if not cleaned:
            return False
        expired = [k for k, exp in self._seen.items() if exp <= now]
        for k in expired:
            del self._seen[k]
        if cleaned in self._seen:
            return False
        self._seen[cleaned] = datetime.fromtimestamp(now.timestamp() + max(1, ttl_seconds), tz=UTC)
        return True


def sign_webhook_payload(
    *,
    secret: str,
    timestamp_unix: int,
    nonce: str,
    body: bytes,
) -> str:
    """Compute canonical `v1=<hex>` HMAC-SHA256 signature over `timestamp.nonce.body`."""
    prefix = f"{timestamp_unix}.{nonce}.".encode()
    digest = hmac.new(secret.encode(), prefix + body, hashlib.sha256).hexdigest()
    return f"v1={digest}"


def verify_signed_webhook_request(
    *,
    secret: str,
    timestamp_header: str,
    nonce_header: str,
    signature_header: str,
    body: bytes,
    nonce_store: NonceStore,
    now: datetime | None = None,
    max_skew_seconds: int = 300,
) -> None:
    """Verify HMAC signature, 5-minute replay window, and single-use nonce (Section 12.9)."""
    if not secret:
        raise WebhookVerificationError("Webhook signing secret is not configured.")
    try:
        ts_val = int(timestamp_header.strip())
    except ValueError as exc:
        raise WebhookVerificationError("Invalid webhook timestamp header.") from exc

    nonce = nonce_header.strip()
    if len(nonce) < 8:
        raise WebhookVerificationError("Invalid or missing webhook nonce.")

    current = now or datetime.now(UTC)
    skew = abs(current.timestamp() - ts_val)
    if skew > max_skew_seconds:
        raise WebhookVerificationError("Webhook timestamp is outside the allowed 5-minute window.")

    expected = sign_webhook_payload(
        secret=secret,
        timestamp_unix=ts_val,
        nonce=nonce,
        body=body,
    )
    if not hmac.compare_digest(expected, signature_header.strip()):
        raise WebhookVerificationError("Webhook HMAC signature verification failed.")

    if not nonce_store.claim_nonce(nonce, now=current, ttl_seconds=max_skew_seconds):
        raise WebhookVerificationError("Webhook replay detected: nonce already used.")
