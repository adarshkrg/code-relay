from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from backend.app.database.db import connect, initialize_database
from backend.app.services.audit import append_audit


NOW = datetime.now(timezone.utc).isoformat()

VENDORS = [
    ("ven-syn-001", "Mango Circuit Works (Synthetic)", "SYN-TAX-0001", "ACTIVE", NOW),
    ("ven-syn-002", "Riverstone Components (Synthetic)", "SYN-TAX-0002", "ACTIVE", NOW),
    ("ven-syn-003", "Blue Kite Industrial (Synthetic)", "SYN-TAX-0003", "SUSPENDED", NOW),
]

SCENARIOS = {
    "inv-correct-001": "MATCHED: invoice, PO and GRN quantities and prices agree.",
    "inv-amount-002": "NEEDS_INVESTIGATION: invoice unit price and total exceed the PO.",
    "inv-duplicate-003": "NEEDS_INVESTIGATION: duplicate vendor and invoice number.",
    "inv-vendor-004": "NEEDS_INVESTIGATION: invoice vendor differs from PO vendor.",
    "inv-quantity-005": "NEEDS_INVESTIGATION: invoice quantity differs from PO and GRN.",
    "inv-no-grn-006": "NEEDS_INVESTIGATION: no goods receipt exists for the PO.",
    "inv-incomplete-007": "REJECTED_OR_BLOCKED: required invoice information is incomplete.",
}


