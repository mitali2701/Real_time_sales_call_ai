"""Unit tests for CNV-048 envelope key rotation, retired-key rejection, and runbook completeness."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pyotp
import pytest

from app.auth.mfa import (
    MfaCryptoError,
    decrypt_totp_secret,
    encrypt_totp_secret,
    reencrypt_totp_secret,
)
from app.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_totp_envelope_key_rotation_and_retirement() -> None:
    """Old ciphertext decrypts under rotated Settings, re-encrypts to dek-v2, then retires v1."""
    user_id = uuid.uuid4()
    old_dek = secrets.token_hex(32)
    new_dek = secrets.token_hex(32)
    secret_b32 = pyotp.random_base32()

    old_ct = encrypt_totp_secret(
        secret_b32,
        user_id=user_id,
        key_material=old_dek,
        key_id="dek-v1",
    )
    assert old_ct.startswith("v1:dek-v1:")

    # Dual-key window: primary is dek-v2, retired dek-v1 is listed in DATA_ENCRYPTION_PREVIOUS_KEYS.
    rotated_settings = Settings(
        app_env="production",
        secret_key=secrets.token_hex(32),
        data_encryption_key=new_dek,
        data_encryption_key_id="dek-v2",
        data_encryption_previous_keys=old_dek,
    )
    assert rotated_settings.parsed_previous_data_encryption_keys == (old_dek,)

    decrypted_during_window = decrypt_totp_secret(
        old_ct,
        user_id=user_id,
        key_material=rotated_settings.validated_data_encryption_key,
        previous_keys=rotated_settings.parsed_previous_data_encryption_keys,
    )
    assert decrypted_during_window == secret_b32

    # Re-encrypt onto dek-v2 (idempotent on second pass).
    new_ct, changed = reencrypt_totp_secret(
        old_ct,
        user_id=user_id,
        current_key_material=rotated_settings.validated_data_encryption_key,
        current_key_id=rotated_settings.data_encryption_key_id,
        previous_keys=rotated_settings.parsed_previous_data_encryption_keys,
    )
    assert changed is True
    assert new_ct.startswith("v1:dek-v2:")
    same_ct, changed_again = reencrypt_totp_secret(
        new_ct,
        user_id=user_id,
        current_key_material=rotated_settings.validated_data_encryption_key,
        current_key_id=rotated_settings.data_encryption_key_id,
        previous_keys=rotated_settings.parsed_previous_data_encryption_keys,
    )
    assert changed_again is False
    assert same_ct == new_ct

    # Retire old key: new ciphertext decrypts cleanly; old ciphertext now fails authentication.
    assert (
        decrypt_totp_secret(
            new_ct,
            user_id=user_id,
            key_material=new_dek,
        )
        == secret_b32
    )
    with pytest.raises(MfaCryptoError):
        decrypt_totp_secret(old_ct, user_id=user_id, key_material=new_dek)


def test_previous_encryption_key_rejects_short_material() -> None:
    """Short previous DEK entries fail closed when parsed."""
    cfg = Settings(
        app_env="test",
        data_encryption_key=secrets.token_hex(32),
        data_encryption_previous_keys="too-short",
    )
    with pytest.raises(ValueError, match="at least 32 characters"):
        _ = cfg.parsed_previous_data_encryption_keys


def test_operational_runbooks_exist_and_document_drills() -> None:
    """Verify all M6 operational runbooks and drill evidence docs exist cleanly."""
    _ = datetime.now(UTC)
    for rel in (
        "docs/runbooks/README.md",
        "docs/runbooks/deploy.md",
        "docs/runbooks/rollback.md",
        "docs/runbooks/restore.md",
        "docs/runbooks/key_rotation.md",
        "docs/runbooks/suspend_tenant.md",
        "docs/runbooks/model_outage.md",
        "docs/evidence/CNV-048-drills.md",
    ):
        path = REPO_ROOT / rel
        assert path.exists(), f"Missing runbook/evidence document: {rel}"
        assert path.read_text(encoding="utf-8").strip()
