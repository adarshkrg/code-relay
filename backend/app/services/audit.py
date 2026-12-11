from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any


GENESIS_HASH = "0" * 64


def _hash_entry(entry: dict[str, Any], previous_hash: str) -> str:
    material = {
        "audit_id": entry["audit_id"],
        "run_id": entry["run_id"],
        "actor": entry["actor"],
        "event_type": entry["event_type"],
        "payload_json": entry["payload_json"],
        "created_at": entry["created_at"],
        "previous_hash": previous_hash,
    }
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def append_audit(
    conn: sqlite3.Connection,
    run_id: str | None,
    actor: str,
    event_type: str,
    payload: dict[str, Any],
    created_at: str | None = None,
) -> int:
    """Append an audit event and hash-chain entry in the caller's transaction."""
    timestamp = created_at or datetime.now(timezone.utc).isoformat()
    payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    cursor = conn.execute(
        "INSERT INTO audit_logs(run_id,actor,event_type,payload_json,created_at) VALUES(?,?,?,?,?)",
        (run_id, actor, event_type, payload_json, timestamp),
    )
    audit_id = int(cursor.lastrowid)
    previous = conn.execute("SELECT entry_hash FROM audit_chain ORDER BY sequence DESC LIMIT 1").fetchone()
    previous_hash = previous[0] if previous else GENESIS_HASH
    entry = {
        "audit_id": audit_id, "run_id": run_id, "actor": actor,
        "event_type": event_type, "payload_json": payload_json, "created_at": timestamp,
    }
    conn.execute(
        "INSERT INTO audit_chain(audit_id,previous_hash,entry_hash) VALUES(?,?,?)",
        (audit_id, previous_hash, _hash_entry(entry, previous_hash)),
    )
    sequence, head_hash = conn.execute(
        "SELECT sequence,entry_hash FROM audit_chain WHERE audit_id=?", (audit_id,),
    ).fetchone()
    conn.execute(
        "INSERT INTO audit_checkpoints(chain_sequence,head_hash,created_at) VALUES(?,?,?)",
        (sequence, head_hash, timestamp),
    )
    return audit_id


def verify_audit_chain(conn: sqlite3.Connection) -> dict[str, Any]:
    """Verify the post-migration chain while reporting preserved legacy rows as unverified."""
    errors: list[dict[str, Any]] = []
    boundary = conn.execute(
        "SELECT max_audit_id,row_count FROM audit_legacy_boundaries WHERE boundary_id=1",
    ).fetchone()
    legacy_max = int(boundary["max_audit_id"]) if boundary else 0
    legacy_count = int(boundary["row_count"]) if boundary else 0
    if boundary:
        actual = conn.execute(
            "SELECT COUNT(*) AS row_count,COALESCE(MAX(audit_id),0) AS max_audit_id FROM audit_logs WHERE audit_id<=?",
            (legacy_max,),
        ).fetchone()
        if actual["row_count"] != legacy_count or actual["max_audit_id"] != legacy_max:
            errors.append({
                "code": "LEGACY_AUDIT_BOUNDARY_MISMATCH",
                "expected_rows": legacy_count,
                "actual_rows": actual["row_count"],
                "expected_max_audit_id": legacy_max,
                "actual_max_audit_id": actual["max_audit_id"],
            })
    chain = conn.execute("SELECT sequence,audit_id,previous_hash,entry_hash FROM audit_chain ORDER BY sequence").fetchall()
    previous_hash = GENESIS_HASH
    expected_sequence = 1
    verified = 0
    for link in chain:
        if link["audit_id"] <= legacy_max:
            errors.append({"code": "LEGACY_AUDIT_IN_CHAIN", "audit_id": link["audit_id"]})
        if link["sequence"] != expected_sequence:
            errors.append({"code": "AUDIT_SEQUENCE_GAP", "sequence": link["sequence"], "expected": expected_sequence})
        row = conn.execute("SELECT * FROM audit_logs WHERE audit_id=?", (link["audit_id"],)).fetchone()
        if row is None:
            errors.append({"code": "AUDIT_ROW_MISSING", "audit_id": link["audit_id"]})
        else:
            entry = dict(row)
            if link["previous_hash"] != previous_hash:
                errors.append({"code": "AUDIT_PREVIOUS_HASH_MISMATCH", "audit_id": link["audit_id"]})
            expected_hash = _hash_entry(entry, link["previous_hash"])
            if link["entry_hash"] != expected_hash:
                errors.append({"code": "AUDIT_ENTRY_HASH_MISMATCH", "audit_id": link["audit_id"]})
            verified += 1
        previous_hash = link["entry_hash"]
        expected_sequence += 1
    log_count = conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
    verifiable_count = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE audit_id>?", (legacy_max,)).fetchone()[0]
    chain_count = len(chain)
    if verifiable_count != chain_count:
        errors.append({"code": "AUDIT_COVERAGE_MISMATCH", "verifiable_rows": verifiable_count, "chain_rows": chain_count})
    checkpoints = conn.execute("SELECT chain_sequence,head_hash FROM audit_checkpoints ORDER BY checkpoint_id").fetchall()
    if len(checkpoints) != chain_count:
        errors.append({"code": "AUDIT_CHECKPOINT_COUNT_MISMATCH", "chain_rows": chain_count, "checkpoint_rows": len(checkpoints)})
    for index, link in enumerate(chain):
        if index >= len(checkpoints):
            break
        if checkpoints[index]["chain_sequence"] != link["sequence"] or checkpoints[index]["head_hash"] != link["entry_hash"]:
            errors.append({"code": "AUDIT_CHECKPOINT_MISMATCH", "sequence": link["sequence"]})
    return {
        "valid": not errors,
        "audit_rows": log_count,
        "legacy_unverified_rows": legacy_count,
        "verifiable_rows": verifiable_count,
        "chain_rows": chain_count,
        "verified_rows": verified,
        "head_hash": previous_hash if chain else None,
        "errors": errors,
    }
