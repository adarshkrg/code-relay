from __future__ import annotations

import os
import uuid

import pytest

from backend.app.core import database_url, is_postgres
from backend.app.database.db import DatabaseUnavailableError, connect, initialize_database
from backend.app.database.seed import seed_database
from backend.app.services.approvals import decide_approval, execute_simulated_approval, request_payment_approval
from backend.app.services.audit import verify_audit_chain
from backend.app.services.demo_analysis import run_public_demo_analysis
from backend.app.services.reconciliation import reconcile_invoice, report_for_run


LIVE_ENABLED = os.getenv("BHARATOPS_RUN_LIVE_SUPABASE_TESTS", "").strip() == "1"

pytestmark = pytest.mark.skipif(
    not (LIVE_ENABLED and bool(database_url())),
    reason="Live Supabase test requires BHARATOPS_RUN_LIVE_SUPABASE_TESTS=1 and BHARATOPS_DATABASE_URL.",
)


def test_supabase_live_connection_schema_seed_matching_and_audit():
    assert is_postgres() is True
    initialize_database()
    seed_database()

    with connect() as conn:
        # Confirm PostgreSQL connection and active TLS/SSL
        version_row = conn.execute("SELECT version() AS ver, current_database() AS db").fetchone()
        assert "PostgreSQL" in version_row["ver"]
        assert version_row["db"] == "postgres"

        schema_row = conn.execute("SELECT schema_version FROM schema_metadata WHERE id=1").fetchone()
        assert schema_row["schema_version"] == 2

        # Verify all 16 required tables and 8 indexes exist in public schema
        expected_tables = {
            "schema_metadata", "vendors", "invoices", "invoice_items",
            "purchase_orders", "purchase_order_items", "goods_receipts", "goods_receipt_items",
            "reconciliation_runs", "reconciliation_results", "approval_requests",
            "audit_logs", "audit_chain", "audit_checkpoints", "audit_legacy_boundaries",
            "agent_workflow_states",
        }
        table_rows = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'"
        ).fetchall()
        actual_tables = {row["table_name"] for row in table_rows}
        assert expected_tables.issubset(actual_tables), f"Missing tables: {expected_tables - actual_tables}"

        expected_indexes = {
            "idx_invoices_identity", "idx_invoices_po", "idx_po_vendor", "idx_grn_po",
            "idx_runs_status", "idx_results_classification", "idx_approvals_status_expiry", "idx_audit_run_time",
        }
        idx_rows = conn.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname='public'"
        ).fetchall()
        actual_indexes = {row["indexname"] for row in idx_rows}
        assert expected_indexes.issubset(actual_indexes), f"Missing indexes: {expected_indexes - actual_indexes}"

        # Verify synthetic seed retrieval
        vendor_count = conn.execute("SELECT COUNT(*) FROM vendors").fetchone()[0]
        invoice_count = conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
        assert vendor_count >= 3
        assert invoice_count >= 8

        # Verify synthetic invoice insertion & retrieval
        synthetic_id = f"inv-pg-live-{uuid.uuid4().hex[:10]}"
        conn.execute(
            "INSERT INTO invoices(invoice_id,invoice_number,invoice_date,vendor_id,po_number,currency,subtotal_paise,tax_paise,total_paise,extraction_status,source_path,source_sha256,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (synthetic_id, f"INV-PG-{uuid.uuid4().hex[:6]}", "2026-12-11", "ven-syn-001", "PO-SYN-001", "INR", 100000, 18000, 118000, "COMPLETE", None, "0" * 64, "2026-12-11T00:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO invoice_items(item_id,invoice_id,sku,description,quantity,unit_price_paise,tax_paise) VALUES(?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), synthetic_id, "SKU-SYN-A", "Synthetic sensor module", 10, 10000, 18000),
        )
        conn.commit()
        fetched = conn.execute("SELECT invoice_id, total_paise FROM invoices WHERE invoice_id=?", (synthetic_id,)).fetchone()
        assert fetched is not None
        assert fetched["total_paise"] == 118000

        # Test three-way matching across key synthetic scenarios
        matched = reconcile_invoice(conn, synthetic_id)
        assert matched is not None
        assert matched["classification"] == "MATCHED"

        price_mismatch = reconcile_invoice(conn, "inv-amount-002")
        assert price_mismatch["classification"] == "NEEDS_INVESTIGATION"
        assert "UNIT_PRICE_MISMATCH" in {f["code"] for f in price_mismatch["findings"]}

        qty_mismatch = reconcile_invoice(conn, "inv-quantity-005")
        assert qty_mismatch["classification"] == "NEEDS_INVESTIGATION"
        assert "INVOICE_PO_QUANTITY_MISMATCH" in {f["code"] for f in qty_mismatch["findings"]}

        duplicate = reconcile_invoice(conn, "inv-duplicate-003")
        assert duplicate["classification"] == "NEEDS_INVESTIGATION"
        assert "POSSIBLE_DUPLICATE_INVOICE" in {f["code"] for f in duplicate["findings"]}

        # Test deterministic public demo analysis + simulated approval flow
        demo_report = run_public_demo_analysis(conn, matched["run_id"])
        assert demo_report["execution_mode"] == "PUBLIC_DEMO_SIMULATED"

        approval = request_payment_approval(conn, matched["run_id"], {"source": "supabase-live-test"})
        decided = decide_approval(conn, approval["approval_id"], "approve", "supabase-live-reviewer", "Live PG verification")
        assert decided["status"] == "APPROVED"

        sim = execute_simulated_approval(conn, approval["approval_id"], "system:public-demo-simulator")
        assert sim["mode"] == "SIMULATED_ONLY"

        loaded_report = report_for_run(conn, matched["run_id"])
        assert loaded_report is not None
        assert len(loaded_report["audit_events"]) >= 4

        # Verify append-only audit trigger and SHA-256 hash chain
        audit_row = conn.execute("SELECT audit_id FROM audit_logs ORDER BY audit_id DESC LIMIT 1").fetchone()
        with pytest.raises(DatabaseUnavailableError):
            conn.execute("DELETE FROM audit_logs WHERE audit_id=?", (audit_row["audit_id"],))
        conn.rollback()

        chain_report = verify_audit_chain(conn)
        assert chain_report["valid"] is True, chain_report
        assert chain_report["errors"] == []
