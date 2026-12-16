"""Email delivery adapter: HTTPS API transport in deployed envs, console sink in local/test."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import socket
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

import httpx

from app.config import Settings
from app.errors import sanitize_log_token

logger = logging.getLogger("convora.auth.email")


class EmailDeliveryError(Exception):
    """Raised when transactional email configuration or HTTPS delivery fails."""


class EmailSandboxRestrictedError(EmailDeliveryError):
    """Raised when the email provider's sandbox configuration rejects external recipients."""


@dataclass(frozen=True, slots=True)
class OutboundVerificationEmail:
    """In-transit verification message payload delivered to the configured email transport."""

    to_email: str
    verification_url: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class OutboundPasswordResetEmail:
    """In-transit password-reset message payload delivered to the email transport."""

    to_email: str
    reset_url: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class OutboundInvitationEmail:
    """In-transit organization invitation message payload delivered to the email transport."""

    to_email: str
    organization_name: str
    role_name: str
    invitation_url: str
    expires_at: datetime


class EmailSender(Protocol):
    """Abstract email transport for verification and transactional messages."""

    async def send_verification_email(
        self,
        *,
        to_email: str,
        verification_url: str,
        expires_at: datetime,
    ) -> None:
        """Send an account verification link without logging tokens or credentials."""

    async def send_password_reset_email(
        self,
        *,
        to_email: str,
        reset_url: str,
        expires_at: datetime,
    ) -> None:
        """Send a single-use password reset link without logging tokens or credentials."""

    async def send_invitation_email(
        self,
        *,
        to_email: str,
        organization_name: str,
        role_name: str,
        invitation_url: str,
        expires_at: datetime,
    ) -> None:
        """Send a single-use organization invitation link without logging tokens."""


@dataclass
class ConsoleEmailSink:
    """Development-only email sink that captures outbound notices without logging secrets."""

    outbox: list[OutboundVerificationEmail] = field(default_factory=list)
    reset_outbox: list[OutboundPasswordResetEmail] = field(default_factory=list)
    invitation_outbox: list[OutboundInvitationEmail] = field(default_factory=list)
    outbox_path: str = ""

    def _append_outbox_file(self, record: dict[str, str]) -> None:
        cleaned = self.outbox_path.strip()
        if not cleaned:
            return
        target = Path(cleaned)
        target.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, separators=(",", ":")) + "\n"
        fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)

    async def send_verification_email(
        self,
        *,
        to_email: str,
        verification_url: str,
        expires_at: datetime,
    ) -> None:
        """Record the outbound verification message in memory and log a token-free notice."""
        self.outbox.append(
            OutboundVerificationEmail(
                to_email=to_email,
                verification_url=verification_url,
                expires_at=expires_at,
            )
        )
        self._append_outbox_file(
            {
                "kind": "verify_email",
                "to_email": to_email,
                "url": verification_url,
                "expires_at": expires_at.isoformat(),
            }
        )
        logger.info("Verification message recorded by development console email sink.")

    async def send_password_reset_email(
        self,
        *,
        to_email: str,
        reset_url: str,
        expires_at: datetime,
    ) -> None:
        """Record outbound reset message in memory and log a token-free notice."""
        self.reset_outbox.append(
            OutboundPasswordResetEmail(
                to_email=to_email,
                reset_url=reset_url,
                expires_at=expires_at,
            )
        )
        self._append_outbox_file(
            {
                "kind": "reset_password",
                "to_email": to_email,
                "url": reset_url,
                "expires_at": expires_at.isoformat(),
            }
        )
        logger.info("Password reset message recorded by development console email sink.")

    async def send_invitation_email(
        self,
        *,
        to_email: str,
        organization_name: str,
        role_name: str,
        invitation_url: str,
        expires_at: datetime,
    ) -> None:
        """Record outbound invitation message in memory and log a token-free notice."""
        self.invitation_outbox.append(
            OutboundInvitationEmail(
                to_email=to_email,
                organization_name=organization_name,
                role_name=role_name,
                invitation_url=invitation_url,
                expires_at=expires_at,
            )
        )
        self._append_outbox_file(
            {
                "kind": "invitation",
                "to_email": to_email,
                "url": invitation_url,
                "expires_at": expires_at.isoformat(),
            }
        )
        logger.info("Invitation message recorded by development console email sink.")


def _is_public_global_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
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


def _is_non_canonical_numeric_host(host: str) -> bool:
    """Reject decimal/hex/octal/shorthand IPv4 host forms accepted by OS resolvers (SSRF bypass)."""
    labels = host.split(".")
    if not labels:
        return False
    return all(
        re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", lbl) is not None
        for lbl in labels
    )


