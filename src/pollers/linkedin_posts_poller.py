from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

import httpx

from src.config import Config
from src.pollers.common import make_dedup_key

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")

# Consolidated 2 Boolean Lahore hiring-post queries (cuts Apify cost by 60%
# while covering all Software, ASE, Full Stack, Backend, AI, ML, GenAI, and Forward Deployed roles)
LAHORE_HR_POST_QUERIES = [
    '"hiring" "Lahore" ("Associate Software Engineer" OR "Software Engineer" OR "Full Stack" OR "Backend" OR "Fresh Graduate" OR "Junior Developer")',
    '"hiring" "Lahore" ("AI Engineer" OR "ML Engineer" OR "Machine Learning" OR "GenAI" OR "Agentic AI" OR "Forward Deployed" OR "AI Intern")',
]


def extract_hr_email(text: str) -> str | None:
    matches = EMAIL_RE.findall(text or "")
    for m in matches:
        lower = m.lower()
        if not any(bad in lower for bad in ("example.com", "noreply", "no-reply")):
            return m
    return None


def _parse_post_timestamp(item: dict[str, Any]) -> datetime:
    """
    Parse posted_at across Apify actor response shapes (ISO string, epoch ms/s,
    or nested dict like {'date': '...', 'timestamp': ...}).
    Falls back to NOW (UTC) because we strictly query date_filter='past-24h'.
    """
    candidates = [
        item.get("posted_at"),
        item.get("postedAt"),
        item.get("created_at"),
        item.get("createdAt"),
        item.get("date"),
    ]
    for raw in candidates:
        if not raw:
            continue
        if isinstance(raw, dict):
            raw = raw.get("timestamp") or raw.get("date") or raw.get("iso")
        if isinstance(raw, (int, float)):
            ts = raw / 1000.0 if raw > 1e12 else float(raw)
            try:
                return datetime.fromtimestamp(ts, tz=timezone.utc)
            except Exception:
                continue
        if isinstance(raw, str):
            s = raw.strip()
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    return datetime.strptime(s[:19], fmt).replace(tzinfo=timezone.utc)
                except ValueError:
                    continue
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
    return datetime.now(timezone.utc)


async def poll_linkedin_hr_posts(max_posts_per_query: int = 25) -> list[dict[str, Any]]:
    """
    Monitors informal Lahore HR & company hiring posts on LinkedIn via Apify
    (e.g., 'We are hiring Associate Software Engineers in Lahore! Send CV to hr@...').
    Requires APIFY_TOKEN in .env.
    """
    if not Config.APIFY_TOKEN:
        print("  [skip] APIFY_TOKEN not set in .env; skipping LinkedIn HR Posts monitor.")
        return []

    run_url = "https://api.apify.com/v2/acts/apimaestro~linkedin-posts-search-scraper-no-cookies/run-sync-get-dataset-items"

    all_jobs: list[dict[str, Any]] = []
    async with httpx.AsyncClient(
        timeout=180.0,
        headers={"Authorization": f"Bearer {Config.APIFY_TOKEN}"},
    ) as client:
        for q in LAHORE_HR_POST_QUERIES:
            payload = {
                "keyword": q,
                "sort_type": "date_posted",
                "date_filter": "past-24h",
                "limit": max_posts_per_query,
            }
            try:
                resp = await client.post(run_url, json=payload)
                if resp.status_code in (402, 403):
                    print(f"  [warn] LinkedIn Posts Apify skipped (HTTP {resp.status_code} — monthly Apify credit limit reached).")
                    break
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
                post_url = (
                    item.get("post_url")
                    or item.get("url")
                    or item.get("postUrl")
                    or ""
                ).strip()
                ext_id = str(
                    item.get("full_urn")
                    or item.get("activity_id")
                    or item.get("urn")
                    or item.get("id")
                    or post_url
                )
                if not post_url and ext_id.startswith("urn:li:"):
                    post_url = f"https://www.linkedin.com/feed/update/{ext_id}"
                hr_email = extract_hr_email(text)

                first_line = text.splitlines()[0][:90].strip()
                # IMPORTANT: Never include "HR" in the prefix so Stage 1 doesn't misclassify it
                title = f"[Hiring Post] {first_line}"
                posted_at = _parse_post_timestamp(item)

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

    print(f"  [linkedin_posts] Captured {len(all_jobs)} Lahore hiring posts.")
    return all_jobs
