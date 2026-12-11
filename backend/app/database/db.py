from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

from backend.app.core import database_path, database_url
from backend.app.database.postgres import (
    DatabaseUnavailableError,
    PostgresConnectionWrapper,
    connect_postgres,
    initialize_postgres,
)


SCHEMA_VERSION = 2


class DatabaseMigrationRequired(RuntimeError):
    pass


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS vendors (
    vendor_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tax_identifier TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('ACTIVE', 'SUSPENDED', 'INACTIVE')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invoices (
    invoice_id TEXT PRIMARY KEY,
    invoice_number TEXT,
    invoice_date TEXT,
    vendor_id TEXT REFERENCES vendors(vendor_id),
    po_number TEXT,
    currency TEXT NOT NULL DEFAULT 'INR',
    subtotal_paise INTEGER,
    tax_paise INTEGER,
    total_paise INTEGER,
    extraction_status TEXT NOT NULL DEFAULT 'COMPLETE'
        CHECK (extraction_status IN ('COMPLETE', 'INCOMPLETE', 'FAILED')),
    source_path TEXT,
    source_sha256 TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invoice_items (
    item_id TEXT PRIMARY KEY,
    invoice_id TEXT NOT NULL REFERENCES invoices(invoice_id) ON DELETE CASCADE,
    sku TEXT,
    description TEXT NOT NULL,
    quantity REAL,
    unit_price_paise INTEGER,
    tax_paise INTEGER,
    UNIQUE(invoice_id, item_id)
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    po_id TEXT PRIMARY KEY,
    po_number TEXT NOT NULL UNIQUE,
    vendor_id TEXT NOT NULL REFERENCES vendors(vendor_id),
    order_date TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'INR',
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'PARTIALLY_RECEIVED', 'CLOSED', 'CANCELLED'))
);

CREATE TABLE IF NOT EXISTS purchase_order_items (
    item_id TEXT PRIMARY KEY,
    po_id TEXT NOT NULL REFERENCES purchase_orders(po_id) ON DELETE CASCADE,
    sku TEXT NOT NULL,
    description TEXT NOT NULL,
    ordered_quantity REAL NOT NULL CHECK (ordered_quantity >= 0),
    unit_price_paise INTEGER NOT NULL CHECK (unit_price_paise >= 0),
    UNIQUE(po_id, sku)
);

CREATE TABLE IF NOT EXISTS goods_receipts (
    grn_id TEXT PRIMARY KEY,
    grn_number TEXT NOT NULL UNIQUE,
    po_id TEXT NOT NULL REFERENCES purchase_orders(po_id),
    received_date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('RECEIVED', 'PARTIAL', 'REJECTED'))
);

CREATE TABLE IF NOT EXISTS goods_receipt_items (
    item_id TEXT PRIMARY KEY,
    grn_id TEXT NOT NULL REFERENCES goods_receipts(grn_id) ON DELETE CASCADE,
    sku TEXT NOT NULL,
    description TEXT NOT NULL,
    received_quantity REAL NOT NULL CHECK (received_quantity >= 0),
    UNIQUE(grn_id, sku)
);

CREATE TABLE IF NOT EXISTS reconciliation_runs (
    run_id TEXT PRIMARY KEY,
    invoice_id TEXT NOT NULL REFERENCES invoices(invoice_id),
    po_number TEXT,
    grn_number TEXT,
    trueforge_session_id TEXT,
    status TEXT NOT NULL CHECK (status IN ('RUNNING', 'COMPLETED', 'FAILED')),
    current_step TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS reconciliation_results (
    result_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL UNIQUE REFERENCES reconciliation_runs(run_id) ON DELETE CASCADE,
    classification TEXT NOT NULL CHECK (classification IN (
        'MATCHED', 'NEEDS_INVESTIGATION', 'REQUIRES_HUMAN_APPROVAL', 'REJECTED_OR_BLOCKED'
    )),
    match_status TEXT NOT NULL CHECK (match_status IN ('MATCHED', 'MISMATCHED', 'INCOMPLETE')),
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approval_requests (
    approval_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES reconciliation_runs(run_id),
    proposed_action TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'INVESTIGATE', 'EXPIRED')),
    actor TEXT,
    decision_reason TEXT,
    requested_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decided_at TEXT,
    execution_result TEXT
);

CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT REFERENCES reconciliation_runs(run_id),
    actor TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_chain (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id INTEGER NOT NULL UNIQUE REFERENCES audit_logs(audit_id),
    previous_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS audit_checkpoints (
    checkpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
    chain_sequence INTEGER NOT NULL,
    head_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_legacy_boundaries (
    boundary_id INTEGER PRIMARY KEY CHECK (boundary_id = 1),
    max_audit_id INTEGER NOT NULL,
    row_count INTEGER NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_workflow_states (
    run_id TEXT PRIMARY KEY REFERENCES reconciliation_runs(run_id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('RUNNING', 'COMPLETED', 'BLOCKED')),
    current_role TEXT,
    attempt INTEGER NOT NULL DEFAULT 1,
    error_code TEXT,
    result_json TEXT,
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TRIGGER IF NOT EXISTS audit_logs_no_update
BEFORE UPDATE ON audit_logs BEGIN SELECT RAISE(ABORT, 'audit logs are append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_logs_no_delete
BEFORE DELETE ON audit_logs BEGIN SELECT RAISE(ABORT, 'audit logs are append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_chain_no_update
BEFORE UPDATE ON audit_chain BEGIN SELECT RAISE(ABORT, 'audit chain is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_chain_no_delete
BEFORE DELETE ON audit_chain BEGIN SELECT RAISE(ABORT, 'audit chain is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_checkpoints_no_update
BEFORE UPDATE ON audit_checkpoints BEGIN SELECT RAISE(ABORT, 'audit checkpoints are append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_checkpoints_no_delete
BEFORE DELETE ON audit_checkpoints BEGIN SELECT RAISE(ABORT, 'audit checkpoints are append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_legacy_boundaries_no_update
BEFORE UPDATE ON audit_legacy_boundaries BEGIN SELECT RAISE(ABORT, 'legacy audit boundary is immutable'); END;
CREATE TRIGGER IF NOT EXISTS audit_legacy_boundaries_no_delete
BEFORE DELETE ON audit_legacy_boundaries BEGIN SELECT RAISE(ABORT, 'legacy audit boundary is immutable'); END;

CREATE INDEX IF NOT EXISTS idx_invoices_identity ON invoices(vendor_id, invoice_number);
CREATE INDEX IF NOT EXISTS idx_invoices_po ON invoices(po_number);
CREATE INDEX IF NOT EXISTS idx_po_vendor ON purchase_orders(vendor_id, po_number);
CREATE INDEX IF NOT EXISTS idx_grn_po ON goods_receipts(po_id);
CREATE INDEX IF NOT EXISTS idx_runs_status ON reconciliation_runs(status, started_at);
CREATE INDEX IF NOT EXISTS idx_results_classification ON reconciliation_results(classification);
CREATE INDEX IF NOT EXISTS idx_approvals_status_expiry ON approval_requests(status, expires_at);
CREATE INDEX IF NOT EXISTS idx_audit_run_time ON audit_logs(run_id, created_at);
"""


def connect(path: str | Path | None = None) -> sqlite3.Connection | PostgresConnectionWrapper:
    if path is None:
        dsn = database_url()
        if dsn:
            return connect_postgres(dsn)
    db_path = Path(path) if path is not None else database_path()
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    last_error: sqlite3.Error | None = None
    for attempt in range(3):
        try:
            conn = sqlite3.connect(str(db_path), timeout=5, isolation_level="DEFERRED")
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            return conn
        except sqlite3.Error as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(0.1 * (2**attempt))
    assert last_error is not None
    raise last_error


def initialize_database(path: str | Path | None = None) -> None:
    if path is None:
        dsn = database_url()
        if dsn:
            initialize_postgres(dsn)
            return
    is_memory = path is not None and str(path) == ":memory:"
    with connect(path) as conn:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        existing = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' LIMIT 1").fetchone()
        if existing and version < SCHEMA_VERSION:
            raise DatabaseMigrationRequired(
                f"Existing database schema version {version} requires an explicit backup-first migration to version {SCHEMA_VERSION}."
            )
        if version > SCHEMA_VERSION:
            raise DatabaseMigrationRequired(f"Database schema version {version} is newer than supported version {SCHEMA_VERSION}.")
        if not is_memory:
            mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if str(mode).lower() != "wal":
                raise DatabaseMigrationRequired(f"SQLite WAL mode could not be enabled (mode={mode}).")
        if not existing:
            _execute_script_transactionally(conn, SCHEMA)
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            conn.commit()
        else:
            conn.executescript(SCHEMA)


def _execute_script_transactionally(conn: sqlite3.Connection, script: str) -> None:
    """Execute a SQL script statement-by-statement without executescript's implicit commit."""
    conn.execute("BEGIN IMMEDIATE")
    pending = ""
    try:
        for line in script.splitlines(keepends=True):
            pending += line
            if sqlite3.complete_statement(pending):
                statement = pending.strip()
                pending = ""
                if statement:
                    conn.execute(statement)
        if pending.strip():
            raise sqlite3.OperationalError("incomplete schema SQL statement")
    except Exception:
        conn.rollback()
        raise


def get_db():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


__all__ = [
    "DatabaseMigrationRequired",
    "DatabaseUnavailableError",
    "PostgresConnectionWrapper",
    "SCHEMA",
    "SCHEMA_VERSION",
    "connect",
    "get_db",
    "initialize_database",
]
