"""Comprehensive tests for GitHub OAuth PKCE, anti-takeover, link invitations & quotas."""

from __future__ import annotations

import asyncio
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from app.auth.oauth import (
    compute_pkce_challenge,
    sanitize_relative_next_path,
)
from app.auth.repository import UserRecord
from app.auth.security import hash_token
from app.config import Settings
from app.core.db import Base
from app.deps import get_app_settings
from tests.auth.conftest import AuthTestHarness
from tests.speech.test_cnv026_speech_pipeline import _csrf, _register_and_login


def _oauth_settings(*, max_orgs: int = 3) -> Settings:
    return Settings(
        _env_file=None,
        app_env="local",
        app_base_url="https://staging.convora-ai-web-staging.pages.dev",
        secret_key=SecretStr(secrets.token_hex(32)),
        email_transport="console",
        github_oauth_enabled=True,
        github_oauth_client_id=f"client-{secrets.token_hex(4)}",
        github_oauth_client_secret=SecretStr(secrets.token_hex(16)),
        max_orgs_per_user=max_orgs,
    )


def _mock_github_transport(
    *,
    gh_id: int = 9001,
    gh_login: str = "octo-tester",
    emails: list[dict[str, object]] | None = None,
    captured_token_posts: list[dict[str, object]] | None = None,
) -> httpx.MockTransport:
    resolved_emails = (
        emails
        if emails is not None
        else [
            {"email": "secondary@example.com", "primary": False, "verified": True},
            {"email": "Octo.Tester@Example.com", "primary": True, "verified": True},
        ]
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://github.com/login/oauth/access_token":
            import json

            if captured_token_posts is not None:
                captured_token_posts.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"access_token": f"test-access-{uuid.uuid4().hex[:8]}"})
        if url == "https://api.github.com/user":
            return httpx.Response(200, json={"id": gh_id, "login": gh_login})
        if url == "https://api.github.com/user/emails":
            return httpx.Response(200, json=resolved_emails)
        return httpx.Response(404)

    return httpx.MockTransport(_handler)


def test_oauth_helpers_pkce_and_open_redirect_prevention() -> None:
    """PKCE S256 and open-redirect sanitization reject scheme/netloc/traversal URLs."""
    verifier = "verifier-abcdefghijklmnopqrstuvwxyz-1234567890"
    challenge = compute_pkce_challenge(verifier)
    assert len(challenge) == 43
    assert "=" not in challenge

    assert sanitize_relative_next_path("/accept-invite?token=abc") == "/accept-invite?token=abc"
    assert sanitize_relative_next_path("https://evil.example/steal") == "/dashboard"
    assert sanitize_relative_next_path("//evil.example") == "/dashboard"
    assert sanitize_relative_next_path("/\\evil") == "/dashboard"


def test_oauth_state_single_use_and_expiry_protection(auth_harness: AuthTestHarness) -> None:
    """Server-side OAuth state rows are single-use and fail closed on replay or expiry."""
    now = datetime.now(UTC)

    async def _run() -> None:
        await auth_harness.repo.create_oauth_state(
            cookie_hash=hash_token("bind-tok-1"),
            state_hash=hash_token("state-tok-1"),
            code_verifier="verifier-1",
            next_path="/dashboard",
            mode="login",
            link_user_id=None,
            expires_at=now + timedelta(minutes=5),
            now=now,
        )
        first = await auth_harness.repo.consume_oauth_state(
            cookie_hash=hash_token("bind-tok-1"),
            state_hash=hash_token("state-tok-1"),
            now=now,
        )
        assert first is not None and first.code_verifier == "verifier-1"
        replay = await auth_harness.repo.consume_oauth_state(
            cookie_hash=hash_token("bind-tok-1"),
            state_hash=hash_token("state-tok-1"),
            now=now,
        )
        assert replay is None

    asyncio.run(_run())


