from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend.app.database.db import DatabaseUnavailableError, connect, get_db
from backend.app.database.seed import SCENARIOS
from backend.app.main import app
from backend.app.security import reset_rate_limiter
from backend.app.services.audit import verify_audit_chain
from backend.app.services.agent_workflow import AgentWorkflowError


@pytest.fixture
def demo_client(database, monkeypatch):
    monkeypatch.setenv("BHARATOPS_PUBLIC_DEMO_MODE", "true")
    monkeypatch.setenv("BHARATOPS_CORS_ORIGINS", "https://bharatops-demo.vercel.app")
    monkeypatch.setenv("BHARATOPS_STORE_UPLOADS_ON_DISK", "false")
    reset_rate_limiter()

    def override_db():
        conn = connect(database)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = override_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        reset_rate_limiter()


def test_public_demo_health_and_info(demo_client):
    health = demo_client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["mode"] == "public-demo-synthetic"
    assert body["public_demo_mode"] is True
    assert body["agent_runtime"] == "simulated-deterministic"
    assert body["external_ai_dependencies"] is False
    assert body["simulated_only"] is True

    info = demo_client.get("/api/v1/demo/info")
    assert info.status_code == 200
    info_body = info.json()
    assert info_body["public_demo_mode"] is True
    assert info_body["execution_mode"] == "PUBLIC_DEMO_SIMULATED"
    assert info_body["live_agents_enabled"] is False
    assert info_body["trueforge_enabled"] is False
    assert info_body["ollama_enabled"] is False
    assert info_body["mcp_enabled"] is False
    assert {item["invoice_id"] for item in info_body["scenarios"]} == set(SCENARIOS.keys())