def _resolve_and_verify_public_dns(host: str, port: int) -> None:
    try:
        infos = socket.getaddrinfo(host, port)
    except socket.gaierror as exc:
        raise EmailDeliveryError("EMAIL_API_URL host could not be resolved.") from exc
    for info in infos:
        addr_raw = str(info[4][0]).split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(addr_raw)
        except ValueError:
            continue
        if not _is_public_global_ip(resolved_ip):
            raise EmailDeliveryError(
                "EMAIL_API_URL resolved to a private, loopback, or metadata IP; blocked."
            )


class _BaseHttpsApiEmailSender:
    """Shared SSRF-checked HTTPS JSON email sender base without duplicated transport logic."""

    _provider_label = "HTTPS email API"

    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        from_address: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        parsed = urlparse(api_url.strip())
        host = (parsed.hostname or "").strip().lower().rstrip(".")
        if parsed.scheme != "https" or not parsed.netloc or not host:
            raise EmailDeliveryError("EMAIL_API_URL must be a valid https:// URL.")
        if parsed.username or parsed.password:
            raise EmailDeliveryError("EMAIL_API_URL must not embed URL credentials.")
        if (
            host in {"localhost", "metadata.google.internal", "metadata.goog", "instance-data"}
            or host.endswith(".local")
            or host.endswith(".internal")
            or host.endswith(".localhost")
        ):
            raise EmailDeliveryError("EMAIL_API_URL internal or metadata hostnames are forbidden.")
        try:
            ip = ipaddress.ip_address(host)
            if not _is_public_global_ip(ip):
                raise EmailDeliveryError("EMAIL_API_URL must target a public routable IP address.")
        except ValueError:
            if _is_non_canonical_numeric_host(host):
                raise EmailDeliveryError(
                    "EMAIL_API_URL must not use non-canonical numeric IPv4 notation."
                ) from None
        cleaned_key = api_key.strip()
        if not cleaned_key or cleaned_key.lower().startswith("replace-with"):
            raise EmailDeliveryError("EMAIL_API_KEY must be configured for HTTPS email delivery.")
        cleaned_from = from_address.strip()
        if "@" not in cleaned_from:
            raise EmailDeliveryError("EMAIL_FROM must be a valid sender email address.")

        self._api_url = api_url.strip()
        self._api_host = host
        self._api_port = parsed.port or 443
        self._api_key = cleaned_key
        self._from_address = cleaned_from
        self._transport = transport

    def _build_headers(self) -> dict[str, str]:
        raise NotImplementedError

    def _build_payload(self, *, to_email: str, subject: str, text_body: str) -> dict[str, Any]:
        raise NotImplementedError

    def _extract_error_name(self, response: httpx.Response) -> str:
        error_name = "unknown"
        try:
            body = response.json()
            if isinstance(body, dict):
                raw_name = body.get("name") or body.get("code")
                if isinstance(raw_name, str) and raw_name.strip():
                    error_name = sanitize_log_token(raw_name)
        except ValueError:
            pass
        return error_name

    def _raise_for_failed_response(self, response: httpx.Response, error_name: str) -> None:
        raise EmailDeliveryError(
            f"{self._provider_label} returned status {response.status_code} ({error_name})."
        )

    async def _post_email(self, *, to_email: str, subject: str, text_body: str) -> None:
        if self._transport is None:
            await asyncio.to_thread(_resolve_and_verify_public_dns, self._api_host, self._api_port)
        payload = self._build_payload(to_email=to_email, subject=subject, text_body=text_body)
        headers = self._build_headers()
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=self._transport) as client:
                response = await client.post(
                    self._api_url,
                    json=payload,
                    headers=headers,
                    follow_redirects=False,
                )
            if response.status_code >= 300:
                error_name = self._extract_error_name(response)
                logger.warning(
                    "%s rejected request (status=%s, error_name=%s).",
                    self._provider_label,
                    response.status_code,
                    error_name,
                )
                self._raise_for_failed_response(response, error_name)
        except httpx.HTTPError as exc:
            logger.warning(
                "%s transport error (%s).", self._provider_label, type(exc).__name__
            )
            raise EmailDeliveryError(f"{self._provider_label} request failed.") from exc

    async def send_verification_email(
        self,
        *,
        to_email: str,
        verification_url: str,
        expires_at: datetime,
    ) -> None:
        """Dispatch verification link via HTTPS POST without logging tokens or credentials."""
        await self._post_email(
            to_email=to_email,
            subject="Verify your CONVORA AI account",
            text_body=(
                "Verify your CONVORA AI account using this link "
                f"(valid until {expires_at.isoformat()}): {verification_url}"
            ),
        )
        logger.info("Verification email accepted by %s.", self._provider_label)

    async def send_password_reset_email(
        self,
        *,
        to_email: str,
        reset_url: str,
        expires_at: datetime,
    ) -> None:
        """Dispatch password reset link via HTTPS POST without logging tokens or credentials."""
        await self._post_email(
            to_email=to_email,
            subject="Reset your CONVORA AI password",
            text_body=(
                "Reset your CONVORA AI password using this single-use link "
                f"(valid until {expires_at.isoformat()}): {reset_url}"
            ),
        )
        logger.info("Password reset email accepted by %s.", self._provider_label)

    async def send_invitation_email(
        self,
        *,
        to_email: str,
        organization_name: str,
        role_name: str,
        invitation_url: str,
        expires_at: datetime,
    ) -> None:
        """Dispatch organization invitation link via HTTPS POST without logging tokens."""
        await self._post_email(
            to_email=to_email,
            subject=f"You are invited to join {organization_name} on CONVORA AI",
            text_body=(
                f"Accept your {role_name} invitation to {organization_name} "
                f"(valid until {expires_at.isoformat()}): {invitation_url}"
            ),
        )
        logger.info("Invitation email accepted by %s.", self._provider_label)


