# BharatOps AI 2.0

Synthetic-only procurement reconciliation prototype. It checks invoices against purchase orders, goods receipts, vendor records and prior invoice records. It has no real banking or payment connection. The execution tool records an internal SIMULATED_ONLY result only after the BharatOps approval record and TrueForge's paused tool call both permit it.

## Phase 3 status

- [x] Python virtual environment and Phase 2 foundation retained.
- [x] Local Ollama model configured in TrueForge as ollama-local/qwen3-4b-instruct; a real TrueForge turn completed and returned MODEL_OK.
- [x] Five named TrueForge specialist agents provisioned. A live run completed extraction, verification, risk analysis, decision planning and reporting.
- [x] Existing bharatops-procurement MCP connector reused. Live verifier and risk roles made 7 and 4 MCP calls respectively.
- [x] Synthetic .txt/.json invoice upload, source hash, deterministic extraction and matching implemented.
- [x] TrueForge emitted a real tool.approval_required event and paused. An intentionally mismatched synthetic request was denied; the MCP server wrote no approval.
- [x] A matched synthetic run is currently paused in TrueForge on execute_simulated_approval; its BharatOps approval request is pending. The simulated action has not been approved or executed.
- [x] Structured-output validation, extraction mismatch blocking, bounded TrueForge retries and stage resume implemented.
- [ ] Live matched approval decision and TrueForge resume/action execution: pending a human decision in the dashboard.
- [ ] TrueForge sandbox: blocked because the Windows local fallback is unsupported and no Daytona API key is configured.
- [ ] Register five Skills: blocked because TrueForge requires a sandbox and GitHub/GitLab-hosted Skills; this workspace has no remote.
- [x] Automated test suite: 33 passed.

See docs/phase3-status.md for evidence and blockers, and docs/architecture.md for the implemented flow.

## Phase 4 status

Selectable-text PDF ingestion and bounded configurable TrueForge/MCP role retry and recovery improvements are implemented and covered by automated tests. See [Phase 4 status](docs/phase4-status.md) for the historical checklist and test matrix. A Phase 4 demo script is in [phase4-demo.md](docs/phase4-demo.md).

## Phase 5 status

Reviewer authentication now protects both approval decisions and TrueForge checkpoint resume. Identity is server-derived from configured environment values; without them, decision features are disabled. Audit events have a SHA-256 chain, SQLite mutation guards and a read-only verifier. The legacy resume route cannot resume an undecided pending approval. The Phase 5 suite most recently reported **59 passed**. Browser verification is partial; live MCP outage/recovery, scanned OCR, sandbox provisioning and TrueForge Skills registration remain unverified or blocked. See [Phase 5 status](docs/phase5-status.md), [security review](docs/security-review.md), [reviewer setup](docs/approval-authentication.md), and [audit integrity](docs/audit-integrity.md).

Reviewer setup and security limits: [Approval authentication](docs/approval-authentication.md). Do not commit credentials or use real procurement/payment data.

The Phase 6 dashboard starts an agent workflow once and polls a read-only status endpoint. GET status checks never restart a run. SQLite errors are logged as safe error codes while the API response stays generic. Legacy audit rows remain marked unverified after migration; they are not reconstructed into fabricated hashes.

## Phase 6 stabilization status

The workflow status endpoint requires persisted outputs and completion audit events for all five roles, plus a final report, before it reports success. Dashboard GETs and the workflow-start acknowledgment have a 10-second timeout; GET retries are bounded and recovery failures are visible.

**A live five-agent Phase 6 demo is not yet verified.** In this environment TrueForge was not accepting connections on its configured local port and reviewer credentials were not configured. Three isolated synthetic scenarios verified deterministic matching only; they did not run TrueForge roles or MCP tools. The pre-existing project database remains unmodified and must be migrated from a verified backup before the updated API can use it. See [Phase 6 status](docs/phase6-status.md), [final test report](docs/final-test-report.md), [end-to-end evidence](docs/end-to-end-evidence.md), and [database migration report](docs/database-migration-report.md).

## Run locally (PowerShell)

From this directory, start FastAPI with:

    .\.venv\Scripts\Activate.ps1
    python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000

In another terminal, start MCP with:

    .\.venv\Scripts\Activate.ps1
    python -m uvicorn mcp_server.server:app --host 127.0.0.1 --port 8001

For an existing pre-Phase-6 database, create and verify a backup-first schema migration before starting the updated API:

    .\.venv\Scripts\python.exe -m backend.app.database.migrate --database data/bharatops.sqlite3

