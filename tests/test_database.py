from backend.app.database.db import connect, initialize_database
import sqlite3


def test_database_initializes_with_foreign_keys_and_required_tables(tmp_path):
    path = tmp_path / "fresh.sqlite3"
    initialize_database(path)
    with connect(path) as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {
            "vendors", "invoices", "invoice_items", "purchase_orders", "purchase_order_items",
            "goods_receipts", "goods_receipt_items", "reconciliation_runs", "reconciliation_results",
            "approval_requests", "audit_logs",
        } <= tables


def test_seed_loads_synthetic_scenarios(database):
    with connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM vendors").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0] == 8
        assert conn.execute("SELECT COUNT(*) FROM invoices WHERE invoice_id LIKE 'inv-%'").fetchone()[0] == 8
        assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE event_type='SYNTHETIC_DATA_SEEDED'").fetchone()[0] == 1


def test_sqlite_connection_retries_transient_failure(tmp_path, monkeypatch):
    import backend.app.database.db as db

    actual_connect = sqlite3.connect
    calls = 0

    def flaky_connect(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls < 3:
            raise sqlite3.OperationalError("synthetic transient busy condition")
        return actual_connect(*args, **kwargs)

    monkeypatch.setattr(db.sqlite3, "connect", flaky_connect)
    monkeypatch.setattr(db.time, "sleep", lambda _: None)
    conn = db.connect(tmp_path / "recovered.sqlite3")
    try:
        assert calls == 3
        assert conn.execute("SELECT 1").fetchone()[0] == 1
    finally:
        conn.close()


def test_sqlite_connection_stops_after_bounded_retries(tmp_path, monkeypatch):
    import backend.app.database.db as db

    calls = 0

    def unavailable(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise sqlite3.OperationalError("synthetic database unavailable")

    monkeypatch.setattr(db.sqlite3, "connect", unavailable)
    monkeypatch.setattr(db.time, "sleep", lambda _: None)
    try:
        db.connect(tmp_path / "unavailable.sqlite3")
        raise AssertionError("connection should have failed")
    except sqlite3.OperationalError as exc:
        assert "unavailable" in str(exc)
    assert calls == 3
