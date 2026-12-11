from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from urllib.parse import quote

from backend.app.core import DEFAULT_DB_PATH
from backend.app.services.audit import verify_audit_chain


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify the BharatOps SQLite audit hash chain (read-only).")
    parser.add_argument("database", nargs="?", default=str(DEFAULT_DB_PATH), help="SQLite database path")
    args = parser.parse_args()
    path = Path(args.database).resolve()
    uri = f"file:{quote(path.as_posix(), safe='/:')}?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True) as conn:
            conn.row_factory = sqlite3.Row
            result = verify_audit_chain(conn)
    except sqlite3.Error as exc:
        print(json.dumps({"valid": False, "error": "DATABASE_READ_ERROR", "message": str(exc)}, sort_keys=True))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
