from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.connection import (
    fetch_companies_for_polling,
    get_db_stats,
    record_scrape_run,
    update_companies_checked_batch,
    upsert_jobs_batch,
)
from src.pollers.ats_poller import poll_ats_companies
from src.pollers.custom_page_poller import poll_custom_career_pages


async def run_career_poll(mode: str = "all", limit: int = 500) -> dict[str, int]:
    all_jobs: list[dict] = []
    all_updates: list[tuple[int, str | None]] = []
    companies_checked = 0

    if mode in ("all", "ats"):
        ats_companies = fetch_companies_for_polling(mode="ats", limit=limit)
        print(f"Polling {len(ats_companies)} ATS-backed Lahore companies...")
        jobs, updates = await poll_ats_companies(ats_companies)
        all_jobs.extend(jobs)
        all_updates.extend(updates)
        companies_checked += len(ats_companies)

    if mode in ("all", "custom"):
        custom_companies = fetch_companies_for_polling(mode="custom", limit=limit)
        print(f"\nPolling {len(custom_companies)} custom career pages...")
        jobs, updates = await poll_custom_career_pages(custom_companies)
        all_jobs.extend(jobs)
        all_updates.extend(updates)
        companies_checked += len(custom_companies)

    submitted, inserted = upsert_jobs_batch(all_jobs)
    update_companies_checked_batch(all_updates)
    record_scrape_run(
        f"poll_careers:{mode}",
        status="completed",
        items_checked=companies_checked,
        items_found=submitted,
        new_items=inserted,
    )

    return {
        "companies_checked": companies_checked,
        "jobs_found": submitted,
        "new_jobs_inserted": inserted,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Poll Lahore company ATS APIs and custom career pages for new jobs."
    )
    parser.add_argument(
        "--mode",
        choices=["all", "ats", "custom"],
        default="all",
        help="Which career sources to poll (default: all).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=500,
        help="Max companies per category to poll (default: 500).",
    )
    args = parser.parse_args()

    result = asyncio.run(run_career_poll(mode=args.mode, limit=args.limit))
    stats = get_db_stats()

    print("\n=== Career Poll Summary ===")
    print(f"  Companies checked : {result['companies_checked']}")
    print(f"  Total jobs seen   : {result['jobs_found']}")
    print(f"  NEW jobs inserted : {result['new_jobs_inserted']}")
    print(f"  Total jobs in Neon: {stats['jobs']}")


if __name__ == "__main__":
    main()
