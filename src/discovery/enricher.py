from __future__ import annotations

import asyncio
import re
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from src.db.connection import (
    fetch_companies_needing_enrichment,
    update_enrichments_batch,
)

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

CAREER_LINK_RE = re.compile(
    r"(career|careers|jobs|hiring|join[-_]?us|join[-_]?our[-_]?team|work[-_]?with[-_]?us|openings|vacancies|opportunities)",
    re.IGNORECASE,
)

LINKEDIN_COMPANY_RE = re.compile(
    r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/company/([a-zA-Z0-9\-_%]+)",
    re.IGNORECASE,
)

# (provider_name, compiled_regex_with_slug_group_1)
ATS_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("greenhouse", re.compile(r"(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_board\?for=)?([a-zA-Z0-9\-_]+)", re.I)),
    ("greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/([a-zA-Z0-9\-_]+)", re.I)),
    ("lever", re.compile(r"jobs\.lever\.co/([a-zA-Z0-9\-_]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([a-zA-Z0-9\-_.]+)", re.I)),
    ("workable", re.compile(r"apply\.workable\.com/([a-zA-Z0-9\-_]+)", re.I)),
    ("workable", re.compile(r"([a-zA-Z0-9\-_]+)\.workable\.com", re.I)),
    ("breezy", re.compile(r"([a-zA-Z0-9\-_]+)\.breezy\.hr", re.I)),
    ("bamboohr", re.compile(r"([a-zA-Z0-9\-_]+)\.bamboohr\.com/(?:careers|jobs)", re.I)),
    ("recruitee", re.compile(r"([a-zA-Z0-9\-_]+)\.recruitee\.com", re.I)),
    ("smartrecruiters", re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([a-zA-Z0-9\-_]+)", re.I)),
    ("zoho", re.compile(r"([a-zA-Z0-9\-_]+)\.zohorecruit\.com", re.I)),
    ("jazzhr", re.compile(r"([a-zA-Z0-9\-_]+)\.applytojob\.com", re.I)),
    ("comeet", re.compile(r"comeet\.com/jobs/([a-zA-Z0-9\-_]+)", re.I)),
    ("rippling", re.compile(r"ats\.rippling\.com/([a-zA-Z0-9\-_]+)", re.I)),
    ("workday", re.compile(r"([a-zA-Z0-9\-_]+)\.wd\d+\.myworkdayjobs\.com", re.I)),
]

ATS_IGNORE_SLUGS = {"www", "app", "api", "help", "support", "blog", "cdn", "static", "login", "embed"}


def detect_ats_in_text(text: str) -> tuple[str | None, str | None]:
    for provider, pattern in ATS_PATTERNS:
        for match in pattern.finditer(text):
            slug = match.group(1).strip().strip("/")
            if slug and slug.lower() not in ATS_IGNORE_SLUGS:
                return provider, slug
    return None, None


def extract_linkedin_url(text: str) -> str | None:
    match = LINKEDIN_COMPANY_RE.search(text)
    if not match:
        return None
    slug = match.group(1).strip("/")
    if slug.lower() in ("about", "mycompany", "setup"):
        return None
    return f"https://www.linkedin.com/company/{slug}/"


