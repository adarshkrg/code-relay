from __future__ import annotations

import pytest

from backend.app.database.db import connect, initialize_database
from backend.app.database.seed import seed_database


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "bharatops-test.sqlite3"
    seed_database(path)
    yield path


@pytest.fixture
def conn(database):
    connection = connect(database)
    yield connection
    connection.close()


@pytest.fixture
def reviewer_env(monkeypatch):
    monkeypatch.setenv("BHARATOPS_REVIEWER_USERNAME", "synthetic-reviewer")
    monkeypatch.setenv("BHARATOPS_REVIEWER_PASSWORD", "synthetic-test-password")
    return ("synthetic-reviewer", "synthetic-test-password")
