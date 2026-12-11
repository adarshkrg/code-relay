from __future__ import annotations

import json
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import sqlite3
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

from backend.app.api.schemas import ApprovalDecision, ApprovalResume, RunCreate
from backend.app.core import PROJECT_ROOT, is_postgres, public_demo_mode, store_uploads_on_disk, upload_directory
from backend.app.database.db import DatabaseUnavailableError, get_db
from backend.app.database.seed import SCENARIOS
from backend.app.security import get_authenticated_reviewer, rate_limit
from backend.app.services.audit import append_audit
from backend.app.services.approvals import ApprovalError, decide_approval, execute_simulated_approval, request_payment_approval
from backend.app.services.demo_analysis import run_public_demo_analysis
from backend.app.services.reconciliation import reconcile_invoice, report_for_run
from backend.app.services.extraction import extract_invoice, extract_pdf_text
from backend.app.services.agent_workflow import AgentWorkflowError, ROLES, resume_trueforge_approval_checkpoint, run_agent_workflow


router = APIRouter(prefix="/api/v1")
MAX_INVOICE_BYTES = 1_000_000


def _error(code: str, message: str, status_code: int) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _approval_error(exc: ApprovalError) -> HTTPException:
    return _error(exc.code, str(exc), exc.status_code)


@router.get("/demo/info")
def demo_info() -> dict[str, Any]:
    demo = public_demo_mode()
    reviewer_configured = bool(
        os.getenv("BHARATOPS_REVIEWER_USERNAME", "").strip()
        and os.getenv("BHARATOPS_REVIEWER_PASSWORD", "")
    )
    return {
        "public_demo_mode": demo,
        "execution_mode": "PUBLIC_DEMO_SIMULATED" if demo else "LOCAL_TRUEFORGE_WORKFLOW",
        "database_backend": "postgresql" if is_postgres() else "sqlite",
        "live_agents_enabled": not demo,
        "trueforge_enabled": not demo,
        "ollama_enabled": not demo,
        "mcp_enabled": not demo,
        "simulated_only": True,
        "reviewer_auth_configured": reviewer_configured,
        "scenarios": [{"invoice_id": k, "description": v} for k, v in SCENARIOS.items()],
    }


