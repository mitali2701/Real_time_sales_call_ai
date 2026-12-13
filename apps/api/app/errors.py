"""RFC 9457 problem+json error types and handlers."""

from __future__ import annotations

import logging

from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("convora.errors")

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
            logger.warning(
                "Request failed with server problem (status=%s, type=%s, request_id=%s, cause=%s).",
                exc.status,
                exc.problem_type,
                request_id,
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
    return problem_response(
        status=500,
        title="Internal server error",
        detail="An unexpected error occurred.",
        problem_type=f"{PROBLEM_BASE_URL}/internal",
        request_id=request_id,
    )
