# Phase 6 database migration report

Updated 2026-12-10.

## Original database inspection

Inspected `data/bharatops.sqlite3` using SQLite read-only mode. No API request, migration, seed, schema write, or approval transition was performed.

| Property | Read-only result |
|---|---|
| SQLite `quick_check` | `ok` |
| `user_version` | `0` |
| Legacy `audit_logs` rows | 148 |
| `audit_chain` table | Absent |
| `agent_workflow_states` table | Absent |

The file is a legacy schema and cannot be opened by the updated app without an explicit schema upgrade. The database was not backed up or migrated during this task.

## Migration behavior

`backend.app.database.migrate` creates a backup first, verifies the backup with `quick_check` and table row counts, then runs the versioned migration. Legacy audit rows are recorded behind an immutable unverified boundary; the migration does not fabricate historical hashes. New audit events are chained normally. A synthetic legacy-database migration regression test passed as part of the automated suite.

## Safe procedure

1. Stop the API process that owns the database.
2. Choose a new backup path that does not already exist.
3. Run `python -m backend.app.database.migrate --database data/bharatops.sqlite3 --backup <new-backup-path>`.
4. Verify the emitted backup row counts, schema version, and audit verification report.
5. Keep the backup and verify a copy before migrating the original database.

Do not run the migration against the original until the operator explicitly approves the backup and downtime. If backup or verification fails, retain the original unchanged and do not start the new API against it.
