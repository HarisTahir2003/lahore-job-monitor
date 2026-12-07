from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.connection import get_db_stats, upsert_company

SAMPLE_LAHORE_COMPANIES = [
    {
        "name": "Arbisoft",
        "website_url": "https://arbisoft.com",
        "careers_url": "https://arbisoft.com/careers",
        "linkedin_url": "https://www.linkedin.com/company/arbisoft/",
        "ats_provider": "workable",
        "ats_slug": "arbisoft",
        "industry": "Software / AI",
        "city": "Lahore",
        "tier": 1,
        "source": "seed",
    },
    {
        "name": "Motive",
        "website_url": "https://gomotive.com",
        "careers_url": "https://boards.greenhouse.io/gomotive",
        "linkedin_url": "https://www.linkedin.com/company/gomotive/",
        "ats_provider": "greenhouse",
        "ats_slug": "gomotive",
        "industry": "AI / IoT / Fleet Tech",
        "city": "Lahore",
        "tier": 1,
        "source": "seed",
    },
    {
        "name": "Devsinc",
        "website_url": "https://www.devsinc.com",
        "careers_url": "https://www.devsinc.com/careers",
        "linkedin_url": "https://www.linkedin.com/company/developers-inc/",
        "ats_provider": "unknown",
        "industry": "Software / IT Services",
        "city": "Lahore",
        "tier": 1,
        "source": "seed",
    },
    {
        "name": "10Pearls",
        "website_url": "https://10pearls.com",
        "careers_url": "https://10pearls.com/careers/",
        "linkedin_url": "https://www.linkedin.com/company/10pearls/",
        "ats_provider": "unknown",
        "industry": "Software / AI",
        "city": "Lahore",
        "tier": 1,
        "source": "seed",
    },
    {
        "name": "Dubizzle Labs",
        "website_url": "https://www.dubizzlelabs.com",
        "careers_url": "https://www.dubizzlelabs.com/careers/",
        "linkedin_url": "https://www.linkedin.com/company/dubizzle-labs/",
        "ats_provider": "workable",
        "ats_slug": "dubizzle-labs",
        "industry": "PropTech / Software",
        "city": "Lahore",
        "tier": 1,
        "source": "seed",
    },
]


def main() -> None:
    print("Seeding 5 sample Lahore tech companies into Neon...")
    for company in SAMPLE_LAHORE_COMPANIES:
        cid = upsert_company(company)
        print(f"  [ok] #{cid} {company['name']} ({company['ats_provider']})")

    stats = get_db_stats()
    print(f"\nDone! Total companies in Neon: {stats['companies']}")


if __name__ == "__main__":
    main()