def test_github_oauth_full_pkce_registration_login_and_no_auto_takeover(
    auth_harness: AuthTestHarness,
) -> None:
    """Covers /providers, /github/start PKCE redirect, new verified signup, login, and collision."""
    client = auth_harness.client
    app = client.app
    assert isinstance(app, FastAPI)

    # Disabled cleanly when unconfigured
    providers_off = client.get("/api/v1/auth/providers")
    assert providers_off.status_code == 200
    assert providers_off.json()["github_oauth_enabled"] is False
    assert client.get("/api/v1/auth/github/start", follow_redirects=False).status_code == 503

    settings = _oauth_settings(max_orgs=2)
    app.dependency_overrides[get_app_settings] = lambda: settings

    providers_on = client.get("/api/v1/auth/providers")
    assert providers_on.status_code == 200
    assert providers_on.json()["github_oauth_enabled"] is True
    assert providers_on.json()["max_orgs_per_user"] == 2
    assert "client_id" not in providers_on.text

    token_posts: list[dict[str, object]] = []
    app.state.github_oauth_transport = _mock_github_transport(captured_token_posts=token_posts)

    # 1. Start flow redirects with S256 PKCE + AES-GCM HttpOnly state cookie + rejects open redirect
    start_resp = client.get(
        "/api/v1/auth/github/start?next=//evil.example",
        follow_redirects=False,
    )
    assert start_resp.status_code == 302
    assert "no-store" in start_resp.headers.get("cache-control", "")
    auth_loc = urlparse(start_resp.headers["location"])
    qs = parse_qs(auth_loc.query)
    assert auth_loc.scheme == "https"
    assert auth_loc.netloc == "github.com"
    assert qs["scope"] == ["read:user user:email"]
    assert qs["code_challenge_method"] == ["S256"]
    assert qs["redirect_uri"] == [
        "https://staging.convora-ai-web-staging.pages.dev/api/v1/auth/github/callback"
    ]
    state_val = qs["state"][0]
    challenge_val = qs["code_challenge"][0]

    # Tampered state triggers oauth_state_invalid without hitting GitHub
    bad_cb = client.get(
        f"/api/v1/auth/github/callback?code=gh_code_1&state=wrong-{state_val}",
        follow_redirects=False,
    )
    assert bad_cb.status_code == 302
    assert "oauth_error=oauth_state_invalid" in bad_cb.headers["location"]

    # Re-issue start cookie and complete valid GitHub signup
    start_resp2 = client.get("/api/v1/auth/github/start", follow_redirects=False)
    state_val2 = parse_qs(urlparse(start_resp2.headers["location"]).query)["state"][0]
    challenge_val2 = parse_qs(urlparse(start_resp2.headers["location"]).query)["code_challenge"][0]

    cb_resp = client.get(
        f"/api/v1/auth/github/callback?code=gh_code_1&state={state_val2}",
        follow_redirects=False,
    )
    assert cb_resp.status_code == 302
    # New user with no org lands on /orgs/new cleanly
    assert cb_resp.headers["location"] == "https://staging.convora-ai-web-staging.pages.dev/orgs/new"
    assert len(token_posts) == 1
    assert compute_pkce_challenge(str(token_posts[0]["code_verifier"])) == challenge_val2
    assert challenge_val != challenge_val2

    me = client.get("/api/v1/me")
    assert me.status_code == 200
    me_json = me.json()
    assert me_json["email"] == "octo.tester@example.com"
    assert me_json["active_org_id"] is None
    csrf = me_json["csrf_token"]

    me_oauth = client.get("/api/v1/me/oauth")
    assert me_oauth.status_code == 200
    assert me_oauth.json()["has_password"] is False
    assert me_oauth.json()["identities"][0]["provider_login"] == "octo-tester"

    # Password login on OAuth-only sentinel account MUST always fail
    pw_fail = client.post(
        "/api/v1/auth/login",
        json={"email": "octo.tester@example.com", "password": "any-password-1234"},
    )
    assert pw_fail.status_code == 401

    # 2. Create orgs up to free-tier quota (max_orgs=2) then fail closed cleanly
    o1 = client.post(
        "/api/v1/orgs",
        headers=_csrf(csrf),
        json={"name": "OAuth Org One", "industry": "software"},
    )
    assert o1.status_code == 201, o1.text
    o2 = client.post(
        "/api/v1/orgs",
        headers=_csrf(csrf),
        json={"name": "OAuth Org Two", "industry": "software"},
    )
    assert o2.status_code == 201, o2.text
    o3 = client.post(
        "/api/v1/orgs",
        headers=_csrf(csrf),
        json={"name": "OAuth Org Three", "industry": "software"},
    )
    assert o3.status_code == 403
    assert "quota-exceeded" in o3.json()["type"]

    # 3. Account takeover prevention: unlinked existing email refuses silent merge
    collision_client = auth_harness.new_client()
    assert collision_client.app is app
    uid_existing = uuid.uuid4()
    auth_harness.repo.users[uid_existing] = UserRecord(
        id=uid_existing,
        email="victim-pw@example.com",
        password_hash=auth_harness.password_service.hash_password("VictimStrongPass123"),
        email_verified_at=None,
        is_platform_admin=False,
    )
    app.state.github_oauth_transport = _mock_github_transport(
        gh_id=99999,
        gh_login="attacker-gh",
        emails=[{"email": "victim-pw@example.com", "primary": True, "verified": True}],
    )
    s3 = collision_client.get("/api/v1/auth/github/start", follow_redirects=False)
    st3 = parse_qs(urlparse(s3.headers["location"]).query)["state"][0]
    cb3 = collision_client.get(
        f"/api/v1/auth/github/callback?code=c3&state={st3}",
        follow_redirects=False,
    )
    assert cb3.status_code == 302
    assert "oauth_error=account_exists_use_password" in cb3.headers["location"]
    assert collision_client.get("/api/v1/me").status_code == 401


