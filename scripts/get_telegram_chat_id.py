from __future__ import annotations

import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import Config


def main() -> None:
    token = Config.TELEGRAM_BOT_TOKEN
    if not token:
        print("Error: Set TELEGRAM_BOT_TOKEN in .env first (from @BotFather).")
        sys.exit(1)

    resp = httpx.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=15.0)
    resp.raise_for_status()
    updates = resp.json().get("result", [])

    if not updates:
        print("No messages found yet. Open your bot in Telegram, click Start (or send 'hi'), then re-run this script.")
        return

    seen: set[int] = set()
    print("Found Telegram chats:")
    for u in updates:
        msg = u.get("message") or u.get("channel_post") or {}
        chat = msg.get("chat") or {}
        cid = chat.get("id")
        if cid and cid not in seen:
            seen.add(cid)
            name = chat.get("username") or chat.get("first_name") or chat.get("title") or ""
            print(f"  TELEGRAM_CHAT_ID={cid}  ({name})")


if __name__ == "__main__":
    main()
