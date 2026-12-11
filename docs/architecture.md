# BharatOps architecture and data flow

## Implemented workflow and Phase 4 additions

1. The dashboard uploads a synthetic UTF-8 text/JSON or PDF invoice to FastAPI. Selectable PDF text is parsed with pypdf; scanned pages stop with a human-review marker because an OCR adapter/runtime is not integrated. The source file is saved under data/uploads; SQLite receives normalized fields, file path and SHA-256.
2. A deterministic parser extracts the supported invoice format. Its result is compared with the Invoice Extraction Agent output. Any mismatch blocks approval.
3. The existing deterministic three-way matcher compares the invoice with SQLite PO, GRN and vendor records and persists the result.
4. FastAPI orchestrates five named TrueForge agents in sequence: extraction, procurement verification, risk analysis, decision planning and reporting. Each completed role is stored so a retry skips successful roles.
5. Verification and risk agents are required to make real read-only calls to the existing 12-tool procurement MCP server. The system records tool names, arguments and response counts, and fails closed if the calls or responses are missing/failed.
6. The Decision Planning Agent can recommend a simulated action only for a deterministic match with verified extraction. FastAPI creates a PENDING approval record.
7. A TrueForge execution turn calls execute_simulated_approval and pauses at tool.approval_required. The dashboard requires a configured authenticated human reviewer; the server derives the audit identity, records the decision, and sends TrueForge a user.tool_approval allow/deny event. The legacy resume route is authenticated too and rejects a pending request.
8. On allow, TrueForge resumes the MCP call. The MCP server checks that the linked request is approved and unexpired before recording SIMULATED_ONLY. Reject, investigate, timeout, unrelated approval, pending and duplicate execution remain blocked.
9. The Reporting Agent output is stored with evidence references, approval status and next steps. The API report includes the audit history.

```mermaid
flowchart LR
    H[Human reviewer] -->|approve / reject / investigate| UI[Dashboard]
    U[Synthetic TXT / JSON / selectable PDF] --> API[FastAPI]
    API --> EX[Deterministic extraction and validation]
    EX --> DB[(SQLite synthetic procurement data)]
    DB --> MATCH[Deterministic invoice / PO / GRN matching]
    MATCH --> WF[Five sequential TrueForge roles]
    WF --> MCP[12 loopback MCP tools]
    MCP --> DB
    WF -->|matched and verified only| AP[Pending approval]
    AP --> UI
    UI -->|human decision| TF[TrueForge approval checkpoint]
    TF -->|allow or deny| MCP
    MCP -->|SIMULATED_ONLY after server-side check| DB
    MATCH --> REPORT[Final evidence report]
    WF --> REPORT
    API --> OCR[Scanned PDF]
    OCR -->|OCR unavailable: review required| REVIEW[Human review]
```

## Component map

- User and dashboard -> upload, reconciliation, workflow and approval API.
- FastAPI -> deterministic parser/matcher, five-role TrueForge workflow and approval state.
- SQLite -> synthetic vendors, invoices, PO/GRN, runs, results, approvals and audit events.
- TrueForge -> five saved role agents, local Ollama model, MCP tool calls and native approval pause.
- MCP server -> the 12 existing procurement tools, including the independently guarded simulated-action tool.
- Local source storage -> uploaded synthetic text files and their SHA-256 references.

The five specialist agents are separate TrueForge agents called in sequence by FastAPI. Shared context is passed from earlier validated outputs; each run has its own audit events and invoice reference. This implementation does not depend on dynamically generated subagents.

## Storage and recovery rules

- Currency amounts are integer paise. The deterministic engine owns financial calculations and classifications.
- All timestamps are UTC ISO-8601. SQLite foreign keys remain enabled.
- Raw invoice documents stay outside BharatOps SQLite. Agent extraction snippets and raw TrueForge event bodies are removed before audit persistence; audit traces keep tool names, arguments, event types and response counts.
- TrueForge stores its own session inputs and history. Therefore only synthetic documents may be uploaded.
- Completed agent roles are persisted and skipped on retry. TrueForge requests use configurable bounded exponential backoff and request/turn timeouts. MCP tool failure or missing response stops the role; retrying after service recovery resumes from the last saved role. Approval requests are reused while pending or approved, unexpired, preventing retries from creating duplicate requests.
- Unsupported, unreadable or incomplete uploads stop safely or remain INCOMPLETE for human review. No code in an invoice is executed.
- A pending approval record must match the run, remain unexpired, and be explicitly approved by a human. Both the app API and MCP server enforce this state.

## Approval boundary

The approval action is a local simulation only. TrueForge pauses the execute_simulated_approval tool. The dashboard requires Basic Auth credentials supplied through environment variables, records the server-authenticated actor, decision, reason, time and expiry, then resumes the corresponding TrueForge call with an allow or deny event. Resume is prohibited until a human decision is recorded. The MCP server independently checks the app database. No model output or frontend state can bypass these checks. No banking, payment rail or external procurement system is connected.

## Audit integrity

Each audit row is linked with a SHA-256 digest and previous hash. SQLite triggers reject routine update/delete attempts, checkpoints make tail deletion detectable, and a read-only CLI verifies row coverage and hashes. A local database administrator can still replace the database or checkpoints; this is tamper-evident local storage, not an external immutable audit service.

## Current external dependencies and limits

- TrueForge v0.188.0 listens on IPv6 localhost:8790 on this Windows host. Its outbound allowlist permits 127.0.0.1 for the MCP and Ollama loopback services.
- Ollama qwen3:4b-instruct is configured as an OpenAI-compatible local provider and has completed a live TrueForge turn.
- TrueForge reports its local sandbox fallback is unsupported on Windows. Daytona credentials are not configured, so Skills remain authored but unregistered and sandboxed code execution remains disabled.
- Upload supports synthetic UTF-8 .txt/.json and selectable-text PDF. Scanned PDF OCR remains blocked until an OCR adapter and supported runtime are integrated and tested.
