from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.connection import (
    fetch_jobs_for_stage1,
    fetch_jobs_for_stage2,
    get_db_stats,
    update_stage1_batch,
    update_stage2_batch,
)
from src.filters.stage1_rules import evaluate_stage1
from src.filters.stage2_gemini import evaluate_stage2_batch
from src.sheets.sync import sync_all


def run_stage1(limit: int = 2000) -> dict[str, int]:
    pending = fetch_jobs_for_stage1(limit=limit)
    if not pending:
        print("Stage 1: No pending jobs to pre-filter.")
        return {"total": 0, "passed": 0, "rejected": 0}

    updates: list[tuple[int, str, str]] = []
    reasons = Counter()
    passed = 0
    rejected = 0

    for job in pending:
        status, reason = evaluate_stage1(job)
        updates.append((job["id"], status, reason))
        if status == "passed":
            passed += 1
        else:
            rejected += 1
            reasons[reason.split(":")[0]] += 1

    update_stage1_batch(updates)
    print(f"=== Stage 1 (Free Rule Pre-Filter) ===")
    print(f"  Evaluated : {len(pending)}")
    print(f"  Passed    : {passed}")
    print(f"  Rejected  : {rejected}")
    if reasons:
        print("  Rejection breakdown:")
        for k, v in reasons.most_common():
            print(f"    - {k}: {v}")
    return {"total": len(pending), "passed": passed, "rejected": rejected}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run Stage 1 (rules) and Stage 2 (Gemini Flash) filtering on Neon jobs."
    )
    parser.add_argument(
        "--stage1-limit",
        type=int,
        default=2000,
        help="Max pending jobs to run through Stage 1 (default: 2000).",
    )
    parser.add_argument(
        "--stage2-limit",
        type=int,
        default=30,
        help="Max Stage-1-passed jobs to evaluate with Gemini Flash (default: 30).",
    )
    parser.add_argument(
        "--skip-stage2",
        action="store_true",
        help="Only run Stage 1 rule pre-filter.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=4.5,
        help="Seconds between Gemini API calls to stay safely under 15 RPM free-tier limit (default: 4.5).",
    )
    args = parser.parse_args()

    run_stage1(limit=args.stage1_limit)

    if not args.skip_stage2:
        to_eval = fetch_jobs_for_stage2(limit=args.stage2_limit)
        print(f"\n=== Stage 2 (Gemini Flash Classifier: {len(to_eval)} jobs) ===")
        if to_eval:
            results = asyncio.run(evaluate_stage2_batch(to_eval, delay_seconds=args.delay))
            update_stage2_batch(results)
            qualified = [r for r in results if r["stage2_status"] == "qualified"]
            rejected = [r for r in results if r["stage2_status"] == "rejected"]
            print(f"\nStage 2 Summary: qualified={len(qualified)}, rejected={len(rejected)}")

            if qualified:
                print("\n=== Top Qualified Lahore 0-1 YoE Tech Jobs ===")
                for q in sorted(qualified, key=lambda x: -(x.get("resume_match_score") or 0)):
                    print(
                        f"  * [{q['resume_match_score']}%] {q['title']} @ {q['company_name']} "
                        f"(YoE: {q['min_years_exp']:g})\n"
                        f"    Summary: {q['ai_summary']}\n"
                        f"    Link   : {q['job_url']}"
                    )

    sync_res = sync_all()
    stats = get_db_stats()
    print(
        f"\nExported {sync_res['jobs_count']} qualified jobs -> {sync_res['jobs_csv']} "
        f"(Total qualified in Neon: {stats['qualified_jobs']})"
    )


if __name__ == "__main__":
    main()
