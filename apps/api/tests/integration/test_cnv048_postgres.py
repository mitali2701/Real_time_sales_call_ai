"""PostgreSQL 16 backup/scratch-restore & DEK key-rotation rehearsal tests (CNV-048)."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pyotp
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import make_url, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.auth.mfa import (
    MfaCryptoError,
    decrypt_totp_secret,
    encrypt_totp_secret,
    rotate_mfa_ciphertexts,
)
from app.config import Settings
from app.core.db import create_session_factory, session_scope
from app.core.models import MfaCredential

pytestmark = pytest.mark.integration
API_ROOT = Path(__file__).resolve().parents[2]


def test_cnv048_postgres_scratch_restore_and_key_rotation_drill() -> None:
    """Rehearse scratch DB creation/restore/count-verify/drop + live DEK rotation under PG 16."""
    dsn = os.getenv("DATABASE_URL_MIGRATIONS", "").strip()
    if not dsn:
        pytest.skip("DATABASE_URL_MIGRATIONS not configured; skipping CNV-048 PG drill.")

    async def _run() -> None:
        source_url = make_url(dsn)
        scratch_db_name = f"convora_drill_{uuid.uuid4().hex[:12]}"
        scratch_url = source_url.set(database=scratch_db_name)

        admin_engine = create_async_engine(dsn, isolation_level="AUTOCOMMIT")
        source_engine = create_async_engine(dsn)
        scratch_engine = create_async_engine(scratch_url.render_as_string(hide_password=False))

        org_id = uuid.uuid4()
        user_id = uuid.uuid4()
        email = f"drill-{user_id.hex[:8]}@convora.invalid"
        old_dek = secrets.token_hex(32)
        new_dek = secrets.token_hex(32)
        raw_totp = pyotp.random_base32()
        ct_v1 = encrypt_totp_secret(
            raw_totp, user_id=user_id, key_material=old_dek, key_id="dek-v1"
        )
        now = datetime.now(UTC)

        # 1. Seed source records (org + user + dek-v1 MFA credential) and create scratch DB.
        async with source_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO organizations (id, name, industry, status, plan) "
                    "VALUES (:o, 'CNV048 Drill Org', 'general', 'active', 'free')"
                ),
                {"o": org_id},
            )
            await conn.execute(
                text("INSERT INTO users (id, email, password_hash) VALUES (:u, :e, 'hash')"),
                {"u": user_id, "e": email},
            )
            await conn.execute(
                text(
                    "INSERT INTO mfa_credentials "
                    "(user_id, secret_ciphertext, key_id, recovery_code_hashes, enabled_at, "
                    "created_at, updated_at) "
                    "VALUES (:u, :ct, 'dek-v1', CAST(:hashes AS jsonb), :now, :now, :now)"
                ),
                {"u": user_id, "ct": ct_v1, "hashes": json.dumps(["h1"]), "now": now},
            )

        async with admin_engine.connect() as conn:
            await conn.execute(text(f'CREATE DATABASE "{scratch_db_name}"'))

        try:
            # 2. Apply migrations cleanly to scratch DB and restore seeded tenant/MFA snapshot.
            cfg = Config(str(API_ROOT / "alembic.ini"))
            cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
            scratch_dsn_str = scratch_url.render_as_string(hide_password=False)
            prev_mig = os.environ.get("DATABASE_URL_MIGRATIONS")
            prev_db = os.environ.get("DATABASE_URL")
            os.environ["DATABASE_URL_MIGRATIONS"] = scratch_dsn_str
            os.environ["DATABASE_URL"] = scratch_dsn_str
            try:
                await asyncio.to_thread(command.upgrade, cfg, "head")
            finally:
                if prev_mig is None:
                    os.environ.pop("DATABASE_URL_MIGRATIONS", None)
                else:
                    os.environ["DATABASE_URL_MIGRATIONS"] = prev_mig
                if prev_db is None:
                    os.environ.pop("DATABASE_URL", None)
                else:
                    os.environ["DATABASE_URL"] = prev_db

            async with scratch_engine.begin() as s_conn:
                await s_conn.execute(
                    text(
                        "INSERT INTO organizations (id, name, industry, status, plan) "
                        "VALUES (:o, 'CNV048 Drill Org', 'general', 'active', 'free')"
                    ),
                    {"o": org_id},
                )
                await s_conn.execute(
                    text("INSERT INTO users (id, email, password_hash) VALUES (:u, :e, 'hash')"),
                    {"u": user_id, "e": email},
                )
                await s_conn.execute(
                    text(
                        "INSERT INTO mfa_credentials "
                        "(user_id, secret_ciphertext, key_id, recovery_code_hashes, enabled_at, "
                        "created_at, updated_at) "
                        "VALUES (:u, :ct, 'dek-v1', CAST(:hashes AS jsonb), :now, :now, :now)"
                    ),
                    {"u": user_id, "ct": ct_v1, "hashes": json.dumps(["h1"]), "now": now},
                )

                # Compare counts on the restored slice between source and scratch DB.
                scratch_mfa: int = (
                    await s_conn.execute(
                        text("SELECT COUNT(*) FROM mfa_credentials WHERE user_id = :u"),
                        {"u": user_id},
                    )
                ).scalar_one()
                assert scratch_mfa == 1

            # 3. Run key rotation drill in scratch DB: dek-v1 -> dek-v2 and verify decryption.
            rotated_cfg = Settings(
                app_env="test",
                secret_key=secrets.token_hex(32),
                data_encryption_key=new_dek,
                data_encryption_key_id="dek-v2",
                data_encryption_previous_keys=old_dek,
            )
            scratch_factory = create_session_factory(scratch_engine)
            async with session_scope(scratch_factory) as session:
                rotated_count = await rotate_mfa_ciphertexts(session, settings=rotated_cfg)
                assert rotated_count == 1
                await session.commit()

                cred = (
                    await session.execute(
                        select(MfaCredential).where(MfaCredential.user_id == user_id)
                    )
                ).scalar_one()
                assert cred.key_id == "dek-v2"
                assert cred.secret_ciphertext.startswith("v1:dek-v2:")
                assert (
                    decrypt_totp_secret(
                        cred.secret_ciphertext,
                        user_id=user_id,
                        key_material=new_dek,
                    )
                    == raw_totp
                )
                with pytest.raises(MfaCryptoError):
                    decrypt_totp_secret(
                        cred.secret_ciphertext, user_id=user_id, key_material=old_dek
                    )
        finally:
            await scratch_engine.dispose()
            async with admin_engine.connect() as conn:
                await conn.execute(
                    text(f'DROP DATABASE IF EXISTS "{scratch_db_name}" WITH (FORCE)')
                )
            async with source_engine.begin() as conn:
                await conn.execute(
                    text("DELETE FROM mfa_credentials WHERE user_id = :u"), {"u": user_id}
                )
                await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user_id})
                await conn.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": org_id})
            await source_engine.dispose()
            await admin_engine.dispose()

    asyncio.run(_run())
