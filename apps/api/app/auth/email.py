"""Email delivery adapter: HTTPS API transport in deployed envs, console sink in local/test."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from urllib.parse import urlparse

import httpx

from app.config import Settings

logger = logging.getLogger("convora.auth.email")


class EmailDeliveryError(Exception):
    """Raised when transactional email configuration or HTTPS delivery fails."""


@dataclass(frozen=True, slots=True)
class OutboundVerificationEmail:
    """In-transit verification message payload delivered to the configured email transport."""

    to_email: str
    verification_url: str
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


@dataclass
class ConsoleEmailSink:
    """Development-only email sink that captures outbound notices without logging secrets."""

    outbox: list[OutboundVerificationEmail] = field(default_factory=list)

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
        logger.info("Verification message recorded by development console email sink.")


class HttpsEmailSender:
    """HTTPS API email transport complying with outbound SMTP port restrictions."""

    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        from_address: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        parsed = urlparse(api_url.strip())
        if parsed.scheme != "https" or not parsed.netloc:
            raise EmailDeliveryError("EMAIL_API_URL must be a valid https:// URL.")
        cleaned_key = api_key.strip()
        if not cleaned_key or cleaned_key.lower().startswith("replace-with"):
            raise EmailDeliveryError("EMAIL_API_KEY must be configured for HTTPS email delivery.")
        cleaned_from = from_address.strip()
        if "@" not in cleaned_from:
            raise EmailDeliveryError("EMAIL_FROM must be a valid sender email address.")

        self._api_url = api_url.strip()
        self._api_key = cleaned_key
        self._from_address = cleaned_from
        self._transport = transport

    async def send_verification_email(
        self,
        *,
        to_email: str,
        verification_url: str,
        expires_at: datetime,
    ) -> None:
        """Dispatch verification link via HTTPS POST with bearer API authentication."""
        payload = {
            "from": self._from_address,
            "to": [to_email],
            "subject": "Verify your CONVORA AI account",
            "text": (
                "Verify your CONVORA AI account using this link "
                f"(valid until {expires_at.isoformat()}): {verification_url}"
            ),
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=self._transport) as client:
                response = await client.post(self._api_url, json=payload, headers=headers)
            if response.status_code >= 400:
                raise EmailDeliveryError(
                    f"HTTPS email API returned status {response.status_code}."
                )
        except httpx.HTTPError as exc:
            raise EmailDeliveryError("HTTPS email API request failed.") from exc
        logger.info("Verification email accepted by HTTPS email provider.")


def build_email_sender(settings: Settings) -> EmailSender:
    """Construct the active EmailSender; console sink is forbidden outside local/test."""
    transport = settings.email_transport.strip().lower()
    if transport == "https":
        return HttpsEmailSender(
            api_url=settings.email_api_url,
            api_key=settings.email_api_key,
            from_address=settings.email_from,
        )
    if transport == "console":
        if not settings.is_local_or_test:
            raise EmailDeliveryError(
                "Console email sink cannot be used outside local/test environments."
            )
        return ConsoleEmailSink()
    raise EmailDeliveryError(f"Unsupported EMAIL_TRANSPORT '{settings.email_transport}'.")
