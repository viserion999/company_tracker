# Running the Placement Tracker

All commands are run from the project folder:

```
cd ~/Desktop/git_folders/placement-tracker
```

## It starts by itself

The tracker is installed as a background service (`placement-tracker.service`). It:
- starts automatically whenever the laptop boots or restarts, even before you log in;
- keeps running after you close the terminal or VS Code;
- restarts itself 30 seconds after a crash, or if there's no internet yet at boot.

You don't need to start it by hand.

## Check, watch, stop

| What | Command |
|---|---|
| Is it running? | `systemctl --user status placement-tracker` |
| Watch the log live | `tail -f tracker.log` |
| Restart it (after editing `config.yaml` or the code) | `systemctl --user restart placement-tracker` |
| Stop it until the next boot | `systemctl --user stop placement-tracker` |
| Start it again | `systemctl --user start placement-tracker` |
| Turn off starting at boot | `systemctl --user disable --now placement-tracker` |
| Turn starting at boot back on | `systemctl --user enable --now ~/Desktop/git_folders/placement-tracker/placement-tracker.service` |
| Crash messages, if any | `journalctl --user -u placement-tracker -n 50` |

**Run only one copy at a time.** Two copies can add duplicate notes to Notion pages. Before running it by hand (`python3 -m tracker.main`, a `--backfill`, or `./start.sh`), stop the service. Start it again afterwards.

## How often it checks

| What | How often | Setting in `config.yaml` |
|---|---|---|
| Gmail (new `from:iiit.ac.in` mail) | every 60 seconds | `poll_seconds` |
| Calendar follows Notion | every 5 minutes, and right after a new mail is written | `calendar_mirror_seconds` |
| Notion "Stage" column | same as Calendar | |

A new placement mail reaches Notion and Calendar within about a minute. Your own edits in Notion reach the calendar within about 5 minutes.

## After the laptop was off for more than 2 days

On a normal start it only looks at the last 2 days of mail. To catch up on more, run it once with a backfill. Mails it has already processed are skipped:

```
systemctl --user stop placement-tracker
python3 -m tracker.main --backfill 7     # wait until it says "Watching Gmail", then Ctrl+C
systemctl --user start placement-tracker
```

## Other useful commands

| Command | What it does |
|---|---|
| `python3 -m tracker.main --dry-run --backfill 14` | Shows what would be written to Notion and Calendar. Writes nothing. |
| `python3 -m tracker.main --test samples/*.txt` | Runs the mail reader on the sample mails. Needs no accounts. |
| `python3 -m tracker.main --setup-notion` | Re-matches Notion columns into `config.yaml`, e.g. after adding a column. |

## Accounts

| Account | Used for |
|---|---|
| the mail account | Reading the forwarded IIITH mails (read-only) |
| the calendar account | Calendar events |
| Notion "Companies Tracker" (under IIITH) | One row per company |

**Signing in again.** Do this if you see a Google sign-in error, or after you revoke access or change your Google password:

1. Delete the token files: `rm token_*.json`
2. Stop the service (`systemctl --user stop placement-tracker`), then run `python3 -m tracker.main` in a terminal.
3. Sign in to 156 first, then 151. Press Ctrl+C, then `systemctl --user start placement-tracker`.

**Adding another calendar account.** Add it under `google: calendars:` in `config.yaml`. Then stop the service, run `python3 -m tracker.main` in a terminal, and sign in to the new account when the browser opens. Press Ctrl+C, then start the service again.

## Updating things by hand

- **Change dates in Notion, not in Google Calendar.** The calendar follows Notion; moving an event in Calendar does not update Notion.
- **To postpone a date with no new date yet,** clear that date in Notion. Its calendar event is removed within 5 minutes.
- **To get calendar events for a company,** make sure its **For Mtech** box is ticked.
- **To remove a company from your calendar,** tick its **Not Interested** box. All of its events are removed within 5 minutes. Untick it to get its upcoming events back.

## Files to keep private (never share or commit)

`config.yaml`, `credentials.json`, `token_*.json`, `state.db`
