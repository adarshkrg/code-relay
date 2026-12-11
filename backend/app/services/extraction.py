from __future__ import annotations

import csv
import io
import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any


LABELS = {
    "vendor_name": r"vendor\s+name",
    "vendor_id": r"vendor\s+id",
    "invoice_number": r"invoice\s+(?:number|no\.?|#)",
    "invoice_date": r"invoice\s+date",
    "po_number": r"(?:purchase\s+order|po)\s+(?:number|no\.?|#)",
    "subtotal": r"subtotal",
    "tax": r"tax(?:\s+amount)?",
    "total": r"(?:invoice\s+)?total(?:\s+amount)?",
}
REQUIRED = ("vendor_id", "invoice_number", "invoice_date", "po_number", "subtotal_paise", "tax_paise", "total_paise")


def extract_pdf_text(data: bytes) -> tuple[str, str, str | None]:
    """Read selectable text from a bounded synthetic PDF; scanned pages require optional OCR."""
    from io import BytesIO
    from pypdf import PdfReader

    try:
        document = PdfReader(BytesIO(data), strict=True)
        if document.is_encrypted:
            raise ValueError("Encrypted PDFs are not supported.")
        if len(document.pages) < 1 or len(document.pages) > 20:
            raise ValueError("PDF must contain between 1 and 20 pages.")
        pages = [page.extract_text() or "" for page in document.pages]
    except Exception as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError("PDF is invalid or unreadable.") from exc
    combined = "\n".join(pages)[:1_000_000]
    if any(len(page.strip()) < 40 for page in pages):
        return combined, "pdf-text", "OCR_ENGINE_UNAVAILABLE"
    if combined.strip():
        return combined, "pdf-text", None
    return "", "pdf-unreadable", "OCR_ENGINE_UNAVAILABLE"


def _paise(value: Any) -> int | None:
    if value is None:
        return None
    text = re.sub(r"^(?:INR|RS\.?|₹)\s*", "", str(value).strip(), flags=re.IGNORECASE).replace(",", "")
    try:
        return int((Decimal(text) * 100).quantize(Decimal("1")))
    except (InvalidOperation, ValueError):
        return None


def _extract_json(text: str) -> dict[str, Any] | None:
    try:
        document = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(document, dict):
        return None
    result = {key: document.get(key) for key in ("vendor_name", "vendor_id", "invoice_number", "invoice_date", "po_number")}
    result["subtotal_paise"] = _paise(document.get("subtotal"))
    result["tax_paise"] = _paise(document.get("tax"))
    result["total_paise"] = _paise(document.get("total"))
    result["items"] = []
    for item in document.get("items", []) if isinstance(document.get("items", []), list) else []:
        if not isinstance(item, dict):
            continue
        result["items"].append({
            "sku": item.get("sku"),
            "description": str(item.get("description", "Unspecified synthetic item"))[:500],
            "quantity": _number(item.get("quantity")),
            "unit_price_paise": _paise(item.get("unit_price")),
            "tax_paise": _paise(item.get("tax", 0)),
        })
    return result


def _number(value: Any) -> float | None:
    try:
        number = float(value)
        return number if number >= 0 else None
    except (TypeError, ValueError):
        return None


def _strip_label(value: str, label: str) -> str:
    return re.sub(rf"^\s*{label}\s*[:=]\s*", "", value, flags=re.IGNORECASE).strip()


