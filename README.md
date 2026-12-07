# Lahore Tech Job Automation System

Automated Lahore tech company database + real-time 0–1 YoE tech job monitor with Neon PostgreSQL, Google Sheets sync, Gemini Flash filtering, and Telegram alerts.

## Stage 1 Quick Start

1. Create a free PostgreSQL database on [Neon](https://console.neon.tech).
2. Paste your Neon connection string into `.env` under `DATABASE_URL`.
3. Initialize the database schema:
   ```bash
   .venv/bin/python scripts/init_db.py
   ```
4. Seed 5 sample Lahore tech companies:
   ```bash
   .venv/bin/python scripts/seed_sample.py
   ```
5. Export to local CSVs (and sync to Google Sheets once configured):
   ```bash
   .venv/bin/python scripts/sync_sheets.py
   ```
