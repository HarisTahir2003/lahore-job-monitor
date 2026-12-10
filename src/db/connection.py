from __future__ import annotations

import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse

import psycopg
from psycopg.rows import dict_row

from src.config import Config

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def normalize_company_name(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()
    for suffix in (" pvt ltd", " private limited", " ltd", " llc", " inc", " corp"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].strip()
    return cleaned


def extract_domain(url: str | None) -> str | None:
    if not url:
        return None
    raw = url.strip()
    if not raw:
        return None
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    host = (urlparse(raw).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host or None


@contextmanager
def get_conn() -> Iterator[psycopg.Connection]:
    dsn = Config.require_database_url()
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        yield conn


def init_db() -> None:
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()


def upsert_company(company: dict[str, Any]) -> int:
    ids = upsert_companies_batch([company])
    return ids[0]


def upsert_companies_batch(companies: list[dict[str, Any]]) -> list[int]:
    if not companies:
        return []
    ids: list[int] = []
    with get_conn() as conn:
        with conn.cursor() as cur:
            for company in companies:
                name = company["name"].strip()
                normalized_name = normalize_company_name(name)
                website_url = company.get("website_url")
                domain = company.get("domain") or extract_domain(website_url)

                params = {
                    "name": name,
                    "normalized_name": normalized_name,
                    "domain": domain,
                    "website_url": website_url,
                    "careers_url": company.get("careers_url"),
                    "linkedin_url": company.get("linkedin_url"),
                    "ats_provider": company.get("ats_provider") or "unknown",
                    "ats_slug": company.get("ats_slug"),
                    "industry": company.get("industry") or "Software",
                    "city": company.get("city") or "Lahore",
                    "address": company.get("address"),
                    "tier": int(company.get("tier", 2)),
                    "source": company.get("source") or "manual",
                }

                if domain:
                    cur.execute(
                        """
                        INSERT INTO companies (
                            name, normalized_name, domain, website_url, careers_url,
                            linkedin_url, ats_provider, ats_slug, industry, city,
                            address, tier, source
                        )
                        VALUES (
                            %(name)s, %(normalized_name)s, %(domain)s, %(website_url)s, %(careers_url)s,
                            %(linkedin_url)s, %(ats_provider)s, %(ats_slug)s, %(industry)s, %(city)s,
                            %(address)s, %(tier)s, %(source)s
                        )
                        ON CONFLICT (domain) DO UPDATE SET
                            name = EXCLUDED.name,
                            normalized_name = EXCLUDED.normalized_name,
                            website_url = COALESCE(EXCLUDED.website_url, companies.website_url),
                            careers_url = COALESCE(EXCLUDED.careers_url, companies.careers_url),
                            linkedin_url = COALESCE(EXCLUDED.linkedin_url, companies.linkedin_url),
                            ats_provider = CASE
                                WHEN EXCLUDED.ats_provider <> 'unknown' THEN EXCLUDED.ats_provider
                                ELSE companies.ats_provider
                            END,
                            ats_slug = COALESCE(EXCLUDED.ats_slug, companies.ats_slug),
                            industry = COALESCE(EXCLUDED.industry, companies.industry),
                            address = COALESCE(EXCLUDED.address, companies.address),
                            tier = LEAST(companies.tier, EXCLUDED.tier),
                            updated_at = NOW()
                        RETURNING id;
                        """,
                        params,
                    )
                else:
                    cur.execute(
                        """
                        INSERT INTO companies (
                            name, normalized_name, domain, website_url, careers_url,
                            linkedin_url, ats_provider, ats_slug, industry, city,
                            address, tier, source
                        )
                        VALUES (
                            %(name)s, %(normalized_name)s, NULL, %(website_url)s, %(careers_url)s,
                            %(linkedin_url)s, %(ats_provider)s, %(ats_slug)s, %(industry)s, %(city)s,
                            %(address)s, %(tier)s, %(source)s
                        )
                        ON CONFLICT (normalized_name) WHERE domain IS NULL DO UPDATE SET
                            careers_url = COALESCE(EXCLUDED.careers_url, companies.careers_url),
                            linkedin_url = COALESCE(EXCLUDED.linkedin_url, companies.linkedin_url),
                            industry = COALESCE(EXCLUDED.industry, companies.industry),
                            address = COALESCE(EXCLUDED.address, companies.address),
                            updated_at = NOW()
                        RETURNING id;
                        """,
                        params,
                    )
                row = cur.fetchone()
                ids.append(int(row["id"]))
        conn.commit()
    return ids


def fetch_all_companies() -> list[dict[str, Any]]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id, name, domain, website_url, careers_url, linkedin_url,
                    ats_provider, ats_slug, industry, city, tier, source,
                    is_active, last_checked_at
                FROM companies
                ORDER BY tier ASC, name ASC;
                """
            )
            return list(cur.fetchall())


def fetch_companies_needing_enrichment(
    limit: int = 100, include_none: bool = False
) -> list[dict[str, Any]]:
    none_clause = "OR ats_provider = 'none'" if include_none else ""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    id, name, domain, website_url, careers_url, linkedin_url,
                    ats_provider, ats_slug
                FROM companies
                WHERE is_active = TRUE
                  AND website_url IS NOT NULL
                  AND (
                      ats_provider IS NULL
                      OR ats_provider = 'unknown'
                      {none_clause}
                      OR careers_url IS NULL
                      OR linkedin_url IS NULL
                  )
                ORDER BY tier ASC, id ASC
                LIMIT %s;
                """,
                (limit,),
            )
            return list(cur.fetchall())


def update_enrichments_batch(rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    with get_conn() as conn:
        with conn.cursor() as cur:
            for r in rows:
                cur.execute(
                    """
                    UPDATE companies
                    SET
                        careers_url = COALESCE(%s, careers_url),
                        linkedin_url = COALESCE(%s, linkedin_url),
                        ats_provider = COALESCE(%s, ats_provider),
                        ats_slug = COALESCE(%s, ats_slug),
                        updated_at = NOW()
                    WHERE id = %s;
                    """,
                    (
                        r.get("careers_url"),
                        r.get("linkedin_url"),
                        r.get("ats_provider"),
                        r.get("ats_slug"),
                        r["id"],
                    ),
                )
        conn.commit()


def fetch_qualified_jobs(
    min_score: int = 60, max_age_days: int | None = None
) -> list[dict[str, Any]]:
    days = Config.MAX_JOB_AGE_DAYS if max_age_days is None else max_age_days
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT * FROM (
                    SELECT DISTINCT ON (
                        LOWER(REGEXP_REPLACE(company_name, '[^a-zA-Z0-9]+', '', 'g')),
                        LOWER(REGEXP_REPLACE(title, '[^a-zA-Z0-9]+', '', 'g'))
                    )
                        id, first_seen_at, posted_at, company_name, title, source, location,
                        min_years_exp, accepts_fresh_grad, resume_match_score,
                        COALESCE(apply_url, job_url, '') AS apply_link,
                        COALESCE(hr_email, '') AS hr_email,
                        COALESCE(ai_summary, '') AS ai_summary,
                        application_status
                    FROM jobs
                    WHERE stage2_status = 'qualified'
                      AND COALESCE(resume_match_score, 0) >= %s
                      AND posted_at IS NOT NULL
                      AND posted_at >= NOW() - (%s * INTERVAL '1 day')
                    ORDER BY
                        LOWER(REGEXP_REPLACE(company_name, '[^a-zA-Z0-9]+', '', 'g')),
                        LOWER(REGEXP_REPLACE(title, '[^a-zA-Z0-9]+', '', 'g')),
                        resume_match_score DESC,
                        posted_at DESC
                ) deduped
                ORDER BY posted_at DESC, resume_match_score DESC;
                """,
                (min_score, days),
            )
            return list(cur.fetchall())


def fetch_unnotified_qualified_jobs(
    min_score: int = 60, limit: int = 25, max_age_days: int | None = None
) -> list[dict[str, Any]]:
    days = Config.MAX_JOB_AGE_DAYS if max_age_days is None else max_age_days
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT * FROM (
                    SELECT DISTINCT ON (
                        LOWER(REGEXP_REPLACE(j.company_name, '[^a-zA-Z0-9]+', '', 'g')),
                        LOWER(REGEXP_REPLACE(j.title, '[^a-zA-Z0-9]+', '', 'g'))
                    )
                        j.id, j.company_name, j.title, j.source, j.location,
                        j.job_url, j.apply_url, j.hr_email, j.suggested_subject,
                        j.min_years_exp, j.accepts_fresh_grad, j.resume_match_score,
                        j.key_skills, j.ai_summary, j.recruiter_note, j.cover_email_draft,
                        j.posted_at, j.first_seen_at
                    FROM jobs j
                    WHERE j.stage2_status = 'qualified'
                      AND j.notified_at IS NULL
                      AND COALESCE(j.resume_match_score, 0) >= %s
                      AND j.posted_at IS NOT NULL
                      AND j.posted_at >= NOW() - (%s * INTERVAL '1 day')
                      AND NOT EXISTS (
                          SELECT 1 FROM jobs prev
                          WHERE prev.notified_at IS NOT NULL
                            AND prev.notified_at >= NOW() - INTERVAL '7 days'
                            AND LOWER(REGEXP_REPLACE(prev.company_name, '[^a-zA-Z0-9]+', '', 'g'))
                                = LOWER(REGEXP_REPLACE(j.company_name, '[^a-zA-Z0-9]+', '', 'g'))
                            AND LOWER(REGEXP_REPLACE(prev.title, '[^a-zA-Z0-9]+', '', 'g'))
                                = LOWER(REGEXP_REPLACE(j.title, '[^a-zA-Z0-9]+', '', 'g'))
                      )
                    ORDER BY
                        LOWER(REGEXP_REPLACE(j.company_name, '[^a-zA-Z0-9]+', '', 'g')),
                        LOWER(REGEXP_REPLACE(j.title, '[^a-zA-Z0-9]+', '', 'g')),
                        j.resume_match_score DESC,
                        j.posted_at DESC
                ) deduped
                ORDER BY posted_at DESC, resume_match_score DESC
                LIMIT %s;
                """,
                (min_score, days, limit),
            )
            return list(cur.fetchall())


def update_application_statuses_batch(statuses: dict[int, str]) -> None:
    if not statuses:
        return
    with get_conn() as conn:
        with conn.cursor() as cur:
            for job_id, status in statuses.items():
                cur.execute(
                    "UPDATE jobs SET application_status = %s WHERE id = %s;",
                    (status, job_id),
                )
        conn.commit()


def mark_jobs_notified_batch(job_ids: list[int]) -> None:
    if not job_ids:
        return
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE jobs
                SET notified_at = NOW()
                WHERE id = ANY(%s);
                """,
                (job_ids,),
            )
        conn.commit()


def get_db_stats() -> dict[str, int]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM companies;")
            companies_count = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM jobs;")
            jobs_count = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM jobs WHERE stage2_status = 'qualified';")
            qualified_count = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM scrape_runs;")
            runs_count = cur.fetchone()["c"]
    return {
        "companies": int(companies_count),
        "jobs": int(jobs_count),
        "qualified_jobs": int(qualified_count),
        "scrape_runs": int(runs_count),
    }


def fetch_companies_for_polling(mode: str = "all", limit: int = 500) -> list[dict[str, Any]]:
    """
    mode:
      - 'ats': companies with a known public ATS provider + slug
      - 'custom': companies with ats_provider = 'custom' and a careers_url
      - 'all': both ats and custom
    """
    if mode == "ats":
        where = (
            "ats_provider NOT IN ('unknown', 'none', 'custom') "
            "AND ats_provider IS NOT NULL AND ats_slug IS NOT NULL"
        )
    elif mode == "custom":
        where = "ats_provider = 'custom' AND careers_url IS NOT NULL"
    else:
        where = (
            "(ats_provider NOT IN ('unknown', 'none', 'custom') AND ats_slug IS NOT NULL) "
            "OR (ats_provider = 'custom' AND careers_url IS NOT NULL)"
        )

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    id, name, domain, website_url, careers_url,
                    ats_provider, ats_slug, last_careers_hash, last_checked_at, tier
                FROM companies
                WHERE is_active = TRUE AND ({where})
                ORDER BY tier ASC, id ASC
                LIMIT %s;
                """,
                (limit,),
            )
            return list(cur.fetchall())


