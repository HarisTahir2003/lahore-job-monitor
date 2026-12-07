from __future__ import annotations

import re
from datetime import datetime
from typing import Any

import httpx

from src.config import Config
from src.pollers.common import make_dedup_key

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")

# Informal Lahore HR hiring post search queries
LAHORE_HR_POST_QUERIES = [
    '"hiring" "Lahore" "Associate Software Engineer"',
    '"hiring" "Lahore" "AI Engineer"',
    '"hiring" "Lahore" "Software Engineer" "fresh graduate"',
    '"hiring" "Lahore" "Backend" ("junior" OR "0-1" OR "fresh")',
    '"hiring" "Lahore" ("Full Stack" OR "ML Engineer" OR "GenAI")',
]


def extract_hr_email(text: str) -> str | None:
    matches = EMAIL_RE.findall(text or "")
    for m in matches:
        lower = m.lower()
        if not any(bad in lower for bad in ("example.com", "noreply", "no-reply")):
            return m
    return None


async def poll_linkedin_hr_posts(max_posts_per_query: int = 20) -> list[dict[str, Any]]:
    """
    Monitors informal Lahore HR & company hiring posts on LinkedIn via Apify
    (e.g., 'We are hiring Associate Software Engineers in Lahore! Send CV to hr@...').
    Requires APIFY_TOKEN in .env.
    """
    if not Config.APIFY_TOKEN:
        print("  [skip] APIFY_TOKEN not set in .env; skipping LinkedIn HR Posts monitor.")
        return []

    run_url = (
        "https://api.apify.com/v2/acts/apimaestro~linkedin-posts-search-scraper-no-cookies/"
        f"run-sync-get-dataset-items?token={Config.APIFY_TOKEN}"
    )

    all_jobs: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=180.0) as client:
        for q in LAHORE_HR_POST_QUERIES:
            payload = {
                "keyword": q,
                "sort_type": "date_posted",
                "date_filter": "past-24h",
                "limit": max_posts_per_query,
            }
            try:
                resp = await client.post(run_url, json=payload)
                if resp.status_code >= 400:
                    print(f"  [warn] LinkedIn Posts Apify query failed ({resp.status_code}) for: {q}")
                    continue
                items = resp.json()
            except Exception as exc:
                print(f"  [warn] LinkedIn Posts error for '{q}': {exc}")
                continue

            for item in items:
                text = (item.get("text") or item.get("commentary") or "").strip()
                if not text or "lahore" not in text.lower():
                    continue

                author = item.get("author") or {}
                author_name = (
                    author.get("name")
                    or item.get("authorName")
                    or "Lahore Hiring Post"
                ).strip()
                post_url = (item.get("url") or item.get("postUrl") or "").strip()
                ext_id = str(item.get("urn") or item.get("id") or post_url)
                hr_email = extract_hr_email(text)

                first_line = text.splitlines()[0][:90].strip()
                title = f"[HR Post] {first_line}"

                posted_at = None
                raw_date = item.get("posted_at") or item.get("postedAt")
                if isinstance(raw_date, str):
                    try:
                        posted_at = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
                    except Exception:
                        posted_at = None

                all_jobs.append(
                    {
                        "company_id": None,
                        "company_name": author_name,
                        "dedup_key": make_dedup_key(author_name, first_line, ext_id),
                        "source": "linkedin_post",
                        "external_id": ext_id[:120],
                        "title": title,
                        "location": "Lahore, Pakistan",
                        "job_url": post_url,
                        "apply_url": post_url,
                        "hr_email": hr_email,
                        "description": text[:8000],
                        "posted_at": posted_at,
                    }
                )

    print(f"  [linkedin_posts] Captured {len(all_jobs)} Lahore HR hiring posts.")
    return all_jobs
