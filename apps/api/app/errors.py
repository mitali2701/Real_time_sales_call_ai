"""RFC 9457 problem+json error types and handlers."""

from __future__ import annotations

import logging
import re

from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("convora.errors")
_UNSAFE_LOG_CHARS_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def sanitize_log_token(value: object, *, fallback: str = "unknown", max_len: int = 64) -> str:
    """Restrict a correlation or provider identifier to safe single-line ASCII characters."""
    cleaned = _UNSAFE_LOG_CHARS_RE.sub("_", str(value)).strip("_")[:max_len]
    return cleaned or fallback

PROBLEM_MEDIA_TYPE = "application/problem+json"
PROBLEM_BASE_URL = "https://api.convora.example/problems"


class ProblemError(Exception):
    """Domain or HTTP exception rendered as RFC 9457 application/problem+json."""

    def __init__(
        self,
        *,
        status: int,
        title: str,
        detail: str,
        problem_type: str = "error",
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.title = title
        self.detail = detail
        self.problem_type = f"{PROBLEM_BASE_URL}/{problem_type}"
        self.headers = headers


def problem_response(
    *,
    status: int,
    title: str,
    detail: str,
    problem_type: str,
    request_id: str,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build a safe RFC 9457 JSONResponse without internal trace details."""
    return JSONResponse(
        status_code=status,
        media_type=PROBLEM_MEDIA_TYPE,
        headers=headers,
        content={
            "type": problem_type,
            "title": title,
            "status": status,
            "detail": detail,
            "request_id": request_id,
        },
    )


async def handle_problem_error(request: Request, exc: Exception) -> JSONResponse:
    """Handle ProblemError exceptions cleanly with request correlation ID."""
    request_id = getattr(request.state, "request_id", "unknown")
    if isinstance(exc, ProblemError):
        if exc.status >= 500:
            cause_name = type(exc.__cause__).__name__ if exc.__cause__ is not None else "none"
            safe_request_id = sanitize_log_token(request_id)
            logger.warning(
                "Request failed with server problem (status=%s, type=%s, request_id=%s, cause=%s).",
                exc.status,
                exc.problem_type,
                safe_request_id,
                cause_name,
            )
        return problem_response(
            status=exc.status,
            title=exc.title,
            detail=exc.detail,
            problem_type=exc.problem_type,
            request_id=request_id,
            headers=exc.headers,
        )
    safe_request_id = sanitize_log_token(request_id)
    logger.error(
        "Unhandled server exception (type=%s, request_id=%s).",
        type(exc).__name__,
        safe_request_id,
    )
    return problem_response(
        status=500,
        title="Internal server error",
        detail="An unexpected error occurred.",
        problem_type=f"{PROBLEM_BASE_URL}/internal",
        request_id=safe_request_id,
        headers={
            "X-Request-ID": safe_request_id,
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "strict-origin-when-cross-origin",
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
        },
    )