@router.post("/invoices/upload", status_code=201, dependencies=[Depends(rate_limit)])
def upload_invoice(file: UploadFile = File(...), conn: Any = Depends(get_db)) -> dict[str, Any]:
    """Ingest a synthetic UTF-8 TXT/CSV/JSON invoice; document text is never executed."""
    extension = Path(file.filename or "").suffix.lower()
    if extension not in {".txt", ".csv", ".json", ".pdf"}:
        raise _error("UNSUPPORTED_INVOICE_FORMAT", "Use a synthetic UTF-8 .txt, .csv, .json or .pdf invoice.", 415)
    data = file.file.read(MAX_INVOICE_BYTES + 1)
    if len(data) > MAX_INVOICE_BYTES:
        raise _error("INVOICE_TOO_LARGE", "Synthetic invoice uploads are limited to 1 MB.", 413)
    extraction_warning = None
    if extension == ".pdf":
        try:
            text, document_method, extraction_warning = extract_pdf_text(data)
        except ValueError as exc:
            raise _error("INVOICE_UNREADABLE", str(exc), 422) from exc
        extracted = extract_invoice(text)
        extracted["method"] = document_method
        if document_method == "pdf-ocr":
            extracted["uncertain_fields"] = ["ocr_recognition"]
            extracted["confidence"] = min(extracted["confidence"], 0.75)
        if extraction_warning:
            extracted["extraction_warning"] = extraction_warning
            extracted["uncertain_fields"] = ["document_text"]
            extracted["confidence"] = 0.0
    else:
        try:
            text = data.decode("utf-8-sig").replace("\x00", "")
        except UnicodeDecodeError as exc:
            raise _error("INVOICE_UNREADABLE", "Invoice text must be valid UTF-8; extraction stopped safely.", 422) from exc
        extracted = extract_invoice(text)
    digest = hashlib.sha256(data).hexdigest()
    invoice_id = f"inv-upload-{uuid.uuid4().hex[:16]}"
    stored_path = None
    if store_uploads_on_disk():
        stored_path = upload_directory() / f"{invoice_id}{extension}"
        stored_path.write_bytes(data)
    try:
        vendor_id = extracted.get("vendor_id")
        if vendor_id and not conn.execute("SELECT 1 FROM vendors WHERE vendor_id=?", (vendor_id,)).fetchone():
            extracted["missing_fields"].append("known_vendor_id")
            extracted["extraction_status"] = "INCOMPLETE"
            vendor_id = None
        relative_or_absolute = (
            str(stored_path.relative_to(PROJECT_ROOT)) if stored_path and stored_path.is_relative_to(PROJECT_ROOT)
            else str(stored_path) if stored_path
            else None
        )
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO invoices(invoice_id,invoice_number,invoice_date,vendor_id,po_number,currency,subtotal_paise,tax_paise,total_paise,extraction_status,source_path,source_sha256,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (invoice_id, extracted.get("invoice_number"), extracted.get("invoice_date"), vendor_id,
             extracted.get("po_number"), extracted.get("currency", "INR"), extracted.get("subtotal_paise"),
             extracted.get("tax_paise"), extracted.get("total_paise"), extracted["extraction_status"],
             relative_or_absolute, digest, now),
        )
        for item in extracted.get("items", []):
            conn.execute(
                "INSERT INTO invoice_items(item_id,invoice_id,sku,description,quantity,unit_price_paise,tax_paise) VALUES(?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), invoice_id, item.get("sku"), item.get("description") or "Unspecified synthetic item",
                 item.get("quantity"), item.get("unit_price_paise"), item.get("tax_paise")),
            )
        conn.commit()
    except (sqlite3.Error, DatabaseUnavailableError) as exc:
        conn.rollback()
        if stored_path is not None:
            stored_path.unlink(missing_ok=True)
        raise _error("DATABASE_ERROR", "Invoice extraction was preserved as a failed upload; no reconciliation was started.", 503) from exc

    return {
        "invoice_id": invoice_id,
        "source_sha256": digest,
        "extraction": extracted,
        "reconciliation_ready": extracted["extraction_status"] == "COMPLETE",
        "next_action": "Run deterministic reconciliation." if extracted["extraction_status"] == "COMPLETE" else "Review missing or ambiguous fields before reconciliation.",
    }


@router.post("/runs", status_code=201)
def create_run(payload: RunCreate, conn: Any = Depends(get_db)) -> dict[str, Any]:
    try:
        result = reconcile_invoice(conn, payload.invoice_id, payload.po_number, payload.grn_number)
    except (sqlite3.Error, DatabaseUnavailableError) as exc:
        raise _error("DATABASE_ERROR", "Unable to complete reconciliation; previous database records are preserved.", 503) from exc
    if result is None:
        raise _error("INVOICE_NOT_FOUND", "Invoice record was not found.", 404)
    return result


