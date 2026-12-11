# MCP recovery evidence

## Automated workflow recovery

`tests/test_agent_workflow.py::test_mcp_outage_preserves_completed_role_and_resumes_after_recovery` injects an MCP failure during the synthetic agent workflow. It verifies the earlier completed extraction remains persisted and is not repeated, then the remaining stages complete after the tool recovers. This is a workflow-boundary test, not a transport outage test.

## Isolated live transport drill

`tests/live_mcp_outage_drill.py` is intended to start a second MCP server on an ephemeral `127.0.0.1` port with a temporary synthetic SQLite database. It checks the tool list, performs an initial read-only invoice lookup, stops only its own subprocess, records bounded failed read attempts, restarts the server, performs one read-only vendor lookup and verifies the audit chain and no approval/action writes. It never contacts the configured port 8001 connector and never invokes approval or execution tools.

**Status: PASS — isolated local MCP transport.** Actual output:

```json
{"approval_or_action_writes":{"approval_requests":0,"executed_simulations":0},"audit_valid":true,"initial_read":"PASS","isolated_port":56693,"outage_retries":[{"attempt":1,"error":"TimeoutError"},{"attempt":2,"error":"TimeoutError"},{"attempt":3,"error":"TimeoutError"}],"recovery_read":"PASS","tools":12,"trueforge_connector_touched":false}
```

The first harness iteration exposed an SDK unpacking bug and a table-name assumption; both were corrected before this successful run. The successful drill started and stopped only its own temporary process. It does not prove that TrueForge itself resumes a five-role agent turn after an outage; that end-to-end integration remains separate.

To rerun:

```powershell
.\.venv\Scripts\python.exe tests/live_mcp_outage_drill.py
```

Expected success JSON includes `tools: 12`, `initial_read: PASS`, three recorded outage retries, `recovery_read: PASS`, `audit_valid: true`, zero approval/action writes and `trueforge_connector_touched: false`. Record the actual output and exit code when the check completes.
