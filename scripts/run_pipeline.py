from __future__ import annotations

import argparse
import asyncio
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.filter_jobs import run_stage1
from scripts.poll_boards import run_boards_poll
from scripts.poll_careers import run_career_poll
from src.alerts.telegram import is_quiet_hours_pkt, send_health_alert, send_job_alerts
from src.db.connection import (
    fetch_jobs_for_stage2,
    fetch_unnotified_qualified_jobs,
    mark_jobs_notified_batch,
    record_scrape_run,
    update_stage2_batch,
)
from src.filters.stage2_gemini import evaluate_stage2_batch
from src.sheets.sync import sync_all


async def _run_filter_and_alert(
    stage2_limit: int = 25,
    min_score: int = 60,
    alert_limit: int = 15,
    delay: float = 4.5,
) -> None:
    run_stage1(limit=2000)

    to_eval = fetch_jobs_for_stage2(limit=stage2_limit)
    print(f"\n[Stage 2] Evaluating {len(to_eval)} jobs with Gemini Flash...")
    if to_eval:
        results = await evaluate_stage2_batch(to_eval, delay_seconds=delay)
        update_stage2_batch(results)
        qualified = sum(1 for r in results if r["stage2_status"] == "qualified")
        print(f"[Stage 2] Done: qualified={qualified}, rejected={len(results) - qualified}")

    if is_quiet_hours_pkt():
        print("\n[Alerts] Quiet hours active (11:00 PM - 8:00 AM PKT). Skipping Telegram alerts; jobs remain queued for 8:00 AM.")
    else:
        jobs = fetch_unnotified_qualified_jobs(min_score=min_score, limit=alert_limit)
        print(f"\n[Alerts] Sending {len(jobs)} unnotified Telegram alerts (match >= {min_score}%)...")
        if jobs:
            sent_ids = await send_job_alerts(jobs, dry_run=False)
            if sent_ids:
                mark_jobs_notified_batch(sent_ids)
                print(f"[Alerts] Marked {len(sent_ids)} jobs as notified in Neon.")

    sync_res = sync_all()
    print(f"[Sync] {sync_res['google_sheets_note']}")


async def run_tier(tier: str, min_score: int = 60, alert_limit: int = 15) -> None:
    if tier == "alerts-only":
        jobs = fetch_unnotified_qualified_jobs(min_score=min_score, limit=alert_limit)
        print(f"[alerts-only] Sending {len(jobs)} unnotified Telegram alerts (match >= {min_score}%)...")
        sent_ids = await send_job_alerts(jobs, dry_run=False)
        if sent_ids:
            mark_jobs_notified_batch(sent_ids)
            print(f"[alerts-only] Marked {len(sent_ids)} jobs as notified.")
        return

    if tier == "fast":
        print("=== FAST LOOP: ATS Career Pages + Recent LinkedIn Jobs ===")
        await run_career_poll(mode="ats", limit=500)
        await run_boards_poll(sources={"linkedin_jobs"}, hours=2)
        await _run_filter_and_alert(stage2_limit=25, min_score=min_score, alert_limit=alert_limit)
        return

    if tier == "medium":
        print("=== MEDIUM LOOP: Custom Career Pages + Rozee.pk + LinkedIn HR Posts + Indeed PK ===")
        await run_career_poll(mode="custom", limit=500)
        await run_boards_poll(sources={"rozee", "linkedin_posts", "indeed"}, hours=6)
        await _run_filter_and_alert(stage2_limit=35, min_score=min_score, alert_limit=alert_limit)
        return

    raise ValueError(f"Unknown tier: {tier}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Unified 24/7 Lahore Job Monitor pipeline runner for GitHub Actions."
    )
    parser.add_argument(
        "--tier",
        choices=["fast", "medium", "alerts-only"],
        required=True,
        help="Pipeline tier to execute.",
    )
    parser.add_argument(
        "--min-score",
        type=int,
        default=60,
        help="Minimum CV match score for Telegram alerts (default: 60).",
    )
    parser.add_argument(
        "--alert-limit",
        type=int,
        default=15,
        help="Maximum Telegram alerts to send per run (default: 15).",
    )
    args = parser.parse_args()

    try:
        asyncio.run(run_tier(args.tier, min_score=args.min_score, alert_limit=args.alert_limit))
    except Exception as exc:
        err_text = f"Pipeline '{args.tier}' failed:\n{exc}\n\n{traceback.format_exc()[-600:]}"
        print(err_text, file=sys.stderr)
        try:
            record_scrape_run(f"pipeline:{args.tier}", status="failed", error_message=str(exc)[:500])
        except Exception:
            pass
        try:
            asyncio.run(send_health_alert(f"Pipeline `{args.tier}` failed: {exc}"))
        except Exception:
            pass
        sys.exit(1)


if __name__ == "__main__":
    main()