@router.get("/runs/{run_id}")
def get_run(run_id: str, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    row = conn.execute(
        "SELECT r.*,x.classification,x.match_status FROM reconciliation_runs r "
        "LEFT JOIN reconciliation_results x ON x.run_id=r.run_id WHERE r.run_id=?", (run_id,),
    ).fetchone()
    if not row:
        raise _error("RUN_NOT_FOUND", "Reconciliation run was not found.", 404)
    return dict(row)


@router.get("/runs/{run_id}/events")
def run_events(run_id: str, conn: sqlite3.Connection = Depends(get_db)) -> StreamingResponse:
    if not conn.execute("SELECT 1 FROM reconciliation_runs WHERE run_id=?", (run_id,)).fetchone():
        raise _error("RUN_NOT_FOUND", "Reconciliation run was not found.", 404)
    events = [dict(row) for row in conn.execute(
        "SELECT audit_id,actor,event_type,payload_json,created_at FROM audit_logs WHERE run_id=? ORDER BY audit_id", (run_id,)
    ).fetchall()]

    def stream():
        for event in events:
            data = json.dumps(event, sort_keys=True)
            yield f"id: {event['audit_id']}\nevent: {event['event_type']}\ndata: {data}\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.get("/runs/{run_id}/report")
def get_report(run_id: str, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    report = report_for_run(conn, run_id)
    if report is None:
        raise _error("REPORT_NOT_FOUND", "Completed reconciliation report was not found.", 404)
    state = conn.execute("SELECT result_json FROM agent_workflow_states WHERE run_id=?", (run_id,)).fetchone()
    if state and state["result_json"]:
        saved = json.loads(state["result_json"])
        for key in ("agent_workflow", "agent_report", "execution_mode", "live_agents_executed", "simulated_only"):
            if key in saved:
                report[key] = saved[key]
        return _decorate_agent_result(conn, run_id, report)
    return report


def _decorate_agent_result(conn: sqlite3.Connection, run_id: str, result: dict[str, Any]) -> dict[str, Any]:
    approval = conn.execute(
        "SELECT approval_id,status,execution_result FROM approval_requests WHERE run_id=? ORDER BY requested_at DESC LIMIT 1",
        (run_id,),
    ).fetchone()
    if not approval:
        result["simulated_action_status"] = "NOT_REQUESTED"
        return result
    execution = json.loads(approval["execution_result"]) if approval["execution_result"] else None
    result["approval"] = {"approval_id": approval["approval_id"], "status": approval["status"]}
    result["simulated_action_status"] = execution.get("mode", "NOT_EXECUTED") if execution else "NOT_EXECUTED"
    if isinstance(result.get("agent_report"), dict):
        result["agent_report"]["approval_status"] = approval["status"]
        result["agent_report"]["simulated_action_status"] = result["simulated_action_status"]
        if execution:
            result["agent_report"]["next_steps"] = ["Human approval was recorded; the local SIMULATED_ONLY action was recorded. No real payment was made."]
        elif approval["status"] == "APPROVED":
            result["agent_report"]["next_steps"] = ["Approval was recorded, but simulated execution is not confirmed. Check the TrueForge resume status."]
    return result


def _has_complete_agent_report(result: Any) -> bool:
    if not isinstance(result, dict) or not isinstance(result.get("agent_report"), dict):
        return False
    workflow = result.get("agent_workflow")
    if not isinstance(workflow, dict) or workflow.get("status") != "COMPLETED":
        return False
    roles = workflow.get("roles")
    return isinstance(roles, dict) and all(isinstance(roles.get(role["key"]), dict) for role in ROLES)


def _completed_agent_roles(conn: sqlite3.Connection, run_id: str) -> set[str]:
    completed: set[str] = set()
    for row in conn.execute(
        "SELECT payload_json FROM audit_logs WHERE run_id=? AND event_type='AGENT_ROLE_COMPLETED'",
        (run_id,),
    ):
        payload = json.loads(row["payload_json"])
        if isinstance(payload.get("role"), str):
            completed.add(payload["role"])
    return completed


def _execute_agent_workflow_background(run_id: str) -> None:
    conn = get_db_connection()
    try:
        result = run_agent_workflow(conn, run_id)
        completed_roles = _completed_agent_roles(conn, run_id)
        if not _has_complete_agent_report(result) or not all(role["key"] in completed_roles for role in ROLES):
            workflow = result.get("agent_workflow") if isinstance(result, dict) else None
            role_outputs = workflow.get("roles", {}) if isinstance(workflow, dict) else {}
            missing_role = next(
                (
                    role["key"] for role in ROLES
                    if not isinstance(role_outputs.get(role["key"]), dict) or role["key"] not in completed_roles
                ),
                "reconciliation_reporting",
            )
            raise AgentWorkflowError(
                "WORKFLOW_INCOMPLETE",
                "The workflow did not persist all five role outputs and a final report.",
                missing_role,
            )
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "UPDATE agent_workflow_states SET status='COMPLETED',current_role=NULL,error_code=NULL,result_json=?,updated_at=?,completed_at=? WHERE run_id=?",
            (json.dumps(result, sort_keys=True), now, now, run_id),
        )
        append_audit(conn, run_id, "system:agent-workflow", "AGENT_WORKFLOW_COMPLETED", {"run_id": run_id})
        conn.commit()
    except AgentWorkflowError as exc:
        current = conn.execute("SELECT current_role FROM agent_workflow_states WHERE run_id=?", (run_id,)).fetchone()
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "UPDATE agent_workflow_states SET status='BLOCKED',error_code=?,updated_at=? WHERE run_id=?",
            (exc.code, now, run_id),
        )
        append_audit(conn, run_id, "system:agent-workflow", "AGENT_WORKFLOW_BLOCKED", {
            "code": exc.code, "role": exc.role or (current["current_role"] if current else None), "message": str(exc),
        })
        conn.commit()
    except Exception as exc:
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "UPDATE agent_workflow_states SET status='BLOCKED',error_code='INTERNAL_WORKFLOW_ERROR',updated_at=? WHERE run_id=?",
            (now, run_id),
        )
        append_audit(conn, run_id, "system:agent-workflow", "AGENT_WORKFLOW_BLOCKED", {
            "code": "INTERNAL_WORKFLOW_ERROR", "error_type": type(exc).__name__,
        })
        conn.commit()
    finally:
        conn.close()