def extract_invoice(text: str) -> dict[str, Any]:
    """Extract a small, explicit synthetic invoice format without executing document content."""
    parsed = _extract_json(text)
    method = "json"
    if parsed is None:
        method = "labeled-text"
        fields: dict[str, Any] = {}
        for field, label in LABELS.items():
            match = re.search(rf"^\s*{label}\s*:\s*(.*?)\s*$", text, re.IGNORECASE | re.MULTILINE)
            fields[field] = match.group(1).strip() if match else None
        parsed = {
            "vendor_name": fields["vendor_name"],
            "vendor_id": fields["vendor_id"],
            "invoice_number": fields["invoice_number"],
            "invoice_date": fields["invoice_date"],
            "po_number": fields["po_number"],
            "subtotal_paise": _paise(fields["subtotal"]),
            "tax_paise": _paise(fields["tax"]),
            "total_paise": _paise(fields["total"]),
            "items": [],
        }
        for line in text.splitlines():
            if not re.match(r"^\s*item\s*:", line, re.IGNORECASE):
                continue
            columns = next(csv.reader([re.sub(r"^\s*item\s*:\s*", "", line, flags=re.IGNORECASE)], delimiter="|", skipinitialspace=True))
            if len(columns) < 5:
                continue
            parsed["items"].append({
                "sku": _strip_label(columns[0], "SKU") or None,
                "description": _strip_label(columns[1], "Description")[:500] or "Unspecified synthetic item",
                "quantity": _number(_strip_label(columns[2], "Quantity")),
                "unit_price_paise": _paise(_strip_label(columns[3], "Unit Price")),
                "tax_paise": _paise(_strip_label(columns[4], "Tax")),
            })

    missing = [key for key in REQUIRED if not parsed.get(key)]
    if not parsed.get("items"):
        missing.append("items")
    total_fields = len(REQUIRED) + 1
    present = total_fields - len(missing)
    return {
        **parsed,
        "currency": "INR",
        "missing_fields": missing,
        "uncertain_fields": [],
        "confidence": round(present / total_fields, 2),
        "method": method if present else "unreadable",
        "extraction_status": "COMPLETE" if not missing else "INCOMPLETE",
    }


def validate_agent_extraction(text: str, agent_output: dict[str, Any]) -> dict[str, Any]:
    """Compare model-extracted values with the supported deterministic source parser."""
    canonical = extract_invoice(text) if text.strip() else None
    if canonical is None or canonical["extraction_status"] != "COMPLETE":
        return {"status": "REQUIRES_REVIEW", "mismatches": ["source_unavailable_or_incomplete"], "canonical_method": canonical.get("method") if canonical else None}
    fields = agent_output.get("fields") if isinstance(agent_output.get("fields"), dict) else {}
    mismatches: list[str] = []
    for key in ("vendor_id", "invoice_number", "invoice_date", "po_number"):
        if fields.get(key) != canonical.get(key):
            mismatches.append(key)
    for name, canonical_key in (("subtotal", "subtotal_paise"), ("tax", "tax_paise"), ("total", "total_paise")):
        extracted = fields.get(f"{name}_paise")
        if extracted is None:
            extracted = _paise(fields.get(name))
        try:
            equal = int(extracted) == canonical[canonical_key]
        except (TypeError, ValueError):
            equal = False
        if not equal:
            mismatches.append(name)
    model_items = fields.get("items") if isinstance(fields.get("items"), list) else []
    canonical_items = canonical.get("items", [])
    if len(model_items) != len(canonical_items):
        mismatches.append("items.count")
    for index, expected in enumerate(canonical_items):
        actual = model_items[index] if index < len(model_items) and isinstance(model_items[index], dict) else {}
        for key in ("sku", "description"):
            if key == "sku" and actual.get(key) != expected.get(key):
                mismatches.append(f"items[{index}].{key}")
        try:
            quantity_matches = float(actual.get("quantity")) == float(expected.get("quantity"))
        except (TypeError, ValueError):
            quantity_matches = False
        if not quantity_matches:
            mismatches.append(f"items[{index}].quantity")
        unit_price = actual.get("unit_price_paise")
        if unit_price is None:
            unit_price = _paise(actual.get("unit_price"))
        try:
            price_matches = int(unit_price) == expected.get("unit_price_paise")
        except (TypeError, ValueError):
            price_matches = False
        if not price_matches:
            mismatches.append(f"items[{index}].unit_price")
    return {"status": "VERIFIED" if not mismatches else "MISMATCH", "mismatches": mismatches, "canonical_method": canonical["method"]}
