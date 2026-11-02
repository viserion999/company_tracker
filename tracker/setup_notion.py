"""`python -m tracker.main --setup-notion`

Reads your Notion database's columns, matches them to the tracker's fields by name and
type, shows the result, and writes it into config.yaml (notion.columns). Run it again
any time you add or rename columns.
"""
from __future__ import annotations

import re

# field -> (allowed Notion types, name hints in priority order)
TEXT = ("rich_text", "select", "multi_select")
FIELDS = {
    "role": (TEXT + ("title",), ["role", "position", "profile", "designation", "job title", "job"]),
    "ctc": (TEXT + ("number",), ["ctc", "package", "salary", "stipend", "compensation", "lpa", "pay"]),
    "eligibility": (TEXT, ["eligibility", "eligible", "branch", "programs"]),
    "cgpa": (TEXT + ("number",), ["cgpa", "cpi", "gpa", "cut off", "cutoff", "academic"]),
    "for_mtech": (("checkbox",), ["mtech", "m tech", "for mtech", "pg"]),
    "type": (("select", "multi_select"), ["type", "opportunity type", "category", "job type"]),
    "location": (TEXT, ["location", "place", "city", "posting"]),
    "link": (("url", "rich_text"), ["registration link", "apply link", "link", "url", "form", "portal"]),
    "ppt_link": (("url", "rich_text"), ["ppt link", "meeting link", "talk link", "join link"]),
    "deadline": (("date",), ["registration deadline", "deadline", "last date", "register by", "registration",
                             "apply by", "due"]),
    "test_date": (("date",), ["test", "oa", "assessment", "exam", "aptitude", "coding round"]),
    "ppt_date": (("date",), ["ppt", "pre placement talk", "presentation"]),
    "interview_date": (("date",), ["interview", "gd", "hr round"]),
    "email_date": (("date",), ["last mail", "mail date", "email date", "received", "mail received"]),
    # never your own Notes/Remarks: these two columns are overwritten by every new mail
    "latest_update": (("rich_text",), ["latest update", "last update", "update"]),
    "summary": (("rich_text",), ["summary", "ai summary", "action needed", "next step"]),
    "status": (("status", "select"), ["status", "progress", "state"]),
    # filled from the dates (Upcoming / Registration closed / Completed), not from mails
    "stage": (("select", "status"), ["stage"]),
    # your own checkbox: ticked -> no calendar events for that company
    "skip_calendar": (("checkbox",), ["not interested", "skip calendar", "hide from calendar"]),
    # numbered by the tracker when it adds a row: highest existing number + 1
    "serial": (("number",), ["s no", "sno", "sr no", "serial no", "serial number", "serial"]),
}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", s.lower()).strip()


def auto_map(schema: dict) -> dict:
    """schema: {column name: {"type": ...}} -> {field: column name or None}"""
    used, out = set(), {}
    for field, (types, hints) in FIELDS.items():
        best = None
        for rank, hint in enumerate(hints):
            for col, p in schema.items():
                if col in used or p["type"] not in types or p["type"] == "title" and field != "role":
                    continue
                n = _norm(col)
                if n == hint or re.search(rf"\b{re.escape(hint)}\b", n):
                    score = (rank, 0 if n == hint else 1, len(n))
                    if best is None or score < best[0]:
                        best = (score, col)
            if best:
                break
        out[field] = best[1] if best else None
        if best:
            used.add(best[1])
    if out.get("role") and schema[out["role"]]["type"] == "title":
        out["role"] = None  # the title column is always the company
    return out


def write_config(path: str, database_id: str, mapping: dict):
    text = open(path, encoding="utf-8").read()
    text = re.sub(r'(?m)^(\s*database_id:\s*).*$', lambda m: f'{m.group(1)}"{database_id}"', text, count=1)
    block = "  columns:\n" + "".join(
        f"    {f}: {_yaml_str(c)}\n" if c else f"    # {f}:   (no matching column)\n" for f, c in mapping.items())
    text, n = re.subn(r"(?m)^  columns:\n(?:(?:    .*|\s*#.*)?\n)*?(?=^  \S|^\S|\Z)", block, text, count=1)
    if not n:
        raise SystemExit("Couldn't find the notion.columns block in config.yaml; edit it by hand.")
    open(path, "w", encoding="utf-8").write(text)


def _yaml_str(s: str) -> str:
    return f'"{s}"' if re.search(r"[:#\-\[\]{}&*!|>'\"%@`,]|^\s|\s$", s) else s


def run(cfg: dict, config_path: str):
    from .notion_sync import NotionSync

    class _NoState:
        def page(self, k): return None
        def set_page(self, k, v): pass

    ncfg = dict(cfg["notion"], columns={})
    n = NotionSync(ncfg, _NoState())
    schema = n.schema
    print(f"\nYour database has {len(schema)} columns:")
    for col, p in schema.items():
        print(f"   - {col}  ({p['type']})" + ("   <- company name" if p["type"] == "title" else ""))
    mapping = auto_map(schema)
    print("\nMatched to tracker fields:")
    for f, c in mapping.items():
        print(f"   {f:15} -> {c or '(none — not filled)'}")
    status_col = mapping.get("status")
    if status_col and schema[status_col]["type"] == "status":
        opts = [o["name"] for o in schema[status_col]["status"]["options"]]
        print(f"\n'{status_col}' is a Notion Status column with options {opts}.\n"
              "   Edit notion.status_map in config.yaml so each mail type maps to one of these.")
    if not mapping.get("latest_update") and not mapping.get("summary"):
        print("\nTip: add a Text column called 'Latest Update' (and optionally 'Summary') so each new mail's"
              " one-line summary shows in Notion. Your own Notes columns are never touched.")
    missing = [f for f in ("deadline", "test_date") if not mapping.get(f)]
    if missing:
        print(f"\nNo date column found for {missing}. Calendar reminders need date columns — "
              "add e.g. 'Registration Deadline' and 'Test Date' (type Date) in Notion, then run this again.")
    write_config(config_path, n.db_id, mapping)
    print(f"\nSaved to {config_path}. Fix any wrong match there by hand, then run --dry-run.")