class HttpsEmailSender(_BaseHttpsApiEmailSender):
    """Bearer-authenticated HTTPS API email transport (Resend-compatible)."""

    _provider_label = "HTTPS email API"

    def _build_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

    def _build_payload(self, *, to_email: str, subject: str, text_body: str) -> dict[str, Any]:
        return {
            "from": self._from_address,
            "to": [to_email],
            "subject": subject,
            "text": text_body,
        }

    def _raise_for_failed_response(self, response: httpx.Response, error_name: str) -> None:
        msg = f"HTTPS email API returned status {response.status_code} ({error_name})."
        if response.status_code == 403 and (
            error_name == "validation_error"
            or self._from_address.lower().endswith("@resend.dev")
        ):
            raise EmailSandboxRestrictedError(msg)
        raise EmailDeliveryError(msg)


DEFAULT_BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"


class BrevoEmailSender(_BaseHttpsApiEmailSender):
    """Brevo Transactional v3 HTTPS API email transport."""

    _provider_label = "Brevo email API"

    def __init__(
        self,
        *,
        api_url: str = "",
        api_key: str,
        from_address: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        resolved_url = api_url.strip() or DEFAULT_BREVO_API_URL
        super().__init__(
            api_url=resolved_url,
            api_key=api_key,
            from_address=from_address,
            transport=transport,
        )
        parsed_name, parsed_email = parseaddr(self._from_address)
        cleaned_email = parsed_email.strip()
        if "@" not in cleaned_email or any(ch.isspace() for ch in cleaned_email):
            raise EmailDeliveryError("EMAIL_FROM must contain a valid sender email address.")
        self._sender_obj: dict[str, str] = {"email": cleaned_email}
        cleaned_name = parsed_name.strip()
        if cleaned_name:
            self._sender_obj["name"] = cleaned_name

    def _build_headers(self) -> dict[str, str]:
        return {
            "api-key": self._api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _build_payload(self, *, to_email: str, subject: str, text_body: str) -> dict[str, Any]:
        return {
            "sender": dict(self._sender_obj),
            "to": [{"email": to_email}],
            "subject": subject,
            "textContent": text_body,
        }


def build_email_sender(settings: Settings) -> EmailSender:
    """Construct the active EmailSender; console sink is forbidden outside local/test."""
    transport = settings.email_transport.strip().lower()
    if transport == "https":
        return HttpsEmailSender(
            api_url=settings.email_api_url,
            api_key=settings.email_api_key.get_secret_value(),
            from_address=settings.email_from,
        )
    if transport == "brevo":
        return BrevoEmailSender(
            api_url=settings.email_api_url,
            api_key=settings.email_api_key.get_secret_value(),
            from_address=settings.email_from,
        )
    if transport == "console":
        if not settings.is_local_or_test:
            raise EmailDeliveryError(
                "Console email sink cannot be used outside local/test environments."
            )
        return ConsoleEmailSink(outbox_path=settings.email_console_outbox_path)
    raise EmailDeliveryError(f"Unsupported EMAIL_TRANSPORT '{settings.email_transport}'.")
