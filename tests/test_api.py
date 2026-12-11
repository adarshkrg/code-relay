from fastapi.testclient import TestClient
import pytest
import sqlite3

from backend.app.api.routes import router
from backend.app.database.db import connect, get_db
from backend.app.database.seed import seed_database
from backend.app.main import app
from backend.app.services.approvals import request_payment_approval
from backend.app.services.reconciliation import reconcile_invoice


def test_api_run_and_report(database):
    def override_db():
        conn = connect(database)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        response = client.post("/api/v1/runs", json={"invoice_id": "inv-correct-001"})
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["classification"] == "MATCHED"
        run_id = body["run_id"]
        assert client.get(f"/api/v1/runs/{run_id}").status_code == 200
        assert client.get(f"/api/v1/runs/{run_id}/report").json()["classification"] == "MATCHED"
        assert "RECONCILIATION_COMPLETED" in client.get(f"/api/v1/runs/{run_id}/events").text
        assert client.get("/api/v1/dashboard/summary").json()["matched_invoices"] == 1
        assert client.post("/api/v1/runs", json={"invoice_id": "absent"}).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_api_records_approval_rejection(database, reviewer_env):
    seed_database(database)
    with connect(database) as conn:
        run = reconcile_invoice(conn, "inv-correct-001")
        approval = request_payment_approval(conn, run["run_id"], {"source": "api-test"})

    def override_db():
        conn = connect(database)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        response = client.post(
            f"/api/v1/approvals/{approval['approval_id']}/decision",
            json={"decision": "reject", "run_id": run["run_id"], "reason": "Test rejection"},
            auth=reviewer_env,
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "REJECTED"
        assert response.json()["actor"] == "synthetic-reviewer"
        assert client.get("/api/v1/approvals?status=pending").json()["approvals"] == []
    finally:
        app.dependency_overrides.clear()


def _approval_for_api(database):
    with connect(database) as conn:
        run_id = reconcile_invoice(conn, "inv-correct-001")["run_id"]
        approval = request_payment_approval(conn, run_id, {"source": "synthetic-auth-test"})
        return run_id, approval["approval_id"]


def _install_test_db(database):
    def override_db():
        conn = connect(database)
        try:
            yield conn
        finally:
            conn.close()
    app.dependency_overrides[get_db] = override_db


def test_approval_decision_requires_authenticated_identity(database, reviewer_env):
    run_id, approval_id = _approval_for_api(database)
    _install_test_db(database)
    try:
        response = TestClient(app).post(
            f"/api/v1/approvals/{approval_id}/decision",
            json={"decision": "approve", "run_id": run_id},
        )
        assert response.status_code == 401
        assert response.json()["detail"]["code"] == "REVIEWER_IDENTITY_REQUIRED"
    finally:
        app.dependency_overrides.clear()


def test_approval_decision_rejects_wrong_credentials(database, reviewer_env):
    run_id, approval_id = _approval_for_api(database)
    _install_test_db(database)
    try:
        response = TestClient(app).post(
            f"/api/v1/approvals/{approval_id}/decision",
            json={"decision": "approve", "run_id": run_id},
            auth=("intruder", "wrong-password"),
        )
        assert response.status_code == 401
        assert response.json()["detail"]["code"] == "REVIEWER_AUTH_INVALID"
    finally:
        app.dependency_overrides.clear()


def test_resume_requires_authenticated_identity(database, reviewer_env):
    run_id, approval_id = _approval_for_api(database)
    _install_test_db(database)
    try:
        response = TestClient(app).post(
            f"/api/v1/approvals/{approval_id}/resume", json={"run_id": run_id},
        )
        assert response.status_code == 401
        assert response.json()["detail"]["code"] == "REVIEWER_IDENTITY_REQUIRED"
        with connect(database) as conn:
            assert conn.execute("SELECT status FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()[0] == "PENDING"
    finally:
        app.dependency_overrides.clear()


def test_pending_approval_cannot_resume_trueforge(database, reviewer_env, monkeypatch):
    run_id, approval_id = _approval_for_api(database)
    _install_test_db(database)
    monkeypatch.setattr("backend.app.api.routes.resume_trueforge_approval_checkpoint", lambda *args, **kwargs: pytest.fail("pending approval attempted to resume"))
    try:
        response = TestClient(app).post(
            f"/api/v1/approvals/{approval_id}/resume", json={"run_id": run_id}, auth=reviewer_env,
        )
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "APPROVAL_DECISION_REQUIRED"
        with connect(database) as conn:
            assert conn.execute("SELECT status FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()[0] == "PENDING"
    finally:
        app.dependency_overrides.clear()


def test_resume_requires_matching_run_id(database, reviewer_env):
    run_id, approval_id = _approval_for_api(database)
    with connect(database) as conn:
        other_run_id = reconcile_invoice(conn, "inv-correct-001")["run_id"]
    _install_test_db(database)
    try:
        response = TestClient(app).post(
            f"/api/v1/approvals/{approval_id}/resume", json={"run_id": other_run_id}, auth=reviewer_env,
        )
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "APPROVAL_RUN_MISMATCH"
        with connect(database) as conn:
            assert conn.execute("SELECT status FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()[0] == "PENDING"
    finally:
        app.dependency_overrides.clear()


def test_decision_requires_matching_run_id_and_does_not_change_request(database, reviewer_env):
    run_id, approval_id = _approval_for_api(database)
    with connect(database) as conn:
        other_run_id = reconcile_invoice(conn, "inv-correct-001")["run_id"]
    _install_test_db(database)
    try:
        response = TestClient(app).post(
            f"/api/v1/approvals/{approval_id}/decision",
            json={"decision": "approve", "run_id": other_run_id},
            auth=reviewer_env,
        )
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "APPROVAL_RUN_MISMATCH"
        with connect(database) as conn:
            assert conn.execute("SELECT status FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()[0] == "PENDING"
    finally:
        app.dependency_overrides.clear()


def test_duplicate_approval_decision_is_rejected(database, reviewer_env):
    run_id, approval_id = _approval_for_api(database)
    _install_test_db(database)
    client = TestClient(app)
    try:
        first = client.post(f"/api/v1/approvals/{approval_id}/decision", json={"decision": "reject", "run_id": run_id}, auth=reviewer_env)
        second = client.post(f"/api/v1/approvals/{approval_id}/decision", json={"decision": "approve", "run_id": run_id}, auth=reviewer_env)
        assert first.status_code == 200
        assert second.status_code == 409
        assert second.json()["detail"]["code"] == "APPROVAL_NOT_PENDING"
    finally:
        app.dependency_overrides.clear()


def test_agent_named_identity_cannot_be_configured_as_reviewer(database, monkeypatch):
    monkeypatch.setenv("BHARATOPS_REVIEWER_USERNAME", "bharatops-decision-planning")
    monkeypatch.setenv("BHARATOPS_REVIEWER_PASSWORD", "synthetic-test-password")
    _install_test_db(database)
    try:
        response = TestClient(app).get("/api/v1/reviewer/session", auth=("bharatops-decision-planning", "synthetic-test-password"))
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "REVIEWER_IDENTITY_INVALID"
    finally:
        app.dependency_overrides.clear()


def test_approval_decisions_are_disabled_when_reviewer_is_not_configured(database, monkeypatch):
    monkeypatch.delenv("BHARATOPS_REVIEWER_USERNAME", raising=False)
    monkeypatch.delenv("BHARATOPS_REVIEWER_PASSWORD", raising=False)
    _install_test_db(database)
    try:
        response = TestClient(app).get("/api/v1/reviewer/session", auth=("some-user", "some-password"))
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "REVIEWER_AUTH_NOT_CONFIGURED"
    finally:
        app.dependency_overrides.clear()


def test_decision_identity_comes_from_auth_not_request_actor(database, reviewer_env):
    run_id, approval_id = _approval_for_api(database)
    _install_test_db(database)
    try:
        response = TestClient(app).post(
            f"/api/v1/approvals/{approval_id}/decision",
            json={"decision": "reject", "run_id": run_id, "actor": "forged-agent"},
            auth=reviewer_env,
        )
        assert response.status_code == 422
        with connect(database) as conn:
            assert conn.execute("SELECT status FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()[0] == "PENDING"
    finally:
        app.dependency_overrides.clear()


def test_authenticated_expired_decision_is_rejected_and_audited(database, reviewer_env):
    from datetime import datetime, timedelta, timezone

    run_id, approval_id = _approval_for_api(database)
    expired_at = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    with connect(database) as conn:
        conn.execute("UPDATE approval_requests SET expires_at=? WHERE approval_id=?", (expired_at, approval_id))
        conn.commit()
    _install_test_db(database)
    try:
        response = TestClient(app).post(
            f"/api/v1/approvals/{approval_id}/decision",
            json={"decision": "approve", "run_id": run_id}, auth=reviewer_env,
        )
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "APPROVAL_EXPIRED"
        with connect(database) as conn:
            assert conn.execute("SELECT status FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()[0] == "EXPIRED"
            assert conn.execute("SELECT COUNT(*) FROM audit_chain").fetchone()[0] == conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
    finally:
        app.dependency_overrides.clear()


def test_dashboard_reads_do_not_mutate_expired_pending_approvals(database):
    from datetime import datetime, timedelta, timezone

    run_id, approval_id = _approval_for_api(database)
    expired_at = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    with connect(database) as conn:
        conn.execute("UPDATE approval_requests SET expires_at=? WHERE approval_id=?", (expired_at, approval_id))
        conn.commit()
        audit_before = conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
    _install_test_db(database)
    try:
        client = TestClient(app)
        assert client.get("/api/v1/dashboard/summary").json()["pending_approvals"] == 0
        assert client.get("/api/v1/approvals?status=pending").json()["approvals"] == []
        with connect(database) as conn:
            assert conn.execute("SELECT status FROM approval_requests WHERE approval_id=?", (approval_id,)).fetchone()[0] == "PENDING"
            assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == audit_before
    finally:
        app.dependency_overrides.clear()


def test_api_blocks_approval_for_mismatch(database):
    def override_db():
        conn = connect(database)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        run = client.post("/api/v1/runs", json={"invoice_id": "inv-amount-002"})
        assert run.status_code == 201
        assert run.json()["classification"] == "NEEDS_INVESTIGATION"
        response = client.post(f"/api/v1/runs/{run.json()['run_id']}/approval", json={})
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "ACTION_BLOCKED"
    finally:
        app.dependency_overrides.clear()


def test_database_unavailable_returns_503_and_logs_only_sqlite_code(caplog):
    def broken_db():
        raise sqlite3.OperationalError("synthetic unavailable database")
        yield

    app.dependency_overrides[get_db] = broken_db
    try:
        response = TestClient(app).get("/api/v1/dashboard/summary")
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "DATABASE_UNAVAILABLE"
        assert "SQLITE_ERROR" in caplog.text
        assert "synthetic unavailable database" not in caplog.text
    finally:
        app.dependency_overrides.clear()
