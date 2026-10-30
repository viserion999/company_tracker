"""AI reading of a placement email — free options only.

provider: gemini  -> Google Gemini API free tier (key from aistudio.google.com)
provider: ollama  -> a model running on your own laptop (fully offline)
provider: none    -> rule-based parser only

The AI never touches Notion or Calendar. It only returns structured JSON;
the script validates it and does the writing. If the AI call fails for any
reason, the rule-based parser result is used instead, so nothing is lost.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime

import requests

from .parser import Placement, company_name, split_reply

log = logging.getLogger(__name__)

UPDATE_TYPES = ["New drive", "Deadline extended", "Rescheduled", "Test scheduled", "Test link",
                "Shortlist out", "Interview scheduled", "Results", "Reminder", "Other"]

FIELDS = {
    "is_placement": ("boolean", "true only if this is about a job/internship drive, test, shortlist, interview or result"),
    "company": ("string", "the company's name only, without mail words like 'Placements for' or '[PLACEMENTS '25]'; "
                          "if it matches a name in KNOWN COMPANIES use that exact spelling"),
    "role": ("string", "job role(s), short"),
    "ctc": ("string", "CTC / package / stipend exactly as stated, e.g. '6.5 LPA' or '40k/month'"),
    "eligibility": ("string", "eligible programs and branches, e.g. 'M.Tech (CSE, CSIS); B.Tech (CSE, ECE)' — no CGPA here"),
    "cgpa": ("string", "CGPA / percentage cut-off exactly as stated, e.g. '7.0 and above'"),
    "mtech_eligible": ("boolean", "true if M.Tech students are eligible, false if the mail clearly limits it to other programs, null if unclear"),
    "opportunity_type": ("string", "one of: {types}"),
    "location": ("string", "job location"),
    "link": ("string", "the registration / application / test link, full URL — not a meeting link for a talk"),
    "ppt_link": ("string", "the online meeting link to join the pre-placement talk (Teams / Zoom / Google Meet), full URL"),
    "registration_deadline": ("string", "last date+time to register, format YYYY-MM-DDTHH:MM in IST"),
    "test_date": ("string", "online test / assessment date+time, YYYY-MM-DDTHH:MM"),
    "ppt_date": ("string", "pre-placement talk (PPT) date+time, YYYY-MM-DDTHH:MM"),
    "interview_date": ("string", "interview / GD date+time, YYYY-MM-DDTHH:MM"),
    "update_type": ("string", "one of: " + ", ".join(UPDATE_TYPES)),
    "summary": ("string", "one sentence: what this mail asks the student to do and by when"),
    "details": ("string", "short notes for the company page, one per line, 'Label: value' — job location, "
                          "selection process, rounds, bond/service agreement, JD in 1-2 lines, venue/mode, "
                          "documents to carry, other instructions. Only what the mail says."),
}
DEFAULT_TYPES = ["Internship + Full Time", "Placement", "Internship", "Research", "Apprenticeship", "Full Time"]

PROMPT = """You extract placement information from a college Training & Placement email for an Indian engineering student.
Today is {today}. Timezone is IST. Dates in these mails are day-first (05/11/2026 = 5 November 2026).
If a year is missing, pick the next upcoming occurrence. If only a date is given (no time), use 23:59 for
deadlines and 10:00 for tests/interviews. Use null for anything the email does not state — never guess.
If this is a follow-up (extension, reschedule, shortlist), only fill the fields the email changes or states.
A reply or forward has the NEWEST MESSAGE first and older quoted messages after it. The newest message wins:
a correction, change or "back to" in it overrides what the older messages and the current tracker row say.

KNOWN COMPANIES (already in the tracker): {known}

CURRENT TRACKER ROW FOR THIS COMPANY (may be empty; this email overrides it): {row}

Return ONLY a JSON object with these keys:
{fields}

EMAIL
Subject: {subject}
From: {sender}
Received: {received}

