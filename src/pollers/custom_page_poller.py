from __future__ import annotations

import asyncio
import hashlib
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from src.pollers.common import make_dedup_key

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# Nav/footer/non-job anchor text to ignore on custom career pages
IGNORE_LINK_TEXT_RE = re.compile(
    r"^(home|about|about us|contact|contact us|blog|news|privacy|privacy policy|"
    r"terms|terms of service|cookies|services|solutions|products|portfolio|"
    r"case studies|careers|jobs|apply|apply now|learn more|read more|view all|"
    r"see all|sign in|login|register|facebook|twitter|linkedin|instagram|youtube|"
    r"explore|our team|leadership|life at|benefits|culture|faq|back|next|previous)$",
    re.IGNORECASE,
)

# Signals that a link or text is an actual job posting (broad to avoid missing creative titles)
JOB_TITLE_SIGNAL_RE = re.compile(
    r"\b(engineer|developer|architect|scientist|analyst|programmer|coder|"
    r"intern|internship|trainee|graduate|associate|junior|senior|lead|staff|"
    r"manager|designer|devops|sre|sdet|qa|tester|ai|ml|genai|llm|data|"
    r"backend|frontend|full[\s-]?stack|python|node|react|angular|vue|java|"
    r"golang|rust|flutter|ios|android|mobile|cloud|security|cyber|"
    r"blockchain|web3|unity|unreal|embedded|firmware|robotics|nlp|vision|"
    r"forward\s+deployed|applied|solutions|platform|systems|automation)\b",
    re.IGNORECASE,
)

JOB_URL_SIGNAL_RE = re.compile(
    r"/(job|jobs|career|careers|opening|openings|position|positions|vacancy|vacancies|role|roles)/.+",
    re.IGNORECASE,
)


def _extract_custom_jobs(
    html: str, careers_url: str, company: dict[str, Any]
) -> tuple[list[dict[str, Any]], str]:
    soup = BeautifulSoup(html, "html.parser")
    seen_urls: set[str] = set()
    jobs: list[dict[str, Any]] = []
    hash_parts: list[str] = []

    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue

        title = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
        if not title or len(title) < 4 or len(title) > 120:
            continue
        if IGNORE_LINK_TEXT_RE.match(title):
            continue

        full_url = urljoin(careers_url, href)
        if full_url in seen_urls or full_url.rstrip("/") == careers_url.rstrip("/"):
            continue

        parsed = urlparse(full_url)
        if any(s in parsed.netloc.lower() for s in ("facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com")):
            continue

        has_title_signal = bool(JOB_TITLE_SIGNAL_RE.search(title))
        has_url_signal = bool(JOB_URL_SIGNAL_RE.search(parsed.path))

        # Require either a clear job-title signal, or a job-specific URL path with multi-word title
        if not has_title_signal and not (has_url_signal and len(title.split()) >= 2):
            continue

        seen_urls.add(full_url)
        hash_parts.append(f"{title}|{full_url}")

        # If this company was ALREADY crawled before (last_checked_at is set),
        # any newly appearing job link wasn't there on the previous poll -> treat as freshly posted!
        # On the first baseline crawl (last_checked_at is None), leave posted_at=None so old links don't spam.
        inferred_posted_at = (
            datetime.now(timezone.utc) if company.get("last_checked_at") is not None else None
        )

        jobs.append(
            {
                "company_id": company["id"],
                "company_name": company["name"],
                "dedup_key": make_dedup_key(company["name"], title, full_url),
                "source": "career_page:custom",
                "external_id": None,
                "title": title,
                "location": "Lahore (verify JD)",
                "job_url": full_url,
                "apply_url": full_url,
                "description": "",
                "posted_at": inferred_posted_at,
            }
        )

    page_hash = hashlib.sha256("\n".join(sorted(hash_parts)).encode("utf-8")).hexdigest()
    return jobs, page_hash


async def poll_custom_career_pages(
    companies: list[dict[str, Any]], concurrency: int = 15
) -> tuple[list[dict[str, Any]], list[tuple[int, str | None]]]:
    sem = asyncio.Semaphore(concurrency)
    all_jobs: list[dict[str, Any]] = []
    checked_updates: list[tuple[int, str | None]] = []

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(12.0, connect=6.0),
        headers={"User-Agent": USER_AGENT},
        verify=False,
    ) as client:

        async def _one(comp: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str | None]:
            url = comp.get("careers_url")
            if not url:
                return comp, [], None
            async with sem:
                try:
                    resp = await client.get(url)
                    if resp.status_code >= 400:
                        return comp, [], None
                    found, page_hash = _extract_custom_jobs(resp.text, str(resp.url), comp)
                    return comp, found, page_hash
                except Exception:
                    return comp, [], None

        results = await asyncio.gather(*[_one(c) for c in companies])
        for comp, found, page_hash in results:
            checked_updates.append((comp["id"], page_hash))
            if found:
                print(f"  [custom        ] {comp['name']:<28} -> {len(found)} job links")
                all_jobs.extend(found)

    return all_jobs, checked_updates
