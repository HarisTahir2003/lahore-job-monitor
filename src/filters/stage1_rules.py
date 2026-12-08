from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from src.config import Config

# Non-Pakistan locations to block (unless Lahore or Pakistan is also mentioned)
FOREIGN_LOCATION_RE = re.compile(
    r"\b(united states|usa|\bus\b|canada|toronto|vancouver|mexico|mexico city|"
    r"india|bangalore|bengaluru|hyderabad|mumbai|delhi|pune|chennai|noida|gurgaon|"
    r"united kingdom|\buk\b|london|manchester|germany|berlin|munich|france|paris|"
    r"poland|warsaw|spain|madrid|barcelona|netherlands|amsterdam|ireland|dublin|"
    r"australia|sydney|melbourne|singapore|philippines|manila|brazil|colombia|"
    r"austin|new york|san francisco|seattle|chicago|boston|atlanta|dallas|denver|"
    r"miami|los angeles|california|texas|dubai|abu dhabi|uae|riyadh|jeddah|saudi|ksa|"
    r"karachi|islamabad|rawalpindi|peshawar|faisalabad|multan)\b",
    re.IGNORECASE,
)

LAHORE_OR_PK_REMOTE_RE = re.compile(
    r"\b(lahore|punjab|pakistan\s*[-–]?\s*remote|remote\s*[-–]?\s*pakistan)\b",
    re.IGNORECASE,
)

# Clearly non-tech roles (blocklist-first so creative tech titles like
# "Forward Deployed Engineer", "Applied AI", "Founding Engineer" are NEVER missed)
NON_TECH_TITLE_RE = re.compile(
    r"\b(account executive|sales development|sales representative|sales manager|sales intern|"
    r"business development|bde\b|bda\b|lead generation|recruiter|talent acquisition|"
    r"human resources|\bhr\b|people operations|general counsel|legal counsel|attorney|"
    r"accountant|accounting|bookkeeper|finance manager|financial analyst|tax\b|"
    r"marketing|seo\b|sem\b|social media|content writer|copywriter|graphic designer|"
    r"video editor|animator|call center|customer support|customer service|"
    r"customer success|receptionist|office boy|driver|admin assistant|"
    r"supply chain|procurement|payroll|billing specialist|medical billing|"
    r"sap\s+b1|sap\s+fico|sap\s+functional|scrum master|agile coach|"
    r"business strategy|business operations|program manager|project coordinator|"
    r"technical outreach)\b",
    re.IGNORECASE,
)

# Clearly senior / management titles (above 0-1 YoE).
# NOTE: Negative lookbehind ensures ranges like "(0-2 Years)" or "(1-2 Years)" are NOT blocked!
SENIOR_TITLE_RE = re.compile(
    r"\b(senior|sr\.?|staff|principal|principle|lead\b|team lead|tech lead|manager|"
    r"director|vp\b|vice president|head of|chief|cto\b|cio\b|architect|"
    r"distinguished|fellow|mid[\s-]?to[\s-]?senior|mid[\s-]?level|"
    r"ii\b|iii\b|iv\b|v\b|level\s*[2-9]|l[3-9]\b|"
    r"(?<!0-)(?<!0–)(?<!0 - )(?<!0 to )(?<!1-)(?<!1–)(?<!1 - )(?<!1 to )[2-9]\+?\s*years?)\b",
    re.IGNORECASE,
)

# Role indicator words to filter out non-job marketing/product nav links from custom career pages
ROLE_WORD_RE = re.compile(
    r"\b(engineer|enginner|developer|dev\b|programmer|coder|scientist|analyst|"
    r"intern|internship|trainee|graduate|associate|junior|jr\.?|ase\b|sde\b|swe\b|"
    r"specialist|consultant|architect|qa\b|sdet\b|tester|devops|sre\b|mlops|"
    r"administrator|technician|researcher|fellow|mto\b|operator|support|designer)\b",
    re.IGNORECASE,
)

POST_PREFIX_RE = re.compile(r"^\[(?:HR|Hiring)\s+Post\]\s*", re.IGNORECASE)


def evaluate_stage1(
    job: dict[str, Any], max_age_days: int | None = None
) -> tuple[str, str]:
    """
    Fast, free blocklist-first filter + max job age check.
    Returns ('passed', reason) or ('rejected', reason).
    """
    title = (job.get("title") or "").strip()
    location = (job.get("location") or "").strip()
    source = (job.get("source") or "").strip()

    if not title:
        return "rejected", "empty_title"

    # Strip our own [Hiring Post] / [HR Post] tag before running title regexes
    clean_title = POST_PREFIX_RE.sub("", title).strip()

    # 0. Freshness check: drop jobs explicitly posted more than MAX_JOB_AGE_DAYS ago
    cutoff_days = Config.MAX_JOB_AGE_DAYS if max_age_days is None else max_age_days
    posted_at = job.get("posted_at")
    if posted_at is not None and cutoff_days > 0:
        if isinstance(posted_at, str):
            try:
                posted_at = datetime.fromisoformat(posted_at.replace("Z", "+00:00"))
            except Exception:
                posted_at = None
        if isinstance(posted_at, datetime):
            if posted_at.tzinfo is None:
                posted_at = posted_at.replace(tzinfo=timezone.utc)
            age = datetime.now(timezone.utc) - posted_at
            if age > timedelta(days=cutoff_days):
                return "rejected", f"too_old:{age.days}d"

    # 1. Location check: block explicit foreign / other-city jobs unless Lahore or PK-remote is mentioned
    if location and FOREIGN_LOCATION_RE.search(location):
        if not LAHORE_OR_PK_REMOTE_RE.search(location):
            return "rejected", f"non_lahore_location:{location[:40]}"

    # 2. Custom career page sanity check: drop marketing/nav links that contain no role word
    if source == "career_page:custom" and not ROLE_WORD_RE.search(clean_title):
        return "rejected", "custom_page_non_job_link"

    # 3. Block clearly non-tech titles
    if NON_TECH_TITLE_RE.search(clean_title):
        return "rejected", "non_tech_title"

    # 4. Block clearly senior / mid-to-senior / management titles
    if SENIOR_TITLE_RE.search(clean_title):
        return "rejected", "senior_or_mid_title"

    return "passed", "passed_stage1"