def upsert_jobs_batch(jobs: list[dict[str, Any]]) -> tuple[int, int]:
    """
    Insert new jobs into Neon, ignoring duplicates by dedup_key.
    Returns (total_submitted, newly_inserted).
    """
    if not jobs:
        return 0, 0

    inserted = 0
    with get_conn() as conn:
        with conn.cursor() as cur:
            for job in jobs:
                cur.execute(
                    """
                    INSERT INTO jobs (
                        company_id, company_name, dedup_key, source, external_id,
                        title, location, job_url, apply_url, hr_email,
                        suggested_subject, description, posted_at
                    )
                    VALUES (
                        %(company_id)s, %(company_name)s, %(dedup_key)s, %(source)s, %(external_id)s,
                        %(title)s, %(location)s, %(job_url)s, %(apply_url)s, %(hr_email)s,
                        %(suggested_subject)s, %(description)s, %(posted_at)s
                    )
                    ON CONFLICT (dedup_key) DO NOTHING
                    RETURNING id;
                    """,
                    {
                        "company_id": job.get("company_id"),
                        "company_name": job["company_name"],
                        "dedup_key": job["dedup_key"],
                        "source": job["source"],
                        "external_id": job.get("external_id"),
                        "title": job["title"],
                        "location": job.get("location"),
                        "job_url": job.get("job_url"),
                        "apply_url": job.get("apply_url"),
                        "hr_email": job.get("hr_email"),
                        "suggested_subject": job.get("suggested_subject"),
                        "description": job.get("description"),
                        "posted_at": job.get("posted_at"),
                    },
                )
                if cur.fetchone() is not None:
                    inserted += 1
        conn.commit()
    return len(jobs), inserted


