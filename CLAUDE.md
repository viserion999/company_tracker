# Placement Tracker: context for Claude

This project was built in a claude.ai chat on 12 Oct 2026. Read this before changing anything.

## What it does
A Python app, hosted on GitHub Actions (runs every 15 minutes; see Status). It can also run on the laptop, polling every 60 s:
Gmail (college Outlook mail forwarded to the user's mail Gmail account; query `label:from-iiith-mail`, the label its Gmail filter puts on all @iiit.ac.in / @*.iiit.ac.in mail, archived out of the inbox)
→ local keyword filter (`tracker/parser.py`, offline)
→ AI reads the mail (`tracker/ai.py`; replies are split with `parser.split_reply` so the newest message overrides quoted history; Gemini free tier, several API keys rotate on 429/invalid; or Ollama local/cloud; rule-based fallback)
→ upserts one row per company in the user's **Notion "Companies Tracker"** DB (`tracker/notion_sync.py`) and appends a dated "📩 update" section to the company page body; document attachments of placement mails (PDF/Word/PPT/Excel, not images) are uploaded into that section via Notion's file upload API (PDFs as inline previews; deduped per page by SHA-256; > `notion.max_upload_mb`, default 5, are only noted)
→ Google Calendar **mirrors Notion's date columns** (`tracker/calendar_sync.py`): create/move/remove events (a deadline is a zero-length event "⏰ Register by 10:00 AM: …" at the closing time; reminders count from it); user-deleted events stay deleted until the date changes; passed events are renamed "✅ …" and greyed (tracked 14 days, never created in the past); with `google.only_for_mtech: true` only rows with "For Mtech" ticked get events; ticking "Not Interested" removes all of a company's events. Multiple calendar accounts supported (`google.calendars`), each with its own OAuth token and reminders.
→ Notion "Stage" select is set from the dates (`tracker/stage.py`): Upcoming / Registration closed / Completed; written only when the computed stage changes, so manual edits stick.

## User decisions (keep these)
- Free only: Gemini free tier (`gemini-3.5-flash-lite`, then `gemini-3.8-flash`), optional Ollama. No paid APIs.
- Mail account and calendar account(s) are different Gmail accounts: mail is read from one, calendar events go to the other (more can be added). The addresses are in CLAUDE.local.md (git-ignored).
- Notion is the source of truth; Calendar follows Notion, including manual edits.
- Never overwrite user content: only mapped columns are written; existing select options only; page notes are append-only.

## Notion database (Companies Tracker, under page "IIITH")
ID in `secrets/config.yaml` and CLAUDE.local.md. Columns: Company Name (title), Role, CTC, Eligibility Criteria, CGPA Criteria (text),
For Mtech (checkbox), Type (select: Internship + Full Time / Placement / Internship / Research / Apprenticeship / Full Time),
Registration Deadline, OA Date, PPT Date, Interview Date (date), Updated Date (last edited, read-only),
Registration Link (url, mapped as `link`, shown in calendar events), Stage (select, mapped as `stage`), Not Interested (checkbox, mapped as `skip_calendar`, only the user sets it); these three were added on 12 Oct 2026.
PPT Link (url, mapped as `ppt_link`, added 13 Oct 2026): meeting link for the PPT; shown as the PPT event's location and description. The registration `link` never takes a meeting link.
S.NO (number, first column, mapped as `serial`, added 2 Nov 2026): set only when the tracker creates a row, to the highest S.NO in the DB + 1 (queried fresh each time, so the user's manual numbers count); never changed afterwards.

## Repo layout
- `tracker/` code · `samples/` test mails · `.github/workflows/tracker.yml` the hosted run
- `documents/` all docs: `hosting.md` (how it runs now), `run_instruction.md`, `limitations.md`, `setup.md` (original setup guide)
- `secrets/` git-ignored except `config.example.yaml`: `config.yaml`, `credentials.json`, `token_*.json`, `github_secret.txt`.
  The code reads config and Google files from here (`main.SECRETS`); the workflow unpacks `TRACKER_SECRETS` into it.
- `deploy/placement-tracker.service` laptop systemd service (currently disabled)
- `state.db` / `tracker.log` are created at the top level when running locally (git-ignored)

## Commands
```
python -m tracker.main --test samples/*.txt        # parser/AI on sample mails, no accounts needed
python -m tracker.main --setup-notion              # auto-match Notion columns into config.yaml
python -m tracker.main --dry-run --backfill 14     # show what would be written
python -m tracker.main                             # run forever
systemctl --user {status|restart|stop|start} placement-tracker   # laptop service (deploy/placement-tracker.service)
(cd secrets && tar czf - config.yaml credentials.json token_*.json) | base64 -w0 > secrets/github_secret.txt   # new TRACKER_SECRETS value
```
The laptop service (systemd user service, linger enabled) is **disabled** while GitHub Actions runs the tracker.
Never run two copies at once; a local run uses a local `state.db` that is not GitHub's memory (`state` branch).

## Status
- Everything is tested with mocked Gmail/Notion/Gemini/Calendar (including a copy of the real Notion schema).
- 12 Oct 2026: all accounts connected (Notion token, 3 Gemini keys, Google OAuth app in production, both sign-ins done) and running for real.
- Calendar events go to the "Placement Companies" calendar in the calendar account (shared with the user's friend), not its primary.
- Gmail query is `label:from-iiith-mail` (a Gmail filter in the mail account labels and archives all IIITH mail).
- Hosting: live on GitHub Actions since 12 Oct 2026 (`.github/workflows/tracker.yml`, repo
  github.com/viserion999/company_tracker, made **public** in Dec 2026 for unlimited free minutes). Secrets come from the `TRACKER_SECRETS` secret (base64 tar.gz of config.yaml,
  credentials.json, token_*.json); memory lives on the `state` branch as `state.db.enc` (AES-256, passphrase in the
  `STATE_KEY` secret and `secrets/state_key.txt`; one commit, force-pushed each run).
- Public repo rules: never commit personal data (email addresses, Notion IDs, real mail text or links; samples must be
  made up). Run logs are public, so the workflow sets `TRACKER_PUBLIC_LOG=1`: console shows only warnings/errors with
  values hidden (`main.PublicFormatter`). Commits use the GitHub no-reply email.
  GitHub's cron schedule never fired for this repo, so the workflow is `workflow_dispatch` only and is started
  every 15 minutes by the user's Google Apps Script time trigger ("tracker trigger", GH_TOKEN in script properties).
  The user has no card, so no cloud VM. The user's other repos also use Actions; private-repo minutes are shared. Only one copy may run: laptop service off while Actions is on (see documents/hosting.md).
- Secrets live in `secrets/` (config.yaml, credentials.json, token_*.json); never commit them (see .gitignore).
  After changing any of them, the user must rebuild `secrets/github_secret.txt` and update TRACKER_SECRETS on GitHub.
