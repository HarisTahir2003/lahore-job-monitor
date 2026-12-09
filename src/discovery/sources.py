from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

import httpx

from src.config import Config
from src.discovery.curated_lahore import CURATED_LAHORE_COMPANIES

# Lahore bounding box: south, west, north, east
LAHORE_BBOX = (31.32, 74.12, 31.68, 74.58)

TECH_KEYWORDS_RE = re.compile(
    r"\b(software|tech|technologies|technology|systems|solutions|labs|digital|"
    r"ai|artificial intelligence|data|cloud|cyber|fintech|healthtech|edtech|"
    r"soft|dev|devs|code|coding|apps|app|web|it\s+services|informatics|"
    r"computing|analytics|robotics|games|gaming|studios|interactive)\b",
    re.IGNORECASE,
)

NON_TECH_BLOCK_RE = re.compile(
    r"\b(property|real estate|builders|construction|hospital|clinic|pharmacy|"
    r"school|college|academy|bank|restaurant|cafe|salon|textile|garments|"
    r"motors|travel|tours|traders|enterprises|logistics|cargo|courier|"
    r"dental|law\s+firm|advocate|bakery|supermarket|mart)\b",
    re.IGNORECASE,
)

APIFY_GMAPS_QUERIES = [
    "software company in Lahore",
    "IT company in Lahore",
    "software house in Gulberg Lahore",
    "software house in DHA Lahore",
    "software house in Johar Town Lahore",
    "software house in Model Town Lahore",
    "software company in Arfa Software Technology Park Lahore",
    "artificial intelligence company in Lahore",
    "fintech company in Lahore",
    "healthtech company in Lahore",
    "edtech company in Lahore",
    "SaaS company in Lahore",
    "mobile app development company in Lahore",
    "web development company in Lahore",
    "data science company in Lahore",
    "game development studio in Lahore",
]


def _normalize_url(raw: str | None) -> str | None:
    if not raw:
        return None
    url = raw.strip()
    if not url:
        return None
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    return url


def _is_likely_tech_company(name: str, tags: dict[str, str] | None = None) -> bool:
    tags = tags or {}
    office_type = (tags.get("office") or "").lower()
    if office_type in ("it", "software", "research", "telecommunication"):
        return not bool(NON_TECH_BLOCK_RE.search(name))
    if NON_TECH_BLOCK_RE.search(name):
        return False
    return bool(TECH_KEYWORDS_RE.search(name))


def fetch_curated_lahore() -> list[dict[str, Any]]:
    results = []
    for item in CURATED_LAHORE_COMPANIES:
        results.append(
            {
                "name": item["name"],
                "website_url": item.get("website_url"),
                "careers_url": item.get("careers_url"),
                "linkedin_url": item.get("linkedin_url"),
                "industry": item.get("industry", "Software"),
                "city": "Lahore",
                "tier": item.get("tier", 2),
                "source": "curated",
            }
        )
    return results


def fetch_osm_lahore_tech(timeout: float = 45.0) -> list[dict[str, Any]]:
    """Query OpenStreetMap Overpass API for IT/Software offices in Lahore (free, no key)."""
    s, w, n, e = LAHORE_BBOX
    query = f"""
    [out:json][timeout:35];
    (
      node["office"="it"]({s},{w},{n},{e});
      way["office"="it"]({s},{w},{n},{e});
      node["office"="company"]({s},{w},{n},{e});
      way["office"="company"]({s},{w},{n},{e});
      node["office"="telecommunication"]({s},{w},{n},{e});
      node["office"="research"]({s},{w},{n},{e});
    );
    out center tags;
    """
    endpoints = [
        "https://overpass-api.de/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
    ]
    data = None
    for endpoint in endpoints:
        try:
            resp = httpx.post(
                endpoint,
                data={"data": query},
                timeout=timeout,
                headers={"User-Agent": "LahoreJobMonitor/1.0"},
            )
            if resp.status_code == 200:
                data = resp.json()
                break
        except Exception:
            continue

    if not data:
        print("  [warn] OpenStreetMap Overpass API unavailable right now; skipping OSM.")
        return []

    results: list[dict[str, Any]] = []
    for elem in data.get("elements", []):
        tags = elem.get("tags") or {}
        name = (tags.get("name") or "").strip()
        if not name or len(name) < 2:
            continue
        if not _is_likely_tech_company(name, tags):
            continue

        website = _normalize_url(tags.get("website") or tags.get("contact:website"))
        addr_parts = [
            tags.get("addr:street"),
            tags.get("addr:suburb"),
            tags.get("addr:city") or "Lahore",
        ]
        address = ", ".join(p for p in addr_parts if p)

        results.append(
            {
                "name": name,
                "website_url": website,
                "industry": "Software / IT",
                "city": "Lahore",
                "address": address or "Lahore",
                "tier": 2,
                "source": "osm",
            }
        )

    return results


