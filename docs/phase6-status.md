# BharatOps AI 2.0 — Phase 6 status

Updated 2026-12-10. Scope remained the synthetic-only local prototype. The expired Phase 3 approval was not read or changed in this work; no approval was made, resumed, or executed.

## Prioritized findings and disposition

1. **SQLite-backed dashboard failures — reliability improvement implemented; historical cause not fully proven.** A prior isolated lock reproduction returned HTTP 503 after 2,549 ms and logged `SQLITE_BUSY`; releasing the lock restored HTTP 200. This does not prove every historical browser 503 had the same cause. SQLite errors retain generic client responses and log only SQLite error name/code. WAL is enabled for new or migrated databases. Repeated GETs now have an abort timeout, bounded retries, and visible errors.
2. **Four-role/final-report failure — completion invariant implemented; live recovery unverified.** The previous run stopped at the reporting role timeout. The worker now refuses to persist `COMPLETED` unless all five role outputs, all five role-completion audit events, and the final report exist. The status route reports an incomplete stored result as blocked, and the start route can resume it. A regression test covers this condition. TrueForge is currently unavailable in this environment, so no live five-agent recovery was run.
3. **Dashboard polling — bounded and read-only.** Workflow startup remains a single POST. Status, summary, and approval polling use GET only; status errors do not re-submit or restart a run. The monitor has bounded backoff and displays a terminal recovery error.
4. **Reviewer credentials — not configured in the normal process environment.** Test-only synthetic credentials are used by automated tests. Approval decisions remain disabled until both environment variables are configured. No credentials were written to source or local config.
5. **Legacy audit schema — migration path and synthetic migration test exist; original database left untouched.** The original file is schema version 0 with 148 legacy audit rows and no `audit_chain`. It passed SQLite `quick_check` in read-only mode. The backup-first migration was not run against it.

## Verification

- Full automated suite: **62 passed** (see [final test report](final-test-report.md)).
- Polling-under-lock regression: ten rounds of summary, approval, and workflow-status GETs; all 30 responses were HTTP 200. Pytest measured the test call at 0.41 seconds in the final suite. The SQLite database contained a synthetic workflow state marked `RUNNING` while an exclusive writer transaction was held; this is a database contention test, not a live TrueForge run.
- Browser timeout simulation: hanging dashboard GETs were aborted, surfaced as a timeout, and retried four times for each endpoint. A separate agent-start timeout mock recorded exactly one workflow POST followed by one status GET; it did not resubmit. These used mocked browser fetches and are not an API outage or end-to-end workflow test.
- Three isolated deterministic scenarios: matched, unit-price discrepancy, and duplicate invoice; all expected classifications and the fresh audit chain verified. TrueForge roles/MCP were not run for these records.
- `node --check frontend/js/app.js`, Python compilation, `pip check`, and the focused Pylance diagnostic were run. Pylance reported one unused `BaseModel` import in `routes.py`; it was left unchanged as unrelated to this stabilization.

## Readiness and blockers

| Capability | Status | Evidence / blocker |
|---|---|---|
| Deterministic reconciliation | Implemented and tested | Synthetic matched, mismatch, duplicate, vendor, quantity, missing-GRN, and incomplete fixtures. |
| Five TrueForge roles and MCP | Implemented; live Phase 6 run not verified | Local TrueForge port 8790 was not accepting connections. Do not claim a completed five-role demo. |
| Reviewer decision | Implemented; normal environment not configured | Both reviewer environment variables were absent. Automated auth tests use synthetic credentials only. |
| Audit migration | Implemented and tested on synthetic legacy DB | Original database remains unchanged; no backup or migration was performed on it. |
| OCR | Not implemented | Scanned PDF fallback remains human review. |
| Daytona sandbox | Blocked | No Daytona credential configured; prior Phase 5 report records Windows local fallback unsupported. |
| TrueForge Skills registration | Blocked | Skills are local; Git-hosted source and sandbox prerequisites are unavailable. |
| Browser end-to-end with live agents/approval pause | Not verified | TrueForge unavailable; no authenticated human approval or simulated action was performed. |
| Competition publishing | Not authorized / not done | No remote push or public release. Submission assets remain incomplete. |

The existing local API and MCP ports were not queried or restarted during this continuation. No request was sent to the API on port 8000 because it may use the original database.

## Next steps before claiming the Prototype Tier demo

1. Back up the original DB to a new path and run the versioned migration on that backup/copy; verify row counts and the audit boundary before considering the original.
2. Configure synthetic reviewer credentials only in the API process environment.
3. Start the intended local TrueForge service and confirm its configured agent IDs/tools.
4. Run fresh synthetic matched, mismatch, and duplicate cases through all five roles; capture per-role MCP/retry/error evidence and final reports.
5. Complete a human-controlled approval checkpoint on a new matched synthetic run, then verify the simulated result and audit chain.
6. Run the full browser/mobile and failure drills; prepare the missing submission assets without inventing team details or publishing.