def seed_database(path: str | Path | None = None) -> None:
    initialize_database(path)
    with connect(path) as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO vendors(vendor_id,name,tax_identifier,status,created_at) VALUES(?,?,?,?,?)",
            VENDORS,
        )
        pos = [
            ("po-id-001", "PO-SYN-001", "ven-syn-001", "2026-10-01", "INR", "OPEN"),
            ("po-id-002", "PO-SYN-002", "ven-syn-002", "2026-10-02", "INR", "OPEN"),
            ("po-id-003", "PO-SYN-003", "ven-syn-001", "2026-10-03", "INR", "OPEN"),
            ("po-id-004", "PO-SYN-004", "ven-syn-002", "2026-10-04", "INR", "OPEN"),
            ("po-id-005", "PO-SYN-005", "ven-syn-001", "2026-10-05", "INR", "OPEN"),
            ("po-id-006", "PO-SYN-006", "ven-syn-002", "2026-10-06", "INR", "OPEN"),
        ]
        conn.executemany(
            "INSERT OR IGNORE INTO purchase_orders(po_id,po_number,vendor_id,order_date,currency,status) VALUES(?,?,?,?,?,?)",
            pos,
        )
        po_items = [
            ("poi-001", "po-id-001", "SKU-SYN-A", "Synthetic sensor module", 10, 10000),
            ("poi-002", "po-id-002", "SKU-SYN-B", "Synthetic relay pack", 5, 20000),
            ("poi-003", "po-id-003", "SKU-SYN-C", "Synthetic control board", 4, 15000),
            ("poi-004", "po-id-004", "SKU-SYN-D", "Synthetic cable bundle", 10, 5000),
            ("poi-005", "po-id-005", "SKU-SYN-E", "Synthetic valve unit", 6, 12000),
            ("poi-006", "po-id-006", "SKU-SYN-F", "Synthetic bracket set", 3, 8000),
        ]
        conn.executemany(
            "INSERT OR IGNORE INTO purchase_order_items(item_id,po_id,sku,description,ordered_quantity,unit_price_paise) VALUES(?,?,?,?,?,?)",
            po_items,
        )
        grns = [
            ("grn-id-001", "GRN-SYN-001", "po-id-001", "2026-10-03", "RECEIVED"),
            ("grn-id-002", "GRN-SYN-002", "po-id-002", "2026-10-04", "RECEIVED"),
            ("grn-id-003", "GRN-SYN-003", "po-id-003", "2026-10-05", "RECEIVED"),
            ("grn-id-004", "GRN-SYN-004", "po-id-004", "2026-10-06", "RECEIVED"),
            ("grn-id-005", "GRN-SYN-005", "po-id-005", "2026-10-07", "RECEIVED"),
        ]
        conn.executemany(
            "INSERT OR IGNORE INTO goods_receipts(grn_id,grn_number,po_id,received_date,status) VALUES(?,?,?,?,?)",
            grns,
        )
        grn_items = [
            ("gri-001", "grn-id-001", "SKU-SYN-A", "Synthetic sensor module", 10),
            ("gri-002", "grn-id-002", "SKU-SYN-B", "Synthetic relay pack", 5),
            ("gri-003", "grn-id-003", "SKU-SYN-C", "Synthetic control board", 4),
            ("gri-004", "grn-id-004", "SKU-SYN-D", "Synthetic cable bundle", 10),
            ("gri-005", "grn-id-005", "SKU-SYN-E", "Synthetic valve unit", 6),
        ]
        conn.executemany(
            "INSERT OR IGNORE INTO goods_receipt_items(item_id,grn_id,sku,description,received_quantity) VALUES(?,?,?,?,?)",
            grn_items,
        )
        invoices = [
            ("inv-correct-001", "INV-SYN-001", "2026-10-04", "ven-syn-001", "PO-SYN-001", "INR", 100000, 18000, 118000, "COMPLETE", None, None, NOW),
            ("inv-amount-002", "INV-SYN-002", "2026-10-05", "ven-syn-002", "PO-SYN-002", "INR", 110000, 19800, 129800, "COMPLETE", None, None, NOW),
            ("inv-duplicate-003", "INV-SYN-DUP-003", "2026-10-07", "ven-syn-001", "PO-SYN-001", "INR", 100000, 18000, 118000, "COMPLETE", None, None, NOW),
            ("inv-prior-duplicate-003", "INV-SYN-DUP-003", "2026-09-25", "ven-syn-001", "PO-SYN-001", "INR", 100000, 18000, 118000, "COMPLETE", None, None, NOW),
            ("inv-vendor-004", "INV-SYN-004", "2026-10-07", "ven-syn-001", "PO-SYN-004", "INR", 50000, 9000, 59000, "COMPLETE", None, None, NOW),
            ("inv-quantity-005", "INV-SYN-005", "2026-10-08", "ven-syn-001", "PO-SYN-005", "INR", 96000, 17280, 113280, "COMPLETE", None, None, NOW),
            ("inv-no-grn-006", "INV-SYN-006", "2026-10-09", "ven-syn-002", "PO-SYN-006", "INR", 24000, 4320, 28320, "COMPLETE", None, None, NOW),
            ("inv-incomplete-007", None, None, None, "PO-SYN-001", "INR", None, None, None, "INCOMPLETE", None, None, NOW),
        ]
        conn.executemany(
            """INSERT OR IGNORE INTO invoices(
                invoice_id,invoice_number,invoice_date,vendor_id,po_number,currency,
                subtotal_paise,tax_paise,total_paise,extraction_status,source_path,source_sha256,created_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            invoices,
        )
        invoice_items = [
            ("ii-001", "inv-correct-001", "SKU-SYN-A", "Synthetic sensor module", 10, 10000, 18000),
            ("ii-002", "inv-amount-002", "SKU-SYN-B", "Synthetic relay pack", 5, 22000, 19800),
            ("ii-003", "inv-duplicate-003", "SKU-SYN-A", "Synthetic sensor module", 10, 10000, 18000),
            ("ii-004", "inv-vendor-004", "SKU-SYN-D", "Synthetic cable bundle", 10, 5000, 9000),
            ("ii-005", "inv-quantity-005", "SKU-SYN-E", "Synthetic valve unit", 8, 12000, 17280),
            ("ii-006", "inv-no-grn-006", "SKU-SYN-F", "Synthetic bracket set", 3, 8000, 4320),
            ("ii-007", "inv-incomplete-007", None, "Unspecified synthetic item", None, None, None),
        ]
        conn.executemany(
            "INSERT OR IGNORE INTO invoice_items(item_id,invoice_id,sku,description,quantity,unit_price_paise,tax_paise) VALUES(?,?,?,?,?,?,?)",
            invoice_items,
        )
        conn.execute(
            "INSERT OR IGNORE INTO invoice_items(item_id,invoice_id,sku,description,quantity,unit_price_paise,tax_paise) VALUES(?,?,?,?,?,?,?)",
            ("ii-prior-003", "inv-prior-duplicate-003", "SKU-SYN-A", "Synthetic sensor module", 10, 10000, 18000),
        )
        if not conn.execute("SELECT 1 FROM audit_logs WHERE actor='system:seed' AND event_type='SYNTHETIC_DATA_SEEDED' LIMIT 1").fetchone():
            append_audit(conn, None, "system:seed", "SYNTHETIC_DATA_SEEDED", {"scenario_count": 7}, NOW)
        conn.commit()


if __name__ == "__main__":
    seed_database()
    print(f"Initialized and seeded synthetic database: {SCENARIOS}")