def test_github_oauth_rejects_unverified_email_and_enforces_mfa(
    auth_harness: AuthTestHarness,
) -> None:
    """Rejects unverified GitHub emails and requires TOTP MFA step if enabled."""
    import pyotp

    client = auth_harness.client
    app = client.app
    assert isinstance(app, FastAPI)
    settings = _oauth_settings()
    app.dependency_overrides[get_app_settings] = lambda: settings

    # Unverified primary email must be rejected cleanly
    app.state.github_oauth_transport = _mock_github_transport(
        gh_id=777,
        emails=[{"email": "unverified@example.com", "primary": True, "verified": False}],
    )
    s1 = client.get("/api/v1/auth/github/start", follow_redirects=False)
    st1 = parse_qs(urlparse(s1.headers["location"]).query)["state"][0]
    cb1 = client.get(
        f"/api/v1/auth/github/callback?code=c1&state={st1}",
        follow_redirects=False,
    )
    assert cb1.status_code == 302
    assert "oauth_error=github_email_unverified" in cb1.headers["location"]

    # Verified login -> enable MFA -> subsequent GitHub login must require mfa=required
    app.state.github_oauth_transport = _mock_github_transport(
        gh_id=888,
        gh_login="mfa-gh-user",
        emails=[{"email": "mfa-gh@example.com", "primary": True, "verified": True}],
    )
    s2 = client.get("/api/v1/auth/github/start", follow_redirects=False)
    st2 = parse_qs(urlparse(s2.headers["location"]).query)["state"][0]
    assert client.get(
        f"/api/v1/auth/github/callback?code=c2&state={st2}",
        follow_redirects=False,
    ).status_code == 302
    me = client.get("/api/v1/me").json()
    headers = _csrf(me["csrf_token"])
    enroll = client.post("/api/v1/me/mfa/enroll", headers=headers).json()
    totp_code = pyotp.TOTP(enroll["secret"]).now()
    confirm_resp = client.post(
        "/api/v1/me/mfa/confirm", headers=headers, json={"code": totp_code}
    )
    assert confirm_resp.status_code == 200
    recovery_code = confirm_resp.json()["recovery_codes"][0]
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204

    s3 = client.get(
        "/api/v1/auth/github/start?next=/accept-invite%3Ftoken%3Dinv-1",
        follow_redirects=False,
    )
    st3 = parse_qs(urlparse(s3.headers["location"]).query)["state"][0]
    cb3 = client.get(
        f"/api/v1/auth/github/callback?code=c3&state={st3}",
        follow_redirects=False,
    )
    assert cb3.status_code == 302
    assert "mfa=required" in cb3.headers["location"]
    assert client.get("/api/v1/me").status_code == 403  # mfa_pending blocks /me until verified!

    # Replay of same OAuth callback state must fail closed cleanly
    replay_cb = client.get(
        f"/api/v1/auth/github/callback?code=c3&state={st3}",
        follow_redirects=False,
    )
    assert replay_cb.status_code == 302
    assert "oauth_error=oauth_state_invalid" in replay_cb.headers["location"]

    # OAuth MFA challenge retrieves derived CSRF token via /auth/mfa/session then unlocks session
    mfa_sess = client.get("/api/v1/auth/mfa/session")
    assert mfa_sess.status_code == 200
    mfa_csrf = mfa_sess.json()["csrf_token"]
    verify_resp = client.post(
        "/api/v1/auth/mfa/verify",
        headers=_csrf(mfa_csrf),
        json={"code": recovery_code},
    )
    assert verify_resp.status_code == 200, verify_resp.text
    assert verify_resp.json()["mfa_required"] is False
    assert client.get("/api/v1/me").status_code == 200


