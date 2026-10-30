"""Offline, rule-based extraction of placement details from an email.

No AI / network calls: keyword scoring decides whether a mail is placement-related,
regexes pull out company, role, CTC, eligibility, link and dates.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from typing import Optional

from dateutil import parser as dparser

# ---------------------------------------------------------------- filtering
STRONG_KEYWORDS = [
    "placement", "recruitment drive", "campus drive", "campus recruitment",
    "hiring drive", "pool campus", "off campus", "off-campus", "on campus",
    "internship drive", "ppo", "training and placement", "t&p", "tpo",
    "career development cell", "cdc", "job opening", "registration link",
    "shortlisted candidates", "online assessment", "aptitude test",
]
WEAK_KEYWORDS = [
    "ctc", "stipend", "package", "lpa", "eligibility", "eligible", "cgpa",
    "register", "registration", "apply", "deadline", "last date", "interview",
    "hiring", "role", "job profile", "batch", "internship", "full time",
    "full-time", "shortlist", "selection process", "company",
]


def placement_score(subject: str, body: str, sender: str, cfg: dict) -> int:
    text = f"{subject}\n{body}".lower()
    subj = subject.lower()
    score = 0
    for kw in STRONG_KEYWORDS + [k.lower() for k in cfg.get("extra_keywords", [])]:
        if kw in subj:
            score += 4
        elif kw in text:
            score += 2
    score += sum(1 for kw in WEAK_KEYWORDS if kw in text)
    sender_l = sender.lower()
    if any(s.lower() in sender_l or s.lower() in text[:3000]
           for s in cfg.get("trusted_senders", [])):
        score += 5
    if any(k.lower() in text for k in cfg.get("ignore_keywords", [])):
        score -= 10
    return score


def is_placement(subject: str, body: str, sender: str, cfg: dict) -> bool:
    return placement_score(subject, body, sender, cfg) >= cfg.get("min_score", 6)


# ---------------------------------------------------------------- extraction
@dataclass
class Placement:
    company: str
    role: Optional[str] = None
    ctc: Optional[str] = None
    eligibility: Optional[str] = None
    location: Optional[str] = None
    link: Optional[str] = None
    ppt_link: Optional[str] = None  # meeting link to join the pre-placement talk
    deadline: Optional[datetime] = None
    test_date: Optional[datetime] = None
    interview_date: Optional[datetime] = None
    ppt_date: Optional[datetime] = None
    cgpa: Optional[str] = None
    for_mtech: Optional[bool] = None
    opp_type: Optional[str] = None
    details: list = field(default_factory=list)   # extra notes for the Notion page body
    files: list = field(default_factory=list)     # JD etc. to upload: [{filename, mime, size, data: bytes}]
    update_type: str = "New drive"
    subject: str = ""
    email_date: Optional[datetime] = None
    email_id: str = ""
    extra: dict = field(default_factory=dict)

    def to_dict(self):
        d = asdict(self)
        d["files"] = [f"{f['filename']} ({f['size'] // 1024} KB)" for f in self.files]
        for k, v in d.items():
            if isinstance(v, datetime):
                d[k] = v.isoformat()
        return d


def _field(body: str, labels: list[str], maxlen: int = 200) -> Optional[str]:
    for lab in labels:
        m = re.search(rf"(?im)^[\s\*\-•>|]*{lab}\s*[:\-–|]\s*(.+)$", body)
        if m:
            val = re.sub(r"[\*\|]+", " ", m.group(1)).strip(" .:-")
            val = re.sub(r"\s{2,}", " ", val)
            if val:
                return val[:maxlen]
    for lab in labels:  # inline, e.g. "(Role: SDE Intern, Stipend: 1,10,000 per month)"
        m = re.search(rf"(?i)\b{lab}\s*:\s*([^\n;)]+?)(?=,\s*[A-Z][\w ]{{1,20}}:|[;)\n]|$)", body)
        if m and m.group(1).strip():
            return m.group(1).strip(" .")[:maxlen]
    return None


SUBJECT_NOISE = re.compile(
    r"(?i)\b(fwd?|re|fw|urgent|important|reminder|update|registration[s]?|register now|"
    r"campus|recruitment|placement|drive|hiring|internship|full[- ]time|opportunity|"
    r"batch|for|of|the|20\d\d|\d{4}\s*passing out|open|invite[sd]?|link|"
    r"off|on|pool|job|opening[s]?|process|notice|students?|apply|now|last date|"
    r"extended|deadline|test|online|assessment|shortlist(ed)?|results?|interview[s]?|"
    r"schedule[d]?|ppo|role|b\.?tech|m\.?tech|mca|mba|ug|pg|sde|swe|intern|analyst|engineer|developer|trainee|"
    r"candidates|list|round|by|till|on|at|in|and|new|visit|visiting|dear|all|oct|nov|dec|jan|feb|mar|apr|may|jun|jul|aug|sep)\b"
)


def _company(subject: str, body: str, cfg: dict) -> str:
    v = _field(body, [r"company(?:\s*name)?", r"organi[sz]ation(?:\s*name)?",
                      r"name of (?:the )?company", r"employer"], 80)
    if v:
        return _clean_company(v)
    # known companies list in config
    blob = f"{subject}\n{body[:1500]}"
    for name in cfg.get("known_companies", []):
        if re.search(rf"(?i)\b{re.escape(name)}\b", blob):
            return name
    m = re.search(r"\b([A-Z][\w&.]+(?:\s+[A-Z][\w&.]+){0,3})\s+(?:is|will be)\s+(?:visiting|conducting|hiring|coming|recruiting)", body)
    # subject: split on separators, take the first segment that isn't just noise words
    s = re.sub(r"(?i)^\s*((fwd?|re|fw)\s*:\s*)+", "", subject)
    for seg in re.split(r"\s+[-–|:]\s+|\s*\|\s*|:\s+", s):
        rest = SUBJECT_NOISE.sub(" ", seg)
        rest = re.sub(r"[^\w&. ]", " ", rest)
        rest = re.sub(r"\b\d+\w*\b", " ", rest)
        rest = re.sub(r"\s{2,}", " ", rest).strip(" .")
        if len(rest) >= 2:
            return _clean_company(rest)
    if m:
        return _clean_company(m.group(1))
    return "Unknown company"


# Words a mail puts before the company, e.g. "Placements for Dell Technologies", "[PLACEMENTS '25] : Dell"
COMPANY_PREFIX = re.compile(
    r"(?i)^(?:\s*(?:\[[^\]]*\]|(?:fwd?|re|placements?|internships?|recruitments?|campus|drive|hiring|"
    r"registrations?|reminder|update|urgent|important|for|of|by|from|with|at)\b|'\d{2}\b|[:|\-–])\s*)+")


def company_name(v: str) -> str:
    """The bare company name: mail words in front and Pvt/Ltd suffixes removed."""
    return _clean_company(v or "") or (v or "").strip()


def _clean_company(v: str) -> str:
    v = COMPANY_PREFIX.sub("", v)
    v = re.split(r"(?i)\s+(?:is|are|has|for the|for|-|–|\(|,)\s+", v)[0]
    v = re.sub(r"(?i)\b(pvt\.?|private|ltd\.?|limited|inc\.?|llp)\b", "", v)
    v = re.sub(r"\s{2,}", " ", v).strip(" .:-|")
    return v[:60]


URL_RE = re.compile(r"https?://[^\s<>\")\]]+")


MEETING_HOSTS = ("teams.microsoft.com", "teams.live.com", "zoom.us", "meet.google.com", "webex.com")


def _is_meeting(url: str) -> bool:
    return any(h in url.lower() for h in MEETING_HOSTS)


def _meeting_link(body: str) -> Optional[str]:
    return next((u.rstrip(".,;") for u in URL_RE.findall(body) if _is_meeting(u)), None)


def _link(body: str) -> Optional[str]:
    """Registration / application link (never a meeting link)."""
    urls = [u.rstrip(".,;") for u in URL_RE.findall(body) if not _is_meeting(u)]
    if not urls:
        return None
    pri = ["forms.gle", "docs.google.com/forms", "forms.office.com", "register",
           "apply", "unstop", "superset", "hackerearth", "hackerrank", "careers"]
    for p in pri:
        for u in urls:
            if p in u.lower():
                return u
    return urls[0]


# ---------------------------------------------------------------- dates
MON = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
DATE_PATTERNS = [
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s*(?:of\s+)?{MON},?\s*(?:\d{{4}})?",
    rf"\b{MON}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s*(?:\d{{4}})?",
    r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}\b",
    r"\b\d{4}-\d{2}-\d{2}\b",
]
DATE_RE = re.compile("|".join(f"(?:{p})" for p in DATE_PATTERNS), re.I)
TIME_RE = re.compile(
    r"\b(\d{1,2})(?::|\.)(\d{2})\s*(am|pm|a\.m\.|p\.m\.|hrs|hours)?\b|\b(\d{1,2})\s*(am|pm|a\.m\.|p\.m\.)\b",
    re.I)

DEADLINE_KW = r"(?:deadline|last date|register(?:ed)? (?:by|before)|registration(?:s)? (?:closes?|ends?|deadline|link (?:will )?(?:close|expire)s?)|apply (?:by|before)|closes? on|submit (?:by|before)|before|due)"
TEST_KW = r"(?:online (?:test|assessment)|\bOA\b|aptitude|assessment|coding (?:test|round)|written test|test (?:date|on|will)|exam)"
INTERVIEW_KW = r"(?:interview|\bPI\b|\bHR round|technical round|GD\b|group discussion)"
PPT_KW = r"(?:pre[- ]placement talk|\bPPT\b|company presentation)"


def _parse_dt(datestr: str, line: str, ref: datetime, default_time: tuple[int, int]) -> Optional[datetime]:
    has_year = bool(re.search(r"\d{4}|[/.\-]\d{2}\b", datestr))
    try:
        d = dparser.parse(datestr, dayfirst=True, fuzzy=True, default=ref.replace(
            hour=0, minute=0, second=0, microsecond=0, tzinfo=None))
    except (ValueError, OverflowError):
        return None
    hh, mm = default_time
    after = line[line.lower().find(datestr.lower()) + len(datestr):] if datestr.lower() in line.lower() else line
    tm = TIME_RE.search(after) or TIME_RE.search(line)
    if tm:
        if tm.group(1):
            hh, mm, ap = int(tm.group(1)), int(tm.group(2)), (tm.group(3) or "").lower()
        else:
            hh, mm, ap = int(tm.group(4)), 0, tm.group(5).lower()
        if ap.startswith("p") and hh < 12:
            hh += 12
        if ap.startswith("a") and hh == 12:
            hh = 0
        if hh > 23 or mm > 59:
            hh, mm = default_time
    d = d.replace(hour=hh, minute=mm)
    refn = ref.replace(tzinfo=None)
    if not has_year and d < refn - timedelta(days=60):
        d = d.replace(year=d.year + 1)
    return d


def _date_after_kw(body: str, kw: str, ref: datetime, default_time) -> Optional[datetime]:
    lines = body.splitlines()
    for i, line in enumerate(lines):
        if re.search(kw, line, re.I):
            # date on same line, or next line (tables / "Date:" on the following row)
            for cand in (line, " ".join(lines[i:i + 2])):
                m = DATE_RE.search(cand[re.search(kw, cand, re.I).start():] if re.search(kw, cand, re.I) else cand)
                if m:
                    dt = _parse_dt(m.group(0), cand, ref, default_time)
                    if dt:
                        return dt
    return None


UPDATE_RULES = [
    ("postpone", "Rescheduled"), ("reschedul", "Rescheduled"), ("extend", "Deadline extended"),
    ("result", "Results"), ("selected", "Results"), ("offer", "Results"),
    ("interview", "Interview scheduled"), ("test link", "Test link"),
    ("test", "Test scheduled"), ("assessment", "Test scheduled"), ("shortlist", "Shortlist out"),
    ("reminder", "Reminder"),
]


# Where quoted history starts in a reply/forward: Outlook "From: … Sent:" header block,
# Gmail "On … wrote:", "--- Original/Forwarded message ---", an Outlook ____ rule, or "> " quoting.
_QUOTE_START = re.compile(
    r"^(?:From:[^\n]*\n(?:[^\n]*\n){0,3}?(?:Sent|Date):"
    r"|On [^\n]{5,200}wrote:\s*$"
    r"|-{2,}\s*(?:Original Message|Forwarded message)\s*-{2,}"
    r"|_{10,}\s*$"
    r"|>)", re.M | re.I)


def split_reply(body: str) -> tuple[str, str]:
    """(newest message, quoted earlier messages). The newest part is empty for a plain forward."""
    m = _QUOTE_START.search(body)
    if not m:
        return body.strip(), ""
    return body[:m.start()].strip(), body[m.start():].strip()


def _update_type(subject: str, body: str) -> str:
    for text in (subject.lower(), body[:400].lower()):
        if re.search(r"drive|recruitment|registration|register|hiring|opening|visiting", text) and \
                not re.search(r"extend|postpone|reschedul|shortlist|result", text):
            return "New drive"
        for kw, label in UPDATE_RULES:
            if kw in text:
                return label
    return "New drive"


def extract(subject: str, body: str, sender: str, received: datetime,
            email_id: str, cfg: dict) -> Placement:
    body = body.replace("\r", "")
    p = Placement(company=_company(subject, body, cfg), subject=subject,
                  email_date=received, email_id=email_id)
    p.role = _field(body, [r"role", r"job (?:role|profile|title)", r"profile",
                           r"designation", r"position", r"post"], 120)
    p.ctc = _field(body, [r"ctc", r"package", r"salary", r"compensation",
                          r"stipend", r"remuneration"], 120)
    p.eligibility = _field(body, [r"eligibility(?: criteria)?", r"eligible (?:branches|courses|degrees|batch)",
                                  r"branches?(?: allowed)?", r"eligible (?:programs?|students)"], 200)
    p.cgpa = _field(body, [r"cgpa(?: criteria| cut[- ]?off| requirement)?", r"cpi", r"minimum cgpa",
                           r"academic criteria"], 80)
    elig = f"{p.eligibility or ''} {body[:3000]}".lower()
    if re.search(r"m\.?\s?tech", elig):
        p.for_mtech = True
    elif p.eligibility and re.search(r"b\.?\s?tech|dual degree|ug only", p.eligibility.lower()):
        p.for_mtech = False
    t = f"{subject} {body[:1500]}".lower()
    if "intern" in t and re.search(r"full[- ]?time|ppo|\bfte\b", t):
        p.opp_type = "Internship + Full Time"
    elif "intern" in t:
        p.opp_type = "Internship"
    elif "apprentice" in t:
        p.opp_type = "Apprenticeship"
    elif re.search(r"full[- ]?time|placement", t):
        p.opp_type = "Full Time"
    p.location = _field(body, [r"(?:job )?location", r"place of posting", r"work location"], 100)
    p.link = _link(body)
    p.deadline = _date_after_kw(body, DEADLINE_KW, received, (23, 59))
    p.test_date = _date_after_kw(body, TEST_KW, received, (10, 0))
    p.interview_date = _date_after_kw(body, INTERVIEW_KW, received, (10, 0))
    p.ppt_date = _date_after_kw(body, PPT_KW, received, (10, 0))
    if re.search(PPT_KW, body, re.I):
        p.ppt_link = _meeting_link(body)
    sel = _field(body, [r"selection process", r"recruitment process", r"process"], 300)
    if p.location:
        p.details.append(f"Job Location: {p.location}")
    if sel:
        p.details.append(f"Selection Process: {sel}")
    # guard against the same line matching both keyword groups
    if p.test_date and p.deadline and p.test_date == p.deadline:
        p.test_date = None
    p.update_type = _update_type(subject, body)
    return p
