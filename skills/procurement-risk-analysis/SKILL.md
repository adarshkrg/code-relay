---
name: procurement-risk-analysis
description: Identify duplicate invoices, vendor inconsistencies, missing data and procurement anomalies without asserting fraud.
---

# Procurement risk analysis

1. Check duplicate identity using vendor ID plus invoice number; cite all matching prior invoice IDs.
2. Check invoice vendor identity and active status against the PO vendor record.
3. Review quantity, unit price, tax, total, missing document and unusual amount findings.
4. Separate observed evidence from interpretation. An anomaly is a reason to investigate, not proof of fraud.
5. Do not recommend payment when any material mismatch or missing record remains unresolved.
6. Return JSON with `risk_indicators`, `evidence`, `severity`, and `investigation_questions`.
