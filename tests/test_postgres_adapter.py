from __future__ import annotations

import sqlite3
import sys
import types

import pytest

from backend.app.database.db import connect, initialize_database
from backend.app.database.postgres import (
    DatabaseUnavailableError,
    DbRow,
    PostgresConnectionWrapper,
    connect_postgres,
    normalize_postgres_url,
    translate_sql,
)
from backend.app.database.seed import seed_database
from backend.app.services.approvals import decide_approval, execute_simulated_approval, request_payment_approval
from backend.app.services.audit import verify_audit_chain
from backend.app.services.reconciliation import reconcile_invoice


def test_normalize_postgres_url_adds_sslmode_for_supabase():
    url = normalize_postgres_url("postgres://user:secret@aws-0-ap-south-1.pooler.supabase.com:6543/postgres")
    assert url.startswith("postgresql://user:secret@aws-0-ap-south-1.pooler.supabase.com:6543/postgres")
    assert "sslmode=require" in url

    local_url = normalize_postgres_url("postgresql://postgres:postgres@127.0.0.1:5432/postgres")
    assert "sslmode=" not in local_url


def test_translate_sql_handles_placeholders_insert_ignore_and_audit_returning():
    sql, returns_id = translate_sql("INSERT OR IGNORE INTO vendors(vendor_id,name) VALUES(?,?)")
    assert returns_id is False
    assert sql == "INSERT INTO vendors(vendor_id,name) VALUES(%s,%s) ON CONFLICT DO NOTHING"

    audit_sql, returns_id = translate_sql(
        "INSERT INTO audit_logs(run_id,actor,event_type,payload_json,created_at) VALUES(?,?,?,?,?)"
    )
    assert returns_id is True
    assert audit_sql.endswith("RETURNING audit_id")
    assert "%s,%s,%s,%s,%s" in audit_sql

    literal_sql, _ = translate_sql("SELECT '?' FROM vendors WHERE vendor_id=?")
    assert literal_sql == "SELECT '?' FROM vendors WHERE vendor_id=%s"

    role_sql, _ = translate_sql("UPDATE agent_workflow_states SET current_role=? WHERE run_id=?")
    assert role_sql == 'UPDATE agent_workflow_states SET "current_role"=%s WHERE run_id=%s'


def test_db_row_supports_dict_index_and_unpacking():
    row = DbRow(["sequence", "entry_hash"], [7, "abc123"])
    seq, digest = row
    assert seq == 7
    assert digest == "abc123"
    assert row[0] == 7
    assert row["entry_hash"] == "abc123"
    assert dict(row) == {"sequence": 7, "entry_hash": "abc123"}


class _FakePsycopgCursor:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._cur: sqlite3.Cursor | None = None
        self.description = None
        self.rowcount = -1

    def execute(self, sql: str, params=()):
        # Adapt PostgreSQL-translated SQL back to SQLite for in-memory driver simulation
        adapted = sql.replace("%s", "?")
        if "ON CONFLICT DO NOTHING" in adapted:
            adapted = adapted.replace("INSERT INTO ", "INSERT OR IGNORE INTO ", 1).replace(" ON CONFLICT DO NOTHING", "")
        if adapted.endswith("RETURNING audit_id"):
            adapted = adapted[: -len(" RETURNING audit_id")]
            self._cur = self._conn.execute(adapted, params)
            self._returned_id = self._cur.lastrowid
            self.description = (("audit_id",),)
            self.rowcount = self._cur.rowcount
            return
        self._returned_id = None
        self._cur = self._conn.execute(adapted, params)
        self.description = self._cur.description
        self.rowcount = self._cur.rowcount

    def executemany(self, sql: str, seq):
        adapted = sql.replace("%s", "?")
        if "ON CONFLICT DO NOTHING" in adapted:
            adapted = adapted.replace("INSERT INTO ", "INSERT OR IGNORE INTO ", 1).replace(" ON CONFLICT DO NOTHING", "")
        self._cur = self._conn.executemany(adapted, seq)
        self.rowcount = self._cur.rowcount

    def fetchone(self):
        if getattr(self, "_returned_id", None) is not None:
            rid = self._returned_id
            self._returned_id = None
            return (rid,)
        row = self._cur.fetchone() if self._cur else None
        return tuple(row) if row is not None else None

    def fetchall(self):
        if not self._cur:
            return []
        return [tuple(r) for r in self._cur.fetchall()]


