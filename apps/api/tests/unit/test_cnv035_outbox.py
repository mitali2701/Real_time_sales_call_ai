"""Unit tests for ConsoleEmailSink local/test file outbox (CNV-035)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.auth.email import ConsoleEmailSink, EmailDeliveryError, build_email_sender
from app.config import Settings


def test_console_email_sink_writes_outbox_jsonl_and_blocks_production(tmp_path: Path) -> None:
    """Verify local/test console outbox JSONL capture and fail-closed production check."""
    outbox_file = tmp_path / "outbox" / "emails.jsonl"
    settings = Settings(
        app_env="test",
        secret_key="a" * 32,
        email_transport="console",
        email_console_outbox_path=str(outbox_file),
    )
    sender = build_email_sender(settings)
    assert isinstance(sender, ConsoleEmailSink)

    asyncio.run(
        sender.send_verification_email(
            to_email="e2e@convora.example",
            verification_url="http://127.0.0.1:4173/verify-email?token=abc123",
            expires_at=datetime(2026, 12, 31, tzinfo=UTC),
        )
    )

    lines = outbox_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["kind"] == "verify_email"
    assert parsed["to_email"] == "e2e@convora.example"
    assert parsed["url"].endswith("/verify-email?token=abc123")

    prod_settings = Settings(
        app_env="production",
        secret_key="b" * 32,
        data_encryption_key="0123456789abcdef" * 4,
        email_transport="console",
        email_console_outbox_path=str(outbox_file),
    )
    with pytest.raises(EmailDeliveryError):
        build_email_sender(prod_settings)