New empty databases can be initialized with synthetic procurement data using:

    python -m backend.app.database.init_db --seed

Dashboard: http://127.0.0.1:8000  
FastAPI docs: http://127.0.0.1:8000/docs  
TrueForge: http://localhost:8790

Run the automated suite from PowerShell with:

    .\.venv\Scripts\python.exe -m pytest -q

## End-to-end synthetic demo

1. Open the dashboard and upload data/synthetic/sample-invoice.txt.
2. Run deterministic reconciliation for the returned invoice ID. The synthetic PO and GRN should match.
3. Click Run five specialist agents. Extraction is checked against the source text; verification and risk roles must call MCP. Outputs and redacted call summaries are saved to the run.
4. For a matched, source-verified invoice, the decision role requests human approval and the TrueForge execution turn pauses before execute_simulated_approval reaches MCP.
5. Review the run in the dashboard Approval Center. Approve, reject or investigate. The decision endpoint updates the app record and sends the matching allow/deny event to the paused TrueForge turn.
6. If approved, the MCP server independently checks approval state and records SIMULATED_ONLY. The report shows the final decision. No payment is sent.

The included invoice is deliberately synthetic:

    Vendor ID: ven-syn-001
    Invoice Number: INV-SYN-DEMO-9001
    Invoice Date: 2026-10-04
    PO Number: PO-SYN-001
    Item: SKU: SKU-SYN-A | Description: Synthetic sensor module | Quantity: 10 | Unit Price: INR 100.00 | Tax: INR 180.00
    Subtotal: INR 1,000.00
    Tax: INR 180.00
    Total: INR 1,180.00

Invalid UTF-8 and malformed PDFs stop with an error. Missing fields create an INCOMPLETE invoice that cannot be reconciled as matched. Selectable-text PDFs are supported. Scanned PDFs are retained for human review with `OCR_ENGINE_UNAVAILABLE`; OCR integration has not been implemented or verified in this Windows setup.

## TrueForge and local model

TrueForge v0.188.0 is configured with a custom OpenAI-compatible provider at http://127.0.0.1:11434/v1. The model is Ollama qwen3:4b-instruct (Q4_K_M). TrueForge's UI/API listens on IPv6 loopback in this Windows environment, so use localhost:8790, not 127.0.0.1:8790. The MCP server stays bound to IPv4 loopback at 127.0.0.1:8001; the configured connector exposes 12 tools.

To start the pinned TrueForge build when it is not already running, set OUTBOUND_URL_ALLOWED_HOSTS to ["127.0.0.1"] and run npx.cmd --yes @truefoundry/trueforge@0.188.0 in PowerShell.

Ollama and the configured provider contain no API key. TrueForge's local sandbox fallback reports that Windows is unsupported. Daytona is the supported sandbox option in this instance, but DAYTONA_API_KEY is not configured. Skills remain local in skills/ and are not registered; TrueForge requires a GitHub/GitLab source and a sandbox to enable them.

## Project layout

- backend/app/database/: SQLite schema, connection helpers and synthetic fixtures.
- backend/app/services/: deterministic matching, TXT/JSON/selectable-PDF extraction, TrueForge orchestration and approval boundary.
- backend/app/api/: upload, reconciliation, workflow, report and approval endpoints.
- agents/: role contract documentation; TrueForge stores the five configured role agents.
- mcp_server/: Streamable HTTP server with 12 procurement tools.
- skills/: five authored but currently unregistered SKILL.md procedures.
- frontend/: reconciliation, upload, agent status, MCP call history and approval dashboard.
- data/synthetic/: synthetic scenario index and demo invoice.
- docs/: architecture and phase status.
- tests/: API, database, matching, upload, extraction validation, approvals and workflow tests.

## Safety and limitations

The upload endpoint is for synthetic UTF-8 .txt/.json and PDF files (1 MB and 20-page limits). Selectable PDF text is parsed with pypdf. Scanned pages remain incomplete with `OCR_ENGINE_UNAVAILABLE` and require human review; an OCR adapter/runtime has not been integrated. Uploaded source files are kept outside the BharatOps SQLite database; database records keep a path and SHA-256. TrueForge session history contains text sent to the local model, so do not upload real procurement documents. Model extraction is compared with the deterministic parser and mismatches block approval. The deterministic engine and MCP server remain authoritative for matching and sensitive actions. No sandbox is configured, no Skills are registered, and no real payments are possible.