class _FakePsycopgConn:
    def __init__(self, sqlite_conn: sqlite3.Connection):
        self._sqlite = sqlite_conn

    def cursor(self):
        return _FakePsycopgCursor(self._sqlite)

    def commit(self):
        self._sqlite.commit()

    def rollback(self):
        self._sqlite.rollback()

    def close(self):
        pass


def test_postgres_wrapper_end_to_end_reconciliation_and_audit_chain(tmp_path, monkeypatch):
    backing = tmp_path / "pg-sim.sqlite3"
    initialize_database(backing)
    sqlite_conn = connect(backing)

    fake_psycopg = types.ModuleType("psycopg")
    fake_psycopg.connect = lambda dsn, **kwargs: _FakePsycopgConn(sqlite_conn)
    monkeypatch.setitem(sys.modules, "psycopg", fake_psycopg)
    monkeypatch.setenv("BHARATOPS_DATABASE_URL", "postgresql://demo:secret@pooler.supabase.com:6543/postgres")

    # Seed through PostgreSQL wrapper via fake psycopg
    wrapper = PostgresConnectionWrapper(_FakePsycopgConn(sqlite_conn))
    from backend.app.database.seed import VENDORS
    wrapper.executemany(
        "INSERT OR IGNORE INTO vendors(vendor_id,name,tax_identifier,status,created_at) VALUES(?,?,?,?,?)",
        VENDORS,
    )
    wrapper.commit()
    sqlite_conn.close()

    # Re-seed using full SQLite seed first, then exercise wrapper for reconcile + approval + audit
    seed_database(backing)
    sqlite_conn2 = connect(backing)
    try:
        pg_conn = connect_postgres("postgresql://demo:secret@pooler.supabase.com:6543/postgres")
        # Re-bind fake connect to sqlite_conn2
        fake_psycopg.connect = lambda dsn, **kwargs: _FakePsycopgConn(sqlite_conn2)
        pg_conn = connect_postgres("postgresql://demo:secret@pooler.supabase.com:6543/postgres")
        run = reconcile_invoice(pg_conn, "inv-correct-001")
        assert run["classification"] == "MATCHED"
        approval = request_payment_approval(pg_conn, run["run_id"], {"source": "pg-test"})
        decided = decide_approval(pg_conn, approval["approval_id"], "approve", "synthetic-reviewer", "OK")
        assert decided["status"] == "APPROVED"
        sim = execute_simulated_approval(pg_conn, approval["approval_id"], "system:public-demo-simulator")
        assert sim["mode"] == "SIMULATED_ONLY"
        assert verify_audit_chain(pg_conn)["valid"] is True
        pg_conn.close()
    finally:
        sqlite_conn2.close()


def test_postgres_connection_failure_raises_sanitized_error(monkeypatch):
    def fail_connect(dsn, **kwargs):
        raise RuntimeError("password authentication failed for secret-password-123")

    fake_psycopg = types.ModuleType("psycopg")
    fake_psycopg.connect = fail_connect
    monkeypatch.setitem(sys.modules, "psycopg", fake_psycopg)
    monkeypatch.setattr("backend.app.database.postgres.time.sleep", lambda _: None)

    with pytest.raises(DatabaseUnavailableError) as exc_info:
        connect_postgres("postgresql://user:secret-password-123@db.example.supabase.co:5432/postgres")
    assert "secret-password-123" not in str(exc_info.value)
