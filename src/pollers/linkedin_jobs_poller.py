from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup

from src.config import Config
from src.pollers.common import make_dedup_key

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# Consolidated Boolean Lahore tech queries (fewer requests -> avoids LinkedIn 429s
# while covering varied titles like Forward Deployed, GenAI, Full Stack AI, ASE, etc.)
LAHORE_LINKEDIN_QUERIES = [
    '("Software Engineer" OR "Associate Software Engineer" OR "Backend" OR "Full Stack" OR "Developer")',
    '("AI Engineer" OR "Machine Learning" OR "GenAI" OR "LLM" OR "Forward Deployed" OR "Data Scientist")',
    '("Junior Engineer" OR "Trainee Software" OR "Graduate Engineer" OR "Software Intern")',
]


def _parse_date(val: str | None) -> datetime | None:
    if not val:
        return None
    try:
        return datetime.fromisoformat(val.replace("Z", "+00:00"))
    except Exception:
        return None


def _extract_job_id_from_url(url: str) -> str:
    m = re.search(r"/view/[^/]*-(\d+)", url) or re.search(r"currentJobId=(\d+)", url) or re.search(r"(\d{8,})", url)
    return m.group(1) if m else ""


async def _poll_linkedin_guest(hours: int = 24, queries: list[str] | None = None) -> list[dict[str, Any]]:
    """
    Free public LinkedIn Guest Jobs endpoint (no cookies, no API key).
    Works great locally for targeted Lahore queries; for 24/7 cloud runs, Apify is preferred.
    """
    search_queries = queries or LAHORE_LINKEDIN_QUERIES
    tpr_seconds = max(3600, hours * 3600)
    location = quote_plus("Lahore, Punjab, Pakistan")
    all_jobs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(15.0, connect=6.0),
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        },
    ) as client:
        for q in search_queries:
            url = (
                "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
                f"?keywords={quote_plus(q)}&location={location}&f_TPR=r{tpr_seconds}&start=0"
            )
            resp = None
            for attempt in range(2):
                try:
                    resp = await client.get(url)
                    if resp.status_code == 429 and attempt == 0:
                        await asyncio.sleep(5.0)
                        continue
                    break
                except Exception as exc:
                    print(f"  [linkedin_guest] Query failed: {exc}")
                    resp = None
                    break

            if not resp or resp.status_code != 200:
                code = resp.status_code if resp else "ERR"
                print(f"  [linkedin_guest] Query returned HTTP {code}")
                await asyncio.sleep(3.5)
                continue

            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.find_all("li")
            query_count = 0

            for card in cards:
                title_el = card.find("h3", class_=re.compile("base-search-card__title"))
                comp_el = card.find("h4", class_=re.compile("base-search-card__subtitle"))
                loc_el = card.find("span", class_=re.compile("job-search-card__location"))
                link_el = card.find("a", class_=re.compile("base-card__full-link"))
                time_el = card.find("time")

                if not title_el or not comp_el:
                    continue

                title = title_el.get_text(" ", strip=True)
                company_name = comp_el.get_text(" ", strip=True)
                loc = loc_el.get_text(" ", strip=True) if loc_el else "Lahore, Punjab, Pakistan"
                job_url = (link_el.get("href") or "").split("?")[0] if link_el else ""
                ext_id = _extract_job_id_from_url(job_url)

                if ext_id and ext_id in seen_ids:
                    continue
                if ext_id:
                    seen_ids.add(ext_id)

                posted_at = _parse_date(time_el.get("datetime") if time_el else None)
                all_jobs.append(
                    {
                        "company_id": None,
                        "company_name": company_name,
                        "dedup_key": make_dedup_key(company_name, title, ext_id or job_url),
                        "source": "linkedin_jobs",
                        "external_id": ext_id or None,
                        "title": title,
                        "location": loc,
                        "job_url": job_url,
                        "apply_url": job_url,
                        "description": "",
                        "posted_at": posted_at,
                    }
                )
                query_count += 1

            print(f"  [linkedin_guest] query (Lahore, last {hours}h) -> {query_count} new cards")
            await asyncio.sleep(3.5)

    return all_jobs


async def _poll_linkedin_apify(hours: int = 24, queries: list[str] | None = None) -> list[dict[str, Any]]:
    """
    Uses Apify LinkedIn Jobs Scraper (curious_coder/linkedin-jobs-scraper) via APIFY_TOKEN.
    Best for 24/7 GitHub Actions / cloud runs where datacenter IPs get blocked by LinkedIn.
    """
    search_queries = queries or LAHORE_LINKEDIN_QUERIES
    tpr_seconds = max(3600, hours * 3600)
    location = quote_plus("Lahore, Punjab, Pakistan")
    urls = [
        f"https://www.linkedin.com/jobs/search/?keywords={quote_plus(q)}&location={location}&f_TPR=r{tpr_seconds}"
        for q in search_queries
    ]

    run_url = "https://api.apify.com/v2/acts/curious_coder~linkedin-jobs-scraper/run-sync-get-dataset-items"
    payload = {
        "urls": urls,
        "scrapeCompany": False,
        "count": 100,
    }
    print(f"  [linkedin_apify] Scraping {len(urls)} Lahore LinkedIn job searches via Apify...")
    async with httpx.AsyncClient(
        timeout=240.0,
        headers={"Authorization": f"Bearer {Config.APIFY_TOKEN}"},
    ) as client:
        resp = await client.post(run_url, json=payload)
        resp.raise_for_status()
        items = resp.json()

    jobs: list[dict[str, Any]] = []
    for item in items:
        title = (item.get("title") or "").strip()
        company_name = (item.get("companyName") or item.get("company") or "").strip()
        if not title or not company_name:
            continue
        job_url = (item.get("link") or item.get("jobUrl") or "").split("?")[0]
        ext_id = str(item.get("id") or _extract_job_id_from_url(job_url) or "")
        jobs.append(
            {
                "company_id": None,
                "company_name": company_name,
                "dedup_key": make_dedup_key(company_name, title, ext_id or job_url),
                "source": "linkedin_jobs",
                "external_id": ext_id or None,
                "title": title,
                "location": item.get("location") or "Lahore, Punjab, Pakistan",
                "job_url": job_url,
                "apply_url": item.get("applyUrl") or job_url,
                "description": (item.get("descriptionText") or item.get("description") or "")[:8000],
                "posted_at": _parse_date(item.get("postedAt") or item.get("publishedAt")),
            }
        )
    return jobs


async def poll_linkedin_jobs(
    hours: int = 24, prefer_apify: bool = True, queries: list[str] | None = None
) -> list[dict[str, Any]]:
    if prefer_apify and Config.APIFY_TOKEN:
        try:
            return await _poll_linkedin_apify(hours=hours, queries=queries)
        except Exception as exc:
            print(f"  [warn] Apify LinkedIn Jobs failed ({exc}); falling back to guest API.")
    return await _poll_linkedin_guest(hours=hours, queries=queries)
