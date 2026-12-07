from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import httpx

from src.pollers.common import html_to_text, make_dedup_key

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def _parse_iso(val: str | int | None) -> datetime | None:
    if not val:
        return None
    if isinstance(val, (int, float)):
        ts = val / 1000.0 if val > 1e12 else float(val)
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    try:
        return datetime.fromisoformat(str(val).replace("Z", "+00:00"))
    except Exception:
        return None


async def _poll_greenhouse(client: httpx.AsyncClient, company: dict[str, Any]) -> list[dict[str, Any]]:
    slug = company["ats_slug"]
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    resp = await client.get(url)
    if resp.status_code != 200:
        return []
    jobs = []
    for item in resp.json().get("jobs", []):
        title = (item.get("title") or "").strip()
        if not title:
            continue
        loc = (item.get("location") or {}).get("name") or ""
        abs_url = item.get("absolute_url") or ""
        ext_id = str(item.get("id") or "")
        jobs.append(
            {
                "company_id": company["id"],
                "company_name": company["name"],
                "dedup_key": make_dedup_key(company["name"], title, ext_id or abs_url),
                "source": "ats:greenhouse",
                "external_id": ext_id,
                "title": title,
                "location": loc,
                "job_url": abs_url,
                "apply_url": abs_url,
                "description": html_to_text(item.get("content")),
                "posted_at": _parse_iso(item.get("updated_at")),
            }
        )
    return jobs


async def _poll_lever(client: httpx.AsyncClient, company: dict[str, Any]) -> list[dict[str, Any]]:
    slug = company["ats_slug"]
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    resp = await client.get(url)
    if resp.status_code != 200:
        return []
    data = resp.json()
    if not isinstance(data, list):
        return []
    jobs = []
    for item in data:
        title = (item.get("text") or "").strip()
        if not title:
            continue
        cats = item.get("categories") or {}
        loc = cats.get("location") or cats.get("allLocations") or ""
        if isinstance(loc, list):
            loc = ", ".join(str(x) for x in loc)
        hosted_url = item.get("hostedUrl") or ""
        apply_url = item.get("applyUrl") or hosted_url
        ext_id = str(item.get("id") or "")
        desc = html_to_text(item.get("descriptionPlain") or item.get("description"))
        jobs.append(
            {
                "company_id": company["id"],
                "company_name": company["name"],
                "dedup_key": make_dedup_key(company["name"], title, ext_id or hosted_url),
                "source": "ats:lever",
                "external_id": ext_id,
                "title": title,
                "location": str(loc),
                "job_url": hosted_url,
                "apply_url": apply_url,
                "description": desc,
                "posted_at": _parse_iso(item.get("createdAt")),
            }
        )
    return jobs


async def _poll_ashby(client: httpx.AsyncClient, company: dict[str, Any]) -> list[dict[str, Any]]:
    slug = company["ats_slug"]
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    resp = await client.get(url)
    if resp.status_code != 200:
        return []
    jobs = []
    for item in resp.json().get("jobs", []):
        title = (item.get("title") or "").strip()
        if not title:
            continue
        loc = item.get("location") or ""
        job_url = item.get("jobUrl") or ""
        apply_url = item.get("applyUrl") or job_url
        ext_id = str(item.get("id") or "")
        jobs.append(
            {
                "company_id": company["id"],
                "company_name": company["name"],
                "dedup_key": make_dedup_key(company["name"], title, ext_id or job_url),
                "source": "ats:ashby",
                "external_id": ext_id,
                "title": title,
                "location": str(loc),
                "job_url": job_url,
                "apply_url": apply_url,
                "description": html_to_text(item.get("descriptionPlain") or item.get("descriptionHtml")),
                "posted_at": _parse_iso(item.get("publishedAt")),
            }
        )
    return jobs


async def _poll_workable(client: httpx.AsyncClient, company: dict[str, Any]) -> list[dict[str, Any]]:
    slug = company["ats_slug"]
    url = f"https://apply.workable.com/api/v1/widget/accounts/{slug}"
    resp = await client.get(url)
    if resp.status_code != 200:
        return []
    jobs = []
    for item in resp.json().get("jobs", []):
        title = (item.get("title") or "").strip()
        if not title:
            continue
        loc_parts = [item.get("city"), item.get("state"), item.get("country")]
        loc = ", ".join(p for p in loc_parts if p)
        job_url = item.get("url") or item.get("application_url") or ""
        ext_id = str(item.get("shortcode") or "")
        jobs.append(
            {
                "company_id": company["id"],
                "company_name": company["name"],
                "dedup_key": make_dedup_key(company["name"], title, ext_id or job_url),
                "source": "ats:workable",
                "external_id": ext_id,
                "title": title,
                "location": loc,
                "job_url": job_url,
                "apply_url": item.get("application_url") or job_url,
                "description": "",
                "posted_at": _parse_iso(item.get("published_on")),
            }
        )
    return jobs


