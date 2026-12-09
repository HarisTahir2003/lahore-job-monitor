from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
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

ROZEE_QUERIES = [
    "software engineer",
    "ai engineer",
    "associate software engineer",
    "backend developer",
    "full stack developer",
    "machine learning",
]

RELATIVE_DAYS_RE = re.compile(r"(\d+)\+?\s*day", re.IGNORECASE)
RELATIVE_HOURS_RE = re.compile(r"(\d+)\+?\s*hour", re.IGNORECASE)


def _parse_flexible_date(raw: Any) -> datetime | None:
    if not raw:
        return None
    if isinstance(raw, (int, float)):
        ts = raw / 1000.0 if raw > 1e12 else float(raw)
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except Exception:
            return None
    if not isinstance(raw, str):
        return None

    s = raw.strip()
    low = s.lower()
    now = datetime.now(timezone.utc)

    if any(tok in low for tok in ("just posted", "today", "just now", "minutes ago", "minute ago")):
        return now
    if "yesterday" in low:
        return now - timedelta(days=1)
    m_hr = RELATIVE_HOURS_RE.search(low)
    if m_hr:
        return now - timedelta(hours=int(m_hr.group(1)))
    m_day = RELATIVE_DAYS_RE.search(low)
    if m_day:
        return now - timedelta(days=int(m_day.group(1)))

    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
        "%b %d, %Y",
        "%d %b, %Y",
        "%d %b %Y",
    ):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _parse_rozee_date(item: dict[str, Any]) -> datetime | None:
    for key in ("created", "created_at", "postedDate", "datePosted", "displayDate", "createdDate"):
        dt = _parse_flexible_date(item.get(key))
        if dt:
            return dt
    return None


def _parse_indeed_date(item: dict[str, Any]) -> datetime | None:
    for key in ("postingDateParsed", "postedAt", "datePosted", "createdAt", "date"):
        dt = _parse_flexible_date(item.get(key))
        if dt:
            return dt
    return None


async def poll_rozee_lahore(queries: list[str] | None = None) -> list[dict[str, Any]]:
    """
    Scrapes recent Lahore tech jobs from Rozee.pk (fc/1185 = Lahore city filter).
    Free, no API key required.
    """
    search_queries = queries or ROZEE_QUERIES
    all_jobs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(15.0, connect=6.0),
        headers={"User-Agent": USER_AGENT},
    ) as client:
        for q in search_queries:
            # fc/1185 filters to Lahore on Rozee.pk
            url = f"https://www.rozee.pk/job/jsearch/q/{quote_plus(q)}/fc/1185"
            try:
                resp = await client.get(url)
                if resp.status_code != 200:
                    continue
            except Exception as exc:
                print(f"  [rozee] Query '{q}' failed: {exc}")
                continue

            found_in_q = 0

            # Rozee embeds structured JSON inside `apResp = {...};` in the HTML
            ap_match = re.search(r"var\s+apResp\s*=\s*(\{.*?\});", resp.text, re.DOTALL)
            if ap_match:
                try:
                    data = json.loads(ap_match.group(1))
                    job_list = (data.get("response") or {}).get("jobs") or {}
                    items = job_list.get("basic", []) + job_list.get("sponsored", [])
                    for item in items:
                        jid = str(item.get("jid") or "")
                        if jid and jid in seen_ids:
                            continue
                        if jid:
                            seen_ids.add(jid)
                        title = (item.get("title") or "").strip()
                        company_name = (item.get("company") or "Unknown").strip()
                        if not title:
                            continue
                        perma = (item.get("permaLink") or "").lstrip("/")
                        job_url = f"https://www.rozee.pk/{perma}" if perma else url
                        city = (item.get("city") or "Lahore").strip()
                        if "lahore" not in city.lower() and "remote" not in city.lower():
                            continue
                        desc = (item.get("description") or "").strip()

                        all_jobs.append(
                            {
                                "company_id": None,
                                "company_name": company_name,
                                "dedup_key": make_dedup_key(company_name, title, jid or job_url),
                                "source": "rozee",
                                "external_id": jid or None,
                                "title": title,
                                "location": f"{city}, Pakistan" if "pakistan" not in city.lower() else city,
                                "job_url": job_url,
                                "apply_url": job_url,
                                "description": desc[:8000],
                                "posted_at": _parse_rozee_date(item),
                            }
                        )
                        found_in_q += 1
                except Exception:
                    pass

            # Fallback HTML parser if apResp wasn't present
            if found_in_q == 0:
                soup = BeautifulSoup(resp.text, "html.parser")
                for a in soup.find_all("a", href=re.compile(r"rozee\.pk/.+-jobs-\d+")):
                    title = a.get_text(" ", strip=True)
                    href = a.get("href") or ""
                    if not title or len(title) < 4:
                        continue
                    m = re.search(r"-jobs-(\d+)", href)
                    jid = m.group(1) if m else href
                    if jid in seen_ids:
                        continue
                    seen_ids.add(jid)
                    all_jobs.append(
                        {
                            "company_id": None,
                            "company_name": "Rozee Employer",
                            "dedup_key": make_dedup_key("rozee", title, jid),
                            "source": "rozee",
                            "external_id": jid,
                            "title": title,
                            "location": "Lahore, Pakistan",
                            "job_url": href,
                            "apply_url": href,
                            "description": "",
                            "posted_at": None,
                        }
                    )
                    found_in_q += 1

            print(f"  [rozee] '{q}' (Lahore) -> {found_in_q} jobs")
            await asyncio.sleep(0.8)

    return all_jobs