def get_db_connection() -> sqlite3.Connection:
    from backend.app.database.db import connect

    return connect()


@router.post("/runs/{run_id}/demo-analysis")
def run_demo_analysis(run_id: str, conn: Any = Depends(get_db)) -> dict[str, Any]:
    """Run deterministic exception analysis and simulated workflow without external AI services."""
    if not conn.execute("SELECT 1 FROM reconciliation_runs WHERE run_id=? AND status='COMPLETED'", (run_id,)).fetchone():
        raise _error("RUN_NOT_FOUND", "Completed reconciliation run was not found.", 404)
    return run_public_demo_analysis(conn, run_id)


@router.post("/runs/{run_id}/agents", status_code=202, dependencies=[Depends(rate_limit)])
def run_agents(
    run_id: str,
    background_tasks: BackgroundTasks,
    conn: Any = Depends(get_db),
) -> dict[str, Any]:
    """Start or safely resume a five-role TrueForge workflow, or run deterministic simulation in public demo mode."""
    if not conn.execute("SELECT 1 FROM reconciliation_runs WHERE run_id=? AND status='COMPLETED'", (run_id,)).fetchone():
        raise _error("RUN_NOT_FOUND", "Completed reconciliation run was not found.", 404)
    if public_demo_mode():
        run_public_demo_analysis(conn, run_id)
        return {
            "run_id": run_id,
            "status": "COMPLETED",
            "execution_mode": "PUBLIC_DEMO_SIMULATED",
            "live_agents_executed": False,
            "simulated_only": True,
        }
    now = datetime.now(timezone.utc)
    state = conn.execute("SELECT status,attempt,updated_at,result_json FROM agent_workflow_states WHERE run_id=?", (run_id,)).fetchone()
    if state and state["status"] == "COMPLETED":
        saved_result = json.loads(state["result_json"]) if state["result_json"] else None
        completed_roles = _completed_agent_roles(conn, run_id)
        if _has_complete_agent_report(saved_result) and all(role["key"] in completed_roles for role in ROLES):
            return {"run_id": run_id, "status": "COMPLETED", "reused": True}
        workflow = saved_result.get("agent_workflow") if isinstance(saved_result, dict) else None
        role_outputs = workflow.get("roles", {}) if isinstance(workflow, dict) else {}
        missing_role = next(
            (
                role["key"] for role in ROLES
                if not isinstance(role_outputs.get(role["key"]), dict) or role["key"] not in completed_roles
            ),
            "reconciliation_reporting",
        )
        conn.execute(
            "UPDATE agent_workflow_states SET status='BLOCKED',current_role=?,error_code='WORKFLOW_INCOMPLETE',updated_at=? WHERE run_id=?",
            (missing_role, now.isoformat(), run_id),
        )
        conn.commit()
        state = conn.execute("SELECT status,attempt FROM agent_workflow_states WHERE run_id=?", (run_id,)).fetchone()
    if state and state["status"] == "RUNNING":
        updated = datetime.fromisoformat(state["updated_at"])
        if now - updated <= timedelta(minutes=15):
            return {"run_id": run_id, "status": "RUNNING", "reused": True}
        conn.execute("UPDATE agent_workflow_states SET status='BLOCKED',error_code='STALE_WORKFLOW_RECOVERED' WHERE run_id=?", (run_id,))
        state = conn.execute("SELECT status,attempt FROM agent_workflow_states WHERE run_id=?", (run_id,)).fetchone()
    if state and state["status"] == "BLOCKED":
        conn.execute(
            "UPDATE agent_workflow_states SET status='RUNNING',current_role='preparing_agents',attempt=attempt+1,error_code=NULL,updated_at=?,completed_at=NULL WHERE run_id=?",
            (now.isoformat(), run_id),
        )
    else:
        conn.execute(
            "INSERT INTO agent_workflow_states(run_id,status,current_role,attempt,started_at,updated_at) VALUES(?,'RUNNING','preparing_agents',1,?,?)",
            (run_id, now.isoformat(), now.isoformat()),
        )
    conn.commit()
    background_tasks.add_task(_execute_agent_workflow_background, run_id)
    return {"run_id": run_id, "status": "RUNNING", "attempt": (state["attempt"] + 1 if state else 1)}