def update_companies_checked_batch(updates: list[tuple[int, str | None]]) -> None:
    """Update last_checked_at and optional last_careers_hash for polled companies."""
    if not updates:
        return
    with get_conn() as conn:
        with conn.cursor() as cur:
            for company_id, careers_hash in updates:
                cur.execute(
                    """
                    UPDATE companies
                    SET
                        last_checked_at = NOW(),
                        last_careers_hash = COALESCE(%s, last_careers_hash)
                    WHERE id = %s;
                    """,
                    (careers_hash, company_id),
                )
        conn.commit()


def record_scrape_run(
    pipeline_name: str,
    *,
    status: str = "completed",
    items_checked: int = 0,
    items_found: int = 0,
    new_items: int = 0,
    error_message: str | None = None,
) -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO scrape_runs (
                    pipeline_name, finished_at, status,
                    items_checked, items_found, new_items, error_message
                )
                VALUES (%s, NOW(), %s, %s, %s, %s, %s);
                """,
                (pipeline_name, status, items_checked, items_found, new_items, error_message),
            )
        conn.commit()


def fetch_jobs_for_stage1(limit: int = 1000) -> list[dict[str, Any]]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, company_name, source, title, location, job_url, description, posted_at
                FROM jobs
                WHERE stage1_status = 'pending'
                ORDER BY id ASC
                LIMIT %s;
                """,
                (limit,),
            )
            return list(cur.fetchall())