async def poll_indeed_pk_lahore(max_items: int = 40) -> list[dict[str, Any]]:
    """
    Monitors Indeed Pakistan (Lahore) posted within MAX_JOB_AGE_DAYS via Apify
    (misceres/indeed-scraper) when APIFY_TOKEN is set.
    """
    if not Config.APIFY_TOKEN:
        print("  [skip] APIFY_TOKEN not set in .env; skipping Indeed PK Apify monitor.")
        return []

    run_url = "https://api.apify.com/v2/acts/misceres~indeed-scraper/run-sync-get-dataset-items"
    headers = {"Authorization": f"Bearer {Config.APIFY_TOKEN}"}
    max_days = max(1, Config.MAX_JOB_AGE_DAYS)
    payload = {
        "position": "software engineer OR ai engineer OR backend developer OR associate software engineer",
        "country": "PK",
        "location": "Lahore",
        "fromage": str(max_days),
        "maxItems": max_items,
        "parseCompanyDetails": False,
        "saveOnlyUniqueItems": True,
        "followApplyRedirects": False,
    }
    async with httpx.AsyncClient(timeout=180.0, headers=headers) as client:
        try:
            resp = await client.post(run_url, json=payload)
            if resp.status_code in (402, 403):
                print(f"  [warn] Indeed PK Apify skipped (HTTP {resp.status_code} — monthly Apify credit limit reached).")
                return []
            resp.raise_for_status()
            items = resp.json()
        except Exception as exc:
            print(f"  [warn] Indeed PK Apify failed ({exc}); continuing with other sources.")
            return []

    jobs: list[dict[str, Any]] = []
    for item in items:
        title = (item.get("positionName") or "").strip()
        company_name = (item.get("company") or "").strip()
        if not title or not company_name:
            continue
        job_url = item.get("url") or ""
        ext_id = str(item.get("id") or job_url)
        # Parse Indeed's exact date (or fall back to NOW since we strictly filtered fromage=2)
        posted_at = _parse_indeed_date(item) or datetime.now(timezone.utc)
        jobs.append(
            {
                "company_id": None,
                "company_name": company_name,
                "dedup_key": make_dedup_key(company_name, title, ext_id),
                "source": "indeed_pk",
                "external_id": ext_id[:120],
                "title": title,
                "location": item.get("location") or "Lahore, Pakistan",
                "job_url": job_url,
                "apply_url": item.get("externalApplyLink") or job_url,
                "description": (item.get("description") or "")[:8000],
                "posted_at": posted_at,
            }
        )
    print(f"  [indeed_pk] Captured {len(jobs)} Lahore jobs (last {max_days}d).")
    return jobs