{body}
"""


def _body_for_prompt(body: str) -> str:
    new, older = split_reply(body)
    if not older or not new:
        return body[:12000]
    return ("NEWEST MESSAGE (written last; it overrides everything below):\n" + new[:4000] +
            "\n\nEARLIER MESSAGES QUOTED IN THIS THREAD (older; use only for what the newest message "
            "doesn't change):\n" + older[:8000])


def _prompt(subject, body, sender, received, known, row, types):
    fields = "\n".join(f'- "{k}": {t} or null — {d.format(types=", ".join(types))}'
                       for k, (t, d) in FIELDS.items())
    return PROMPT.format(
        today=datetime.now().strftime("%A %d %B %Y"), known=", ".join(known[:300]) or "(none yet)",
        row=json.dumps(row, ensure_ascii=False, default=str) if row else "(none)", fields=fields,
        subject=subject, sender=sender, received=f"{received:%d %b %Y %H:%M}", body=_body_for_prompt(body))


def _schema_gemini(types=None):
    props = {k: {"type": "BOOLEAN" if t == "boolean" else "STRING", "nullable": True}
             for k, (t, _) in FIELDS.items()}
    props["update_type"]["enum"] = UPDATE_TYPES
    props["opportunity_type"]["enum"] = list(types or DEFAULT_TYPES)
    return {"type": "OBJECT", "properties": props, "required": list(FIELDS)}


def _schema_json():
    props = {k: {"type": ["boolean" if t == "boolean" else "string", "null"]} for k, (t, _) in FIELDS.items()}
    return {"type": "object", "properties": props, "required": list(FIELDS)}


class AIReader:
    def __init__(self, cfg: dict):
        self.cfg = cfg or {}
        self._types = list(DEFAULT_TYPES)
        self.provider = self.cfg.get("provider", "none")
        self._last = 0.0

    @property
    def enabled(self):
        return self.provider in ("gemini", "ollama")

    # ------------------------------------------------------------ providers
    def _gemini(self, prompt: str) -> str:
        """Tries each model in order; within a model, uses the first working key and moves to the
        next key when one is rate-limited (rested for a while) or rejected (skipped until restart)."""
        g = self.cfg["gemini"]
        keys = [k for k in (g.get("api_keys") or [g.get("api_key")]) if k]
        if not keys:
            raise RuntimeError("no Gemini key: fill ai.gemini.api_keys in config.yaml")
        if not hasattr(self, "_rest"):
            self._rest, self._dead = {}, set()  # key index -> rest-until time; invalid key indexes
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                 "responseSchema": _schema_gemini(self._types)},
        }
        last_err = "all keys are resting after hitting limits"
        for model in g.get("models", ["gemini-3.5-flash-lite", "gemini-3.8-flash"]):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            model_unusable = False
            for i, key in enumerate(keys, 1):
                if i in self._dead or self._rest.get((i, model), 0) > time.time():
                    continue
                for attempt in range(2):
                    r = requests.post(url, json=body, headers={"x-goog-api-key": key}, timeout=60)
                    if r.status_code >= 500:
                        last_err = f"{model} key#{i}: {r.status_code}"
                        time.sleep(5)
                        continue
                    break
                if r.status_code == 429:
                    daily = "perday" in r.text.lower().replace("_", "").replace(" ", "")
                    self._rest[(i, model)] = time.time() + (6 * 3600 if daily else 65)
                    log.info("Gemini key #%d hit its %s limit on %s; trying the next key",
                             i, "daily" if daily else "per-minute", model)
                    last_err = f"{model} key#{i}: 429"
                    continue
                if r.status_code in (401, 403) or (r.status_code == 400 and "api key" in r.text.lower()):
                    self._dead.add(i)
                    log.warning("Gemini key #%d was rejected (%s); skipping it until restart",
                                i, r.status_code)
                    last_err = f"key#{i}: {r.status_code} {r.text[:150]}"
                    continue
                if r.status_code >= 400:  # model retired / unavailable -> next model
                    last_err = f"{model}: {r.status_code} {r.text[:200]}"
                    model_unusable = True
                    break
                if r.status_code != 200:
                    continue
                cand = r.json().get("candidates") or []
                if not cand:
                    last_err = f"{model}: empty response {r.text[:200]}"
                    model_unusable = True
                    break
                return "".join(p.get("text", "") for p in cand[0]["content"].get("parts", []))
            if model_unusable:
                continue
        raise RuntimeError(f"Gemini failed: {last_err}")

    def _ollama(self, prompt: str) -> str:
        """Local Ollama (url http://localhost:11434) or Ollama Cloud (url https://ollama.com + api_key)."""
        o = self.cfg.get("ollama", {})
        headers = {"Authorization": f"Bearer {o['api_key']}"} if o.get("api_key") else {}
        body = {"model": o.get("model", "qwen2.5:7b"), "stream": False, "format": _schema_json(),
                "options": {"temperature": 0}, "messages": [{"role": "user", "content": prompt}]}
        url = o.get("url", "http://localhost:11434").rstrip("/") + "/api/chat"
        for attempt in range(3):
            r = requests.post(url, json=body, headers=headers, timeout=300)
            if r.status_code == 400 and "format" in body:  # schema not supported -> plain JSON mode
                body["format"] = "json"
                continue
            if r.status_code == 429 or r.status_code >= 500:  # cloud free plan: 1 request at a time
                time.sleep(15 * (attempt + 1))
                continue
            break
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama {r.status_code}: {r.text[:300]}")
        return r.json()["message"]["content"]

    # ------------------------------------------------------------ public
    def read(self, subject, body, sender, received, email_id, known, row, types=None) -> Placement | None:
        """Returns a Placement, or None if the AI says it's not a placement mail.
        Raises on failure (caller falls back to rules)."""
        gap = self.cfg.get("min_seconds_between_calls", 5)  # stay well under free-tier per-minute limits
        wait = self._last + gap - time.time()
        if wait > 0:
            time.sleep(wait)
        self._types = list(types or DEFAULT_TYPES)
        prompt = _prompt(subject, body, sender, received, known, row, self._types)
        raw = self._gemini(prompt) if self.provider == "gemini" else self._ollama(prompt)
        self._last = time.time()
        data = _loads(raw)
        if data.get("is_placement") is False:
            return None
        if not data.get("company"):
            raise RuntimeError(f"AI returned no company: {raw[:200]}")
        p = Placement(company=company_name(data["company"])[:80], subject=subject, email_date=received,
                      email_id=email_id)
        for k in ("role", "ctc", "eligibility", "location"):
            setattr(p, k, _s(data.get(k)))
        link = _s(data.get("link"))
        p.link = link if link and link.startswith("http") and link in body else None  # no invented links
        ppt_link = _s(data.get("ppt_link"))
        p.ppt_link = ppt_link if ppt_link and ppt_link.startswith("http") and ppt_link in body else None
        p.deadline = _dt(data.get("registration_deadline"))
        p.test_date = _dt(data.get("test_date"), (10, 0))
        p.interview_date = _dt(data.get("interview_date"), (10, 0))
        p.ppt_date = _dt(data.get("ppt_date"), (10, 0))
        p.cgpa = _s(data.get("cgpa"))
        me = data.get("mtech_eligible")
        p.for_mtech = me if isinstance(me, bool) else None
        ot = _s(data.get("opportunity_type"))
        p.opp_type = ot if ot in self._types else None
        p.details = [ln.strip(" -•*") for ln in (_s(data.get("details")) or "").splitlines() if ln.strip(" -•*")][:15]
        ut = data.get("update_type")
        p.update_type = ut if ut in UPDATE_TYPES else "Other"
        p.extra["summary"] = _s(data.get("summary"))
        return p


def _loads(raw: str) -> dict:
    raw = raw.strip()
    m = re.search(r"\{.*\}", raw, re.S)
    return json.loads(m.group(0) if m else raw)


def _s(v):
    if v is None:
        return None
    v = str(v).strip()
    return None if v.lower() in ("", "null", "none", "n/a", "na", "not mentioned") else v


def _dt(v, date_only_time=(23, 59)):
    v = _s(v)
    if not v:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            d = datetime.strptime(v[:19] if "T" in v or " " in v else v[:10], fmt)
            return d.replace(hour=date_only_time[0], minute=date_only_time[1]) if fmt == "%Y-%m-%d" else d
        except ValueError:
            continue
    return None
