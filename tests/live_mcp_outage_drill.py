"""Isolated local MCP transport outage/recovery drill; never targets the configured live connector."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.database.db import connect
from backend.app.database.seed import seed_database
from backend.app.services.audit import append_audit, verify_audit_chain


def free_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def start_server(database: Path, port: int) -> subprocess.Popen:
    env = os.environ.copy()
    env["BHARATOPS_DATABASE_PATH"] = str(database)
    env["BHARATOPS_UPLOAD_DIR"] = str(database.parent / "uploads")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "mcp_server.server:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
    )
    return proc


async def invoke(url: str, tool: str, arguments: dict[str, str]):
    async with streamable_http_client(url) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            if tool == "__list__":
                return await session.list_tools()
            return await session.call_tool(tool, arguments)


def wait_ready(proc: subprocess.Popen, url: str) -> None:
    deadline = time.monotonic() + 12
    error: Exception | None = None

    def describe(exc: BaseException) -> str:
        nested = getattr(exc, "exceptions", ())
        detail = "; ".join(describe(item) for item in nested) if nested else repr(exc)
        return f"{type(exc).__name__}: {detail}"

    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"isolated MCP process exited with {proc.returncode}")
        try:
            asyncio.run(asyncio.wait_for(invoke(url, "__list__", {}), timeout=3))
            return
        except Exception as exc:  # bounded startup retry only
            error = exc
            time.sleep(0.25)
    raise RuntimeError(f"isolated MCP server did not become ready: {describe(error) if error else 'unknown error'}")


def stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="bharatops-mcp-drill-", ignore_cleanup_errors=True) as temp:
        directory = Path(temp)
        database = directory / "synthetic.sqlite3"
        seed_database(database)
        print("isolated_db=seeded", flush=True)
        port = free_loopback_port()
        url = f"http://127.0.0.1:{port}/mcp"
        server = start_server(database, port)
        try:
            wait_ready(server, url)
            listed = asyncio.run(invoke(url, "__list__", {}))
            tool_names = sorted(item.name for item in listed.tools)
            print(f"isolated_mcp_tools={len(tool_names)}", flush=True)
            if len(tool_names) != 12:
                raise AssertionError(f"expected 12 MCP tools, received {len(tool_names)}")

            # Success is read-only. Do not invoke reconciliation, approval or execution tools.
            result = asyncio.run(invoke(url, "get_invoice", {"invoice_id": "inv-correct-001"}))
            payload = "".join(part.text for part in result.content if getattr(part, "text", None))
            invoice = json.loads(payload)
            if invoice.get("invoice_id") != "inv-correct-001":
                raise AssertionError("read-only MCP call did not return the seeded synthetic invoice")
            with connect(database) as conn:
                append_audit(conn, None, "system:phase5-mcp-drill", "MCP_DRILL_READ_SUCCEEDED", {"tool": "get_invoice", "invoice_id": invoice["invoice_id"]})
                conn.commit()
            print("initial_read=PASS", flush=True)

            stop_server(server)
            errors = []
            for attempt, delay in enumerate((0.1, 0.2, 0.4), start=1):
                try:
                    awaitable = invoke(url, "get_vendor", {"vendor_id": "ven-syn-001"})
                    asyncio.run(asyncio.wait_for(awaitable, timeout=2))
                    raise AssertionError("stopped MCP server unexpectedly answered")
                except Exception as exc:
                    errors.append({"attempt": attempt, "error": type(exc).__name__})
                    with connect(database) as conn:
                        append_audit(conn, None, "system:phase5-mcp-drill", "MCP_DRILL_RETRY_FAILED", {"tool": "get_vendor", "attempt": attempt, "error": type(exc).__name__})
                        conn.commit()
                time.sleep(delay)

            # No retry happened while down. Restart and perform one read-only recovery call.
            server = start_server(database, port)
            wait_ready(server, url)
            print("mcp_restarted=ready", flush=True)
            recovered = asyncio.run(invoke(url, "get_vendor", {"vendor_id": "ven-syn-001"}))
            recovered_text = "".join(part.text for part in recovered.content if getattr(part, "text", None))
            vendor = json.loads(recovered_text)
            if vendor.get("vendor_id") != "ven-syn-001":
                raise AssertionError("read-only MCP recovery call returned the wrong synthetic vendor")
            with connect(database) as conn:
                append_audit(conn, None, "system:phase5-mcp-drill", "MCP_DRILL_RECOVERED", {"tool": "get_vendor", "vendor_id": vendor["vendor_id"]})
                conn.commit()
                audit = verify_audit_chain(conn)
                counts = {
                    "approval_requests": conn.execute("SELECT COUNT(*) FROM approval_requests").fetchone()[0],
                    "executed_simulations": conn.execute("SELECT COUNT(*) FROM approval_requests WHERE execution_result IS NOT NULL").fetchone()[0],
                }
            if not audit["valid"] or any(counts.values()):
                raise AssertionError(f"audit or no-write guard failed: {audit}; {counts}")
            print(json.dumps({"isolated_port": port, "tools": len(tool_names), "initial_read": "PASS", "outage_retries": errors, "recovery_read": "PASS", "audit_valid": audit["valid"], "approval_or_action_writes": counts, "trueforge_connector_touched": False}, sort_keys=True))
            return 0
        finally:
            stop_server(server)


if __name__ == "__main__":
    raise SystemExit(main())
