# Placement Tracker: context for Claude

This project was built in a claude.ai chat on 12 Oct 2026. Read this before changing anything.

## What it does
A local Python app (runs on the user's laptop, polls every 60 s):
Gmail (college Outlook mail forwarded to the mail account; query `label:from-iiith-mail`, the label its Gmail filter puts on all @iiit.ac.in / @*.iiit.ac.in mail, archived out of the inbox)
→ local keyword filter (`tracker/parser.py`, offline)
→ AI reads the mail (`tracker/ai.py`; replies are split with `parser.split_reply` so the newest message overrides quoted history; Gemini free tier, several API keys rotate on 429/invalid; or Ollama local/cloud; rule-based fallback)
→ upserts one row per company in the user's **Notion "Companies Tracker"** DB (`tracker/notion_sync.py`) and appends a dated "📩 update" section to the company page body
→ Google Calendar **mirrors Notion's date columns** (`tracker/calendar_sync.py`): create/move/remove events (a deadline is a zero-length event "⏰ Register by 10:00 AM: …" at the closing time; reminders count from it); user-deleted events stay deleted until the date changes; passed events are renamed "✅ …" and greyed (tracked 14 days, never created in the past); with `google.only_for_mtech: true` only rows with "For Mtech" ticked get events; ticking "Not Interested" removes all of a company's events. Multiple calendar accounts supported (`google.calendars`), each with its own OAuth token and reminders.
→ Notion "Stage" select is set from the dates (`tracker/stage.py`): Upcoming / Registration closed / Completed; written only when the computed stage changes, so manual edits stick.

## User decisions (keep these)
- Free only: Gemini free tier (`gemini-3.5-flash-lite`, then `gemini-3.8-flash`), optional Ollama. No paid APIs.
- Mail account and calendar account(s) are different Gmail accounts: mail is read from the mail account, calendar events go to the calendar account (more can be added).
- Notion is the source of truth; Calendar follows Notion, including manual edits.
- Never overwrite user content: only mapped columns are written; existing select options only; page notes are append-only.

## Notion database (Companies Tracker, under page "IIITH")
ID `(Notion DB ID)`. Columns: Company Name (title), Role, CTC, Eligibility Criteria, CGPA Criteria (text),
For Mtech (checkbox), Type (select: Internship + Full Time / Placement / Internship / Research / Apprenticeship / Full Time),
Registration Deadline, OA Date, PPT Date, Interview Date (date), Updated Date (last edited, read-only),
Registration Link (url, mapped as `link`, shown in calendar events), Stage (select, mapped as `stage`), Not Interested (checkbox, mapped as `skip_calendar`, only the user sets it); these three were added on 12 Oct 2026.
PPT Link (url, mapped as `ppt_link`, added 13 Oct 2026): meeting link for the PPT; shown as the PPT event's location and description. The registration `link` never takes a meeting link.

## Commands
```
python -m tracker.main --test samples/*.txt        # parser/AI on sample mails, no accounts needed
python -m tracker.main --setup-notion              # auto-match Notion columns into config.yaml
python -m tracker.main --dry-run --backfill 14     # show what would be written
python -m tracker.main                             # run forever
systemctl --user {status|restart|stop|start} placement-tracker   # installed service (placement-tracker.service)
```
The tracker runs as a systemd **user** service with linger enabled (starts at boot). Stop it before any manual run so
two copies never run at once.

## Status
- Everything is tested with mocked Gmail/Notion/Gemini/Calendar (including a copy of the real Notion schema).
- 12 Oct 2026: all accounts connected (Notion token, 3 Gemini keys, Google OAuth app in production, both sign-ins done). `--dry-run --backfill 14` works against the real accounts. Not yet run for real (writing).
- Hosting: live on GitHub Actions since 12 Oct 2026 (`.github/workflows/tracker.yml`, private repo
  github.com/viserion999/company_tracker). Secrets come from the `TRACKER_SECRETS` secret (base64 tar.gz of config.yaml,
  credentials.json, token_*.json); memory `state.db` lives on the `state` branch (one commit, force-pushed each run).
  GitHub's cron schedule never fired for this repo, so the workflow is `workflow_dispatch` only and is started
  hourly by the user's Google Apps Script time trigger ("tracker trigger", GH_TOKEN in script properties).
  The user has no card, so no cloud VM. The user's other repos also use Actions; private-repo minutes are shared. Only one copy may run: laptop service off while Actions is on (see hosting.md).
- Secrets live in config.yaml, credentials.json and token*.json; never commit them (see .gitignore).
