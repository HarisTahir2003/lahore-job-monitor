from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.connection import (
    fetch_all_companies,
    get_db_stats,
    normalize_company_name,
    record_scrape_run,
    upsert_jobs_batch,
)
from src.pollers.linkedin_jobs_poller import poll_linkedin_jobs
from src.pollers.linkedin_posts_poller import poll_linkedin_hr_posts
from src.pollers.local_boards_poller import poll_indeed_pk_lahore, poll_rozee_lahore


def _attach_known_company_ids(jobs: list[dict]) -> None:
    if not jobs:
        return
    companies = fetch_all_companies()
    lookup = {normalize_company_name(c["name"]): c["id"] for c in companies}
    for j in jobs:
        if not j.get("company_id") and j.get("company_name"):
            cid = lookup.get(normalize_company_name(j["company_name"]))
            if cid:
                j["company_id"] = cid


async def run_boards_poll(sources: set[str], hours: int = 24) -> dict[str, int]:
    all_jobs: list[dict] = []

    if "linkedin_jobs" in sources:
        print(f"Polling LinkedIn Jobs (Lahore, last {hours}h)...")
        try:
            all_jobs.extend(await poll_linkedin_jobs(hours=hours))
        except Exception as exc:
            print(f"  [warn] linkedin_jobs failed ({exc}); continuing.")

    if "linkedin_posts" in sources:
        print("\nPolling LinkedIn HR Hiring Posts (Lahore)...")
        try:
            all_jobs.extend(await poll_linkedin_hr_posts())
        except Exception as exc:
            print(f"  [warn] linkedin_posts failed ({exc}); continuing.")

    if "rozee" in sources:
        print("\nPolling Rozee.pk (Lahore tech jobs)...")
        try:
            all_jobs.extend(await poll_rozee_lahore())
        except Exception as exc:
            print(f"  [warn] rozee failed ({exc}); continuing.")

    if "indeed" in sources:
        print("\nPolling Indeed Pakistan (Lahore)...")
        try:
            all_jobs.extend(await poll_indeed_pk_lahore())
        except Exception as exc:
            print(f"  [warn] indeed failed ({exc}); continuing.")

    _attach_known_company_ids(all_jobs)
    submitted, inserted = upsert_jobs_batch(all_jobs)

    record_scrape_run(
        f"poll_boards:{','.join(sorted(sources))}",
        status="completed",
        items_checked=len(sources),
        items_found=submitted,
        new_items=inserted,
    )

    return {"jobs_found": submitted, "new_jobs_inserted": inserted}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Poll LinkedIn Jobs, LinkedIn HR Posts, Rozee.pk, and Indeed PK for Lahore tech jobs."
    )
    parser.add_argument(
        "--sources",
        default="linkedin_jobs,linkedin_posts,rozee,indeed",
        help="Comma-separated sources: linkedin_jobs, linkedin_posts, rozee, indeed",
    )
    parser.add_argument(
        "--hours",
        type=int,
        default=24,
        help="Time window in hours for LinkedIn Jobs (default: 24; use 1 for hourly cron).",
    )
    args = parser.parse_args()

    selected = {s.strip().lower() for s in args.sources.split(",") if s.strip()}
    result = asyncio.run(run_boards_poll(sources=selected, hours=args.hours))
    stats = get_db_stats()

    print("\n=== Boards Poll Summary ===")
    print(f"  Total jobs seen   : {result['jobs_found']}")
    print(f"  NEW jobs inserted : {result['new_jobs_inserted']}")
    print(f"  Total jobs in Neon: {stats['jobs']}")


if __name__ == "__main__":
    main()
