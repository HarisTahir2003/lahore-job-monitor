from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.connection import get_db_stats, init_db


def main() -> None:
    print("Initializing Neon PostgreSQL schema...")
    init_db()
    stats = get_db_stats()
    print("Database ready! Current row counts:")
    for table, count in stats.items():
        print(f"  - {table}: {count}")


if __name__ == "__main__":
    main()
