# First-time setup guide

> This is the original setup guide, written when the tracker ran on a laptop. Your accounts are already set up.
> For how it runs now, see [hosting.md](hosting.md) (GitHub Actions, every 15 minutes) and [run_instruction.md](run_instruction.md).

A small app that runs on your laptop, free to run.

```
Gmail ──► local keyword filter ──► AI reads the mail ──► your Notion database
           (free, offline;            (Gemini free tier,      (one row per company,
            junk never leaves          or Ollama on your       updated, never duplicated)
            your laptop)               laptop)                        │
                                                                     ▼
                            Google Calendar  ◄── mirrors Notion's date columns
                            (pop-ups 1 day / 3 h / 30 min before + email)
```

- **Every minute** it checks Gmail, but only the mails matching your filter (default: label `placements`).
- A **local keyword filter** throws away non-placement mail first, so only real placement mails are sent to the AI.
- The **AI** gets the mail plus that company's current Notion row and returns clean fields: company, role, CTC, eligibility, location, link, registration deadline, test date, interview date, what changed, and a one-line summary.
  - The AI only *reads*. The script does the Notion writing, so columns are never invented or wiped.
  - The AI is not allowed to invent links. A link must actually appear in the mail.
  - If the AI is down or out of free quota, the built-in **rule-based reader** takes over automatically.
- **Each company page gets a dated note.** A `📩 12 Oct · Rescheduled` section is added at the bottom of the company's page, with the summary, location, selection process, link and dates. What you've written on the page is never changed.
- **Google Calendar follows Notion.** If a date is added, the event is created. If a date is changed, even by hand in Notion, the event moves. If a date is cleared, the event is removed. If you delete an event yourself, it stays deleted until that date changes again.

---

## Setup (about 20 minutes, once)

### 1. Forward college mail to Gmail and label it

- In **Outlook (college)** → Settings → Mail → **Forwarding** → forward to your Gmail.
  If forwarding is blocked, use **Rules** → "Redirect to" your Gmail.
- In **Gmail** → search `from:(yourcollege.ac.in)` → *Create filter* → **Apply the label** `placements`.
  The tool only looks at mails matching `google.gmail_query` (default `label:placements`).

### 2. Google sign-in for Gmail (read-only) and Calendar

1. Go to <https://console.cloud.google.com/> and create a project.
2. **APIs & Services → Library** → enable **Gmail API** and **Google Calendar API**.
3. **OAuth consent screen** → *External* → add your Gmail address under **Test users**.
4. **Credentials → Create credentials → OAuth client ID → Desktop app** → **Download JSON**, then save it as **`secrets/credentials.json`**.

**Events in one or more other Google accounts?** List them under `google.calendars` in `secrets/config.yaml`. For example, mail goes to `a@gmail.com` and you want events in `b@gmail.com` and `c@gmail.com`:
- add **every** address under Test users;
- add one entry per account under `google.calendars`. Use `same_as_gmail: true` for the mail account's own calendar.

The first run opens the browser once for Gmail, then once for each calendar account, and the terminal says which account to pick each time. Every account gets the same events with its own reminders. You can give an account different reminder times with `reminder_minutes`. If one account is unreachable, the others still update and it catches up on the next sync. The log's first lines show which account each calendar actually signed in as, so you can check you didn't pick the wrong one.

To add an account later, add it to the list and restart. Only the new account asks you to sign in.

The first run opens your browser to sign in. Apps in "Testing" mode need a fresh sign-in about every 7 days. To avoid that, click **Publish app** on the consent screen. It is still usable only by you.

### 3. Notion

1. <https://www.notion.so/my-integrations> → **New integration** → copy the secret.
2. Open your placement database → `•••` → **Connections** → add the integration.
3. Copy the database link.

### 4. Free AI key (Gemini)

1. Go to <https://aistudio.google.com/apikey> → **Create API key**. No card is needed for the free tier.
2. Paste the key under `ai.gemini.api_keys` in `secrets/config.yaml`. You can list several keys. If one hits its limit or is rejected, the next one is used automatically.

Free-tier limits are per minute and per day. A placement inbox stays far below them, and the tool waits 5 s between calls to stay safe. You can see your current limits in AI Studio. If one model is retired or hits its limit, the next model in `ai.gemini.models` is tried.

> **Privacy note:** Google's terms allow free-tier API prompts to be used to improve their products. Only mails that pass the local placement filter are ever sent. If you'd prefer that nothing leaves your laptop, use Ollama instead (below).

**Ollama, fully offline (optional):** install from <https://ollama.com>, run `ollama pull qwen2.5:7b` (needs about 8 GB RAM), and set `ai.provider: ollama`. It is slower and a little less accurate.

**No AI:** set `ai.provider: none` to use only the rule-based reader.

### 5. Configure

Copy `secrets/config.example.yaml` to `secrets/config.yaml`, set `notion.database_id`, and fill in `notion.token` and `ai.gemini.api_keys`, then run:

```bash
python -m tracker.main --setup-notion
```

This reads your database's columns, matches them to the tracker's fields (deadline, test date, CTC and so on), shows you the matches, and saves them in `secrets/config.yaml`. Fix any wrong match there by hand.

The tool only writes to columns it matched. Columns like *Notes* or *Remarks* are never written to. If your Status column is a Notion **Status** column, set `notion.status_map` to its option names; values that aren't valid options are skipped.

Calendar events come from the three date columns: `deadline`, `test_date` and `interview_date`.

### 6. Install and try

Needs Python 3.10+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

python -m tracker.main --setup-notion                # match your Notion columns (step 5)
python -m tracker.main --test samples/*.txt           # try the AI on sample mails (only needs the Gemini key)
python -m tracker.main --dry-run --backfill 14       # sign in; shows what it WOULD write, writes nothing
python -m tracker.main --once --backfill 30          # really process the last 30 days
python -m tracker.main                               # keep running
```

---

## Run automatically in the background

- **On GitHub, every 15 minutes, laptop off:** see [hosting.md](hosting.md).
- **On the laptop, from boot:** the systemd user service in `deploy/placement-tracker.service`; see [run_instruction.md](run_instruction.md).

Mail from the last 2 days is caught up at startup; use `--backfill N` for longer gaps.

---

## Tuning

- **Missed a drive?** Lower `filter.min_score`, or add the sender to `filter.trusted_senders`.
- **Junk got in?** Raise `min_score`, or add phrases to `ignore_keywords`. The AI also rejects mails that turn out not to be placement mails.
- **Check a tricky mail:** save it as a `.txt` file (line 1 `Subject: …`, line 2 `From: …`, then the body) and run `--test thatfile.txt`.
- **Reminder times:** `google.reminder_minutes`. **How fast Calendar picks up manual Notion edits:** `calendar_mirror_seconds`.
- `tracker.log` shows whether each mail was read by the AI (`via ai`) or the rules (`via rules`).

| File | What it is |
|---|---|
| `secrets/config.yaml` | your settings and keys (keep private) |
| `secrets/credentials.json`, `token.json` | Google sign-in (keep private) |
| `state.db` | which mails are done, and which calendar event belongs to which Notion row |
| `tracker.log` | activity log |
