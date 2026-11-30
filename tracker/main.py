"""Placement tracker.

  Gmail ──► local keyword filter ──► AI (free Gemini / local Ollama) reads it ──► Notion row
                                         └── rule-based parser if AI unavailable
  Notion date columns ──► Google Calendar (created / moved / removed to match Notion)

  python -m tracker.main                  run forever
  python -m tracker.main --once           single pass, then exit
  python -m tracker.main --dry-run        show what would happen, write nothing
  python -m tracker.main --backfill 30    also process the last 30 days of mail
  python -m tracker.main --setup-notion   match your Notion columns automatically
  python -m tracker.main --test FILE...   try the reader on saved .txt/.eml files
                                          (uses the AI if configured; no Gmail/Notion needed)
"""
from __future__ import annotations

import argparse
import email
import json
import logging
import os
import sys
import time
from datetime import datetime
from email import policy
from logging.handlers import RotatingFileHandler

import yaml

from .ai import AIReader
from .parser import extract, is_placement, placement_score

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRETS = os.path.join(HERE, "secrets")  # config.yaml, credentials.json, token_*.json (git-ignored)
log = logging.getLogger("tracker")


class PublicFormatter(logging.Formatter):
    """For a public console (GitHub Actions log): keeps the message's fixed text but hides its
    values (company names, subjects, file names) and shows only the error type, not its text."""

    def format(self, record):
        msg = str(record.msg)
        if record.args:
            n = len(record.args) if isinstance(record.args, tuple) else 1
            try:
                msg = msg % (("[hidden]",) * n)
            except (TypeError, ValueError):
                msg += " [details hidden]"
        if record.exc_info and record.exc_info[0]:
            msg += f" ({record.exc_info[0].__name__}; details hidden)"
        line = f"{record.module}:{record.lineno}"
        return f"{self.formatTime(record, '%Y-%m-%d %H:%M:%S')}  {record.levelname:<7} {msg}  [{line}]"


def setup_logging():
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    # TRACKER_PUBLIC_LOG=1 (set by the GitHub workflow; the repo is public, so its logs are too):
    # the console shows only warnings/errors, with names and subjects hidden. tracker.log keeps full detail.
    if os.environ.get("TRACKER_PUBLIC_LOG") == "1":
        sh.setLevel(logging.WARNING)
        sh.setFormatter(PublicFormatter())
    fh = RotatingFileHandler(os.path.join(HERE, "tracker.log"), maxBytes=1_000_000, backupCount=2)
    fh.setFormatter(fmt)
    root.handlers = [sh, fh]
    logging.getLogger("googleapiclient").setLevel(logging.WARNING)


def load_config(path):
    if not os.path.exists(path):
        raise SystemExit(f"{path} not found. Copy secrets/config.example.yaml to secrets/config.yaml and fill it in.")
    with open(path) as f:
        return yaml.safe_load(f)


