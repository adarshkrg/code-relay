# Phase 6 end-to-end evidence

Updated 2026-12-10. This report separates deterministic tests from the unverified TrueForge/browser workflow. No prerecorded output is represented as a live demonstration.

## Isolated synthetic scenarios

Each run below used a fresh temporary seeded SQLite database. The DB was removed after collection. The deterministic reconciliation report and audit chain completed; no TrueForge role or MCP call was attempted.

| Scenario | Run ID | Deterministic run status / classification / finding | Agent workflow / MCP / errors | Report generation |
|---|---|---|---|---|
| Fully matched invoice (`inv-correct-001`) | `09ace35a-c254-422b-9c9a-56f98df37211` | Completed / `MATCHED` / none | Not run; zero role start/completion events; MCP/retries/errors not observed | Deterministic report generated; TrueForge report not generated |
| Unit-price mismatch (`inv-amount-002`) | `9a898a57-b8c5-4c99-97eb-48d408d5cfcf` | Completed / `NEEDS_INVESTIGATION` / `UNIT_PRICE_MISMATCH` | Not run; zero role start/completion events; MCP/retries/errors not observed | Deterministic report generated; TrueForge report not generated |
| Duplicate invoice (`inv-duplicate-003`) | `0f59c57e-257f-4618-847e-21c6e48353ea` | Completed / `NEEDS_INVESTIGATION` / `POSSIBLE_DUPLICATE_INVOICE` | Not run; zero role start/completion events; MCP/retries/errors not observed | Deterministic report generated; TrueForge report not generated |

For each scenario, the five configured role names (`invoice_extraction`, `procurement_verification`, `risk_analysis`, `decision_planning`, and `reconciliation_reporting`) were not invoked. No agent retry count or role error can be reported because TrueForge was unavailable and the agent workflow was not started.

The fresh database audit verifier returned `valid: true` with no errors.

## Dashboard and database reliability evidence

- Prior isolated exclusive-lock reproduction: HTTP 503 at 2,549 ms with safe log code `SQLITE_BUSY`; read endpoint returned HTTP 200 after releasing the lock. The old browser-run 503s are not all proven to share this cause.
- Regression test: 10 rounds × (dashboard summary, pending approvals, workflow status) while the synthetic workflow row was `RUNNING` and an exclusive SQLite writer transaction was held. Actual response codes: **30 × HTTP 200**. Final-suite pytest test-call duration: **0.41 s**.
- Browser harness: stalled dashboard GETs were canceled by the configured timeout and retried 4 times per endpoint. The dashboard rendered timeout errors; that startup check made GETs only. A separate mocked agent-start timeout produced exactly one POST and one status GET, with no repost. The harness shortened timer duration and mocked the network; it did not run the backend.

## Live execution status

The local TrueForge service was not accepting connections on port 8790 during this continuation. The existing API/MCP ports were left untouched to avoid interacting with the original project database or an existing service. Therefore there is no verified Phase 6 evidence for:

- all five roles completing on a new run;
- per-role MCP calls and retry counts from a live agent execution;
- a generated TrueForge final report;
- a genuine paused `execute_simulated_approval` tool call;
- a human reviewer decision, TrueForge resume, or simulated action result;
- full browser refresh/interruption/unauthorized/expired approval flow on the live stack.

The expired Phase 3 approval was not changed, resumed, or executed. Do not use any existing approval for a demo. Repeat the workflow only with a new synthetic run after TrueForge is available and reviewer credentials are set in the isolated API process.