def extract_careers_url(html: str, base_url: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    candidates: list[tuple[int, str]] = []

    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        full_url = urljoin(base_url, href)
        link_text = a.get_text(" ", strip=True)

        # Direct ATS link gets top priority
        ats_provider, _ = detect_ats_in_text(full_url)
        if ats_provider:
            return full_url

        score = 0
        if CAREER_LINK_RE.search(full_url):
            score += 3
        if CAREER_LINK_RE.search(link_text):
            score += 2
        if score > 0:
            # Prefer shorter, cleaner paths like /careers over /blog/careers-tips
            parsed = urlparse(full_url)
            if "blog" in parsed.path.lower():
                score -= 3
            if score > 0:
                candidates.append((score, full_url))

    if not candidates:
        return None
    candidates.sort(key=lambda x: (-x[0], len(x[1])))
    return candidates[0][1]


async def _safe_get(client: httpx.AsyncClient, url: str) -> httpx.Response | None:
    try:
        resp = await client.get(url)
        if resp.status_code < 400 and "text/html" in resp.headers.get("content-type", "").lower():
            return resp
    except Exception:
        return None
    return None


async def enrich_single_company(
    client: httpx.AsyncClient, sem: asyncio.Semaphore, company: dict[str, Any]
) -> dict[str, Any]:
    async with sem:
        website = company["website_url"]
        careers_url = company.get("careers_url")
        linkedin_url = company.get("linkedin_url")
        ats_provider = company.get("ats_provider")
        ats_slug = company.get("ats_slug")

        if ats_provider in ("unknown", "none"):
            ats_provider = None

        home_resp = await _safe_get(client, website)
        home_html = home_resp.text if home_resp else ""
        final_home_url = str(home_resp.url) if home_resp else website

        if home_html:
            if not linkedin_url:
                linkedin_url = extract_linkedin_url(home_html)
            if not careers_url:
                careers_url = extract_careers_url(home_html, final_home_url)
            if not ats_provider:
                ats_provider, ats_slug = detect_ats_in_text(home_html)

        # If no careers URL was found on homepage, probe /careers, /jobs, and subdomains
        if not careers_url:
            probe_candidates: list[str] = []
            if home_resp:
                for path in ("/careers", "/jobs", "/join-us"):
                    probe_candidates.append(urljoin(final_home_url, path))
            domain = company.get("domain") or (urlparse(final_home_url).hostname or "").removeprefix("www.")
            if domain:
                probe_candidates.extend([f"https://careers.{domain}", f"https://jobs.{domain}"])

            for probe_url in probe_candidates:
                probe_resp = await _safe_get(client, probe_url)
                if probe_resp and len(probe_resp.text) > 400:
                    parsed_final = urlparse(str(probe_resp.url))
                    is_subdomain = (parsed_final.hostname or "").startswith(("careers.", "jobs."))
                    has_path = parsed_final.path.rstrip("/") != ""
                    if is_subdomain or has_path:
                        careers_url = str(probe_resp.url)
                        if not ats_provider:
                            ats_provider, ats_slug = detect_ats_in_text(
                                str(probe_resp.url) + "\n" + probe_resp.text
                            )
                        if not linkedin_url:
                            linkedin_url = extract_linkedin_url(probe_resp.text)
                        break

        # Fetch discovered careers page to detect embedded ATS iframes/links
        if careers_url and not ats_provider:
            ats_provider, ats_slug = detect_ats_in_text(careers_url)
            if not ats_provider:
                c_resp = await _safe_get(client, careers_url)
                if c_resp:
                    careers_url = str(c_resp.url)
                    ats_provider, ats_slug = detect_ats_in_text(
                        careers_url + "\n" + c_resp.text
                    )
                    if not linkedin_url:
                        linkedin_url = extract_linkedin_url(c_resp.text)

        if not ats_provider:
            ats_provider = "custom" if careers_url else "none"

        return {
            "id": company["id"],
            "name": company["name"],
            "careers_url": careers_url,
            "linkedin_url": linkedin_url,
            "ats_provider": ats_provider,
            "ats_slug": ats_slug,
        }


async def run_enrichment(
    limit: int = 100, concurrency: int = 20, include_none: bool = False
) -> dict[str, int]:
    companies = fetch_companies_needing_enrichment(limit=limit, include_none=include_none)
    if not companies:
        print("No companies need enrichment.")
        return {"processed": 0, "ats_found": 0, "careers_found": 0, "linkedin_found": 0}

    print(f"Enriching {len(companies)} Lahore companies (concurrency={concurrency})...")
    sem = asyncio.Semaphore(concurrency)
    limits = httpx.Limits(max_connections=concurrency * 2, max_keepalive_connections=concurrency)

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(12.0, connect=6.0),
        headers={"User-Agent": USER_AGENT},
        limits=limits,
        verify=False,
    ) as client:
        tasks = [enrich_single_company(client, sem, c) for c in companies]
        results = await asyncio.gather(*tasks)

    update_enrichments_batch(results)

    stats = {"processed": len(results), "ats_found": 0, "careers_found": 0, "linkedin_found": 0}
    for r in results:
        if r["ats_provider"] not in (None, "unknown", "custom", "none"):
            stats["ats_found"] += 1
        if r["careers_url"]:
            stats["careers_found"] += 1
        if r["linkedin_url"]:
            stats["linkedin_found"] += 1

        ats_label = f"{r['ats_provider']}:{r['ats_slug']}" if r["ats_slug"] else r["ats_provider"]
        print(
            f"  [{ats_label:<18}] {r['name']:<32} | "
            f"careers={'yes' if r['careers_url'] else 'no ':3} | "
            f"linkedin={'yes' if r['linkedin_url'] else 'no'}"
        )

    return stats
