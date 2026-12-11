from __future__ import annotations

import json
import sqlite3
import subprocess
import sys

import pytest

from backend.app.database.db import connect, initialize_database, DatabaseMigrationRequired
from backend.app.database.migrate import migrate_database
from backend.app.services.audit import append_audit, verify_audit_chain


def test_seeded_and_new_audit_events_have_a_valid_hash_chain(database):
    with connect(database) as conn:
        append_audit(conn, None, "synthetic-reviewer", "AUDIT_TEST_EVENT", {"tool": "test_tool", "outcome": "recorded"})
        conn.commit()
        report = verify_audit_chain(conn)
        assert report["valid"] is True
        assert report["audit_rows"] == report["chain_rows"]
        row = conn.execute("SELECT actor,event_type,payload_json FROM audit_logs ORDER BY audit_id DESC LIMIT 1").fetchone()
        assert row["actor"] == "synthetic-reviewer"
        assert json.loads(row["payload_json"]) == {"outcome": "recorded", "tool": "test_tool"}


def test_application_database_blocks_audit_edits_and_deletes(database):
    with connect(database) as conn:
        audit_id = conn.execute("SELECT audit_id FROM audit_logs ORDER BY audit_id LIMIT 1").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE audit_logs SET payload_json='{}' WHERE audit_id=?", (audit_id,))
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("DELETE FROM audit_logs WHERE audit_id=?", (audit_id,))
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE audit_chain SET entry_hash=? WHERE audit_id=?", ("f" * 64, audit_id))


@pytest.mark.parametrize("tamper", ["modify", "delete", "reorder"])
def test_hash_verifier_detects_privileged_audit_tampering(database, tamper):
    with connect(database) as conn:
        append_audit(conn, None, "test", "SECOND_EVENT", {"n": 2})
        append_audit(conn, None, "test", "THIRD_EVENT", {"n": 3})
        conn.commit()
        if tamper == "modify":
            conn.execute("DROP TRIGGER audit_logs_no_update")
            conn.execute("UPDATE audit_logs SET payload_json='{}' WHERE audit_id=(SELECT MIN(audit_id) FROM audit_logs)")
        elif tamper == "delete":
            conn.execute("DROP TRIGGER audit_chain_no_delete")
            conn.execute("DROP TRIGGER audit_logs_no_delete")
            audit_id = conn.execute("SELECT MAX(audit_id) FROM audit_logs").fetchone()[0]
            conn.execute("DELETE FROM audit_chain WHERE audit_id=?", (audit_id,))
            conn.execute("DELETE FROM audit_logs WHERE audit_id=?", (audit_id,))
        else:
            conn.execute("DROP TRIGGER audit_chain_no_update")
            rows = conn.execute("SELECT sequence,audit_id FROM audit_chain ORDER BY sequence").fetchall()
            for row in rows:
                conn.execute("UPDATE audit_chain SET sequence=sequence+1000 WHERE audit_id=?", (row["audit_id"],))
            for sequence, row in enumerate(reversed(rows), start=1):
                conn.execute("UPDATE audit_chain SET sequence=? WHERE audit_id=?", (sequence, row["audit_id"]))
        conn.commit()
        report = verify_audit_chain(conn)
        assert report["valid"] is False
        assert report["errors"]


def test_audit_verifier_cli_runs_read_only(database):
    completed = subprocess.run(
        [sys.executable, "-m", "backend.app.services.audit_verify", str(database)],
        check=False, capture_output=True, text=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["valid"] is True


def test_legacy_migration_preserves_rows_without_forging_historical_hashes(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    backup = tmp_path / "backup.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE audit_logs(audit_id INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT,actor TEXT NOT NULL,event_type TEXT NOT NULL,payload_json TEXT NOT NULL,created_at TEXT NOT NULL)")
        conn.execute(
            "INSERT INTO audit_logs(run_id,actor,event_type,payload_json,created_at) VALUES(NULL,?,?,?,?)",
            ("legacy-test", "LEGACY_EVENT", '{"keep":"exact"}', "2026-12-06T00:00:00+00:00"),
        )
        conn.execute("PRAGMA user_version=0")
        conn.commit()
    with pytest.raises(DatabaseMigrationRequired):
        initialize_database(path)
    result = migrate_database(path, backup)
    assert result["status"] == "migrated"
    assert result["audit_verification"]["legacy_unverified_rows"] == 1
    with sqlite3.connect(backup) as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='audit_chain'").fetchone()[0] == 0
    with connect(path) as conn:
        assert conn.execute("SELECT payload_json FROM audit_logs").fetchone()[0] == '{"keep":"exact"}'
        assert conn.execute("SELECT COUNT(*) FROM audit_chain").fetchone()[0] == 0
        assert verify_audit_chain(conn)["valid"] is True
        append_audit(conn, None, "synthetic-reviewer", "POST_MIGRATION_EVENT", {"ok": True})
        conn.commit()
        report = verify_audit_chain(conn)
        assert report["valid"] is True
        assert report["legacy_unverified_rows"] == 1
        assert report["verifiable_rows"] == 1
