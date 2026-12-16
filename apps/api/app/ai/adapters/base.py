"""Provider-neutral LLM adapter protocol, error taxonomy, and private-URL SSRF guard."""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse


class LLMAdapterError(Exception):
    """Base exception for all AI model adapter failures."""


class LLMConfigurationError(LLMAdapterError):
    """Raised when model configuration is missing, inactive, or invalid."""


class LLMUnsafeUrlError(LLMConfigurationError):
    """Raised when an adapter endpoint violates private/loopback allow-list rules."""


class LLMTimeoutError(LLMAdapterError):
    """Raised when connect, first-token, or total generation timeouts expire."""


class LLMUnavailableError(LLMAdapterError):
    """Raised when the underlying inference service is unreachable or returns HTTP error."""


class LLMQuotaExhaustedError(LLMUnavailableError):
    """Raised when an AI provider reports rate-limit or quota exhaustion (HTTP 429)."""

    def __init__(self, message: str, *, quota_scope: str = "model") -> None:
        super().__init__(message)
        self.quota_scope = quota_scope


class LLMAuthenticationError(LLMConfigurationError):
    """Raised when provider API credentials or project access are rejected (HTTP 401/402/403)."""


class LLMModelNotFoundError(LLMConfigurationError):
    """Raised when the configured model identifier does not exist or is unavailable (HTTP 404)."""


class LLMInvalidRequestError(LLMAdapterError):
    """Raised on non-retryable caller/request validation errors (HTTP 400)."""


class LLMStructuredOutputError(LLMAdapterError):
    """Raised when structured output parsing fails or response payload is malformed."""


@dataclass(frozen=True, slots=True)
class LLMGenerateRequest:
    """Provider-neutral inference invocation request."""

    task_type: str
    model: str
    system_prompt: str
    user_prompt: str
    num_ctx: int = 8192
    temperature: float = 0.1
    response_schema: dict[str, Any] | None = None
    connect_timeout_seconds: float = 3.0
    first_token_timeout_seconds: float = 20.0
    total_timeout_seconds: float = 60.0
    max_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class LLMGenerateResult:
    """Normalized response returned by an LLMAdapter implementation."""

    text: str
    model: str
    provider: str = ""
    digest: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    first_token_ms: int | None = None
    parsed_json: dict[str, Any] | list[Any] | None = None


@dataclass(frozen=True, slots=True)
class AdapterHealthStatus:
    """Structured readiness probe output for an LLM adapter tier."""

    healthy: bool
    provider: str
    model: str
    digest: str = ""
    latency_ms: int = 0
    detail: str = ""


class LLMAdapter(Protocol):
    """Abstraction decouple application services from Ollama or cloud providers."""

    provider_name: str

    async def generate(self, request: LLMGenerateRequest) -> LLMGenerateResult:
        """Execute a bounded generation request enforcing configured timeouts."""

    async def health_check(
        self,
        *,
        model: str,
        connect_timeout_seconds: float = 3.0,
        first_token_timeout_seconds: float = 10.0,
        total_timeout_seconds: float = 15.0,
    ) -> AdapterHealthStatus:
        """Execute a tiny generation health probe against the configured endpoint."""


def _is_permitted_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Allow loopback or RFC1918/ULA private addresses only; reject link-local/metadata/public."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_multicast or ip.is_unspecified or ip.is_link_local or ip.is_reserved:
        return False
    if ip.is_loopback:
        return True
    return bool(ip.is_private and not ip.is_global)