def test_public_demo_cors_and_frontend_config(database, monkeypatch):
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware
    from backend.app.api.routes import router as api_router
    from backend.app.core import cors_allowed_origins

    monkeypatch.setenv("BHARATOPS_PUBLIC_DEMO_MODE", "true")
    monkeypatch.setenv("BHARATOPS_CORS_ORIGINS", "https://bharatops-demo.vercel.app")
    origins = cors_allowed_origins()
    assert origins == ["https://bharatops-demo.vercel.app"]

    cors_app = FastAPI()
    cors_app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    cors_app.include_router(api_router)
    client = TestClient(cors_app)

    allowed = client.options(
        "/api/v1/demo/info",
        headers={"Origin": "https://bharatops-demo.vercel.app", "Access-Control-Request-Method": "GET"},
    )
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "https://bharatops-demo.vercel.app"

    disallowed = client.options(
        "/api/v1/demo/info",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in disallowed.headers

    # Verify vercel.json disables FastAPI framework auto-detection and .vercelignore excludes Python services
    vercel_cfg = json.loads(Path("vercel.json").read_text(encoding="utf-8"))
    assert vercel_cfg.get("framework") is None
    assert "framework" in vercel_cfg
    assert vercel_cfg.get("outputDirectory") == "frontend"
    vercel_ignore = Path(".vercelignore").read_text(encoding="utf-8")
    for excluded in ("backend/", "mcp_server/", "requirements*.txt"):
        assert excluded in vercel_ignore

    # Verify vercel build config generator supports both VITE_API_BASE_URL and BHARATOPS_API_BASE_URL
    script = Path("scripts/build-vercel-config.mjs").resolve()
    config_file = Path("frontend/js/config.js").resolve()
    original_config = config_file.read_text(encoding="utf-8")
    try:
        for env_key in ("VITE_API_BASE_URL", "BHARATOPS_API_BASE_URL"):
            proc = subprocess.run(
                ["node", str(script)],
                env={**subprocess.os.environ, env_key: "https://bharatops-api.onrender.com/"},
                capture_output=True,
                text=True,
                check=True,
            )
            assert "https://bharatops-api.onrender.com" in proc.stdout
            generated = config_file.read_text(encoding="utf-8")
            assert 'apiBaseUrl: "https://bharatops-api.onrender.com"' in generated
    finally:
        config_file.write_text(original_config, encoding="utf-8")


@pytest.mark.parametrize(
    "invoice_id,expected_class,expected_code",
    [
        ("inv-correct-001", "MATCHED", None),
        ("inv-amount-002", "NEEDS_INVESTIGATION", "UNIT_PRICE_MISMATCH"),
        ("inv-duplicate-003", "NEEDS_INVESTIGATION", "POSSIBLE_DUPLICATE_INVOICE"),
        ("inv-vendor-004", "NEEDS_INVESTIGATION", "VENDOR_MISMATCH"),
        ("inv-quantity-005", "NEEDS_INVESTIGATION", "INVOICE_PO_QUANTITY_MISMATCH"),
        ("inv-no-grn-006", "REJECTED_OR_BLOCKED", "GOODS_RECEIPT_MISSING"),
        ("inv-incomplete-007", "REJECTED_OR_BLOCKED", "MISSING_INFORMATION"),
    ],
)
def test_public_demo_all_synthetic_scenarios_without_trueforge_or_ollama(
    demo_client, monkeypatch, invoice_id, expected_class, expected_code
):
    def forbid_external_ai(*args, **kwargs):
        raise AssertionError("Public demo must not call TrueForge, Ollama, or MCP.")

    monkeypatch.setattr("backend.app.services.agent_workflow._api", forbid_external_ai)
    monkeypatch.setattr("httpx.request", forbid_external_ai)

    run_resp = demo_client.post("/api/v1/runs", json={"invoice_id": invoice_id})
    assert run_resp.status_code == 201, run_resp.text
    run_body = run_resp.json()
    assert run_body["classification"] == expected_class
    if expected_code:
        assert expected_code in {f["code"] for f in run_body["findings"]}

    run_id = run_body["run_id"]
    wf_resp = demo_client.post(f"/api/v1/runs/{run_id}/agents", json={})
    assert wf_resp.status_code == 202, wf_resp.text
    wf_body = wf_resp.json()
    assert wf_body["status"] == "COMPLETED"
    assert wf_body["execution_mode"] == "PUBLIC_DEMO_SIMULATED"
    assert wf_body["live_agents_executed"] is False
    assert wf_body["simulated_only"] is True

    status_resp = demo_client.get(f"/api/v1/runs/{run_id}/agents/status")
    assert status_resp.status_code == 200
    status_body = status_resp.json()
    assert status_body["status"] == "COMPLETED"
    assert status_body["execution_mode"] == "PUBLIC_DEMO_SIMULATED"
    assert status_body["live_agents_executed"] is False
    assert status_body["report_ready"] is True
    assert status_body["result"]["agent_workflow"]["execution_mode"] == "PUBLIC_DEMO_SIMULATED"
    assert status_body["result"]["agent_workflow"]["live_agents_executed"] is False


def test_public_demo_upload_skips_ephemeral_disk_and_completes_simulated_approval(
    demo_client, database, reviewer_env, monkeypatch
):
    def forbid_external(*args, **kwargs):
        raise AssertionError("No external AI or payment call allowed in public demo.")

    monkeypatch.setattr("backend.app.services.agent_workflow._api", forbid_external)
    monkeypatch.setattr("httpx.request", forbid_external)

    sample = Path("data/synthetic/sample-invoice.txt").read_bytes()
    upload = demo_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("sample-invoice.txt", sample, "text/plain")},
    )
    assert upload.status_code == 201, upload.text
    invoice_id = upload.json()["invoice_id"]

    with connect(database) as conn:
        row = conn.execute("SELECT source_path, source_sha256 FROM invoices WHERE invoice_id=?", (invoice_id,)).fetchone()
        assert row["source_path"] is None
        assert row["source_sha256"] == upload.json()["source_sha256"]

    run_id = demo_client.post("/api/v1/runs", json={"invoice_id": invoice_id}).json()["run_id"]
    demo_client.post(f"/api/v1/runs/{run_id}/agents", json={})

    approvals = demo_client.get("/api/v1/approvals?status=pending").json()["approvals"]
    assert len(approvals) == 1
    approval_id = approvals[0]["approval_id"]

    # Unauthorized approval attempts must fail
    assert demo_client.post(
        f"/api/v1/approvals/{approval_id}/decision",
        json={"decision": "approve", "run_id": run_id},
    ).status_code == 401
    assert demo_client.post(
        f"/api/v1/approvals/{approval_id}/decision",
        json={"decision": "approve", "run_id": run_id},
        auth=("synthetic-reviewer", "wrong-pass"),
    ).status_code == 401

    # Authenticated approval executes SIMULATED_ONLY without external payment or vendor notification
    approved = demo_client.post(
        f"/api/v1/approvals/{approval_id}/decision",
        json={"decision": "approve", "run_id": run_id, "reason": "Public demo approval check"},
        auth=reviewer_env,
    )
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["status"] == "APPROVED"
    assert body["simulated_resolution"]["mode"] == "SIMULATED_ONLY"
    assert body["simulated_resolution"]["real_payment_executed"] is False
    assert body["simulated_resolution"]["vendor_notified"] is False
    assert body["simulated_resolution"]["execution_mode"] == "PUBLIC_DEMO_SIMULATED"

    report = demo_client.get(f"/api/v1/runs/{run_id}/report").json()
    assert report["approval_requests"][0]["status"] == "APPROVED"
    assert json.loads(report["approval_requests"][0]["execution_result"])["mode"] == "SIMULATED_ONLY"

    with connect(database) as conn:
        assert verify_audit_chain(conn)["valid"] is True


def test_public_demo_mismatched_run_cannot_approve_or_execute(demo_client, reviewer_env):
    run_id = demo_client.post("/api/v1/runs", json={"invoice_id": "inv-amount-002"}).json()["run_id"]
    demo_client.post(f"/api/v1/runs/{run_id}/agents", json={})
    assert demo_client.get("/api/v1/approvals?status=pending").json()["approvals"] == []
    create = demo_client.post(f"/api/v1/runs/{run_id}/approval", json={})
    assert create.status_code == 403


def test_database_failure_handling_returns_generic_503(monkeypatch):
    def broken_db():
        raise DatabaseUnavailableError("DATABASE_UNAVAILABLE", "simulated connection outage")

    app.dependency_overrides[get_db] = broken_db
    try:
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/api/v1/dashboard/summary")
        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert detail["code"] == "DATABASE_UNAVAILABLE"
        assert "postgres://" not in resp.text and "password" not in resp.text.lower()
    finally:
        app.dependency_overrides.clear()
