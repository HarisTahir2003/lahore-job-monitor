from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


class Config:
    DATABASE_URL: str = os.getenv("DATABASE_URL", "").strip()
    GOOGLE_SHEET_ID: str = os.getenv("GOOGLE_SHEET_ID", "").strip()
    GOOGLE_SERVICE_ACCOUNT_FILE: str = os.getenv(
        "GOOGLE_SERVICE_ACCOUNT_FILE", "credentials/google_service_account.json"
    ).strip()

    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
    APIFY_TOKEN: str = os.getenv("APIFY_TOKEN", "").strip()
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    TELEGRAM_CHAT_ID: str = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    @classmethod
    def require_database_url(cls) -> str:
        if not cls.DATABASE_URL:
            raise RuntimeError(
                "DATABASE_URL is not set. Copy .env.example to .env and paste your Neon connection string."
            )
        return cls.DATABASE_URL
