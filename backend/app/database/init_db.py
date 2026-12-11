from __future__ import annotations

import argparse

from backend.app.database.db import initialize_database
from backend.app.database.seed import seed_database


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize BharatOps SQLite database")
    parser.add_argument("--seed", action="store_true", help="load made-up procurement scenario records")
    args = parser.parse_args()
    if args.seed:
        seed_database()
        print("Database initialized; 7 synthetic scenarios loaded (plus one duplicate-history record).")
    else:
        initialize_database()
        print("Database schema initialized.")


if __name__ == "__main__":
    main()
