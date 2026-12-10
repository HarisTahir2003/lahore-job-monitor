from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx

from src.config import Config
from src.filters.candidate_profile import CANDIDATE_PROFILE
from src.pollers.common import html_to_text

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-flash-lite-latest",
    "gemini-flash-latest",
]

SYSTEM_PROMPT = f"""You are a strict, high-accuracy technical recruiting filter for a fresh Computer Science (AI Specialization) graduate in Lahore, Pakistan.

CANDIDATE PROFILE:
{CANDIDATE_PROFILE}

TASK:
Analyze the job posting below and return ONLY a valid JSON object matching this exact schema:
{{
  "is_valid_job_posting": boolean,
  "is_tech_role": boolean,
  "clean_company_name": string (the ACTUAL hiring company name extracted from the post/JD, e.g. "Systems Limited", "CoalDev", "Talentive HR" — NOT the HR recruiter's personal name or a job board aggregator like "JobLagGayi"; fall back to original company only if truly unnamed),
  "clean_role_title": string (concise, clean job title ONLY, e.g. "Associate Software Engineer", "Junior AI & Full-Stack Engineer" — strip emojis, "[Hiring Post]", "We are hiring", "Details", city names, and hashtags),
  "min_years_exp": number,
  "accepts_fresh_grad": boolean,
  "is_lahore_or_pk_remote": boolean,
  "resume_match_score": integer (0-100),
  "key_skills": array of up to 6 short skill strings,
  "ai_summary": string (1 crisp sentence: what the role does and why it fits or does not fit),
  "hr_email": string or null,
  "suggested_subject": string or null,
  "recruiter_note": string or null (if qualified, write a LinkedIn connection-request note STRICTLY UNDER 190 CHARACTERS total so it fits LinkedIn's 200-char limit! Start with "Hi [Name], I just applied for the <role> role at <company>." Focus ONLY on 1 concrete thing Haris practically built/shipped and WHERE — e.g., "built a production voice AI CV bot at Rozee.pk", "shipped an enterprise inventory platform at Power Zone that cut mismatches 98%", "built a 97%-accurate speech ML classifier at Cleft Lip Hospital", or "built a live multi-tenant AI compliance SaaS (CertGuard)". NEVER list tech stacks, frameworks, or API names! End with "Would love to connect!"; else null),
  "cover_email_draft": string or null (if qualified, write a concise 3-4 line tailored application email/follow-up from Haris focusing on what he practically built and where rather than listing tech stacks; else null)
}}

STRICT EVALUATION RULES:
1. is_valid_job_posting: false if the text is a company marketing page, product page, blog post, or generic "Submit your resume" link rather than a specific open job.
2. is_tech_role: true for ANY software, AI, ML, GenAI, LLM, Forward Deployed Engineer, Applied AI, Backend, Frontend, Full Stack, Mobile, Data Engineering/Science, Cloud, DevOps, Embedded, Systems, Platform, Solutions Engineer, QA/SDET, or CS/AI Internship role. False for sales, marketing, HR, business development, non-technical support, finance, legal, or graphic design.
3. min_years_exp: Extract the MINIMUM required years of experience from the job description. Use 0 for internships, trainee, fresh graduate, or "0-1 years". If not explicitly stated and the title is entry-level/junior/ASE/intern/general engineer without senior signals, estimate 0 or 1; if the JD clearly asks for 2+, 3+, 5+ years, set that exact number!
4. accepts_fresh_grad: true if fresh graduates or candidates with <= 1 year of experience are eligible.
5. is_lahore_or_pk_remote: true ONLY if the job is based in Lahore (on-site/hybrid) OR explicitly remote within Pakistan / globally remote (open to Pakistan). False if it is Karachi-only, Islamabad-only, US-only, India-only, UAE-only, etc.
6. resume_match_score: Score 0-100 based on overlap with Haris's skills (Python, TypeScript, Next.js, React, FastAPI, Node.js, PostgreSQL, PyTorch, LangChain/RAG/LLMs, CV, GCP).
"""


async def _fetch_missing_description(client: httpx.AsyncClient, job_url: str) -> str:
    if not job_url:
        return ""
    try:
        resp = await client.get(job_url)
        if resp.status_code < 400:
            return html_to_text(resp.text, max_chars=5000)
    except Exception:
        return ""
    return ""