@router.get("/runs/{run_id}/agents/status")
def agent_workflow_status(run_id: str, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    if not conn.execute("SELECT 1 FROM reconciliation_runs WHERE run_id=? AND status='COMPLETED'", (run_id,)).fetchone():
        raise _error("RUN_NOT_FOUND", "Completed reconciliation run was not found.", 404)
    state = conn.execute("SELECT * FROM agent_workflow_states WHERE run_id=?", (run_id,)).fetchone()
    completed: dict[str, dict[str, Any]] = {}
    started: dict[str, int] = {}
    retries: dict[str, int] = {}
    blocked_role: str | None = None
    blocked_message: str | None = None
    for row in conn.execute(
        "SELECT event_type,payload_json FROM audit_logs WHERE run_id=? AND event_type IN ('AGENT_ROLE_STARTED','AGENT_ROLE_COMPLETED','MCP_ROLE_RETRY','AGENT_WORKFLOW_BLOCKED') ORDER BY audit_id",
        (run_id,),
    ):
        payload = json.loads(row["payload_json"])
        role = payload.get("role")
        if row["event_type"] == "AGENT_ROLE_STARTED" and role:
            started[role] = started.get(role, 0) + 1
        elif row["event_type"] == "AGENT_ROLE_COMPLETED" and role:
            completed[role] = payload
        elif row["event_type"] == "MCP_ROLE_RETRY" and role:
            retries[role] = retries.get(role, 0) + 1
        elif row["event_type"] == "AGENT_WORKFLOW_BLOCKED":
            blocked_role = payload.get("role")
            blocked_message = payload.get("message")
    roles = []
    for role in ROLES:
        key = role["key"]
        completion = completed.get(key)
        trace = completion.get("trace", {}) if completion else {}
        roles.append({
            "key": key,
            "status": "COMPLETED" if completion else "BLOCKED" if state and state["status"] == "BLOCKED" and blocked_role == key else "RUNNING" if state and state["status"] == "RUNNING" and state["current_role"] == key else "PENDING",
            "start_count": started.get(key, 0),
            "mcp_calls": len(trace.get("tool_calls", [])),
            "mcp_retries": retries.get(key, 0),
        })
    result = json.loads(state["result_json"]) if state and state["result_json"] else None
    if result:
        result = _decorate_agent_result(conn, run_id, result)
    report_ready = (
        _has_complete_agent_report(result)
        and all(role["key"] in completed for role in ROLES)
    )
    workflow_status = state["status"] if state else "NOT_STARTED"
    error_code = state["error_code"] if state else None
    error_message = blocked_message
    if workflow_status == "COMPLETED" and not report_ready:
        workflow_status = "BLOCKED"
        error_code = "WORKFLOW_INCOMPLETE"
        error_message = "The workflow did not persist all five role outputs and a final report."
    execution_mode = (
        result.get("execution_mode")
        if isinstance(result, dict) and result.get("execution_mode")
        else ("PUBLIC_DEMO_SIMULATED" if public_demo_mode() else "LIVE_TRUEFORGE")
    )
    return {
        "run_id": run_id,
        "status": workflow_status,
        "execution_mode": execution_mode,
        "live_agents_executed": execution_mode != "PUBLIC_DEMO_SIMULATED",
        "current_role": state["current_role"] if state else None,
        "attempt": state["attempt"] if state else 0,
        "error_code": error_code,
        "error_message": error_message,
        "roles": roles,
        "report_ready": report_ready,
        "result": result,
    }


@router.get("/approvals")
def list_approvals(status: str | None = Query(default=None), conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    allowed = {"PENDING", "APPROVED", "REJECTED", "INVESTIGATE", "EXPIRED"}
    if status and status.upper() not in allowed:
        raise _error("INVALID_STATUS", "Unsupported approval status filter.", 422)
    if status:
        if status.upper() == "PENDING":
            rows = conn.execute(
                "SELECT * FROM approval_requests WHERE status='PENDING' AND expires_at>? ORDER BY requested_at",
                (datetime.now(timezone.utc).isoformat(),),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM approval_requests WHERE status=? ORDER BY requested_at", (status.upper(),)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM approval_requests ORDER BY requested_at").fetchall()
    return {"approvals": [dict(row) for row in rows]}


@router.get("/reviewer/session")
def reviewer_session(reviewer: str = Depends(get_authenticated_reviewer)) -> dict[str, str]:
    return {"identity": reviewer, "role": "human_reviewer"}


@router.post("/runs/{run_id}/approval", status_code=201)
def create_approval(run_id: str, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    try:
        row = conn.execute(
            "SELECT r.invoice_id,x.classification,x.result_json FROM reconciliation_runs r "
            "JOIN reconciliation_results x ON x.run_id=r.run_id WHERE r.run_id=?", (run_id,)
        ).fetchone()
        if not row:
            raise _error("RUN_NOT_FOUND", "Completed reconciliation run was not found.", 404)
        result = json.loads(row["result_json"])
        evidence = {
            "invoice_id": row["invoice_id"],
            "classification": row["classification"],
            "total_paise": result["invoice"].get("total_paise"),
            "findings": result["findings"],
        }
        return request_payment_approval(conn, run_id, evidence)
    except ApprovalError as exc:
        raise _approval_error(exc) from exc


@router.post("/approvals/{approval_id}/decision")
def approval_decision(
    approval_id: str,
    payload: ApprovalDecision,
    conn: sqlite3.Connection = Depends(get_db),
    reviewer: str = Depends(get_authenticated_reviewer),
) -> dict[str, Any]:
    try:
        approval = conn.execute("SELECT run_id FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()
        if not approval:
            append_audit(conn, None, reviewer, "APPROVAL_DECISION_DENIED", {
                "approval_id": approval_id, "requested_run_id": payload.run_id,
                "decision": payload.decision.value, "error_code": "APPROVAL_NOT_FOUND",
            })
            conn.commit()
            raise _error("APPROVAL_NOT_FOUND", "Approval request does not exist.", 404)
        if approval["run_id"] != payload.run_id:
            append_audit(conn, approval["run_id"], reviewer, "APPROVAL_DECISION_DENIED", {
                "approval_id": approval_id, "requested_run_id": payload.run_id,
                "decision": payload.decision.value, "error_code": "APPROVAL_RUN_MISMATCH",
            })
            conn.commit()
            raise _error("APPROVAL_RUN_MISMATCH", "Approval request does not belong to the supplied run.", 409)
        result = decide_approval(conn, approval_id, payload.decision.value, reviewer, payload.reason)
        row = conn.execute("SELECT run_id,evidence_json FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()
        evidence = json.loads(row["evidence_json"]) if row else {}
        if public_demo_mode():
            if result["status"] == "APPROVED":
                sim_result = execute_simulated_approval(conn, approval_id, "system:public-demo-simulator")
                result["simulated_resolution"] = {
                    **sim_result,
                    "execution_mode": "PUBLIC_DEMO_SIMULATED",
                    "real_payment_executed": False,
                    "vendor_notified": False,
                }
            return result
        try:
            resumed = resume_trueforge_approval_checkpoint(approval_id, evidence, result["status"] == "APPROVED", payload.reason)
        except AgentWorkflowError as exc:
            append_audit(conn, row["run_id"], "system:trueforge-resume", "TRUEFORGE_RESUME_BLOCKED", {"approval_id": approval_id, "code": exc.code, "message": str(exc)})
            conn.commit()
            raise _error(exc.code, str(exc), 503) from exc
        if resumed:
            result["trueforge_resume"] = resumed
            append_audit(conn, row["run_id"], "system:trueforge-resume", "TRUEFORGE_ACTION_RESUMED", {"approval_id": approval_id, **resumed})
            conn.commit()
        return result
    except ApprovalError as exc:
        current = conn.execute("SELECT run_id FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()
        append_audit(conn, current["run_id"] if current else None, reviewer, "APPROVAL_DECISION_DENIED", {
            "approval_id": approval_id, "requested_run_id": payload.run_id,
            "decision": payload.decision.value, "error_code": exc.code, "message": str(exc),
        })
        conn.commit()
        raise _approval_error(exc) from exc


@router.post("/approvals/{approval_id}/resume")
def resume_approval(
    approval_id: str,
    payload: ApprovalResume,
    conn: sqlite3.Connection = Depends(get_db),
    reviewer: str = Depends(get_authenticated_reviewer),
) -> dict[str, Any]:
    row = conn.execute("SELECT run_id,status,evidence_json FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()
    if not row:
        raise _error("APPROVAL_NOT_FOUND", "Approval request does not exist.", 404)
    if row["run_id"] != payload.run_id:
        append_audit(conn, row["run_id"], reviewer, "APPROVAL_RESUME_DENIED", {
            "approval_id": approval_id, "requested_run_id": payload.run_id, "error_code": "APPROVAL_RUN_MISMATCH",
        })
        conn.commit()
        raise _error("APPROVAL_RUN_MISMATCH", "Approval request does not belong to the supplied run.", 409)
    if row["status"] == "PENDING":
        append_audit(conn, row["run_id"], reviewer, "APPROVAL_RESUME_DENIED", {
            "approval_id": approval_id, "error_code": "APPROVAL_DECISION_REQUIRED",
        })
        conn.commit()
        raise _error("APPROVAL_DECISION_REQUIRED", "Record an authenticated human decision before resuming TrueForge.", 409)
    evidence = json.loads(row["evidence_json"])
    if public_demo_mode():
        return {
            "approval_id": approval_id,
            "status": row["status"],
            "trueforge_resume": None,
            "execution_mode": "PUBLIC_DEMO_SIMULATED",
        }
    try:
        resumed = resume_trueforge_approval_checkpoint(
            approval_id, evidence, row["status"] == "APPROVED", "Human decision does not permit this action.",
        )
    except AgentWorkflowError as exc:
        raise _error(exc.code, str(exc), 503) from exc
    return {"approval_id": approval_id, "status": row["status"], "trueforge_resume": resumed}


@router.get("/dashboard/summary")
def dashboard_summary(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, int]:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "invoices_processed": conn.execute("SELECT COUNT(*) FROM reconciliation_runs WHERE status='COMPLETED'").fetchone()[0],
        "matched_invoices": conn.execute("SELECT COUNT(*) FROM reconciliation_results WHERE classification='MATCHED'").fetchone()[0],
        "flagged_invoices": conn.execute("SELECT COUNT(*) FROM reconciliation_results WHERE classification IN ('NEEDS_INVESTIGATION','REJECTED_OR_BLOCKED')").fetchone()[0],
        "pending_approvals": conn.execute("SELECT COUNT(*) FROM approval_requests WHERE status='PENDING' AND expires_at>?", (now,)).fetchone()[0],
    }
