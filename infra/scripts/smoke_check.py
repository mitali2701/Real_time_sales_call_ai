"""Post-deploy HTTP smoke checks for CONVORA AI (CNV-043 / CNV-044 / AC-21)."""

from __future__ import annotations

import argparse
import http.client
import json
import sys
import time
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True, slots=True)
class SmokeResult:
    health_status: int
    ready_status: int
    database: str
    model_adapter: str


def _fetch_json(
    base_url: str, path: str, timeout_seconds: float
) -> tuple[int, dict[str, str], dict[str, object]]:
    parsed = urlsplit(base_url.strip().rstrip("/"))
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("base_url must be a valid http:// or https:// URL")
    conn_cls = (
        http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    )
    base_path = parsed.path.rstrip("/")
    conn = conn_cls(parsed.netloc, timeout=timeout_seconds)
    try:
        conn.request("GET", f"{base_path}{path}")
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8")
        headers = {k.lower(): v for k, v in resp.headers.items()}
        body = json.loads(raw) if raw else {}
        return int(resp.status), headers, body
    finally:
        conn.close()


def verify_base_url(
    base_url: str,
    *,
    timeout_seconds: float = 15.0,
    wait_seconds: float = 0.0,
    poll_interval_seconds: float = 5.0,
) -> SmokeResult:
    """Verify /health (200), /ready (200 + database=ok), and defensive security headers."""
    deadline = time.monotonic() + max(0.0, wait_seconds)
    last_error: Exception | None = None

    while True:
        try:
            h_code, h_headers, h_body = _fetch_json(base_url, "/health", timeout_seconds)
            if h_code != 200 or h_body.get("status") != "ok":
                raise RuntimeError(f"/health check failed: status={h_code} body={h_body}")
            if h_headers.get("x-content-type-options", "").lower() != "nosniff":
                raise RuntimeError("Missing X-Content-Type-Options: nosniff header on /health")
            if h_headers.get("x-frame-options", "").upper() != "DENY":
                raise RuntimeError("Missing X-Frame-Options: DENY header on /health")

            r_code, _, r_body = _fetch_json(base_url, "/ready", timeout_seconds)
            if r_code != 200 or r_body.get("status") != "ready" or r_body.get("database") != "ok":
                raise RuntimeError(f"/ready check failed: status={r_code} body={r_body}")

            return SmokeResult(
                health_status=h_code,
                ready_status=r_code,
                database=str(r_body.get("database", "")),
                model_adapter=str(r_body.get("model_adapter", "")),
            )
        except ValueError:
            raise
        except (OSError, http.client.HTTPException, json.JSONDecodeError, RuntimeError) as exc:
            last_error = exc
            if time.monotonic() >= deadline:
                raise RuntimeError(str(last_error)) from exc
            time.sleep(min(poll_interval_seconds, max(0.1, deadline - time.monotonic())))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run CONVORA AI deployment smoke checks.")
    parser.add_argument(
        "--base-url",
        required=True,
        help="Target origin (e.g. https://demo.example)",
    )
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--wait-seconds", type=float, default=0.0)
    args = parser.parse_args(argv)
    try:
        result = verify_base_url(
            args.base_url,
            timeout_seconds=args.timeout,
            wait_seconds=args.wait_seconds,
        )
    except (OSError, http.client.HTTPException, ValueError, RuntimeError) as exc:
        print(f"SMOKE CHECK FAILED: {exc}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "status": "ok",
                "health_status": result.health_status,
                "ready_status": result.ready_status,
                "database": result.database,
                "model_adapter": result.model_adapter,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
