from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _env(key: str, default: str = "") -> str:
    val = os.getenv(key, default).strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        val = val[1:-1].strip()
    return val


class Config:
    DATABASE_URL: str = _env("DATABASE_URL")
    GOOGLE_SHEET_ID: str = _env("GOOGLE_SHEET_ID")
    GOOGLE_SERVICE_ACCOUNT_FILE: str = _env(
        "GOOGLE_SERVICE_ACCOUNT_FILE", "credentials/google_service_account.json"
    )
    GOOGLE_SERVICE_ACCOUNT_JSON: str = _env("GOOGLE_SERVICE_ACCOUNT_JSON")

    GEMINI_API_KEY: str = _env("GEMINI_API_KEY")
    APIFY_TOKEN: str = _env("APIFY_TOKEN")
    TELEGRAM_BOT_TOKEN: str = _env("TELEGRAM_BOT_TOKEN")
    TELEGRAM_CHAT_ID: str = _env("TELEGRAM_CHAT_ID")
    TELEGRAM_BOT_TOKEN_2: str = _env("TELEGRAM_BOT_TOKEN_2").replace("\n", "").replace("\r", "").strip()
    TELEGRAM_CHAT_ID_2: str = _env("TELEGRAM_CHAT_ID_2").replace("\n", "").replace("\r", "").strip()
    MAX_JOB_AGE_DAYS: int = int(_env("MAX_JOB_AGE_DAYS", "2") or "2")

    @classmethod
    def require_database_url(cls) -> str:
        if not cls.DATABASE_URL:
            raise RuntimeError(
                "DATABASE_URL is not set. Copy .env.example to .env and paste your Neon connection string."
            )
        return cls.DATABASE_URL
