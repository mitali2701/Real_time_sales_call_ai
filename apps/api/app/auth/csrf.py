"""CSRF double-submit/session token, Origin, and Fetch-Metadata checks (Section 12.2)."""

from __future__ import annotations

import secrets
from urllib.parse import urlparse

from fastapi import Request

from app.auth.security import hash_token
from app.config import Settings
from app.errors import ProblemError

_ALLOWED_FETCH_SITES = {"same-origin", "same-site", "none"}


def _origin_of(url_value: str) -> str | None:
    parsed = urlparse(url_value.strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _forbidden(detail: str) -> ProblemError:
    return ProblemError(
        status=403,
        title="CSRF verification failed",
        detail=detail,
        problem_type="csrf-failed",
    )


def verify_csrf_and_origin(
    request: Request,
    *,
    expected_csrf_hash: str,
    settings: Settings,
) -> None:
    """Reject state-changing authenticated requests lacking valid CSRF token or trusted origin."""
    fetch_site = request.headers.get("Sec-Fetch-Site", "").strip().lower()
    if fetch_site and fetch_site not in _ALLOWED_FETCH_SITES:
        raise _forbidden("Cross-site state-changing request rejected.")

    request_origin = f"{request.url.scheme.lower()}://{request.url.netloc.lower()}"
    trusted_origins = {o.lower() for o in settings.cors_origins} | {request_origin}

    origin_header = request.headers.get("Origin", "").strip()
    if origin_header:
        normalized_origin = _origin_of(origin_header)
        if normalized_origin is None or normalized_origin not in trusted_origins:
            raise _forbidden("Untrusted request Origin.")
    else:
        referer_header = request.headers.get("Referer", "").strip()
        if referer_header:
            referer_origin = _origin_of(referer_header)
            if referer_origin is None or referer_origin not in trusted_origins:
                raise _forbidden("Untrusted request Referer origin.")

    presented_csrf = request.headers.get("X-CSRF-Token", "").strip()
    if not presented_csrf:
        raise _forbidden("Missing CSRF token.")

    if not secrets.compare_digest(hash_token(presented_csrf), expected_csrf_hash):
        raise _forbidden("Invalid CSRF token.")
