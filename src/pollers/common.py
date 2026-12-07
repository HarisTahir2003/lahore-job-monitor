from __future__ import annotations

import hashlib
import re
from bs4 import BeautifulSoup


def make_dedup_key(company_name: str, title: str, extra: str = "") -> str:
    norm_company = re.sub(r"[^a-z0-9]+", "", company_name.lower())
    norm_title = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    norm_extra = re.sub(r"[^a-z0-9]+", "", extra.lower())[:80]
    raw = f"{norm_company}|{norm_title}|{norm_extra}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def html_to_text(raw_html: str | None, max_chars: int = 8000) -> str:
    if not raw_html:
        return ""
    if "<" not in raw_html:
        return re.sub(r"\s+", " ", raw_html).strip()[:max_chars]
    soup = BeautifulSoup(raw_html, "html.parser")
    text = soup.get_text(separator="\n")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines)[:max_chars]