async def _poll_breezy(client: httpx.AsyncClient, company: dict[str, Any]) -> list[dict[str, Any]]:
    slug = company["ats_slug"]
    url = f"https://{slug}.breezy.hr/json"
    resp = await client.get(url)
    if resp.status_code != 200:
        return []
    data = resp.json()
    if not isinstance(data, list):
        return []
    jobs = []
    for item in data:
        title = (item.get("name") or "").strip()
        if not title:
            continue
        loc = (item.get("location") or {}).get("name") or ""
        job_url = item.get("url") or ""
        ext_id = str(item.get("id") or "")
        jobs.append(
            {
                "company_id": company["id"],
                "company_name": company["name"],
                "dedup_key": make_dedup_key(company["name"], title, ext_id or job_url),
                "source": "ats:breezy",
                "external_id": ext_id,
                "title": title,
                "location": loc,
                "job_url": job_url,
                "apply_url": job_url,
                "description": "",
                "posted_at": _parse_iso(item.get("published_date")),
            }
        )
    return jobs


async def _poll_recruitee(client: httpx.AsyncClient, company: dict[str, Any]) -> list[dict[str, Any]]:
    slug = company["ats_slug"]
    url = f"https://{slug}.recruitee.com/api/offers/"
    resp = await client.get(url)
    if resp.status_code != 200:
        return []
    jobs = []
    for item in resp.json().get("offers", []):
        title = (item.get("title") or "").strip()
        if not title:
            continue
        loc = item.get("location") or item.get("city") or ""
        job_url = item.get("careers_url") or ""
        ext_id = str(item.get("id") or "")
        jobs.append(
            {
                "company_id": company["id"],
                "company_name": company["name"],
                "dedup_key": make_dedup_key(company["name"], title, ext_id or job_url),
                "source": "ats:recruitee",
                "external_id": ext_id,
                "title": title,
                "location": str(loc),
                "job_url": job_url,
                "apply_url": item.get("careers_apply_url") or job_url,
                "description": html_to_text(item.get("description")),
                "posted_at": _parse_iso(item.get("published_at")),
            }
        )
    return jobs


async def _poll_smartrecruiters(
    client: httpx.AsyncClient, company: dict[str, Any]
) -> list[dict[str, Any]]:
    slug = company["ats_slug"]
    url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
    resp = await client.get(url)
    if resp.status_code != 200:
        return []
    jobs = []
    for item in resp.json().get("content", []):
        title = (item.get("name") or "").strip()
        if not title:
            continue
        loc_obj = item.get("location") or {}
        loc = ", ".join(p for p in [loc_obj.get("city"), loc_obj.get("country")] if p)
        ext_id = str(item.get("id") or "")
        job_url = f"https://jobs.smartrecruiters.com/{slug}/{ext_id}" if ext_id else ""
        jobs.append(
            {
                "company_id": company["id"],
                "company_name": company["name"],
                "dedup_key": make_dedup_key(company["name"], title, ext_id or job_url),
                "source": "ats:smartrecruiters",
                "external_id": ext_id,
                "title": title,
                "location": loc,
                "job_url": job_url,
                "apply_url": job_url,
                "description": "",
                "posted_at": _parse_iso(item.get("releasedDate")),
            }
        )
    return jobs


ATS_HANDLERS = {
    "greenhouse": _poll_greenhouse,
    "lever": _poll_lever,
    "ashby": _poll_ashby,
    "workable": _poll_workable,
    "breezy": _poll_breezy,
    "recruitee": _poll_recruitee,
    "smartrecruiters": _poll_smartrecruiters,
}


async def poll_ats_companies(
    companies: list[dict[str, Any]], concurrency: int = 20
) -> tuple[list[dict[str, Any]], list[tuple[int, str | None]]]:
    sem = asyncio.Semaphore(concurrency)
    all_jobs: list[dict[str, Any]] = []
    checked_updates: list[tuple[int, str | None]] = []

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(15.0, connect=6.0),
        headers={"User-Agent": USER_AGENT},
    ) as client:

        async def _one(comp: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
            provider = (comp.get("ats_provider") or "").lower()
            handler = ATS_HANDLERS.get(provider)
            if not handler:
                return comp, []
            async with sem:
                try:
                    found = await handler(client, comp)
                    return comp, found
                except Exception as exc:
                    print(f"  [warn] ATS poll failed for {comp['name']} ({provider}): {exc}")
                    return comp, []

        results = await asyncio.gather(*[_one(c) for c in companies])
        for comp, found in results:
            checked_updates.append((comp["id"], None))
            if found:
                print(
                    f"  [ats:{comp['ats_provider']:<10}] {comp['name']:<28} -> {len(found)} open jobs"
                )
                all_jobs.extend(found)

    return all_jobs, checked_updates
