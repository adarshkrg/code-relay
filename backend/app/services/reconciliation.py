from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.app.services.audit import append_audit


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _items(conn: sqlite3.Connection, table: str, fk: str, record_id: str) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(f"SELECT * FROM {table} WHERE {fk}=?", (record_id,)).fetchall()]


def _record_audit(conn: sqlite3.Connection, run_id: str | None, actor: str, event: str, payload: dict[str, Any]) -> None:
    append_audit(conn, run_id, actor, event, payload, utc_now())


def reconcile_invoice(
    conn: sqlite3.Connection,
    invoice_id: str,
    po_number: str | None = None,
    grn_number: str | None = None,
    trueforge_session_id: str | None = None,
) -> dict[str, Any] | None:
    """Run deterministic three-way checks against stored synthetic procurement records."""
    invoice_row = conn.execute("SELECT * FROM invoices WHERE invoice_id=?", (invoice_id,)).fetchone()
    if invoice_row is None:
        return None
    invoice = dict(invoice_row)
    resolved_po_number = po_number or invoice.get("po_number")
    po_row = conn.execute("SELECT * FROM purchase_orders WHERE po_number=?", (resolved_po_number,)).fetchone() if resolved_po_number else None
    po = _dict(po_row)
    resolved_grn_number = grn_number
    if not resolved_grn_number and po:
        grn_row = conn.execute("SELECT * FROM goods_receipts WHERE po_id=? ORDER BY received_date DESC LIMIT 1", (po["po_id"],)).fetchone()
        resolved_grn_number = grn_row["grn_number"] if grn_row else None
    grn_row = conn.execute("SELECT * FROM goods_receipts WHERE grn_number=?", (resolved_grn_number,)).fetchone() if resolved_grn_number else None
    grn = _dict(grn_row)

    run_id = str(uuid.uuid4())
    started = utc_now()
    conn.execute(
        "INSERT INTO reconciliation_runs(run_id,invoice_id,po_number,grn_number,trueforge_session_id,status,current_step,started_at) VALUES(?,?,?,?,?,'RUNNING','verification',?)",
        (run_id, invoice_id, resolved_po_number, resolved_grn_number, trueforge_session_id, started),
    )
    _record_audit(conn, run_id, "system:deterministic-engine", "RECONCILIATION_STARTED", {"invoice_id": invoice_id})

    invoice_items = _items(conn, "invoice_items", "invoice_id", invoice_id)
    po_items = _items(conn, "purchase_order_items", "po_id", po["po_id"]) if po else []
    grn_items = _items(conn, "goods_receipt_items", "grn_id", grn["grn_id"]) if grn else []
    vendor = _dict(conn.execute("SELECT * FROM vendors WHERE vendor_id=?", (invoice.get("vendor_id"),)).fetchone()) if invoice.get("vendor_id") else None

    findings: list[dict[str, Any]] = []
    missing_fields = [
        field for field in ("invoice_number", "invoice_date", "vendor_id", "total_paise")
        if invoice.get(field) is None or invoice.get(field) == ""
    ]
    if not invoice_items:
        missing_fields.append("line_items")
    for item in invoice_items:
        if not item.get("sku"):
            missing_fields.append("line_item.sku")
        if item.get("quantity") is None:
            missing_fields.append("line_item.quantity")
        if item.get("unit_price_paise") is None:
            missing_fields.append("line_item.unit_price")
    missing_fields = sorted(set(missing_fields))
    if missing_fields:
        findings.append({"code": "MISSING_INFORMATION", "severity": "high", "evidence": {"fields": missing_fields}})

    if not po:
        findings.append({"code": "PURCHASE_ORDER_NOT_FOUND", "severity": "high", "evidence": {"po_number": resolved_po_number}})
    if not grn:
        findings.append({"code": "GOODS_RECEIPT_MISSING", "severity": "high", "evidence": {"grn_number": resolved_grn_number, "po_number": resolved_po_number}})
    if invoice.get("vendor_id") and not vendor:
        findings.append({"code": "VENDOR_NOT_FOUND", "severity": "high", "evidence": {"vendor_id": invoice["vendor_id"]}})
    elif vendor and vendor["status"] != "ACTIVE":
        findings.append({"code": "VENDOR_NOT_ACTIVE", "severity": "high", "evidence": {"vendor_id": vendor["vendor_id"], "status": vendor["status"]}})
    if po and invoice.get("vendor_id") and po["vendor_id"] != invoice["vendor_id"]:
        findings.append({"code": "VENDOR_MISMATCH", "severity": "high", "evidence": {"invoice_vendor_id": invoice["vendor_id"], "po_vendor_id": po["vendor_id"]}})
    if grn and po and grn["po_id"] != po["po_id"]:
        findings.append({"code": "GRN_PO_MISMATCH", "severity": "high", "evidence": {"grn_po_id": grn["po_id"], "expected_po_id": po["po_id"]}})

    if invoice.get("vendor_id") and invoice.get("invoice_number"):
        dupes = conn.execute(
            "SELECT invoice_id FROM invoices WHERE vendor_id=? AND invoice_number=? AND invoice_id<>? ORDER BY invoice_id",
            (invoice["vendor_id"], invoice["invoice_number"], invoice_id),
        ).fetchall()
        if dupes:
            findings.append({"code": "POSSIBLE_DUPLICATE_INVOICE", "severity": "high", "evidence": {"invoice_number": invoice["invoice_number"], "prior_invoice_ids": [r["invoice_id"] for r in dupes]}})

    comparisons: list[dict[str, Any]] = []
    inv_by_sku = {i["sku"]: i for i in invoice_items if i.get("sku")}
    po_by_sku = {i["sku"]: i for i in po_items if i.get("sku")}
    grn_by_sku = {i["sku"]: i for i in grn_items if i.get("sku")}
    for sku in sorted(set(inv_by_sku) | set(po_by_sku) | set(grn_by_sku)):
        inv_i, po_i, grn_i = inv_by_sku.get(sku), po_by_sku.get(sku), grn_by_sku.get(sku)
        row = {"sku": sku, "invoice": {}, "purchase_order": {}, "goods_receipt": {}}
        if inv_i:
            row["invoice"] = {"quantity": inv_i.get("quantity"), "unit_price_paise": inv_i.get("unit_price_paise")}
        if po_i:
            row["purchase_order"] = {"quantity": po_i.get("ordered_quantity"), "unit_price_paise": po_i.get("unit_price_paise")}
        if grn_i:
            row["goods_receipt"] = {"quantity": grn_i.get("received_quantity")}
        comparisons.append(row)
        if inv_i and po_i:
            if inv_i.get("quantity") is not None and abs(float(inv_i["quantity"]) - float(po_i["ordered_quantity"])) > 1e-6:
                findings.append({"code": "INVOICE_PO_QUANTITY_MISMATCH", "severity": "high", "evidence": {"sku": sku, "invoice_quantity": inv_i["quantity"], "po_quantity": po_i["ordered_quantity"]}})
            if inv_i.get("unit_price_paise") is not None and int(inv_i["unit_price_paise"]) != int(po_i["unit_price_paise"]):
                findings.append({"code": "UNIT_PRICE_MISMATCH", "severity": "high", "evidence": {"sku": sku, "invoice_unit_price_paise": inv_i["unit_price_paise"], "po_unit_price_paise": po_i["unit_price_paise"]}})
        if inv_i and grn_i and inv_i.get("quantity") is not None and abs(float(inv_i["quantity"]) - float(grn_i["received_quantity"])) > 1e-6:
            findings.append({"code": "INVOICE_GRN_QUANTITY_MISMATCH", "severity": "high", "evidence": {"sku": sku, "invoice_quantity": inv_i["quantity"], "received_quantity": grn_i["received_quantity"]}})
        if po_i and grn_i and abs(float(po_i["ordered_quantity"]) - float(grn_i["received_quantity"])) > 1e-6:
            findings.append({"code": "PO_GRN_QUANTITY_MISMATCH", "severity": "high", "evidence": {"sku": sku, "po_quantity": po_i["ordered_quantity"], "received_quantity": grn_i["received_quantity"]}})

    calculated_subtotal = None
    if all(i.get("quantity") is not None and i.get("unit_price_paise") is not None for i in invoice_items) and invoice_items:
        calculated_subtotal = sum(round(float(i["quantity"]) * int(i["unit_price_paise"])) for i in invoice_items)
        if invoice.get("subtotal_paise") is not None and calculated_subtotal != invoice["subtotal_paise"]:
            findings.append({"code": "SUBTOTAL_CALCULATION_MISMATCH", "severity": "high", "evidence": {"calculated_subtotal_paise": calculated_subtotal, "declared_subtotal_paise": invoice["subtotal_paise"]}})
    if invoice_items and all(i.get("tax_paise") is not None for i in invoice_items) and invoice.get("tax_paise") is not None:
        calculated_tax = sum(int(i["tax_paise"]) for i in invoice_items)
        if calculated_tax != invoice["tax_paise"]:
            findings.append({"code": "TAX_CALCULATION_MISMATCH", "severity": "high", "evidence": {"calculated_tax_paise": calculated_tax, "declared_tax_paise": invoice["tax_paise"]}})
    if invoice.get("subtotal_paise") is not None and invoice.get("tax_paise") is not None and invoice.get("total_paise") is not None:
        expected_total = invoice["subtotal_paise"] + invoice["tax_paise"]
        if expected_total != invoice["total_paise"]:
            findings.append({"code": "TOTAL_CALCULATION_MISMATCH", "severity": "high", "evidence": {"calculated_total_paise": expected_total, "declared_total_paise": invoice["total_paise"]}})
    if po and invoice.get("currency") != po.get("currency"):
        findings.append({"code": "CURRENCY_MISMATCH", "severity": "high", "evidence": {"invoice_currency": invoice.get("currency"), "po_currency": po.get("currency")}})

    blocked = bool(missing_fields or not po or not vendor or not grn)
    classification = "REJECTED_OR_BLOCKED" if blocked else ("MATCHED" if not findings else "NEEDS_INVESTIGATION")
    match_status = "INCOMPLETE" if missing_fields else ("MATCHED" if not findings else "MISMATCHED")
    result = {
        "run_id": run_id,
        "invoice": {k: invoice.get(k) for k in ("invoice_id", "invoice_number", "invoice_date", "vendor_id", "currency", "subtotal_paise", "tax_paise", "total_paise")},
        "vendor": vendor,
        "purchase_order": {**po, "items": po_items} if po else None,
        "goods_receipt": {**grn, "items": grn_items} if grn else None,
        "invoice_items": invoice_items,
        "comparisons": comparisons,
        "calculated_subtotal_paise": calculated_subtotal,
        "classification": classification,
        "match_status": match_status,
        "findings": findings,
        "recommended_next_action": (
            "Request a complete invoice and manually review missing records." if blocked else
            "Investigate the listed discrepancies; do not proceed with a simulated action." if findings else
            "Three-way checks passed. A human must still approve any simulated action."
        ),
    }
    completed = utc_now()
    conn.execute("UPDATE reconciliation_runs SET status='COMPLETED',current_step='reporting',completed_at=? WHERE run_id=?", (completed, run_id))
    conn.execute(
        "INSERT INTO reconciliation_results(result_id,run_id,classification,match_status,result_json,created_at) VALUES(?,?,?,?,?,?)",
        (str(uuid.uuid4()), run_id, classification, match_status, json.dumps(result, sort_keys=True), completed),
    )
    _record_audit(conn, run_id, "system:deterministic-engine", "RECONCILIATION_COMPLETED", {"classification": classification, "finding_count": len(findings)})
    conn.commit()
    return result


