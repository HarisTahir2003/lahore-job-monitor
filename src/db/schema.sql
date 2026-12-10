-- Lahore Tech Job Automation System - Neon PostgreSQL Schema

CREATE TABLE IF NOT EXISTS companies (
    id                  BIGSERIAL PRIMARY KEY,
    name                TEXT NOT NULL,
    normalized_name     TEXT NOT NULL,
    domain              TEXT UNIQUE,
    website_url         TEXT,
    careers_url         TEXT,
    linkedin_url        TEXT,
    ats_provider        TEXT DEFAULT 'unknown',
    ats_slug            TEXT,
    industry            TEXT DEFAULT 'Software',
    city                TEXT DEFAULT 'Lahore',
    address             TEXT,
    tier                SMALLINT DEFAULT 2,
    source              TEXT DEFAULT 'manual',
    is_active           BOOLEAN DEFAULT TRUE,
    last_careers_hash   TEXT,
    last_checked_at     TIMESTAMPTZ,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_companies_normalized_name_no_domain
    ON companies (normalized_name)
    WHERE domain IS NULL;

CREATE INDEX IF NOT EXISTS idx_companies_ats_provider ON companies (ats_provider);
CREATE INDEX IF NOT EXISTS idx_companies_tier_active ON companies (tier, is_active);

CREATE TABLE IF NOT EXISTS jobs (
    id                      BIGSERIAL PRIMARY KEY,
    company_id              BIGINT REFERENCES companies(id) ON DELETE SET NULL,
    company_name            TEXT NOT NULL,
    dedup_key               TEXT UNIQUE NOT NULL,
    source                  TEXT NOT NULL,
    external_id             TEXT,
    title                   TEXT NOT NULL,
    location                TEXT,
    job_url                 TEXT,
    apply_url               TEXT,
    hr_email                TEXT,
    suggested_subject       TEXT,
    description             TEXT,
    posted_at               TIMESTAMPTZ,
    first_seen_at           TIMESTAMPTZ DEFAULT NOW(),

    -- Stage 1: Fast rule/regex pre-filter
    stage1_status           TEXT DEFAULT 'pending',
    stage1_reason           TEXT,

    -- Stage 2: LLM classification (Gemini Flash)
    stage2_status           TEXT DEFAULT 'pending',
    stage2_reason           TEXT,
    is_tech_role            BOOLEAN,
    min_years_exp           NUMERIC(3,1),
    accepts_fresh_grad      BOOLEAN,
    is_lahore_or_pk_remote  BOOLEAN,
    resume_match_score      SMALLINT,
    key_skills              TEXT[],
    ai_summary              TEXT,
    recruiter_note          TEXT,
    cover_email_draft       TEXT,

    -- Notification & tracking
    notified_at             TIMESTAMPTZ,
    application_status      TEXT DEFAULT 'New'
);

CREATE INDEX IF NOT EXISTS idx_jobs_company_id ON jobs (company_id);
CREATE INDEX IF NOT EXISTS idx_jobs_stage1_status ON jobs (stage1_status);
CREATE INDEX IF NOT EXISTS idx_jobs_stage2_status ON jobs (stage2_status);
CREATE INDEX IF NOT EXISTS idx_jobs_notified_at ON jobs (notified_at);
CREATE INDEX IF NOT EXISTS idx_jobs_first_seen_at ON jobs (first_seen_at DESC);

CREATE TABLE IF NOT EXISTS scrape_runs (
    id              BIGSERIAL PRIMARY KEY,
    pipeline_name   TEXT NOT NULL,
    started_at      TIMESTAMPTZ DEFAULT NOW(),
    finished_at     TIMESTAMPTZ,
    status          TEXT DEFAULT 'running',
    items_checked   INTEGER DEFAULT 0,
    items_found     INTEGER DEFAULT 0,
    new_items       INTEGER DEFAULT 0,
    error_message   TEXT
);
