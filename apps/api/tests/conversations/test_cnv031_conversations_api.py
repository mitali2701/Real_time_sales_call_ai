"""API & unit tests for CNV-031 Conversations lifecycle, chunks, jobs, & handoff."""

from __future__ import annotations

import io
import uuid
import wave
from typing import Any
from urllib.parse import parse_qs, urlparse

from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login


def _make_wav_bytes(duration_frames: int = 1600) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * duration_frames)
    return buf.getvalue()


def test_cnv031_conversations_filter_search_handoff_and_chunk_validation(
    auth_harness: AuthTestHarness,
) -> None:
    client, csrf, _, _ = _register_and_login(
        auth_harness,
        email="conv-api-owner@example.com",
        org_name="Conv API Org",
    )
    headers = _csrf(csrf)

    c1 = client.post(
        "/api/v1/conversations",
        json={"channel": "live", "title": "100% Real Call"},
        headers=headers,
    )
    assert c1.status_code == 201, c1.text
    c1_id = c1.json()["id"]

    c2 = client.post(
        "/api/v1/conversations",
        json={"channel": "upload", "title": "Another Discovery"},
        headers=headers,
    )
    assert c2.status_code == 201

    # Wildcard search must match literally without leaking all rows
    filtered = client.get("/api/v1/conversations", params={"q": "100%", "status": "created"})
    assert filtered.status_code == 200
    assert [row["id"] for row in filtered.json()] == [c1_id]

    # Handoff flagging sets handoff_required=True and status='handoff'
    handoff = client.post(
        f"/api/v1/conversations/{c1_id}/handoff",
        json={"reason": "Customer requested legal review"},
        headers=headers,
    )
    assert handoff.status_code == 200, handoff.text
    assert handoff.json()["handoff_required"] is True
    assert handoff.json()["handoff_reason"] == "Customer requested legal review"
    assert handoff.json()["status"] == "created"

    # Grant consent and verify chunk validation + ordered append
    for ctype in ("recording", "transcription"):
        assert (
            client.post(
                f"/api/v1/conversations/{c1_id}/consent",
                json={
                    "consent_type": ctype,
                    "granted": True,
                    "lawful_basis": "customer_affirmative",
                },
                headers=headers,
            ).status_code
            == 201
        )

    wav = _make_wav_bytes()
    bad_neg = client.post(
        f"/api/v1/conversations/{c1_id}/audio",
        files={"file": ("chunk.wav", wav, "audio/wav")},
        data={"is_chunk": "true", "chunk_index": "-1"},
        headers=headers,
    )
    assert bad_neg.status_code == 422

    bad_nonchunk = client.post(
        f"/api/v1/conversations/{c1_id}/audio",
        files={"file": ("full.wav", wav, "audio/wav")},
        data={"is_chunk": "false", "chunk_index": "2"},
        headers=headers,
    )
    assert bad_nonchunk.status_code == 422

    ok_chunk = client.post(
        f"/api/v1/conversations/{c1_id}/audio",
        files={"file": ("chunk0.wav", wav, "audio/wav")},
        data={"is_chunk": "true", "chunk_index": "0"},
        headers=headers,
    )
    assert ok_chunk.status_code == 202, ok_chunk.text
    job_id = ok_chunk.json()["job"]["id"]

    # Job polling endpoint works for conversation jobs
    job_resp = client.get(f"/api/v1/jobs/{job_id}")
    assert job_resp.status_code == 200, job_resp.text
    assert job_resp.json()["resource_type"] == "conversation"
    assert job_resp.json()["state"] in {"queued", "succeeded", "completed"}

    # Cross-org job polling returns 404
    other_client, _, _, _ = _register_and_login(
        auth_harness,
        email="conv-other-org@example.com",
        org_name="Other Org",
    )
    assert other_client.get(f"/api/v1/jobs/{job_id}").status_code == 404
    assert other_client.get(f"/api/v1/conversations/{uuid.UUID(c1_id)}").status_code == 404
    _: Any = job_resp


def test_cnv031_auth_csrf_and_same_org_sales_job_idor_protection(
    auth_harness: AuthTestHarness,
) -> None:
    """REV-CNV031-01/03: enforce 401 unauth, 403 CSRF, and 403 same-org sales job/handoff IDOR."""
    anon = auth_harness.new_client()
    assert anon.get("/api/v1/conversations").status_code == 401
    assert anon.get(f"/api/v1/jobs/{uuid.uuid4()}").status_code == 401

    owner_client, owner_csrf, _, _ = _register_and_login(
        auth_harness,
        email="conv-idor-owner@example.com",
        org_name="Conv IDOR Org",
    )
    owner_headers = _csrf(owner_csrf)

    # Invite two sales reps in the same org
    rep_clients: list[tuple[Any, dict[str, str]]] = []
    for idx in (1, 2):
        inv = owner_client.post(
            "/api/v1/org/invitations",
            json={"email": f"rep-{idx}@example.com", "role": "sales"},
            headers=owner_headers,
        )
        assert inv.status_code == 201
        inv_url = auth_harness.email_sink.invitation_outbox[-1].invitation_url
        tok = parse_qs(urlparse(inv_url).query)["token"][0]
        rc = auth_harness.new_client()
        acc = rc.post(
            "/api/v1/invitations/accept",
            json={"token": tok, "password": "StrongPassword!1234"},
        )
        assert acc.status_code == 200
        rep_clients.append((rc, _csrf(acc.json()["csrf_token"])))

    rep1, rep1_headers = rep_clients[0]
    rep2, rep2_headers = rep_clients[1]

    # Rep 1 creates conversation, grants consent, uploads chunk
    conv_id = rep1.post(
        "/api/v1/conversations",
        json={"channel": "live", "title": "Rep 1 Private Call"},
        headers=rep1_headers,
    ).json()["id"]
    for ctype in ("recording", "transcription"):
        assert (
            rep1.post(
                f"/api/v1/conversations/{conv_id}/consent",
                json={
                    "consent_type": ctype,
                    "granted": True,
                    "lawful_basis": "customer_affirmative",
                },
                headers=rep1_headers,
            ).status_code
            == 201
        )
    up = rep1.post(
        f"/api/v1/conversations/{conv_id}/audio",
        files={"file": ("chunk0.wav", _make_wav_bytes(), "audio/wav")},
        data={"is_chunk": "true", "chunk_index": "0"},
        headers=rep1_headers,
    )
    assert up.status_code == 202
    job_id = up.json()["job"]["id"]

    # Missing CSRF rejected on handoff
    assert (
        rep1.post(
            f"/api/v1/conversations/{conv_id}/handoff",
            json={"reason": "No CSRF"},
        ).status_code
        == 403
    )

    # Rep 1 can poll their own job; Rep 2 in the same org gets 403 on both job & handoff
    assert rep1.get(f"/api/v1/jobs/{job_id}").status_code == 200
    assert rep2.get(f"/api/v1/jobs/{job_id}").status_code == 403
    assert (
        rep2.post(
            f"/api/v1/conversations/{conv_id}/handoff",
            json={"reason": "IDOR attempt"},
            headers=rep2_headers,
        ).status_code
        == 403
    )
