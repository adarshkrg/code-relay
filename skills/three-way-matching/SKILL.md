---
name: three-way-matching
description: Reconcile invoice lines against purchase orders and goods receipts using evidence-preserving quantity and price checks.
---

# Three-way matching

1. Retrieve the invoice, PO, GRN, vendor and prior invoice records through procurement tools. Never invent missing records.
2. Match line items by SKU. Report unmatched SKUs explicitly; do not silently match by similar descriptions.
3. Compare invoice quantities to PO ordered quantities and GRN received quantities. Compare PO ordered quantities to GRN received quantities.
4. Compare invoice unit prices with PO unit prices and calculate line extensions in integer paise.
5. Validate declared subtotal, tax and total against the line calculations and supplied tax values. Report both expected and actual values.
6. If records are missing or disagree, stop sensitive actions and return findings with source identifiers.
7. Return structured JSON with `match_status`, `comparisons`, `mismatched_fields`, `evidence`, and `recommended_next_action`.
