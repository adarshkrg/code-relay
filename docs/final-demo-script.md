# BharatOps AI 2.0 — provisional three-minute demo script

**Status: not yet cleared for a live competition demo.** The local TrueForge service was unavailable during Phase 6 stabilization. The following is a runbook for a future live execution, not a record of a completed demo. Use only a fresh synthetic test run; do not present screenshots or previous output as live execution.

## Preconditions

- Run the API and MCP server against a verified, migrated or fresh synthetic database.
- Configure synthetic reviewer credentials in the API process environment; never put them in the repository or screen-share them.
- Confirm TrueForge and Ollama health, all five role agents, and the configured MCP tools.
- Confirm no pending workflow from an earlier test is being reused. Create a new synthetic run.
- Keep the API bound to loopback. Do not use or alter the expired Phase 3 approval.

## Timed sequence

| Time | Live action / narration |
|---|---|
| 0:00–0:20 | “BharatOps compares a synthetic invoice with purchase-order and goods-receipt evidence. It does not connect to a real payment system.” |
| 0:20–0:40 | Upload `data/synthetic/sample-invoice.txt`; show the extracted invoice ID and source hash. |
| 0:40–1:15 | Start one new reconciliation and the five specialist roles. Show each role's actual status and the MCP calls made by verification and risk analysis. |
| 1:15–1:40 | Show invoice, PO, and GRN findings from the deterministic reconciliation. Do not claim a match unless the displayed evidence says `MATCHED`. |
| 1:40–2:00 | Show the decision and reporting output. For a discrepancy, explain the exact finding; do not claim fraud. |
| 2:00–2:20 | On an eligible matched synthetic run, show the genuine TrueForge `execute_simulated_approval` pause and the pending BharatOps approval. |
| 2:20–2:40 | Have the designated human reviewer sign in and make their own explicit decision. Do not let an agent or this script decide. |
| 2:40–2:55 | Show the actual final report, decision, simulated action status (if any), and audit verification. |
| 2:55–3:00 | “A model can recommend; only a human can authorize. No real payment was made.” |

If any role, MCP call, approval pause, decision, final report, or audit check is missing, stop and describe the run as incomplete. Do not substitute prerecorded results.
