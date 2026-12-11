import pytest

from backend.app.services.reconciliation import reconcile_invoice


@pytest.mark.parametrize(
    ("invoice_id", "expected"),
    [
        ("inv-correct-001", "MATCHED"),
        ("inv-amount-002", "NEEDS_INVESTIGATION"),
        ("inv-duplicate-003", "NEEDS_INVESTIGATION"),
        ("inv-vendor-004", "NEEDS_INVESTIGATION"),
        ("inv-quantity-005", "NEEDS_INVESTIGATION"),
        ("inv-no-grn-006", "REJECTED_OR_BLOCKED"),
        ("inv-incomplete-007", "REJECTED_OR_BLOCKED"),
    ],
)
def test_seeded_scenario_classifications(conn, invoice_id, expected):
    result = reconcile_invoice(conn, invoice_id)
    assert result is not None
    assert result["classification"] == expected


def test_expected_discrepancy_codes(conn):
    expected = {
        "inv-amount-002": {"UNIT_PRICE_MISMATCH"},
        "inv-duplicate-003": {"POSSIBLE_DUPLICATE_INVOICE"},
        "inv-vendor-004": {"VENDOR_MISMATCH"},
        "inv-quantity-005": {"INVOICE_PO_QUANTITY_MISMATCH", "INVOICE_GRN_QUANTITY_MISMATCH"},
        "inv-no-grn-006": {"GOODS_RECEIPT_MISSING"},
        "inv-incomplete-007": {"MISSING_INFORMATION"},
    }
    for invoice_id, codes in expected.items():
        result = reconcile_invoice(conn, invoice_id)
        found = {finding["code"] for finding in result["findings"]}
        assert codes <= found


def test_unknown_invoice_returns_none(conn):
    assert reconcile_invoice(conn, "not-a-record") is None
