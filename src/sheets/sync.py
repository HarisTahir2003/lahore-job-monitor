from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from src.config import Config, PROJECT_ROOT
from src.db.connection import (
    fetch_all_companies,
    fetch_qualified_jobs,
    update_application_statuses_batch,
)

COMPANY_HEADERS = [
    "ID",
    "Company Name",
    "Industry",
    "City",
    "Tier",
    "Website URL",
    "Careers Page URL",
    "LinkedIn URL",
    "ATS Provider",
    "ATS Slug",
    "Source",
    "Active",
]

JOB_HEADERS = [
    "ID",
    "Date Found",
    "Posted Date",
    "Company",
    "Role Title",
    "Source",
    "Location",
    "Min YoE",
    "Fresh Grad OK",
    "Match %",
    "Apply Link",
    "HR Email",
    "AI Summary",
    "Status",
]


def _company_to_row(c: dict[str, Any]) -> list[str]:
    return [
        str(c.get("id", "")),
        str(c.get("name") or ""),
        str(c.get("industry") or ""),
        str(c.get("city") or "Lahore"),
        str(c.get("tier") or 2),
        str(c.get("website_url") or ""),
        str(c.get("careers_url") or ""),
        str(c.get("linkedin_url") or ""),
        str(c.get("ats_provider") or ""),
        str(c.get("ats_slug") or ""),
        str(c.get("source") or ""),
        "Yes" if c.get("is_active", True) else "No",
    ]


def _job_to_row(j: dict[str, Any]) -> list[str]:
    seen = j.get("first_seen_at")
    seen_str = seen.strftime("%Y-%m-%d %H:%M") if seen else ""
    posted = j.get("posted_at")
    posted_str = posted.strftime("%Y-%m-%d") if posted else ""
    return [
        str(j.get("id", "")),
        seen_str,
        posted_str,
        str(j.get("company_name") or ""),
        str(j.get("title") or ""),
        str(j.get("source") or ""),
        str(j.get("location") or ""),
        "" if j.get("min_years_exp") is None else str(j.get("min_years_exp")),
        "Yes" if j.get("accepts_fresh_grad") else "No",
        "" if j.get("resume_match_score") is None else str(j.get("resume_match_score")),
        str(j.get("apply_link") or ""),
        str(j.get("hr_email") or ""),
        str(j.get("ai_summary") or ""),
        str(j.get("application_status") or "New"),
    ]


def export_csv_backups(
    companies: list[dict[str, Any]], jobs: list[dict[str, Any]]
) -> tuple[Path, Path]:
    exports_dir = PROJECT_ROOT / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)

    companies_csv = exports_dir / "companies.csv"
    with companies_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(COMPANY_HEADERS)
        for c in companies:
            writer.writerow(_company_to_row(c))

    jobs_csv = exports_dir / "matched_jobs.csv"
    with jobs_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(JOB_HEADERS)
        for j in jobs:
            writer.writerow(_job_to_row(j))

    return companies_csv, jobs_csv


def _sync_worksheet(spreadsheet: Any, title: str, headers: list[str], rows: list[list[str]]) -> None:
    import gspread

    try:
        ws = spreadsheet.worksheet(title)
    except gspread.WorksheetNotFound:
        ws = spreadsheet.add_worksheet(title=title, rows=max(len(rows) + 50, 100), cols=len(headers))

    ws.clear()
    payload = [headers] + rows
    ws.update(range_name="A1", values=payload, value_input_option="USER_ENTERED")


def _preserve_sheet_statuses(spreadsheet: Any, jobs: list[dict[str, Any]]) -> None:
    """
    Read user-edited Status values (e.g. Applied, Interview, Rejected) from the
    existing Matched Jobs worksheet before overwriting, and sync them back to Neon.
    """
    import gspread

    try:
        ws = spreadsheet.worksheet("Matched Jobs")
    except gspread.WorksheetNotFound:
        return

    existing_rows = ws.get_all_values()
    if len(existing_rows) < 2:
        return

    headers = existing_rows[0]
    try:
        id_idx = headers.index("ID")
        status_idx = headers.index("Status")
    except ValueError:
        return

    sheet_statuses: dict[int, str] = {}
    for row in existing_rows[1:]:
        if len(row) <= max(id_idx, status_idx):
            continue
        raw_id = row[id_idx].strip()
        raw_status = row[status_idx].strip()
        if raw_id.isdigit() and raw_status and raw_status != "New":
            sheet_statuses[int(raw_id)] = raw_status

    if not sheet_statuses:
        return

    # Persist user edits back into Neon and reflect in outgoing rows
    update_application_statuses_batch(sheet_statuses)
    for j in jobs:
        jid = int(j["id"])
        if jid in sheet_statuses:
            j["application_status"] = sheet_statuses[jid]


def sync_all() -> dict[str, Any]:
    companies = fetch_all_companies()
    jobs = fetch_qualified_jobs()

    result: dict[str, Any] = {
        "companies_count": len(companies),
        "jobs_count": len(jobs),
        "companies_csv": "",
        "jobs_csv": "",
        "google_sheets_synced": False,
        "google_sheets_note": "",
    }

    if not Config.GOOGLE_SHEET_ID:
        companies_csv, jobs_csv = export_csv_backups(companies, jobs)
        result["companies_csv"] = str(companies_csv)
        result["jobs_csv"] = str(jobs_csv)
        result["google_sheets_note"] = (
            "GOOGLE_SHEET_ID not set in .env; exported local CSVs only."
        )
        return result

    import gspread
    from google.oauth2.service_account import Credentials

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]

    if Config.GOOGLE_SERVICE_ACCOUNT_JSON:
        info = json.loads(Config.GOOGLE_SERVICE_ACCOUNT_JSON)
        creds = Credentials.from_service_account_info(info, scopes=scopes)
    else:
        sa_path = Path(Config.GOOGLE_SERVICE_ACCOUNT_FILE)
        if not sa_path.is_absolute():
            sa_path = PROJECT_ROOT / sa_path
        if not sa_path.exists():
            companies_csv, jobs_csv = export_csv_backups(companies, jobs)
            result["companies_csv"] = str(companies_csv)
            result["jobs_csv"] = str(jobs_csv)
            result["google_sheets_note"] = (
                f"Service account file not found at {sa_path} and GOOGLE_SERVICE_ACCOUNT_JSON not set; exported local CSVs only."
            )
            return result
        creds = Credentials.from_service_account_file(str(sa_path), scopes=scopes)

    client = gspread.authorize(creds)
    spreadsheet = client.open_by_key(Config.GOOGLE_SHEET_ID)

    # Preserve any Status edits the user made in Google Sheets before updating
    _preserve_sheet_statuses(spreadsheet, jobs)

    companies_csv, jobs_csv = export_csv_backups(companies, jobs)
    result["companies_csv"] = str(companies_csv)
    result["jobs_csv"] = str(jobs_csv)

    _sync_worksheet(
        spreadsheet,
        "Companies",
        COMPANY_HEADERS,
        [_company_to_row(c) for c in companies],
    )
    _sync_worksheet(
        spreadsheet,
        "Matched Jobs",
        JOB_HEADERS,
        [_job_to_row(j) for j in jobs],
    )

    result["google_sheets_synced"] = True
    result["google_sheets_note"] = "Synced Companies and Matched Jobs tabs to Google Sheets."
    return result
