from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from backend.app.core import DEFAULT_DB_PATH
from backend.app.database.db import SCHEMA, SCHEMA_VERSION, _execute_script_transactionally, connect
from backend.app.services.audit import verify_audit_chain


def _read_only(path: Path) -> sqlite3.Connection:
    uri = f"file:{quote(path.resolve().as_posix(), safe='/:')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _row_counts(conn: sqlite3.Connection) -> dict[str, int]:
    tables = [
        row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name",
        )
    ]
    return {
        table: int(conn.execute(f' SELECT COUNT(*) FROM "{table.replace(chr(34), chr(34) * 2)}"').fetchone()[0])
        for table in tables
    }


def create_backup(database: str | Path, backup: str | Path) -> dict[str, object]:
    source_path, backup_path = Path(database).resolve(), Path(backup).resolve()
    if source_path == backup_path:
        raise ValueError("Backup path must differ from the database path.")
    if backup_path.exists():
        raise FileExistsError(f"Backup already exists: {backup_path}")
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    with _read_only(source_path) as source:
        source_counts = _row_counts(source)
        integrity = source.execute("PRAGMA quick_check").fetchone()[0]
        if integrity != "ok":
            raise sqlite3.DatabaseError(f"Source database quick_check failed: {integrity}")
        destination = sqlite3.connect(str(backup_path), timeout=5)
        try:
            source.backup(destination)
            destination.commit()
            backup_integrity = destination.execute("PRAGMA quick_check").fetchone()[0]
            backup_counts = _row_counts(destination)
        finally:
            destination.close()
    if backup_integrity != "ok" or source_counts != backup_counts:
        backup_path.unlink(missing_ok=True)
        raise sqlite3.DatabaseError("Backup verification failed; migration was not started.")
    return {"backup_path": str(backup_path), "quick_check": backup_integrity, "table_rows": backup_counts}


def migrate_database(database: str | Path, backup: str | Path) -> dict[str, object]:
    database_path, backup_path = Path(database).resolve(), Path(backup).resolve()
    backup_result = create_backup(database_path, backup_path)
    with connect(database_path) as conn:
        current_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if current_version > SCHEMA_VERSION:
            raise RuntimeError(f"Database version {current_version} is newer than supported version {SCHEMA_VERSION}.")
        if current_version == SCHEMA_VERSION:
            return {"status": "already_current", "schema_version": current_version, "backup": backup_result}

        audit_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='audit_logs'").fetchone()
        audit_count = int(conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]) if audit_exists else 0
        max_audit_id = int(conn.execute("SELECT COALESCE(MAX(audit_id),0) FROM audit_logs").fetchone()[0]) if audit_exists else 0
        has_chain = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='audit_chain'").fetchone()
        chain_count = int(conn.execute("SELECT COUNT(*) FROM audit_chain").fetchone()[0]) if has_chain else 0
        boundary_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='audit_legacy_boundaries'").fetchone()
        if chain_count and chain_count != audit_count and not boundary_exists:
            raise RuntimeError("Existing partial audit chain found; automatic migration is unsafe. Original database and backup were preserved.")

        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' LIMIT 1").fetchone():
            conn.execute("PRAGMA journal_mode=WAL")
        _execute_script_transactionally(conn, SCHEMA)
        if audit_count and chain_count == 0 and not boundary_exists:
            conn.execute(
                "INSERT INTO audit_legacy_boundaries(boundary_id,max_audit_id,row_count,recorded_at) VALUES(1,?,?,?)",
                (max_audit_id, audit_count, datetime.now(timezone.utc).isoformat()),
            )
        conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        conn.commit()
        conn.execute("PRAGMA journal_mode=WAL")
        post_counts = _row_counts(conn)
        audit_report = verify_audit_chain(conn)
        if not audit_report["valid"]:
            raise RuntimeError(f"Post-migration audit verification failed: {audit_report['errors']}")
    before_counts = backup_result["table_rows"]
    preserved_counts = {name: count for name, count in before_counts.items() if name in post_counts}
    if any(post_counts[name] != count for name, count in preserved_counts.items()):
        raise RuntimeError("Migration changed one or more pre-existing table row counts; backup retained.")
    return {
        "status": "migrated",
        "schema_version": SCHEMA_VERSION,
        "backup": backup_result,
        "preserved_table_rows": preserved_counts,
        "audit_verification": audit_report,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Back up and safely upgrade a BharatOps SQLite database.")
    parser.add_argument("--database", default=str(DEFAULT_DB_PATH), help="SQLite database to migrate")
    parser.add_argument("--backup", help="new backup destination; must not already exist")
    args = parser.parse_args()
    database = Path(args.database).resolve()
    backup = Path(args.backup).resolve() if args.backup else database.parent / "backups" / f"{database.stem}-pre-v{SCHEMA_VERSION}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.sqlite3"
    try:
        result = migrate_database(database, backup)
    except Exception as exc:
        print(json.dumps({"status": "failed", "error_type": type(exc).__name__, "message": str(exc)}, sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
