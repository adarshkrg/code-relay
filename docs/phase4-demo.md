# BharatOps AI 2.0 — three-minute synthetic demo

**Prerequisite:** FastAPI, MCP and TrueForge are already running on loopback; seed data is synthetic. Use a fresh synthetic matched invoice/run for the demo. A human reviewer must make the decision live. Do not open or decide the separately pending Phase 3 request `c683c939-3e95-46cf-a7fb-4fa152aed8b4` as part of this demo.

| Time | Action | Show |
|---|---|---|
| 0:00–0:20 | Open the BharatOps dashboard and call out the synthetic-only label. | Processed/matched/flagged counts and approval center. No real payment rail is connected. |
| 0:20–0:40 | Upload `data/synthetic/sample-invoice.txt`. | Stored invoice ID, extraction status, confidence and source hash. |
| 0:40–1:00 | Run deterministic checks. | `MATCHED`, synthetic vendor, PO and GRN evidence. |
| 1:00–1:35 | Run five TrueForge agents on this fresh run. | Five specialist roles; verification and risk MCP call names; source validation and report. |
| 1:35–1:55 | Point out the approval request and TrueForge's paused `execute_simulated_approval` checkpoint. | Pending request, matching run ID, expiry and no executed result. |
| 1:55–2:20 | Ask the designated human reviewer to choose approve, reject or investigate for this fresh demo request. | Recorded actor/reason/time; never click on the old Phase 3 request. |
| 2:20–2:40 | If the fresh request is approved, show TrueForge resume and MCP's independent approval check. If rejected/investigated, show the blocked outcome instead. | In either path, show only `SIMULATED_ONLY` or no execution. No real payment occurs. |
| 2:40–3:00 | Open the final report and audit events. | Matching evidence, agent results, final human state and actionable next step. |

**Fallback for an unavailable dependency:** show a seeded discrepancy such as `inv-amount-002`, explain that missing providers fail closed, and use the deterministic report. Do not claim that a live agent, sandbox, Skill, OCR engine or browser flow ran if it did not.
