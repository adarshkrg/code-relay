# Phase 2 progress

Updated 2026-12-05.

| Stage | Status | Evidence / remaining work |
|---|---|---|
| 1. Environment | COMPLETED | Node v24.19.0, npm/npx v11.17.0, Python v3.14.7, Git v2.55.0, VS Code v1.147.0. Project `.venv` created; dependencies install and import. |
| 2. TrueForge | IN PROGRESS | v0.188.0 UI and `/api/v1/docs` returned HTTP 200. Outbound guard permits only `127.0.0.1` for loopback MCP. Custom connector registered and exposes 12 discovered tools. No model provider is configured. Local sandbox fallback is unavailable on Windows; Daytona credentials are unavailable. The destructive MCP annotation is visible, but a TrueForge agent-turn approval pause has not been exercised. |
| 3. Project structure | COMPLETED | Backend, frontend, agents, MCP, Skills, data, docs and tests folders exist. Git repository initialized; the host/container owner mismatch requires a per-command `safe.directory` override for Git status. |
| 4. SQLite schema | COMPLETED | Eleven required tables; foreign keys are enabled on every connection; currency is paise; timestamps use UTC; indexes and constraints are defined. |
| 5. Synthetic data | COMPLETED | Seven named scenarios plus one historical duplicate record. No real vendor or payment information. |
| 6. FastAPI | COMPLETED | Run, status, events, report, approval proposal/list/decision and dashboard endpoints; OpenAPI docs and same-origin dashboard are served. Live HTTP checks returned 200/201 and mismatch approval returned 403. |
| 7. Deterministic matching | COMPLETED | Quantity, unit price, subtotal, tax, total, vendor, duplicate and GRN checks return structured findings. |
| 8. Agent foundation | IN PROGRESS | Five role contracts and five focused Skills are authored. No model-backed agent/sub-agent has run. Skills are not registered because TrueForge requires a sandbox and Git-backed source. |
| 9. Approval foundation | IN PROGRESS | App stores requests, actor, decision, reason, expiry and audit. Only matched runs can request approval; pending/rejected/expired/unapproved requests fail the server-side simulation gate. Live MCP flow proved pending denial, explicit API approval, then `SIMULATED_ONLY` execution. TrueForge UI pause remains unverified. |
| 10. Tests | COMPLETED (current scope) | `pytest -q`: 22 passed. Coverage includes schema/seed, seven classifications, discrepancy codes, API report/events, mismatch approval block, database retry/recovery, rejection, expiry, unauthorized/pending writes and single execution. MCP live smoke: 12 tools; read, deny, approve and simulated execute verified. |

## Known blockers

- No local LLM runtime or configured provider credentials were found. TrueForge model catalog entries alone do not make an executable model available.
- The shipped Windows local sandbox fallback is unsupported. Daytona is the only sandbox provider listed by this TrueForge instance; no API credential was available.
- TrueForge Skills only load from a registered Git repository and need an enabled sandbox. The project is local and has no Git remote.
- MCP is integrated in local TrueForge, but the environment variable allowlist must be set each time TrueForge starts.
- Git repository status commands must use `git -c safe.directory='C:/code relay iit/project' -C 'C:/code relay iit/project' ...` due sandbox/container file ownership; no global Git configuration was changed.
- SQLite connection recovery has three bounded attempts and is tested. MCP server outage resume/retry orchestration and document extraction recovery have not been implemented or tested yet; the current verified foundation is deterministic record-based reconciliation.
