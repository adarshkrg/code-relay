from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.app.core import approval_timeout_minutes
from backend.app.services.reconciliation import _record_audit, utc_now


class ApprovalError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 409):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def request_payment_approval(conn: sqlite3.Connection, run_id: str, evidence: dict[str, Any]) -> dict[str, Any]:
    run = conn.execute("SELECT run_id FROM reconciliation_runs WHERE run_id=?", (run_id,)).fetchone()
    if not run:
        raise ApprovalError("RUN_NOT_FOUND", "Reconciliation run does not exist.", 404)
    result = conn.execute("SELECT classification FROM reconciliation_results WHERE run_id=?", (run_id,)).fetchone()
    if not result or result["classification"] != "MATCHED":
        raise ApprovalError("ACTION_BLOCKED", "Sensitive action cannot be proposed for an unmatched or incomplete case.", 403)
    extraction_event = conn.execute(
        "SELECT payload_json FROM audit_logs WHERE run_id=? AND event_type='AGENT_EXTRACTION_VALIDATION' ORDER BY audit_id DESC LIMIT 1",
        (run_id,),
    ).fetchone()
    if extraction_event and json.loads(extraction_event["payload_json"]).get("status") != "VERIFIED":
        raise ApprovalError("EXTRACTION_REVIEW_REQUIRED", "Sensitive action is blocked until invoice extraction matches its source document.", 403)
    executed = conn.execute(
        "SELECT 1 FROM approval_requests WHERE run_id=? AND execution_result IS NOT NULL LIMIT 1", (run_id,),
    ).fetchone()
    if executed:
        raise ApprovalError("ACTION_ALREADY_EXECUTED", "This run already has a recorded simulated action.")
    existing = conn.execute(
        "SELECT approval_id,status,requested_at,expires_at FROM approval_requests "
        "WHERE run_id=? AND status IN ('PENDING','APPROVED') AND expires_at>? ORDER BY requested_at DESC LIMIT 1",
        (run_id, datetime.now(timezone.utc).isoformat()),
    ).fetchone()
    if existing:
        return {
            "approval_id": existing["approval_id"], "run_id": run_id, "status": existing["status"],
            "requested_at": existing["requested_at"], "expires_at": existing["expires_at"], "reused": True,
        }
    approval_id = str(uuid.uuid4())
    requested = datetime.now(timezone.utc)
    expires = requested + timedelta(minutes=approval_timeout_minutes())
    conn.execute(
        "INSERT INTO approval_requests(approval_id,run_id,proposed_action,evidence_json,status,requested_at,expires_at) VALUES(?,?,?,?,'PENDING',?,?)",
        (approval_id, run_id, "EXECUTE_SIMULATED_APPROVAL", json.dumps(evidence, sort_keys=True), requested.isoformat(), expires.isoformat()),
    )
    _record_audit(conn, run_id, "system:approval-manager", "APPROVAL_REQUESTED", {"approval_id": approval_id, "evidence": evidence})
    conn.commit()
    return {"approval_id": approval_id, "run_id": run_id, "status": "PENDING", "requested_at": requested.isoformat(), "expires_at": expires.isoformat()}


def expire_pending_approvals(conn: sqlite3.Connection) -> int:
    now = datetime.now(timezone.utc)
    rows = conn.execute("SELECT approval_id,run_id FROM approval_requests WHERE status='PENDING' AND expires_at<=?", (now.isoformat(),)).fetchall()
    for row in rows:
        conn.execute("UPDATE approval_requests SET status='EXPIRED',decided_at=? WHERE approval_id=? AND status='PENDING'", (now.isoformat(), row["approval_id"]))
        _record_audit(conn, row["run_id"], "system:approval-manager", "APPROVAL_EXPIRED", {"approval_id": row["approval_id"]})
    if rows:
        conn.commit()
    return len(rows)


