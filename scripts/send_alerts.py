from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.alerts.telegram import is_quiet_hours_pkt, send_job_alerts
from src.db.connection import (
    fetch_unnotified_qualified_jobs,
    mark_jobs_notified_batch,
)
from src.sheets.sync import sync_all


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Send instant Telegram alerts for qualified Lahore 0-1 YoE tech jobs."
    )
    parser.add_argument(
        "--min-score",
        type=int,
        default=60,
        help="Minimum resume match score (0-100) to alert (default: 60).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=15,
        help="Max alerts to send in one run (default: 15).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview formatted Telegram alerts in terminal without sending or marking notified.",
    )
    parser.add_argument(
        "--skip-sync",
        action="store_true",
        help="Skip syncing Google Sheets / CSV exports after sending alerts.",
    )
    parser.add_argument(
        "--ignore-quiet-hours",
        action="store_true",
        help="Send Telegram alerts even during quiet hours (11 PM - 8 AM PKT).",
    )
    args = parser.parse_args()

    if not args.dry_run and not args.ignore_quiet_hours and is_quiet_hours_pkt():
        print("Quiet hours active (11:00 PM - 8:00 AM PKT). Skipping Telegram alerts; jobs stay queued for 8:00 AM.")
        return

    jobs = fetch_unnotified_qualified_jobs(min_score=args.min_score, limit=args.limit)
    print(f"Found {len(jobs)} unnotified qualified jobs (match >= {args.min_score}%).")

    if jobs:
        sent_ids = asyncio.run(send_job_alerts(jobs, dry_run=args.dry_run))
        if not args.dry_run and sent_ids:
            mark_jobs_notified_batch(sent_ids)
            print(f"\nMarked {len(sent_ids)} jobs as notified in Neon.")
        elif args.dry_run:
            print(f"\n[dry-run] Previewed {len(sent_ids)} alerts (not sent, not marked notified).")

    if not args.skip_sync:
        res = sync_all()
        print(
            f"\nTracker sync: {res['jobs_count']} qualified jobs (>=60%) -> {res['jobs_csv']} "
            f"| Google Sheets: {res['google_sheets_note']}"
        )


if __name__ == "__main__":
    main()