def report_for_run(conn: sqlite3.Connection, run_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT r.run_id,r.status,r.started_at,r.completed_at,x.result_json "
        "FROM reconciliation_runs r JOIN reconciliation_results x ON x.run_id=r.run_id WHERE r.run_id=?",
        (run_id,),
    ).fetchone()
    if not row:
        return None
    report = json.loads(row["result_json"])
    report["run"] = {"run_id": row["run_id"], "status": row["status"], "started_at": row["started_at"], "completed_at": row["completed_at"]}
    report["audit_events"] = [dict(r) for r in conn.execute("SELECT actor,event_type,payload_json,created_at FROM audit_logs WHERE run_id=? ORDER BY audit_id", (run_id,)).fetchall()]
    report["approval_requests"] = [dict(r) for r in conn.execute("SELECT approval_id,proposed_action,status,actor,decision_reason,requested_at,expires_at,decided_at,execution_result FROM approval_requests WHERE run_id=? ORDER BY requested_at", (run_id,)).fetchall()]
    role_outputs: dict[str, Any] = {}
    role_traces: dict[str, Any] = {}
    checkpoint = None
    for event in report["audit_events"]:
        if event["event_type"] == "AGENT_ROLE_COMPLETED":
            payload = json.loads(event["payload_json"])
            role_outputs[payload.get("role", event["actor"])] = payload.get("output")
            role_traces[payload.get("role", event["actor"])] = payload.get("trace")
        elif event["event_type"] == "TRUEFORGE_APPROVAL_PAUSED":
            checkpoint = json.loads(event["payload_json"])
    if role_outputs or checkpoint:
        report["agent_workflow"] = {
            "status": "COMPLETED" if len(role_outputs) == 5 else "IN_PROGRESS",
            "roles": role_outputs,
            "trace": role_traces,
            "approval_checkpoint": checkpoint,
        }
    final_agent_report = conn.execute(
        "SELECT payload_json FROM audit_logs WHERE run_id=? AND event_type='AGENT_FINAL_REPORT' ORDER BY audit_id DESC LIMIT 1", (run_id,),
    ).fetchone()
    if final_agent_report:
        report["agent_report"] = json.loads(final_agent_report["payload_json"])
        if report["approval_requests"]:
            latest_approval = report["approval_requests"][-1]
            report["agent_report"]["approval_status"] = latest_approval["status"]
            if latest_approval["execution_result"]:
                report["agent_report"]["approval_status"] = "SIMULATED_ONLY_EXECUTED"
                report["agent_report"]["next_steps"] = ["The approved simulated action was recorded. No real payment was made."]
    return report