def validate_private_ollama_url(
    raw_url: str,
    *,
    allowed_service_hosts: Iterable[str] = ("ollama", "ollama-local"),
    resolve_dns: bool = True,
) -> str:
    """Enforce SSRF protection by restricting Ollama base URLs to loopback/private addresses."""
    cleaned = raw_url.strip().rstrip("/")
    if not cleaned:
        raise LLMUnsafeUrlError("OLLAMA_BASE_URL must not be empty.")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise LLMUnsafeUrlError("OLLAMA_BASE_URL must use http or https.")
    if parsed.username or parsed.password:
        raise LLMUnsafeUrlError("OLLAMA_BASE_URL must not embed URL credentials.")
    if parsed.query or parsed.fragment or (parsed.path and parsed.path not in {"", "/"}):
        raise LLMUnsafeUrlError(
            "OLLAMA_BASE_URL must be a base origin without path, query, or fragment."
        )
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise LLMUnsafeUrlError("OLLAMA_BASE_URL must specify a valid host.")
    if host in {"metadata.google.internal", "metadata.goog", "instance-data"} or host.endswith(
        ".metadata.google.internal"
    ):
        raise LLMUnsafeUrlError("OLLAMA_BASE_URL cloud metadata hostnames are forbidden.")

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None

    if ip is not None:
        if not _is_permitted_ip(ip):
            raise LLMUnsafeUrlError(
                "OLLAMA_BASE_URL IP address must be loopback or RFC1918/ULA private space."
            )
        return cleaned

    permitted_hosts = {
        "localhost",
        *(h.strip().lower() for h in allowed_service_hosts if h.strip()),
    }
    is_internal_suffix = host.endswith(".local") or host.endswith(".internal")
    if host not in permitted_hosts and not is_internal_suffix:
        raise LLMUnsafeUrlError(
            "OLLAMA_BASE_URL hostname is not in the private/loopback allow-list."
        )

    if resolve_dns:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port)
        except socket.gaierror:
            # Allow offline container hostnames such as 'ollama' / '*.internal' when unresolvable.
            return cleaned
        for info in infos:
            addr_raw = str(info[4][0]).split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(addr_raw)
            except ValueError:
                continue
            if not _is_permitted_ip(resolved_ip):
                raise LLMUnsafeUrlError(
                    "OLLAMA_BASE_URL resolved to a non-private IP address; blocked."
                )
    return cleaned


def _is_non_canonical_numeric_host(host: str) -> bool:
    """Reject decimal/hex/octal/shorthand IPv4 host forms accepted by OS resolvers."""
    labels = host.split(".")
    if not labels:
        return False
    return all(
        re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", lbl) is not None
        for lbl in labels
    )


def _is_public_global_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Allow only globally routable unicast IPs; block loopback, RFC1918, link-local, metadata."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(
        ip.is_global
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def validate_public_https_endpoint(
    raw_url: str,
    *,
    env_name: str = "LLM_API_BASE_URL",
    resolve_dns: bool = True,
) -> str:
    """Validate an external HTTPS API endpoint with strict SSRF protection."""
    cleaned = raw_url.strip().rstrip("/")
    if not cleaned:
        raise LLMUnsafeUrlError(f"{env_name} must not be empty.")
    parsed = urlparse(cleaned)
    if parsed.scheme != "https":
        raise LLMUnsafeUrlError(f"{env_name} must use https://.")
    if parsed.username or parsed.password:
        raise LLMUnsafeUrlError(f"{env_name} must not embed URL credentials.")
    if parsed.query or parsed.fragment:
        raise LLMUnsafeUrlError(f"{env_name} must not include query parameters or fragments.")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise LLMUnsafeUrlError(f"{env_name} must specify a valid host.")
    blocked_hosts = {
        "localhost",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
    }
    if (
        host in blocked_hosts
        or host.endswith(".local")
        or host.endswith(".internal")
        or host.endswith(".localhost")
    ):
        raise LLMUnsafeUrlError(f"{env_name} internal or metadata hostnames are forbidden.")

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None

    if ip is not None:
        if not _is_public_global_ip(ip):
            raise LLMUnsafeUrlError(f"{env_name} must resolve to a public routable IP address.")
        return cleaned

    if _is_non_canonical_numeric_host(host):
        raise LLMUnsafeUrlError(f"{env_name} must not use non-canonical numeric IPv4 notation.")

    if resolve_dns:
        port = parsed.port or 443
        try:
            infos = socket.getaddrinfo(host, port)
        except socket.gaierror as exc:
            raise LLMUnsafeUrlError(f"{env_name} host could not be resolved.") from exc
        for info in infos:
            addr_raw = str(info[4][0]).split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(addr_raw)
            except ValueError:
                continue
            if not _is_public_global_ip(resolved_ip):
                raise LLMUnsafeUrlError(
                    f"{env_name} resolved to a private, loopback, or metadata IP; blocked."
                )
    return cleaned
