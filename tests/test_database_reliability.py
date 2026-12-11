from __future__ import annotations

from fastapi.testclient import TestClient
from datetime import datetime, timezone

from backend.app.database.db import connect, get_db
from backend.app.main import app
from backend.app.services.reconciliation import reconcile_invoice


def test_wal_read_endpoints_remain_available_during_writer_transaction(database):
    with connect(database) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        run_id = reconcile_invoice(conn, "inv-correct-001")["run_id"]
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO agent_workflow_states(run_id,status,current_role,attempt,started_at,updated_at) "
            "VALUES(?,'RUNNING','procurement_verification',1,?,?)",
            (run_id, now, now),
        )
        conn.commit()

    def override_db():
        conn = connect(database)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = override_db
    writer = connect(database)
    try:
        writer.execute("BEGIN EXCLUSIVE")
        client = TestClient(app)
        for _ in range(10):
            summary = client.get("/api/v1/dashboard/summary")
            approvals = client.get("/api/v1/approvals?status=pending")
            status = client.get(f"/api/v1/runs/{run_id}/agents/status")
            assert summary.status_code == 200, summary.text
            assert approvals.status_code == 200, approvals.text
            assert status.status_code == 200, status.text
            assert status.json()["status"] == "RUNNING"
            assert status.json()["report_ready"] is False
    finally:
        writer.rollback()
        writer.close()
        app.dependency_overrides.clear()
