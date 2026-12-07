from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.sheets.sync import sync_all


def main() -> None:
    result = sync_all()
    print(f"Exported {result['companies_count']} companies -> {result['companies_csv']}")
    print(f"Exported {result['jobs_count']} qualified jobs -> {result['jobs_csv']}")
    print(f"Google Sheets: {result['google_sheets_note']}")


if __name__ == "__main__":
    main()
