from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.connection import get_db_stats, upsert_companies_batch
from src.discovery.enricher import run_enrichment
from src.discovery.sources import (
    fetch_apify_google_maps_lahore,
    fetch_curated_lahore,
    fetch_osm_lahore_tech,
    load_companies_from_csv,
)
from src.sheets.sync import sync_all


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Discover and enrich Lahore-based tech companies into Neon."
    )
    parser.add_argument(
        "--sources",
        default="curated,osm",
        help="Comma-separated sources: curated, osm, apify (default: curated,osm)",
    )
    parser.add_argument(
        "--csv",
        default="",
        help="Optional path to a CSV file (Apollo/PSEB/Clutch export) to import.",
    )
    parser.add_argument(
        "--apify-max",
        type=int,
        default=80,
        help="Max places per Google Maps search query when using --sources apify.",
    )
    parser.add_argument(
        "--enrich",
        action="store_true",
        help="Run async website enrichment (careers page, ATS detection, LinkedIn URL).",
    )
    parser.add_argument(
        "--enrich-limit",
        type=int,
        default=100,
        help="Maximum companies to enrich in this run (default: 100).",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=20,
        help="Concurrent HTTP requests during enrichment (default: 20).",
    )
    parser.add_argument(
        "--reprobe-none",
        action="store_true",
        help="Also re-enrich companies previously marked ats_provider='none' (e.g. for subdomain probing).",
    )
    args = parser.parse_args()

    selected = {s.strip().lower() for s in args.sources.split(",") if s.strip()}
    discovered: list[dict] = []

    if "curated" in selected:
        curated = fetch_curated_lahore()
        print(f"[curated] Loaded {len(curated)} major Lahore tech companies.")
        discovered.extend(curated)

    if "osm" in selected:
        print("[osm] Querying OpenStreetMap Overpass API for Lahore IT/tech offices...")
        osm = fetch_osm_lahore_tech()
        print(f"[osm] Found {len(osm)} Lahore tech companies.")
        discovered.extend(osm)

    if "apify" in selected:
        apify_items = fetch_apify_google_maps_lahore(max_per_query=args.apify_max)
        print(f"[apify] Found {len(apify_items)} Lahore tech companies from Google Maps.")
        discovered.extend(apify_items)

    if args.csv:
        csv_items = load_companies_from_csv(args.csv)
        print(f"[csv] Loaded {len(csv_items)} companies from {args.csv}.")
        discovered.extend(csv_items)

    if discovered:
        print(f"\nUpserting {len(discovered)} discovered records into Neon...")
        upsert_companies_batch(discovered)
        stats = get_db_stats()
        print(f"Total unique Lahore companies in Neon: {stats['companies']}\n")

    if args.enrich:
        enrich_stats = asyncio.run(
            run_enrichment(
                limit=args.enrich_limit,
                concurrency=args.concurrency,
                include_none=args.reprobe_none,
            )
        )
        print(
            f"\nEnrichment summary: processed={enrich_stats['processed']}, "
            f"ats_found={enrich_stats['ats_found']}, "
            f"careers_found={enrich_stats['careers_found']}, "
            f"linkedin_found={enrich_stats['linkedin_found']}"
        )

    sync_result = sync_all()
    print(f"\nExported {sync_result['companies_count']} companies -> {sync_result['companies_csv']}")


if __name__ == "__main__":
    main()
