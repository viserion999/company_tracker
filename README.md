# Placement Tracker

Reads IIITH placement mails, keeps the **Notion "Companies Tracker"** up to date, and mirrors its dates to a shared
**Google Calendar** ("Placement Companies"). Free to run. Hosted on **GitHub Actions**, every 15 minutes.

```
Gmail (label "From IIITH MAIL") ──► keyword filter ──► AI (Gemini, free) ──► Notion: one row per company
                                                                                  │
                         Google Calendar "Placement Companies" ◄── follows Notion's dates
```

## What it does

- **Notion:** one row per company. Role, CTC, eligibility, CGPA, For Mtech, Type, dates, Registration Link,
  PPT Link and **Stage** (Upcoming → Registration closed → Completed) are filled in from mails. A dated note is added to the company's page.
- **Calendar:**
  - Registration events are shown as "⏰ Register by <time>"; there are also 📢 PPT (with join link), 📝 OA and 🧑‍💼 Interview events.
  - Only companies open to **MTech** get events; ticking **Not Interested** removes a company's events.
  - Events that have passed are marked ✅ and greyed out.
- **Replies are read correctly:** a correction in a reply overrides the quoted older mail.

## Documents

| Document | What's in it |
|---|---|
| [documents/hosting.md](documents/hosting.md) | **How it runs now** (GitHub Actions + 15-minute Apps Script trigger), day-to-day use, fixing failed runs |
| [documents/run_instruction.md](documents/run_instruction.md) | Updating the GitHub secret, manual edits in Notion, running on the laptop |
| [documents/limitations.md](documents/limitations.md) | What it can't do, and what to watch for |
| [documents/setup.md](documents/setup.md) | Original first-time setup guide (Google Cloud, Notion, Gemini) |

## Layout

| Path | What it is |
|---|---|
| `tracker/` | the code |
| `.github/workflows/tracker.yml` | the 15-minute run on GitHub |
| `secrets/` | private files: `config.yaml`, `credentials.json`, `token_*.json`. Git-ignored, except the template `config.example.yaml` |
| `deploy/placement-tracker.service` | laptop background service (off while GitHub runs it) |
| `samples/` | example mails for `python -m tracker.main --test samples/*.txt` |
