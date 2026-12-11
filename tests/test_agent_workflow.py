from __future__ import annotations

import pytest
import httpx
import json

from backend.app.services import agent_workflow
from backend.app.services.agent_workflow import AgentWorkflowError


def test_agent_endpoint_exposes_resumable_workflow(database, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app.database.db import connect, get_db
    from backend.app.main import app
    from backend.app.services.reconciliation import reconcile_invoice

    with connect(database) as conn:
        run_id = reconcile_invoice(conn, "inv-correct-001")["run_id"]

    def override_db():
        conn = connect(database)
        try:
            yield conn
        finally:
            conn.close()

    workflow_calls = []

    def completed_workflow(conn, run):
        workflow_calls.append(run)
        roles = {role["key"]: {} for role in agent_workflow.ROLES}
        for key in roles:
            append_audit(conn, run, f"trueforge:{key}", "AGENT_ROLE_COMPLETED", {"role": key, "output": {}, "trace": {}})
        conn.commit()
        return {
            "run_id": run,
            "agent_workflow": {"status": "COMPLETED", "roles": roles},
            "agent_report": {"summary": "synthetic"},
        }

    from backend.app.services.audit import append_audit

    monkeypatch.setattr("backend.app.api.routes.run_agent_workflow", completed_workflow)
    monkeypatch.setattr("backend.app.api.routes.get_db_connection", lambda: connect(database))
    app.dependency_overrides[get_db] = override_db
    try:
        response = TestClient(app).post(f"/api/v1/runs/{run_id}/agents", json={})
        assert response.status_code == 202
        assert response.json()["status"] == "RUNNING"
        status = TestClient(app).get(f"/api/v1/runs/{run_id}/agents/status")
        assert status.status_code == 200
        assert status.json()["status"] == "COMPLETED"
        assert status.json()["report_ready"] is True
        repeated = TestClient(app).post(f"/api/v1/runs/{run_id}/agents", json={})
        assert repeated.status_code == 202
        assert repeated.json()["reused"] is True
        assert workflow_calls == [run_id]
    finally:
        app.dependency_overrides.clear()


def test_agent_endpoint_blocks_completion_without_all_roles_and_final_report(database, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app.database.db import connect, get_db
    from backend.app.main import app
    from backend.app.services.reconciliation import reconcile_invoice

    with connect(database) as conn:
        run_id = reconcile_invoice(conn, "inv-correct-001")["run_id"]

    def override_db():
        conn = connect(database)
        try:
            yield conn
        finally:
            conn.close()

    incomplete = {
        "run_id": run_id,
        "agent_workflow": {
            "status": "COMPLETED",
            "roles": {role["key"]: {} for role in agent_workflow.ROLES[:-1]},
        },
        "agent_report": None,
    }
    monkeypatch.setattr("backend.app.api.routes.run_agent_workflow", lambda *_args: incomplete)
    monkeypatch.setattr("backend.app.api.routes.get_db_connection", lambda: connect(database))
    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        started = client.post(f"/api/v1/runs/{run_id}/agents", json={})
        assert started.status_code == 202
        status = client.get(f"/api/v1/runs/{run_id}/agents/status").json()
        assert status["status"] == "BLOCKED"
        assert status["error_code"] == "WORKFLOW_INCOMPLETE"
        assert status["report_ready"] is False
    finally:
        app.dependency_overrides.clear()


def test_approval_route_records_decision_then_resumes_checkpoint(database, monkeypatch, reviewer_env):
    from fastapi.testclient import TestClient
    from backend.app.database.db import connect, get_db
    from backend.app.main import app
    from backend.app.services.approvals import request_payment_approval
    from backend.app.services.reconciliation import reconcile_invoice

    with connect(database) as conn:
        run_id = reconcile_invoice(conn, "inv-correct-001")["run_id"]
        approval = request_payment_approval(conn, run_id, {"trueforge_checkpoint": {"status": "PAUSED"}})

    def override_db():
        conn = connect(database)
        try:
            yield conn
        finally:
            conn.close()

    monkeypatch.setattr("backend.app.api.routes.resume_trueforge_approval_checkpoint", lambda *args, **kwargs: {"status": "RESUMED", "agent_message": '{"mode":"SIMULATED_ONLY"}'})
    app.dependency_overrides[get_db] = override_db
    try:
        response = TestClient(app).post(
            f"/api/v1/approvals/{approval['approval_id']}/decision",
            json={"decision": "approve", "run_id": run_id, "reason": "Approve test resume"},
            auth=reviewer_env,
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "APPROVED"
        assert response.json()["trueforge_resume"]["status"] == "RESUMED"
    finally:
        app.dependency_overrides.clear()


def test_trueforge_approval_checkpoint_extracts_pending_tool_call(monkeypatch):
    calls = [
        {"id": "session-1"},
        {"id": "turn-1"},
        {"state": {"status": "paused"}},
        [
            {"type": "model.message", "tool_calls": [{"id": "call-1", "tool_info": {"type": "mcp", "name": "execute_simulated_approval"}, "function": {"arguments": '{"approval_id":"approval-1"}'}}]},
            {"type": "tool.approval_required", "thread_id": "main", "tool_calls": [{"id": "call-1"}]},
        ],
    ]
    monkeypatch.setattr(agent_workflow, "_api", lambda *args, **kwargs: calls.pop(0))
    result = agent_workflow.start_trueforge_approval_checkpoint("run-1", "approval-1")
    assert result == {
        "status": "PAUSED", "session_id": "session-1", "turn_id": "turn-1", "thread_id": "main",
        "tool_call_id": "call-1", "tool_name": "execute_simulated_approval", "approval_id": "approval-1",
    }


def test_human_decision_resumes_trueforge_with_approval_event(monkeypatch):
    calls = []
    responses = [
        {"state": {"status": "paused"}},
        {},
        {"state": {"status": "done", "output": {"content": '{"mode":"SIMULATED_ONLY"}'}}},
    ]

    def fake_api(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(agent_workflow, "_api", fake_api)
    evidence = {"trueforge_checkpoint": {"status": "PAUSED", "session_id": "session-1", "turn_id": "turn-1", "thread_id": "main", "tool_call_id": "call-1"}}
    result = agent_workflow.resume_trueforge_approval_checkpoint("approval-1", evidence, approved=True)
    assert result["status"] == "RESUMED"
    event = calls[1][2]["json"]["events"][0]
    assert event["type"] == "user.tool_approval"
    assert event["approval"] == {"status": "allow"}


def test_trueforge_http_retries_are_bounded(monkeypatch):
    attempts = []

    def fail(*args, **kwargs):
        attempts.append(1)
        raise httpx.ConnectError("offline", request=httpx.Request("GET", "http://localhost"))

    monkeypatch.setattr(agent_workflow.httpx, "request", fail)
    monkeypatch.setattr(agent_workflow.time, "sleep", lambda _: None)
    with pytest.raises(AgentWorkflowError, match="bounded retries"):
        agent_workflow._api("GET", "/agents")
    assert len(attempts) == 3


def test_trueforge_http_retry_uses_bounded_exponential_backoff(monkeypatch):
    attempts = []
    delays = []

    def unavailable(*args, **kwargs):
        attempts.append(1)
        raise httpx.ConnectError("offline", request=httpx.Request("GET", "http://localhost"))

    monkeypatch.setattr(agent_workflow.httpx, "request", unavailable)
    monkeypatch.setattr(agent_workflow.time, "sleep", delays.append)
    monkeypatch.setattr(agent_workflow, "TRUEFORGE_RETRY_LIMIT", 4)
    monkeypatch.setattr(agent_workflow, "TRUEFORGE_RETRY_BASE_DELAY_SECONDS", 0.125)
    with pytest.raises(AgentWorkflowError) as error:
        agent_workflow._api("GET", "/agents")
    assert error.value.code == "TRUEFORGE_UNAVAILABLE"
    assert len(attempts) == 4
    assert delays == [0.125, 0.25, 0.5]


def test_mcp_outage_preserves_completed_role_and_resumes_after_recovery(database, monkeypatch):
    from backend.app.database.db import connect
    from backend.app.services.audit import append_audit
    from backend.app.services.reconciliation import reconcile_invoice

    with connect(database) as conn:
        run_id = reconcile_invoice(conn, "inv-correct-001")["run_id"]
        saved_extraction = {
            "role": "invoice_extraction",
            "output": {"invoice_id": "inv-correct-001", "fields": {}, "missing_fields": [], "uncertain_fields": [], "confidence": 0.9,
                       "backend_validation": {"status": "REQUIRES_REVIEW"}},
            "trace": {"session_id": "completed-extraction"},
        }
        append_audit(conn, run_id, "test", "AGENT_ROLE_COMPLETED", saved_extraction, "2026-12-06T00:00:00+00:00")
        conn.commit()

        role_agents = {role["key"]: role["key"] for role in agent_workflow.ROLES}
        monkeypatch.setattr(agent_workflow, "ensure_role_agents", lambda: role_agents)
        monkeypatch.setattr(agent_workflow, "MCP_ROLE_RETRY_LIMIT", 3)
        monkeypatch.setattr(agent_workflow, "MCP_ROLE_RETRY_BASE_DELAY_SECONDS", 0.1)
        calls = []
        delays = []
        monkeypatch.setattr(agent_workflow.time, "sleep", delays.append)

        def recovered_call(agent_id, role, prompt, invoice_id):
            calls.append(role["key"])
            if role["key"] == "procurement_verification" and calls.count("procurement_verification") < 3:
                raise AgentWorkflowError("MCP_TOOL_FAILED", "Synthetic MCP outage", role["key"])
            key = role["key"]
            outputs = {
                "procurement_verification": {"invoice_id": invoice_id, "records_retrieved": [], "checks": [], "discrepancy_codes": []},
                "risk_analysis": {"invoice_id": invoice_id, "risk_indicators": [], "severity": "low", "investigation_questions": []},
                "decision_planning": {"invoice_id": invoice_id, "classification": "NEEDS_INVESTIGATION", "rationale": "test", "recommended_next_action": "review", "approval_required": False},
                "reconciliation_reporting": {"invoice_id": invoice_id, "summary": "test", "evidence": [], "risk_indicators": [], "approval_status": "NOT_REQUESTED", "next_steps": ["review"]},
            }
            return outputs[key], {"session_id": f"session-{key}", "tool_calls": [], "tool_responses": 0}

        monkeypatch.setattr(agent_workflow, "_run_role", recovered_call)
        result = agent_workflow.run_agent_workflow(conn, run_id)
        assert result["agent_workflow"]["status"] == "COMPLETED"
        assert calls[:3] == ["procurement_verification"] * 3
        assert "invoice_extraction" not in calls
        assert delays == [0.1, 0.2]
        retries = [json.loads(row[0]) for row in conn.execute(
            "SELECT payload_json FROM audit_logs WHERE run_id=? AND event_type='MCP_ROLE_RETRY' ORDER BY audit_id", (run_id,)
        )]
        assert [entry["delay_seconds"] for entry in retries] == [0.1, 0.2]
        completed = [row[0] for row in conn.execute(
            "SELECT json_extract(payload_json,'$.role') FROM audit_logs WHERE run_id=? AND event_type='AGENT_ROLE_COMPLETED' ORDER BY audit_id", (run_id,)
        )]
        assert completed == ["invoice_extraction", "procurement_verification", "risk_analysis", "decision_planning", "reconciliation_reporting"]
        started = [row[0] for row in conn.execute(
            "SELECT json_extract(payload_json,'$.role') FROM audit_logs WHERE run_id=? AND event_type='AGENT_ROLE_STARTED' ORDER BY audit_id", (run_id,)
        )]
        assert started == ["procurement_verification", "risk_analysis", "decision_planning", "reconciliation_reporting"]


def test_agent_failure_returns_structured_error_and_audit_event(database, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app.database.db import connect, get_db
    from backend.app.main import app
    from backend.app.services.reconciliation import reconcile_invoice

    with connect(database) as conn:
        run_id = reconcile_invoice(conn, "inv-correct-001")["run_id"]

    def override_db():
        conn = connect(database)
        try:
            yield conn
        finally:
            conn.close()

    def unavailable(*_args):
        raise AgentWorkflowError("TRUEFORGE_UNAVAILABLE", "Provider unavailable after retries.", "invoice_extraction")

    monkeypatch.setattr("backend.app.api.routes.run_agent_workflow", unavailable)
    monkeypatch.setattr("backend.app.api.routes.get_db_connection", lambda: connect(database))
    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        response = client.post(f"/api/v1/runs/{run_id}/agents", json={})
        assert response.status_code == 202
        status = client.get(f"/api/v1/runs/{run_id}/agents/status")
        assert status.status_code == 200
        assert status.json()["status"] == "BLOCKED"
        assert status.json()["error_code"] == "TRUEFORGE_UNAVAILABLE"
        with connect(database) as conn:
            audit = conn.execute("SELECT event_type,payload_json FROM audit_logs WHERE run_id=? ORDER BY audit_id DESC LIMIT 1", (run_id,)).fetchone()
            assert audit["event_type"] == "AGENT_WORKFLOW_BLOCKED"
            assert json.loads(audit["payload_json"])["role"] == "invoice_extraction"
    finally:
        app.dependency_overrides.clear()