def decide_approval(conn: sqlite3.Connection, approval_id: str, decision: str, actor: str, reason: str | None = None) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()
    if not row:
        raise ApprovalError("APPROVAL_NOT_FOUND", "Approval request does not exist.", 404)
    if row["status"] != "PENDING":
        raise ApprovalError("APPROVAL_NOT_PENDING", f"Approval request is already {row['status']}.")
    now = datetime.now(timezone.utc)
    if now >= datetime.fromisoformat(row["expires_at"]):
        conn.execute("UPDATE approval_requests SET status='EXPIRED',decided_at=? WHERE approval_id=?", (now.isoformat(), approval_id))
        _record_audit(conn, row["run_id"], "system:approval-manager", "APPROVAL_EXPIRED", {"approval_id": approval_id})
        conn.commit()
        raise ApprovalError("APPROVAL_EXPIRED", "Approval request expired; it cannot authorize an action.")
    status = {"approve": "APPROVED", "reject": "REJECTED", "investigate": "INVESTIGATE"}[decision]
    updated = conn.execute(
        "UPDATE approval_requests SET status=?,actor=?,decision_reason=?,decided_at=? WHERE approval_id=? AND status='PENDING'",
        (status, actor, reason, now.isoformat(), approval_id),
    )
    if updated.rowcount != 1:
        conn.rollback()
        raise ApprovalError("APPROVAL_NOT_PENDING", "Approval request already received a decision.")
    _record_audit(conn, row["run_id"], actor, "APPROVAL_DECISION", {"approval_id": approval_id, "decision": status, "reason": reason})
    conn.commit()
    return {"approval_id": approval_id, "run_id": row["run_id"], "status": status, "actor": actor, "reason": reason, "decided_at": now.isoformat()}


def execute_simulated_approval(conn: sqlite3.Connection, approval_id: str, actor: str = "system:mcp") -> dict[str, Any]:
    """Fail-closed server-side gate; a UI decision alone cannot bypass this check."""
    row = conn.execute("SELECT * FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()
    if not row:
        raise ApprovalError("APPROVAL_NOT_FOUND", "Approval request does not exist.", 404)
    if row["status"] != "APPROVED":
        if row["status"] == "PENDING" and datetime.now(timezone.utc) >= datetime.fromisoformat(row["expires_at"]):
            conn.execute("UPDATE approval_requests SET status='EXPIRED',decided_at=? WHERE approval_id=?", (utc_now(), approval_id))
            _record_audit(conn, row["run_id"], "system:approval-manager", "APPROVAL_EXPIRED", {"approval_id": approval_id})
            conn.commit()
        raise ApprovalError("APPROVAL_REQUIRED", "Only an approved, unexpired request permits a simulated action.", 403)
    if datetime.now(timezone.utc) >= datetime.fromisoformat(row["expires_at"]):
        conn.execute("UPDATE approval_requests SET status='EXPIRED',decided_at=? WHERE approval_id=?", (utc_now(), approval_id))
        _record_audit(conn, row["run_id"], "system:approval-manager", "APPROVAL_EXPIRED", {"approval_id": approval_id})
        conn.commit()
        raise ApprovalError("APPROVAL_EXPIRED", "Approval expired before execution.")
    if row["execution_result"]:
        raise ApprovalError("ACTION_ALREADY_EXECUTED", "This approved simulated action was already executed.")
    result = {"mode": "SIMULATED_ONLY", "action": row["proposed_action"], "executed_at": utc_now()}
    encoded = json.dumps(result, sort_keys=True)
    updated = conn.execute("UPDATE approval_requests SET execution_result=? WHERE approval_id=? AND status='APPROVED' AND execution_result IS NULL", (encoded, approval_id))
    if updated.rowcount != 1:
        conn.rollback()
        raise ApprovalError("ACTION_ALREADY_EXECUTED", "This approved simulated action was already executed.")
    _record_audit(conn, row["run_id"], actor, "SIMULATED_ACTION_EXECUTED", {"approval_id": approval_id, **result})
    conn.commit()
    return result