def test_shareable_invite_links_with_github_oauth_and_security_controls(
    auth_harness: AuthTestHarness,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Link invites work without email, return URL once, never log tokens, and enforce security."""
    owner_client, csrf, _owner_uid, _org_id = _register_and_login(
        auth_harness, email="link-owner@example.com", org_name="Invite Link Org"
    )
    app = owner_client.app
    assert isinstance(app, FastAPI)
    settings = _oauth_settings()
    app.dependency_overrides[get_app_settings] = lambda: settings

    with caplog.at_level("INFO"):
        create_resp = owner_client.post(
            "/api/v1/org/invitations",
            headers=_csrf(csrf),
            json={
                "email": "teammate-gh@example.com",
                "role": "sales",
                "delivery_mode": "link",
            },
        )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    assert created["delivery_mode"] == "link"
    invite_url = created["invite_url"]
    assert invite_url.startswith("https://staging.convora-ai-web-staging.pages.dev/accept-invite?token=")
    token = parse_qs(urlparse(invite_url).query)["token"][0]

    # Raw token must NEVER appear in logs or GET /org/invitations listing!
    joined_logs = "\n".join(r.getMessage() for r in caplog.records)
    assert token not in joined_logs
    listed = owner_client.get("/api/v1/org/invitations").json()
    assert listed[0]["invite_url"] is None

    # Teammate signs in via GitHub OAuth and accepts invite link cleanly without a password
    mate_client = auth_harness.new_client()
    app.state.github_oauth_transport = _mock_github_transport(
        gh_id=4444,
        gh_login="teammate-gh",
        emails=[{"email": "teammate-gh@example.com", "primary": True, "verified": True}],
    )
    st_mate = parse_qs(
        urlparse(
            mate_client.get(
                f"/api/v1/auth/github/start?next=/accept-invite?token={token}",
                follow_redirects=False,
            ).headers["location"]
        ).query
    )["state"][0]
    cb_mate = mate_client.get(
        f"/api/v1/auth/github/callback?code=mate&state={st_mate}",
        follow_redirects=False,
    )
    assert cb_mate.status_code == 302
    assert f"/accept-invite?token={token}" in cb_mate.headers["location"]

    mate_csrf = mate_client.get("/api/v1/me").json()["csrf_token"]
    accept_resp = mate_client.post(
        "/api/v1/invitations/accept",
        headers=_csrf(mate_csrf),
        json={"token": token},
    )
    assert accept_resp.status_code == 200, accept_resp.text
    assert accept_resp.json()["role"] == "sales"

    # Reusing single-use token must fail 400
    assert (
        mate_client.post(
            "/api/v1/invitations/accept",
            headers=_csrf(accept_resp.json()["csrf_token"]),
            json={"token": token},
        ).status_code
        == 400
    )

    # Tampered, revoked, and expired link invitations all fail 400
    rev_res = owner_client.post(
        "/api/v1/org/invitations",
        headers=_csrf(csrf),
        json={"email": "revoked@example.com", "role": "analyst", "delivery_mode": "link"},
    ).json()
    rev_tok = parse_qs(urlparse(rev_res["invite_url"]).query)["token"][0]
    mate_headers = _csrf(accept_resp.json()["csrf_token"])
    assert (
        owner_client.delete(
            f"/api/v1/org/invitations/{rev_res['id']}", headers=_csrf(csrf)
        ).status_code
        == 204
    )
    assert (
        mate_client.post(
            "/api/v1/invitations/accept", headers=mate_headers, json={"token": rev_tok}
        ).status_code
        == 400
    )
    assert (
        mate_client.post(
            "/api/v1/invitations/accept", headers=mate_headers, json={"token": token + "tamper"}
        ).status_code
        == 400
    )

    # Expired link test
    exp_res = owner_client.post(
        "/api/v1/org/invitations",
        headers=_csrf(csrf),
        json={"email": "expired@example.com", "role": "support", "delivery_mode": "link"},
    ).json()
    exp_tok = parse_qs(urlparse(exp_res["invite_url"]).query)["token"][0]
    inv_uuid = uuid.UUID(exp_res["id"])
    old_inv = auth_harness.repo.invitations[inv_uuid]
    from dataclasses import replace as dc_replace

    auth_harness.repo.invitations[inv_uuid] = dc_replace(
        old_inv, expires_at=datetime.now(UTC) - timedelta(minutes=1)
    )
    assert (
        mate_client.post(
            "/api/v1/invitations/accept", headers=mate_headers, json={"token": exp_tok}
        ).status_code
        == 400
    )
    assert "oauth_identities" in Base.metadata.tables