def update_stage1_batch(updates: list[tuple[int, str, str]]) -> None:
    """updates: list of (job_id, status, reason)"""
    if not updates:
        return
    with get_conn() as conn:
        with conn.cursor() as cur:
            for job_id, status, reason in updates:
                cur.execute(
                    """
                    UPDATE jobs
                    SET stage1_status = %s, stage1_reason = %s
                    WHERE id = %s;
                    """,
                    (status, reason, job_id),
                )
        conn.commit()


def fetch_jobs_for_stage2(limit: int = 30) -> list[dict[str, Any]]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, company_name, source, title, location, job_url, apply_url, hr_email, description
                FROM jobs
                WHERE stage1_status = 'passed'
                  AND stage2_status = 'pending'
                ORDER BY
                    CASE source
                        WHEN 'linkedin_jobs' THEN 1
                        WHEN 'linkedin_post' THEN 2
                        WHEN 'rozee' THEN 3
                        WHEN 'indeed_pk' THEN 4
                        ELSE 5
                    END ASC,
                    id DESC
                LIMIT %s;
                """,
                (limit,),
            )
            return list(cur.fetchall())


def update_stage2_batch(updates: list[dict[str, Any]]) -> None:
    if not updates:
        return
    with get_conn() as conn:
        with conn.cursor() as cur:
            for u in updates:
                cur.execute(
                    """
                    UPDATE jobs
                    SET
                        company_name = COALESCE(NULLIF(%s, ''), company_name),
                        title = COALESCE(NULLIF(%s, ''), title),
                        description = COALESCE(NULLIF(%s, ''), description),
                        stage2_status = %s,
                        stage2_reason = %s,
                        is_tech_role = %s,
                        min_years_exp = %s,
                        accepts_fresh_grad = %s,
                        is_lahore_or_pk_remote = %s,
                        resume_match_score = %s,
                        key_skills = %s,
                        ai_summary = %s,
                        hr_email = COALESCE(%s, hr_email),
                        suggested_subject = COALESCE(%s, suggested_subject),
                        recruiter_note = %s,
                        cover_email_draft = %s
                    WHERE id = %s;
                    """,
                    (
                        u.get("clean_company_name") or "",
                        u.get("clean_role_title") or "",
                        u.get("description") or "",
                        u["stage2_status"],
                        u.get("stage2_reason"),
                        u.get("is_tech_role"),
                        u.get("min_years_exp"),
                        u.get("accepts_fresh_grad"),
                        u.get("is_lahore_or_pk_remote"),
                        u.get("resume_match_score"),
                        u.get("key_skills"),
                        u.get("ai_summary"),
                        u.get("hr_email"),
                        u.get("suggested_subject"),
                        u.get("recruiter_note"),
                        u.get("cover_email_draft"),
                        u["id"],
                    ),
                )
        conn.commit()
