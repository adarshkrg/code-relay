# Phase 5 security review

Scope: local synthetic procurement prototype, API, dashboard, MCP tools, approval routes, audit storage and repository preparation. Review conducted 2026-12-10 (Asia/Kolkata).

## Findings addressed

| Finding | Change | Verification |
|---|---|---|
| Approval decision accepted a caller-supplied actor without authenticating the reviewer. | Added environment-configured reviewer Basic Auth; server derives actor identity from the authenticated username and rejects caller-supplied actor fields. | API tests cover missing/incorrect auth, reserved agent identity, spoofed identity, mismatch, expiry and duplicate decisions. |
| Legacy `/approvals/{id}/resume` path was unauthenticated and could send a deny event to a pending TrueForge checkpoint without changing the approval row. | Resume requires reviewer auth and matching run ID; pending approval cannot resume until a human decision is recorded. | `test_resume_requires_authenticated_identity`, `test_pending_approval_cannot_resume_trueforge`, `test_resume_requires_matching_run_id`. |
| Audit rows could be modified or deleted with ordinary SQL and did not have a verifiable chain. | Added append-linked hashes, SQLite update/delete guards, checkpoints and read-only verifier. | `tests/test_audit_integrity.py`; audit verification output is recorded separately when run. |
| Duplicate or racing approval decisions could obscure a state conflict. | Approval update is conditional on pending state and checks affected-row count. | Duplicate-decision API test and service tests. |

## Remaining limits

- Basic Auth is suitable only for a trusted local prototype over loopback. It is not a substitute for TLS, account lifecycle, MFA, rate limiting or a production identity provider.
- Credentials are configured through `BHARATOPS_REVIEWER_USERNAME` and `BHARATOPS_REVIEWER_PASSWORD`; both must be present. No fallback identity/password exists. Do not commit real values.
- SQLite triggers and hash checkpoints detect routine tampering, but a privileged database owner can replace the database, schema, chain and checkpoints. There is no remote immutable log or signed checkpoint.
- FastAPI and MCP must remain loopback-bound. Public exposure is not reviewed or supported.
- OCR, sandbox isolation, Skills registration and a completed browser regression remain unavailable/unverified as recorded in the status report.
- No real banking/payment system or external vendor endpoint is connected. Never treat the simulated action record as payment execution.

## Data boundary

Use synthetic procurement data only. Uploaded invoice content is parsed as data; no invoice-supplied code runs. Test credentials are synthetic and process-local. No production credentials, customer documents or payment data belong in this repository.