def fetch_apify_google_maps_lahore(
    max_per_query: int = 80, queries: list[str] | None = None
) -> list[dict[str, Any]]:
    """
    Uses Apify's compass/crawler-google-places actor via APIFY_TOKEN to discover
    hundreds to thousands of Lahore software/AI/fintech/healthtech/edtech companies.
    """
    if not Config.APIFY_TOKEN:
        print("  [skip] APIFY_TOKEN not set in .env; skipping Apify Google Maps source.")
        return []

    search_queries = queries or APIFY_GMAPS_QUERIES
    run_url = "https://api.apify.com/v2/acts/compass~crawler-google-places/run-sync-get-dataset-items"
    payload = {
        "searchStringsArray": search_queries,
        "locationQuery": "Lahore, Punjab, Pakistan",
        "maxCrawledPlacesPerSearch": max_per_query,
        "language": "en",
        "includeWebResults": False,
        "skipClosedPlaces": True,
    }
    print(
        f"  [apify] Running Google Maps discovery for {len(search_queries)} Lahore queries "
        f"(up to {max_per_query} each)..."
    )
    resp = httpx.post(
        run_url,
        json=payload,
        headers={"Authorization": f"Bearer {Config.APIFY_TOKEN}"},
        timeout=300.0,
    )
    resp.raise_for_status()
    items = resp.json()

    results: list[dict[str, Any]] = []
    for place in items:
        name = (place.get("title") or "").strip()
        if not name:
            continue
        address = (place.get("address") or "").strip()
        if address and "lahore" not in address.lower():
            continue
        category = (place.get("categoryName") or "Software / IT").strip()
        if NON_TECH_BLOCK_RE.search(name):
            continue

        results.append(
            {
                "name": name,
                "website_url": _normalize_url(place.get("website")),
                "industry": category,
                "city": "Lahore",
                "address": address or "Lahore",
                "tier": 2,
                "source": "apify_gmaps",
            }
        )
    return results


def load_companies_from_csv(csv_path: str | Path) -> list[dict[str, Any]]:
    """Import companies from any CSV (Apollo, PSEB, Clutch, LinkedIn export)."""
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")

    results: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            lower = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            name = (
                lower.get("company name")
                or lower.get("company")
                or lower.get("name")
                or lower.get("organization name")
            )
            if not name:
                continue
            website = _normalize_url(
                lower.get("website")
                or lower.get("website url")
                or lower.get("domain")
                or lower.get("url")
            )
            linkedin = _normalize_url(
                lower.get("linkedin")
                or lower.get("linkedin url")
                or lower.get("company linkedin url")
            )
            careers = _normalize_url(
                lower.get("careers")
                or lower.get("careers url")
                or lower.get("careers page url")
            )
            results.append(
                {
                    "name": name,
                    "website_url": website,
                    "careers_url": careers,
                    "linkedin_url": linkedin,
                    "industry": lower.get("industry") or "Software",
                    "city": "Lahore",
                    "address": lower.get("address") or "Lahore",
                    "tier": int(lower.get("tier") or 2),
                    "source": f"csv:{path.name}",
                }
            )
    return results
