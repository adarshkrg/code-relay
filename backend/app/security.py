from __future__ import annotations

from collections import defaultdict, deque
import hmac
import os
import re
import threading
import time

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from backend.app.core import rate_limit_per_minute
from backend.app.database.db import get_db
from backend.app.services.audit import append_audit


reviewer_basic = HTTPBasic(auto_error=False, scheme_name="bharatops-reviewer")
_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,80}$")
_RESERVED_PREFIXES = ("system:", "trueforge:", "agent:", "bharatops-")
_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
_MAX_RATE_CLIENTS = 1024


def reset_rate_limiter() -> None:
    with _RATE_LOCK:
        _RATE_BUCKETS.clear()


def rate_limit(request: Request) -> None:
    """Lightweight bounded sliding-window rate limiter for public demo endpoints."""
    limit = rate_limit_per_minute()
    if limit <= 0:
        return
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    client_ip = forwarded or (request.client.host if request.client else "unknown")
    now = time.monotonic()
    cutoff = now - 60.0
    with _RATE_LOCK:
        if client_ip not in _RATE_BUCKETS and len(_RATE_BUCKETS) >= _MAX_RATE_CLIENTS:
            stale = [ip for ip, q in _RATE_BUCKETS.items() if not q or q[-1] < cutoff]
            for ip in stale:
                del _RATE_BUCKETS[ip]
            if len(_RATE_BUCKETS) >= _MAX_RATE_CLIENTS:
                oldest = next(iter(_RATE_BUCKETS))
                del _RATE_BUCKETS[oldest]
        bucket = _RATE_BUCKETS[client_ip]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(
                status_code=429,
                detail={"code": "RATE_LIMITED", "message": "Too many demo requests; please wait a minute and retry."},
            )
        bucket.append(now)


def get_authenticated_reviewer(
    credentials: HTTPBasicCredentials | None = Depends(reviewer_basic),
    request: Request = None,
    conn=Depends(get_db),
) -> str:
    """Authenticate the single configured local reviewer; there is no default identity."""
    expected_username = os.getenv("BHARATOPS_REVIEWER_USERNAME", "").strip()
    expected_password = os.getenv("BHARATOPS_REVIEWER_PASSWORD", "")

    def deny(status_code: int, code: str, message: str, challenge: bool = False):
        approval_id = request.path_params.get("approval_id") if request else None
        if approval_id:
            approval = conn.execute("SELECT run_id FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()
            append_audit(conn, approval["run_id"] if approval else None, "anonymous", "APPROVAL_AUTH_DENIED", {
                "approval_id": approval_id, "code": code, "action": request.method,
            })
            conn.commit()
        headers = {"WWW-Authenticate": "Basic"} if challenge else None
        raise HTTPException(status_code=status_code, detail={"code": code, "message": message}, headers=headers)

    if not expected_username or not expected_password:
        deny(503, "REVIEWER_AUTH_NOT_CONFIGURED", "Reviewer authentication is not configured; approval decisions are disabled.")
    if (not _USERNAME_PATTERN.fullmatch(expected_username)
            or expected_username.lower().startswith(_RESERVED_PREFIXES)):
        deny(503, "REVIEWER_IDENTITY_INVALID", "Configured reviewer identity is invalid or uses a reserved agent/system name.")
    if credentials is None:
        deny(401, "REVIEWER_IDENTITY_REQUIRED", "Sign in as the configured human reviewer to decide approvals.", challenge=True)
    valid_user = hmac.compare_digest(credentials.username, expected_username)
    valid_password = hmac.compare_digest(credentials.password, expected_password)
    if not (valid_user and valid_password):
        deny(401, "REVIEWER_AUTH_INVALID", "Reviewer credentials were not accepted.", challenge=True)
    return expected_username