async def _call_gemini(client: httpx.AsyncClient, job: dict[str, Any], desc: str) -> dict[str, Any]:
    api_key = Config.GEMINI_API_KEY
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set in .env")

    user_prompt = (
        f"Company: {job.get('company_name')}\n"
        f"Title: {job.get('title')}\n"
        f"Location: {job.get('location') or 'Not specified'}\n"
        f"Source: {job.get('source')}\n"
        f"URL: {job.get('job_url') or ''}\n"
        f"Description:\n{desc[:4500] if desc else '(No description text available — evaluate carefully from title, company, location, and URL)'}"
    )

    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    last_err = None
    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        for attempt in range(3):
            try:
                resp = await client.post(url, json=payload)
                if resp.status_code == 429:
                    last_err = f"429 rate-limited on {model}"
                    wait = 15.0 * (attempt + 1)
                    await asyncio.sleep(wait)
                    continue
                if resp.status_code == 404:
                    last_err = f"404 not available: {model}"
                    break  # try next model
                resp.raise_for_status()
                data = resp.json()
                text = (
                    data["candidates"][0]["content"]["parts"][0]["text"]
                    .strip()
                )
                # Strip markdown fences if any
                text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
                return json.loads(text)
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    await asyncio.sleep(2.0)
    raise RuntimeError(f"Gemini API call failed: {last_err}")


async def evaluate_stage2_batch(
    jobs: list[dict[str, Any]], delay_seconds: float = 4.5
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(30.0, connect=8.0),
        headers={"User-Agent": USER_AGENT},
        verify=False,
    ) as client:
        for idx, job in enumerate(jobs, 1):
            desc = (job.get("description") or "").strip()
            if len(desc) < 120 and job.get("job_url"):
                fetched = await _fetch_missing_description(client, job["job_url"])
                if fetched:
                    desc = fetched

            try:
                parsed = await _call_gemini(client, job, desc)
            except Exception as exc:
                print(f"  [error] Job #{job['id']} ({job['title'][:35]}): {exc}")
                continue

            is_valid = bool(parsed.get("is_valid_job_posting", True))
            is_tech = bool(parsed.get("is_tech_role", False))
            min_yoe = parsed.get("min_years_exp")
            try:
                min_yoe_num = float(min_yoe) if min_yoe is not None else 0.0
            except Exception:
                min_yoe_num = 0.0
            fresh_ok = bool(parsed.get("accepts_fresh_grad", False))
            loc_ok = bool(parsed.get("is_lahore_or_pk_remote", False))
            score = int(parsed.get("resume_match_score") or 0)
            skills = parsed.get("key_skills") or []
            if not isinstance(skills, list):
                skills = []
            skills = [str(s)[:40] for s in skills[:6]]

            reasons = []
            if not is_valid:
                reasons.append("not_a_job_posting")
            if not is_tech:
                reasons.append("not_tech_role")
            if not loc_ok:
                reasons.append("not_lahore_or_pk_remote")
            if not (min_yoe_num <= 1.0 or fresh_ok):
                reasons.append(f"requires_{min_yoe_num:g}_yoe")

            if not reasons:
                status = "qualified"
                reason = f"qualified (match={score}%, yoe={min_yoe_num:g})"
            else:
                status = "rejected"
                reason = ", ".join(reasons)

            clean_company = (parsed.get("clean_company_name") or "").strip()[:100]
            clean_title = (parsed.get("clean_role_title") or "").strip()[:120]
            raw_note = (parsed.get("recruiter_note") or "").strip()
            if len(raw_note) > 195:
                raw_note = raw_note[:192].rsplit(" ", 1)[0].rstrip(".,;:") + "..."

            results.append(
                {
                    "id": job["id"],
                    "company_name": clean_company or job["company_name"],
                    "title": clean_title or job["title"],
                    "clean_company_name": clean_company or None,
                    "clean_role_title": clean_title or None,
                    "job_url": job.get("job_url"),
                    "description": desc if desc and not job.get("description") else "",
                    "stage2_status": status,
                    "stage2_reason": reason,
                    "is_tech_role": is_tech,
                    "min_years_exp": min_yoe_num,
                    "accepts_fresh_grad": fresh_ok,
                    "is_lahore_or_pk_remote": loc_ok,
                    "resume_match_score": score,
                    "key_skills": skills,
                    "ai_summary": (parsed.get("ai_summary") or "")[:500],
                    "hr_email": parsed.get("hr_email") or job.get("hr_email"),
                    "suggested_subject": parsed.get("suggested_subject"),
                    "recruiter_note": raw_note if status == "qualified" and raw_note else None,
                    "cover_email_draft": parsed.get("cover_email_draft") if status == "qualified" else None,
                }
            )

            tag = "QUALIFIED" if status == "qualified" else "REJECTED "
            print(
                f"  [{idx:02d}/{len(jobs):02d}] {tag} | {score:3d}% | yoe={min_yoe_num:<3g} | "
                f"{job['company_name'][:18]:<18} | {job['title'][:36]:<36} | {reason}"
            )
            await asyncio.sleep(delay_seconds)

    return results
