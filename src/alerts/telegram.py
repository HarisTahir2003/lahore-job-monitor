from __future__ import annotations

import asyncio
import html
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import httpx

from src.config import Config

PKT = ZoneInfo("Asia/Karachi")


def is_quiet_hours_pkt(start_hour: int = 23, end_hour: int = 8) -> bool:
    """
    Returns True during quiet hours in Pakistan time (default 23:00 -> 08:00 PKT).
    Jobs found during quiet hours stay unnotified in Neon and are delivered at 8:00 AM PKT.
    """
    now_pkt = datetime.now(PKT)
    if start_hour > end_hour:
        return now_pkt.hour >= start_hour or now_pkt.hour < end_hour
    return start_hour <= now_pkt.hour < end_hour


def _h(val: Any) -> str:
    return html.escape(str(val or "").strip())


def format_job_alert_html(job: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    score = int(job.get("resume_match_score") or 0)
    badge = "🔥" if score >= 85 else ("✅" if score >= 70 else "✨")

    title = _h(job.get("title"))
    company = _h(job.get("company_name"))
    location = _h(job.get("location") or "Lahore, Pakistan")
    source = _h(job.get("source"))
    yoe = job.get("min_years_exp")
    yoe_str = "0" if yoe is None else f"{float(yoe):g}"
    fresh_tag = " • Fresh Grad OK" if job.get("accepts_fresh_grad") else ""

    skills = job.get("key_skills") or []
    skills_str = ", ".join(_h(s) for s in skills[:6]) if skills else ""
    summary = _h(job.get("ai_summary") or "")
    hr_email = (job.get("hr_email") or "").strip()
    subject = (job.get("suggested_subject") or "").strip()
    recruiter_note = (job.get("recruiter_note") or "").strip()
    draft = (job.get("cover_email_draft") or "").strip()

    posted_at = job.get("posted_at")
    if isinstance(posted_at, datetime):
        dt = posted_at if posted_at.tzinfo else posted_at.replace(tzinfo=timezone.utc)
        hours_ago = max(0, int((datetime.now(timezone.utc) - dt).total_seconds() // 3600))
        if hours_ago < 1:
            freshness = "Posted <1h ago"
        elif hours_ago < 48:
            freshness = f"Posted {hours_ago}h ago"
        else:
            freshness = f"Posted {dt.strftime('%b %d')}"
    else:
        freshness = "Newly detected"

    lines = [
        f"{badge} <b>{score}% Match — {title}</b>",
        f"🏢 <b>{company}</b>  •  📍 {location}",
        f"🎯 {yoe_str} YoE{fresh_tag}  •  🕒 {freshness}  •  🔎 <code>{source}</code>",
    ]
    if skills_str:
        lines.append(f"🛠 <b>Skills:</b> {skills_str}")
    if summary:
        lines.append(f"\n💡 {summary}")
    if hr_email:
        lines.append(f"\n📧 <b>HR Email:</b> <code>{_h(hr_email)}</code>")
        if subject:
            lines.append(f"📝 <b>Subject:</b> <code>{_h(subject)}</code>")
    if recruiter_note:
        lines.append(
            f"\n🤝 <b>Recruiter Note ({len(recruiter_note)}/200 chars — click to copy):</b>\n"
            f"<code>{_h(recruiter_note)}</code>"
        )
    if draft and hr_email:
        lines.append(f"\n✉️ <b>Email Cover Note:</b>\n<i>{_h(draft[:1000])}</i>")

    apply_link = (job.get("apply_url") or job.get("job_url") or "").strip()
    hm_query = quote_plus(f'("{job.get("company_name", "")}") ("Engineering Manager" OR "Tech Recruiter" OR "Talent Acquisition" OR "HR") Lahore')
    hm_link = f"https://www.linkedin.com/search/results/people/?keywords={hm_query}"

    buttons = []
    if apply_link.startswith(("http://", "https://")):
        buttons.append({"text": "🚀 Apply Now", "url": apply_link})
    buttons.append({"text": "🔍 Hiring Manager", "url": hm_link})

    reply_markup = {"inline_keyboard": [buttons]} if buttons else None
    return "\n".join(lines), reply_markup


async def send_telegram_message(
    client: httpx.AsyncClient,
    text_html: str,
    reply_markup: dict[str, Any] | None = None,
    *,
    bot_token: str | None = None,
    chat_id: str | None = None,
) -> bool:
    token = (bot_token or Config.TELEGRAM_BOT_TOKEN).strip()
    target_chat = (chat_id or Config.TELEGRAM_CHAT_ID).strip()
    if not token or not target_chat:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set in .env to send Telegram alerts."
        )

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: dict[str, Any] = {
        "chat_id": target_chat,
        "text": text_html,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    resp = await client.post(url, json=payload)
    if resp.status_code != 200:
        print(f"  [telegram error] HTTP {resp.status_code}: {resp.text[:250]}")
        return False
    return True


async def send_job_alerts(
    jobs: list[dict[str, Any]], dry_run: bool = False
) -> list[int]:
    """Send Telegram alerts for qualified jobs. Returns list of successfully sent job IDs."""
    if not jobs:
        return []

    sent_ids: list[int] = []
    if dry_run:
        for job in jobs:
            msg, markup = format_job_alert_html(job)
            print("=" * 60)
            print(msg)
            if markup:
                btn_str = " | ".join(b["text"] + " -> " + b["url"] for b in markup["inline_keyboard"][0])
                print(f"[Buttons] {btn_str}")
            sent_ids.append(job["id"])
        return sent_ids

    has_secondary = bool(Config.TELEGRAM_BOT_TOKEN_2 and Config.TELEGRAM_CHAT_ID_2)

    async with httpx.AsyncClient(timeout=15.0) as client:
        for job in jobs:
            msg, markup = format_job_alert_html(job)
            ok = await send_telegram_message(client, msg, markup)
            if ok:
                sent_ids.append(job["id"])
                print(
                    f"  [sent] [{job['resume_match_score']}%] {job['title'][:40]} @ {job['company_name']}"
                )
            # Isolated best-effort forward to secondary Telegram recipient (never affects primary)
            if has_secondary:
                try:
                    await send_telegram_message(
                        client,
                        msg,
                        markup,
                        bot_token=Config.TELEGRAM_BOT_TOKEN_2,
                        chat_id=Config.TELEGRAM_CHAT_ID_2,
                    )
                except Exception as exc:
                    print(f"  [telegram secondary warn] {exc}")
            await asyncio.sleep(0.6)
    return sent_ids


async def send_health_alert(message: str) -> bool:
    """Send a pipeline health/error alert to Telegram."""
    if not Config.TELEGRAM_BOT_TOKEN or not Config.TELEGRAM_CHAT_ID:
        return False
    async with httpx.AsyncClient(timeout=15.0) as client:
        return await send_telegram_message(
            client, f"⚠️ <b>Lahore Job Monitor Alert</b>\n{_h(message)}"
        )