DOC_EXT = (".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".odt", ".rtf")


def job_files(gmail, msg, cfg) -> list[dict]:
    """Document attachments (JD etc.) of a placement mail. Images (logos, signatures, pasted pictures) are skipped.
    Files over notion.max_upload_mb (Notion free plan: 5 MB) are listed without data."""
    limit = cfg.get("notion", {}).get("max_upload_mb", 5) * 1024 * 1024
    out = []
    for a in msg.get("attachments", []):
        if not a["filename"].lower().endswith(DOC_EXT):
            continue
        f = {"filename": a["filename"], "mime": a["mime"], "size": a["size"], "data": None}
        if a["size"] <= limit:
            try:
                f["data"] = gmail.attachment(msg["id"], a)
            except Exception as e:
                log.warning("Couldn't download attachment %s: %s", a["filename"], str(e)[:150])
        out.append(f)
    return out


def read_mail(msg, cfg, ai: AIReader, notion=None):
    """Filter + extract. Returns a Placement or None."""
    fcfg = cfg["filter"]
    if not is_placement(msg["subject"], msg["body"], msg["sender"], fcfg):
        return None
    rules = extract(msg["subject"], msg["body"], msg["sender"], msg["received"], msg["id"], fcfg)
    if not ai.enabled:
        return rules
    known, row = [], {}
    if notion:
        known = notion.titles()
        match = notion.match_title(rules.company)
        if match:
            row = notion.row(match)
    try:
        p = ai.read(msg["subject"], msg["body"], msg["sender"], msg["received"], msg["id"], known, row)
        if p is None:
            log.info("AI: not a placement mail, skipped: %s", msg["subject"][:80])
            return None
        p.link = p.link or rules.link
        p.ppt_link = p.ppt_link or rules.ppt_link
        p.extra["via"] = "ai"
        return p
    except Exception as e:
        log.warning("AI unavailable (%s); using rule-based reading", str(e)[:200])
        rules.extra["via"] = "rules"
        return rules


def run_test(files, cfg):
    ai = AIReader(cfg.get("ai"))
    for fp in files:
        raw = open(fp, encoding="utf-8", errors="replace").read()
        if fp.endswith(".eml"):
            m = email.message_from_string(raw, policy=policy.default)
            subject, sender = m["subject"] or "", m["from"] or ""
            part = m.get_body(preferencelist=("plain", "html"))
            body = part.get_content() if part else ""
        else:  # .txt: "Subject: ..." line, optional "From: ..." line, then body
            lines = raw.splitlines()
            subject = lines[0].removeprefix("Subject:").strip()
            sender = lines[1].removeprefix("From:").strip() if lines[1:2] and lines[1].startswith("From:") else ""
            body = "\n".join(lines[2 if sender else 1:])
        msg = {"id": fp, "subject": subject, "sender": sender, "body": body,
               "received": datetime.now().astimezone()}
        score = placement_score(subject, body, sender, cfg["filter"])
        p = read_mail(msg, cfg, ai)
        print(f"\n=== {os.path.basename(fp)}  (filter score {score})  ->  "
              f"{'PLACEMENT via ' + p.extra.get('via', 'rules') if p else 'skipped'}")
        if p:
            print(json.dumps({k: v for k, v in p.to_dict().items()
                              if v and k not in ("email_id", "email_date")}, indent=2, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description="Placement mail tracker")
    ap.add_argument("--config", default=os.path.join(SECRETS, "config.yaml"))
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--backfill", type=int, default=0, help="days of older mail to process on this run")
    ap.add_argument("--test", nargs="+", metavar="FILE")
    ap.add_argument("--setup-notion", action="store_true",
                    help="read your Notion columns and fill notion.columns in config.yaml")
    a = ap.parse_args()
    setup_logging()
    cfg = load_config(a.config)

    if a.test:
        return run_test(a.test, cfg)
    if a.setup_notion:
        from .setup_notion import run
        return run(cfg, a.config)

    from .calendar_sync import CalendarMirror
    from .gmail_source import GmailSource
    from .google_auth import get_all
    from .notion_sync import NotionSync
    from .stage import update_stages
    from .state import State

    if not cfg.get("notion", {}).get("token"):
        raise SystemExit("Fill in notion.token and notion.database_id in config.yaml first.")
    state = State(os.path.join(HERE, "state.db"))
    g = cfg["google"]
    gmail_creds, cal_accounts = get_all(g, SECRETS)
    gmail = GmailSource(gmail_creds, g.get("gmail_query", ""))
    notion = NotionSync(cfg["notion"], state)
    mirrors = [CalendarMirror(creds, g, cfg["notion"].get("columns", {}), state, label, acct)
               for label, creds, acct in cal_accounts] if g.get("calendar", True) else []
    for m in mirrors:
        log.info("Calendar%s: %s (calendar %s)", m._tag(), m.account(), m.cal)
    ai = AIReader(cfg.get("ai"))
    log.info("AI reader: %s", ai.provider if ai.enabled else "off (rule-based only)")

    window = max(a.backfill, 2)
    interval = cfg.get("poll_seconds", 60)
    mirror_every = cfg.get("calendar_mirror_seconds", 300)
    last_mirror = 0.0
    log.info("Watching Gmail every %ss (query: %r); Calendar follows Notion every %ss",
             interval, gmail.query, mirror_every)
    while True:
        wrote = False
        try:
            for msg in gmail.iter_new(window, state.seen):
                try:
                    p = read_mail(msg, cfg, ai, notion)
                    if p:
                        p.files = job_files(gmail, msg, cfg)
                        if p.company != "Unknown company" and not a.dry_run:
                            p.company = notion.match_title(p.company) or state.canonical(p.company)
                        log.info("Placement mail (%s): %s | %s deadline=%s test=%s interview=%s",
                                 p.extra.get("via", "rules"), msg["subject"][:60], p.company,
                                 p.deadline, p.test_date, p.interview_date)
                        notion.upsert(p, a.dry_run)
                        wrote = True
                    if not a.dry_run:
                        state.mark_seen(msg["id"], bool(p))
                except Exception:
                    log.exception("Failed on mail %r; will retry next cycle", msg.get("subject"))
        except Exception:
            log.exception("Mail check failed (network?); retrying in %ss", interval)

        if (mirrors or notion.cols.get("stage")) and (wrote or time.time() - last_mirror >= mirror_every):
            try:
                pages = notion.all_pages()
                try:
                    update_stages(notion, pages, a.dry_run)
                except Exception:
                    log.exception("Notion Stage update failed; retrying later")
                for m in mirrors:  # one account failing never blocks the others
                    try:
                        m.sync(pages, notion.title_col, a.dry_run)
                    except Exception:
                        log.exception("Calendar%s sync failed; retrying later", m._tag())
                last_mirror = time.time()
            except Exception:
                log.exception("Couldn't read Notion for calendar sync; retrying later")

        if a.once or a.dry_run:
            break
        window = 2
        time.sleep(interval)


if __name__ == "__main__":
    main()
