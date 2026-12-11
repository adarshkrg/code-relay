# Audit integrity

Every application audit event is written with `append_audit`, which inserts the event and its SHA-256 hash-chain link in the same SQLite transaction. Canonical JSON is hashed with the previous entry hash. A checkpoint records each chain head. SQLite triggers reject ordinary `UPDATE` and `DELETE` on audit rows and chain entries.

Run the verifier read-only:

```powershell
.\.venv\Scripts\python.exe -m backend.app.services.audit_verify
.\.venv\Scripts\python.exe -m backend.app.services.audit_verify path\to\synthetic.sqlite3
```

It emits JSON with `valid`, row counts, head hash and errors; exit code 0 means valid, 1 means integrity failure and 2 means database read failure. It opens SQLite with `mode=ro` and does not backfill or mutate the database.

Legacy audit rows are linked once during database initialization without changing their event content. This improves detection from that point onward; it cannot prove that old rows were not edited before backfill. Tests simulate a privileged actor bypassing the triggers and verify that content changes, deletions, reordering and missing tails are detected.

The mechanism is tamper-evident, not a secure external archive: a privileged local writer can replace schema and checkpoints. Production use requires an independently controlled immutable audit sink and protected signing/checkpoint keys.
