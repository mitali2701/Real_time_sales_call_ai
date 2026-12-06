"""Password policy, Argon2id hashing, opaque token generation, and safe hashing."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
import secrets
from collections.abc import Sequence
from ipaddress import IPv4Network, IPv6Network
from typing import Final

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Request

from app.errors import ProblemError

_EMAIL_RE: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)
_OWASP_MIN_MEMORY_KIB: Final[int] = 19456
_OWASP_MIN_TIME_COST: Final[int] = 2
_OWASP_MIN_PARALLELISM: Final[int] = 1

MIN_PASSWORD_LENGTH: Final[int] = 12
MAX_PASSWORD_LENGTH: Final[int] = 128

_COMMON_PASSWORDS: Final[frozenset[str]] = frozenset(
    {
        "123456789012",
        "1234567890123",
        "password1234",
        "password12345",
        "password123456",
        "qwertyuiop12",
        "qwerty123456",
        "letmein12345",
        "welcome12345",
        "admin1234567",
        "convora12345",
        "changeme1234",
    }
)


def normalize_email(raw_email: str) -> str:
    """Validate and lowercase an email address, failing closed with 422 on invalid input."""
    cleaned = raw_email.strip().lower()
    if (
        not cleaned
        or len(cleaned) > 320
        or any(ord(ch) < 32 or ch in "\r\n\0" for ch in cleaned)
        or not _EMAIL_RE.fullmatch(cleaned)
    ):
        raise ProblemError(
            status=422,
            title="Validation failed",
            detail="email: must be a valid email address",
            problem_type="validation",
        )
    local_part, domain = cleaned.split("@", 1)
    if not local_part or len(local_part) > 64 or domain.startswith("-") or domain.endswith("-"):
        raise ProblemError(
            status=422,
            title="Validation failed",
            detail="email: must be a valid email address",
            problem_type="validation",
        )
    return cleaned


def validate_password_policy(password: str) -> None:
    """Enforce Blueprint Section 12.2 password length and common-password checks."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ProblemError(
            status=422,
            title="Validation failed",
            detail=f"password: must be at least {MIN_PASSWORD_LENGTH} characters long",
            problem_type="validation",
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ProblemError(
            status=422,
            title="Validation failed",
            detail=f"password: must not exceed {MAX_PASSWORD_LENGTH} characters",
            problem_type="validation",
        )
    stripped = password.strip()
    if not stripped or len(set(password)) == 1 or stripped.lower() in _COMMON_PASSWORDS:
        raise ProblemError(
            status=422,
            title="Validation failed",
            detail="password: chosen password is too weak or commonly used",
            problem_type="validation",
        )


def generate_opaque_token() -> str:
    """Generate a URL-safe 256-bit cryptographically random token."""
    return secrets.token_urlsafe(32)


def hash_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest for storing verification, session, and CSRF tokens."""
    return hashlib.sha256(raw_token.encode()).hexdigest()


def derive_session_csrf_token(raw_session_id: str, secret_key: str) -> str:
    """Derive a per-session 256-bit CSRF token without storing plaintext secrets in DB."""
    return hmac.new(
        secret_key.encode(),
        f"csrf:{raw_session_id}".encode(),
        hashlib.sha256,
    ).hexdigest()


def hash_metadata(value: str | None, secret_key: str) -> str | None:
    """Compute keyed HMAC-SHA256 digest of optional request metadata (IP/User-Agent)."""
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    return hmac.new(
        secret_key.encode(),
        trimmed.encode(),
        hashlib.sha256,
    ).hexdigest()


def extract_client_ip(
    request: Request,
    trusted_proxies: Sequence[IPv4Network | IPv6Network] = (),
) -> str | None:
    """Resolve client IP honoring X-Forwarded-For only when immediate peer is a trusted proxy."""
    if request.client is None or not request.client.host:
        return None
    peer_host = request.client.host.strip()
    if not peer_host:
        return None

    try:
        peer_addr = ipaddress.ip_address(peer_host)
    except ValueError:
        # Non-IP peer hosts (e.g. test harnesses) never match trusted proxy CIDRs.
        return peer_host

    if not trusted_proxies or not any(peer_addr in net for net in trusted_proxies):
        return str(peer_addr)

    forwarded = request.headers.get("X-Forwarded-For", "").strip()
    if not forwarded:
        return str(peer_addr)

    hops = [part.strip() for part in forwarded.split(",") if part.strip()]
    # Walk right-to-left skipping verified trusted proxies; stop at first untrusted hop.
    for hop in reversed(hops):
        try:
            hop_addr = ipaddress.ip_address(hop)
        except ValueError:
            return str(peer_addr)
        if not any(hop_addr in net for net in trusted_proxies):
            return str(hop_addr)
    return str(peer_addr)


class PasswordService:
    """Argon2id password hasher enforcing OWASP parameters and transparent rehashing."""

    def __init__(
        self,
        *,
        time_cost: int = _OWASP_MIN_TIME_COST,
        memory_cost: int = _OWASP_MIN_MEMORY_KIB,
        parallelism: int = _OWASP_MIN_PARALLELISM,
    ) -> None:
        if (
            time_cost < _OWASP_MIN_TIME_COST
            or memory_cost < _OWASP_MIN_MEMORY_KIB
            or parallelism < _OWASP_MIN_PARALLELISM
        ):
            raise ValueError(
                "Argon2id parameters must meet OWASP minimums "
                f"(time_cost>={_OWASP_MIN_TIME_COST}, memory_cost>={_OWASP_MIN_MEMORY_KIB}, "
                f"parallelism>={_OWASP_MIN_PARALLELISM})."
            )
        self._hasher = PasswordHasher(
            time_cost=time_cost,
            memory_cost=memory_cost,
            parallelism=parallelism,
            hash_len=32,
            salt_len=16,
            type=Type.ID,
        )
        self._dummy_hash: str = self._hasher.hash("dummy-timing-equalization-password")

    @property
    def algorithm_params(self) -> tuple[Type, int, int, int]:
        """Expose configured Argon2 type and parameters for verification tests."""
        return (
            self._hasher.type,
            self._hasher.time_cost,
            self._hasher.memory_cost,
            self._hasher.parallelism,
        )

    def hash_password(self, password: str) -> str:
        """Hash a raw password using Argon2id."""
        return self._hasher.hash(password)

    def verify_password(self, password_hash: str, candidate: str) -> bool:
        """Verify candidate password against an Argon2id hash without raising on mismatch."""
        try:
            return self._hasher.verify(password_hash, candidate)
        except (VerifyMismatchError, InvalidHashError, VerificationError):
            return False

    def dummy_verify(self, candidate: str = "dummy-timing-equalization-password") -> None:
        """Execute an Argon2id verification to equalize timing when email is absent/duplicate."""
        self.verify_password(self._dummy_hash, candidate)

    def needs_rehash(self, password_hash: str) -> bool:
        """Return True if stored hash parameters no longer match current policy."""
        try:
            return self._hasher.check_needs_rehash(password_hash)
        except InvalidHashError:
            return False
