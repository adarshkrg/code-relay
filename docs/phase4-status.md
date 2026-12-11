# BharatOps AI 2.0 — Phase 4 status

Updated 2026-12-06 (Asia/Kolkata). “Completed” means the stated evidence was observed during this work. All test records and uploaded files used for Phase 4 verification are synthetic.

## Progress checklist

| Stage | Status | Verified work and remaining blocker |
|---|---|---|
| 1. TrueForge sandbox diagnosis | **BLOCKED** | Read the current [TrueForge sandbox guide](https://trueforge.dev/sandbox) and [initial setup guide](https://trueforge.dev/harness/initial-setup). The docs list Daytona as the only provider and require a key with `write:sandboxes`, `write:snapshots`, and `manage:secrets`. No Daytona key is present; TrueForge's Windows local fallback is unsupported. WSL enumeration returned `E_ACCESSDENIED`, so Ubuntu/WSL2 and isolated execution could not be tested. No sandbox was enabled. |
| 2. Register the five Skills | **BLOCKED** | Validated the five existing local `SKILL.md` files; no duplicate files or registrations were created. TrueForge requires a sandbox and a Git-backed source; no Git remote, GitHub/GitLab credential, or sandbox is available. Live discovery/invocation remains unverified. |
| 3. MCP failure recovery | **IN PROGRESS** | TrueForge HTTP retry count, request timeout, exponential backoff and role-turn timeout are configurable and bounded. MCP tool failures/missing responses receive configurable bounded exponential retries; each retry creates a structured audit event. Completed role output is persisted and skipped on retry. Duplicate pending/unexpired approvals are reused. Tests inject an MCP-role failure, verify the earlier extraction role is not rerun, and verify successful continuation after recovery. A live MCP server outage/recovery drill remains outstanding. |
| 4. PDF and OCR extraction | **IN PROGRESS** | Added pypdf 6.21.4, verified installed and running on Python 3.14.7. Selectable-text PDF upload, parse, source retention, SHA-256, confidence and matching readiness passed an end-to-end API test. Malformed PDF is rejected. PyMuPDF was evaluated but Windows Application Control blocked its native DLL. No OCR adapter/runtime is integrated; scanned PDFs are retained as incomplete with `OCR_ENGINE_UNAVAILABLE` for human review. Scanned-document OCR is not complete. |
| 5. End-to-end scenarios | **IN PROGRESS** | Automated suite: **41 passed**. Synthetic matching, approval, extraction and workflow recovery scenarios are listed below. The MCP-outage test injects the failure at the workflow boundary; it does not substitute for the outstanding live-server outage drill. |
| 6. Dashboard/browser testing | **BLOCKED** | Updated the upload control and extraction warning display for selectable PDFs. `node --check frontend/js/app.js` passed. FastAPI health returned `{"status":"ok","mode":"synthetic-prototype"}` on an isolated test database. Edge automation was attempted twice; the local DevTools socket did not answer `Page.enable` and timed out, so no browser interaction or visual test is claimed. |
| 7. Security and audit review | **IN PROGRESS** | Confirmed the MCP app binds to `127.0.0.1`; the README's Uvicorn examples bind FastAPI to `127.0.0.1`. Uploads are size-limited, extension-checked, stored under generated names, hashed, and parsed as data; invoice text is never executed. The MCP execution tool independently checks approval state and duplicate execution. See open security findings below. |
| 8. Git hosting preparation | **IN PROGRESS** | README, architecture and `.gitignore` are present and updated. No remote is configured. Git status shows the project files as untracked; no remote was created and nothing was published. A final repository secret scan and clean commit review remain. |
| 9. Three-minute demo | **COMPLETED (script prepared)** | See [demo script](phase4-demo.md). It requires a fresh synthetic run and a human reviewer. It explicitly excludes the separately pending Phase 3 approval. The demonstration itself has not been performed. |

## Scenario test evidence

| Scenario / synthetic input | Expected | Actual | Status and test evidence |
|---|---|---|---|
| Matched invoice `inv-correct-001` | `MATCHED` | `MATCHED` | PASS — `test_seeded_scenario_classifications[inv-correct-001-MATCHED]`; PDF upload additionally completed matching in `test_selectable_text_pdf_upload_extracts_invoice_and_hashes_source`. |
| Incorrect amount `inv-amount-002` | Investigation required | `NEEDS_INVESTIGATION` | PASS — seeded scenario classification test. |
| Duplicate `inv-duplicate-003` | Investigation required | `NEEDS_INVESTIGATION` | PASS — seeded scenario classification test. |
| Vendor mismatch `inv-vendor-004` | Investigation required | `NEEDS_INVESTIGATION` | PASS — seeded scenario classification test. |
| Quantity mismatch `inv-quantity-005` | Investigation required | `NEEDS_INVESTIGATION` | PASS — seeded scenario classification test. |
| Missing GRN `inv-no-grn-006` | Block sensitive action | `REJECTED_OR_BLOCKED` | PASS — seeded scenario classification test. |
| Incomplete `inv-incomplete-007` | Block sensitive action | `REJECTED_OR_BLOCKED` | PASS — seeded scenario classification test. |
| Malformed PDF | Stop upload with structured error | HTTP 422 `INVOICE_UNREADABLE` | PASS — `test_unreadable_or_unsupported_upload_stops_safely`. |
| Scanned PDF without OCR | Preserve source; require review | HTTP 201, incomplete, confidence 0, `OCR_ENGINE_UNAVAILABLE` | PASS — safe fallback only; OCR itself is BLOCKED. |
| MCP unavailable during verification | Stop without losing earlier completed roles; resume after recovery | Injected `MCP_TOOL_FAILED`; extraction remained saved; retry completed remaining roles without repeating extraction | PASS at workflow boundary — `test_mcp_outage_preserves_completed_role_and_resumes_after_recovery`; live MCP outage drill is outstanding. |
| Approval timeout | Expire without authorization | `EXPIRED`; approval denied | PASS — `test_timeout_expires_without_approval`. |
| Human rejection | Deny simulated action | `REJECTED`; action denied | PASS — `test_approval_rejection_never_executes` and API rejection test. |
| Unauthorized simulated action | Deny pending/unapproved execution | `APPROVAL_REQUIRED`; no action result | PASS — `test_pending_and_investigation_actions_are_denied`. |
| Duplicate action retry after execution | Refuse another action for the same run | `ACTION_ALREADY_EXECUTED` | PASS — `test_executed_run_cannot_request_another_simulated_action`; update-row guard also rejects a lost race. |
| Agent/service failure | Return structured failure and audit it | HTTP 503 `TRUEFORGE_UNAVAILABLE`; `AGENT_WORKFLOW_BLOCKED` recorded | PASS — `test_agent_failure_returns_structured_error_and_audit_event`. |
| Workflow resumption | Skip successful roles and continue after recovery | All five completion events present once in order | PASS — recovery test and existing approval checkpoint resume tests. |

Final automated result: `.venv\\Scripts\\python.exe -m pytest -q` → **41 passed in 2.03s**. Syntax/compile checks: `node --check frontend/js/app.js` passed; `python -m compileall -q backend mcp_server tests` passed; `python -m pip check` reported no broken requirements. Browser testing is separately blocked as stated above.

## Security findings

- The approve/reject endpoint has no login or identity verification in this local prototype. Its actor field is client-supplied; approval gating enforces a recorded state but does not authenticate the person who chose it. Run only in a trusted local environment.
- SQLite audit rows are append-style in application code but are not tamper-proof against a local database writer. There is no external immutable audit sink.
- Localhost binding is the documented deployment posture; a caller can override Uvicorn's host at launch. Do not expose either API or MCP listener to a public network.
- The browser test harness could not reach an Edge DevTools command. Responsive layout, keyboard interaction, and visual rendering remain unverified.
- No banking, payment, vendor-contact or external procurement integration exists. The only write-like action is the approval-gated local `SIMULATED_ONLY` record.

## Existing approval kept untouched

The separately pending Phase 3 request `c683c939-3e95-46cf-a7fb-4fa152aed8b4` was read using SQLite read-only mode after implementation. It remains `PENDING`, linked to run `111cadee-b299-4f79-96d7-a714b48f80ca`, with `execution_result = NULL`. No approve, reject, investigate, resume, expiry update or other write was made to that request.
