from __future__ import annotations

import json
import sqlite3
from typing import Any

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from backend.app.database.db import connect
from backend.app.services.approvals import (
    ApprovalError,
    execute_simulated_approval as execute_approved_simulation,
    request_payment_approval as create_payment_approval_request,
)
from backend.app.services.reconciliation import reconcile_invoice


mcp = MCPServer(
    name="bharatops-procurement",
    title="BharatOps synthetic procurement tools",
    description="Read and reconcile made-up procurement records; sensitive actions are simulated and approval-gated.",
    version="0.1.0",
)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def get_invoice(invoice_id: str) -> str:
    """Retrieve a synthetic invoice and its line items by invoice ID."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM invoices WHERE invoice_id=?", (invoice_id,)).fetchone()
        if row is None:
            return _json({"error": "INVOICE_NOT_FOUND", "invoice_id": invoice_id})
        result = dict(row)
        result["items"] = [dict(r) for r in conn.execute("SELECT * FROM invoice_items WHERE invoice_id=?", (invoice_id,)).fetchall()]
        return _json(result)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def get_purchase_order(po_number: str) -> str:
    """Retrieve a synthetic purchase order and its items by PO number."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM purchase_orders WHERE po_number=?", (po_number,)).fetchone()
        if row is None:
            return _json({"error": "PURCHASE_ORDER_NOT_FOUND", "po_number": po_number})
        result = dict(row)
        result["items"] = [dict(r) for r in conn.execute("SELECT * FROM purchase_order_items WHERE po_id=?", (result["po_id"],)).fetchall()]
        return _json(result)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def get_goods_receipt(grn_number: str) -> str:
    """Retrieve a synthetic goods receipt and its items by GRN number."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM goods_receipts WHERE grn_number=?", (grn_number,)).fetchone()
        if row is None:
            return _json({"error": "GRN_NOT_FOUND", "grn_number": grn_number})
        result = dict(row)
        result["items"] = [dict(r) for r in conn.execute("SELECT * FROM goods_receipt_items WHERE grn_id=?", (result["grn_id"],)).fetchall()]
        return _json(result)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def get_vendor(vendor_id: str) -> str:
    """Retrieve synthetic vendor identity and status."""
    with connect() as conn:
        row = conn.execute("SELECT vendor_id,name,status FROM vendors WHERE vendor_id=?", (vendor_id,)).fetchone()
        return _json(dict(row) if row else {"error": "VENDOR_NOT_FOUND", "vendor_id": vendor_id})


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def check_duplicate_invoice(vendor_id: str, invoice_number: str) -> str:
    """Find synthetic invoice records sharing both vendor ID and invoice number."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT invoice_id,invoice_number,vendor_id,invoice_date,total_paise FROM invoices WHERE vendor_id=? AND invoice_number=? ORDER BY invoice_id",
            (vendor_id, invoice_number),
        ).fetchall()
        return _json({"duplicate": len(rows) > 1, "records": [dict(r) for r in rows]})


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def get_previous_reconciliation(invoice_id: str) -> str:
    """Return saved reconciliation runs for the supplied synthetic invoice."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT r.run_id,r.status,r.started_at,x.classification,x.match_status FROM reconciliation_runs r "
            "LEFT JOIN reconciliation_results x ON x.run_id=r.run_id WHERE r.invoice_id=? ORDER BY r.started_at DESC",
            (invoice_id,),
        ).fetchall()
        return _json({"invoice_id": invoice_id, "runs": [dict(r) for r in rows]})


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def calculate_invoice_total(invoice_id: str) -> str:
    """Calculate a synthetic invoice subtotal and total in integer paise."""
    with connect() as conn:
        invoice = conn.execute("SELECT * FROM invoices WHERE invoice_id=?", (invoice_id,)).fetchone()
        if invoice is None:
            return _json({"error": "INVOICE_NOT_FOUND", "invoice_id": invoice_id})
        items = [dict(r) for r in conn.execute("SELECT quantity,unit_price_paise FROM invoice_items WHERE invoice_id=?", (invoice_id,)).fetchall()]
        if not items or any(i["quantity"] is None or i["unit_price_paise"] is None for i in items):
            return _json({"error": "INCOMPLETE_LINE_ITEMS", "invoice_id": invoice_id})
        subtotal = sum(round(float(i["quantity"]) * int(i["unit_price_paise"])) for i in items)
        return _json({"invoice_id": invoice_id, "calculated_subtotal_paise": subtotal, "declared_subtotal_paise": invoice["subtotal_paise"], "tax_paise": invoice["tax_paise"], "declared_total_paise": invoice["total_paise"]})


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def compare_quantities(invoice_id: str) -> str:
    """Compare synthetic invoice quantities with the referenced PO and GRN."""
    with connect() as conn:
        invoice = conn.execute("SELECT po_number FROM invoices WHERE invoice_id=?", (invoice_id,)).fetchone()
        if not invoice:
            return _json({"error": "INVOICE_NOT_FOUND", "invoice_id": invoice_id})
        po = conn.execute("SELECT po_id FROM purchase_orders WHERE po_number=?", (invoice["po_number"],)).fetchone() if invoice["po_number"] else None
        grn = conn.execute("SELECT grn_id FROM goods_receipts WHERE po_id=? ORDER BY received_date DESC LIMIT 1", (po["po_id"],)).fetchone() if po else None
        inv_rows = {r["sku"]: r["quantity"] for r in conn.execute("SELECT sku,quantity FROM invoice_items WHERE invoice_id=?", (invoice_id,)) if r["sku"]}
        po_rows = {r["sku"]: r["ordered_quantity"] for r in conn.execute("SELECT sku,ordered_quantity FROM purchase_order_items WHERE po_id=?", (po["po_id"],))} if po else {}
        grn_rows = {r["sku"]: r["received_quantity"] for r in conn.execute("SELECT sku,received_quantity FROM goods_receipt_items WHERE grn_id=?", (grn["grn_id"],))} if grn else {}
        comparison = []
        for sku in sorted(set(inv_rows) | set(po_rows) | set(grn_rows)):
            values = {"sku": sku, "invoice_quantity": inv_rows.get(sku), "po_quantity": po_rows.get(sku), "grn_quantity": grn_rows.get(sku)}
            values["all_equal"] = values["invoice_quantity"] is not None and values["po_quantity"] is not None and values["grn_quantity"] is not None and len({values["invoice_quantity"], values["po_quantity"], values["grn_quantity"]}) == 1
            comparison.append(values)
        return _json({"invoice_id": invoice_id, "grn_missing": grn is None, "items": comparison})


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def compare_prices(invoice_id: str) -> str:
    """Compare synthetic invoice unit prices with the referenced purchase order."""
    with connect() as conn:
        invoice = conn.execute("SELECT po_number FROM invoices WHERE invoice_id=?", (invoice_id,)).fetchone()
        if not invoice:
            return _json({"error": "INVOICE_NOT_FOUND", "invoice_id": invoice_id})
        po = conn.execute("SELECT po_id FROM purchase_orders WHERE po_number=?", (invoice["po_number"],)).fetchone() if invoice["po_number"] else None
        inv_rows = {r["sku"]: r["unit_price_paise"] for r in conn.execute("SELECT sku,unit_price_paise FROM invoice_items WHERE invoice_id=?", (invoice_id,)) if r["sku"]}
        po_rows = {r["sku"]: r["unit_price_paise"] for r in conn.execute("SELECT sku,unit_price_paise FROM purchase_order_items WHERE po_id=?", (po["po_id"],))} if po else {}
        items = []
        for sku in sorted(set(inv_rows) | set(po_rows)):
            actual, expected = inv_rows.get(sku), po_rows.get(sku)
            items.append({"sku": sku, "invoice_unit_price_paise": actual, "po_unit_price_paise": expected, "matches": actual is not None and actual == expected})
        return _json({"invoice_id": invoice_id, "items": items})


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
def perform_three_way_matching(invoice_id: str) -> str:
    """Run and persist deterministic invoice/PO/GRN checks for a synthetic invoice."""
    with connect() as conn:
        result = reconcile_invoice(conn, invoice_id)
        return _json(result or {"error": "INVOICE_NOT_FOUND", "invoice_id": invoice_id})


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
def request_payment_approval(run_id: str) -> str:
    """Create a human approval request for a matched synthetic run; this does not execute payment."""
    try:
        with connect() as conn:
            result = create_payment_approval_request(conn, run_id, {"source": "TrueForge MCP", "action": "simulated_only"})
            return _json(result)
    except ApprovalError as exc:
        return _json({"error": exc.code, "message": str(exc)})


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False))
def execute_simulated_approval(approval_id: str) -> str:
    """Execute an internal simulation only after the app records explicit human approval."""
    try:
        with connect() as conn:
            result = execute_approved_simulation(conn, approval_id, "system:trueforge-mcp")
            return _json(result)
    except ApprovalError as exc:
        return _json({"error": exc.code, "message": str(exc)})


app = mcp.streamable_http_app(host="127.0.0.1", json_response=True, stateless_http=True)

