from datetime import datetime, timedelta, timezone

import pytest

from backend.app.services.approvals import (
    ApprovalError,
    decide_approval,
    execute_simulated_approval,
    request_payment_approval,
)
from backend.app.services.audit import append_audit
from backend.app.services.reconciliation import reconcile_invoice


def _matched_run(conn):
    result = reconcile_invoice(conn, "inv-correct-001")
    assert result["classification"] == "MATCHED"
    return result["run_id"]


def test_approval_rejection_never_executes(conn):
    run_id = _matched_run(conn)
    approval = request_payment_approval(conn, run_id, {"invoice_id": "inv-correct-001"})
    decision = decide_approval(conn, approval["approval_id"], "reject", "synthetic-reviewer", "Hold for review")
    assert decision["status"] == "REJECTED"
    with pytest.raises(ApprovalError, match="Only an approved"):
        execute_simulated_approval(conn, approval["approval_id"])


def test_pending_and_investigation_actions_are_denied(conn):
    run_id = _matched_run(conn)
    pending = request_payment_approval(conn, run_id, {})
    with pytest.raises(ApprovalError):
        execute_simulated_approval(conn, pending["approval_id"])

    run_id = reconcile_invoice(conn, "inv-correct-001")["run_id"]
    investigate = request_payment_approval(conn, run_id, {})
    decide_approval(conn, investigate["approval_id"], "investigate", "synthetic-reviewer", "Need more evidence")
    with pytest.raises(ApprovalError):
        execute_simulated_approval(conn, investigate["approval_id"])


def test_timeout_expires_without_approval(conn):
    run_id = _matched_run(conn)
    approval = request_payment_approval(conn, run_id, {})
    expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    conn.execute("UPDATE approval_requests SET expires_at=? WHERE approval_id=?", (expired, approval["approval_id"]))
    conn.commit()
    with pytest.raises(ApprovalError, match="expired"):
        decide_approval(conn, approval["approval_id"], "approve", "synthetic-reviewer")
    assert conn.execute("SELECT status FROM approval_requests WHERE approval_id=?", (approval["approval_id"],)).fetchone()[0] == "EXPIRED"


def test_only_approved_request_executes_once(conn):
    run_id = _matched_run(conn)
    approval = request_payment_approval(conn, run_id, {"evidence": "synthetic test"})
    decide_approval(conn, approval["approval_id"], "approve", "synthetic-reviewer", "Approved simulation")
    result = execute_simulated_approval(conn, approval["approval_id"])
    assert result["mode"] == "SIMULATED_ONLY"
    with pytest.raises(ApprovalError, match="already executed"):
        execute_simulated_approval(conn, approval["approval_id"])


def test_repeated_approval_request_reuses_pending_request(conn):
    run_id = _matched_run(conn)
    first = request_payment_approval(conn, run_id, {"evidence": "synthetic test"})
    second = request_payment_approval(conn, run_id, {"evidence": "retry after workflow interruption"})
    assert second["approval_id"] == first["approval_id"]
    assert second["reused"] is True
    assert conn.execute("SELECT COUNT(*) FROM approval_requests WHERE run_id=?", (run_id,)).fetchone()[0] == 1


def test_executed_run_cannot_request_another_simulated_action(conn):
    run_id = _matched_run(conn)
    approval = request_payment_approval(conn, run_id, {"evidence": "synthetic test"})
    decide_approval(conn, approval["approval_id"], "approve", "synthetic-reviewer")
    execute_simulated_approval(conn, approval["approval_id"])
    with pytest.raises(ApprovalError) as error:
        request_payment_approval(conn, run_id, {"evidence": "retry"})
    assert error.value.code == "ACTION_ALREADY_EXECUTED"


def test_mismatched_run_cannot_request_sensitive_action(conn):
    run_id = reconcile_invoice(conn, "inv-amount-002")["run_id"]
    with pytest.raises(ApprovalError, match="cannot be proposed"):
        request_payment_approval(conn, run_id, {})


def test_agent_extraction_mismatch_blocks_approval(conn):
    run_id = _matched_run(conn)
    append_audit(conn, run_id, "system:extraction-validator", "AGENT_EXTRACTION_VALIDATION", {"status": "MISMATCH", "mismatches": ["items[0].unit_price"]})
    conn.commit()
    with pytest.raises(ApprovalError, match="matches its source document") as error:
        request_payment_approval(conn, run_id, {})
    assert error.value.code == "EXTRACTION_REVIEW_REQUIRED"
