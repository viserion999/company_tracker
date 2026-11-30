# Running the Placement Tracker

> **Now hosted on GitHub Actions** (see [hosting.md](hosting.md)); the laptop service below is turned off.
> This page is for running it on the laptop again, plus things that apply either way (updating the secret, manual edits).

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
| Restart it (after editing `secrets/config.yaml` or the code) | `systemctl --user restart placement-tracker` |
| Stop it until the next boot | `systemctl --user stop placement-tracker` |
| Start it again | `systemctl --user start placement-tracker` |
| Turn off starting at boot | `systemctl --user disable --now placement-tracker` |
| Turn starting at boot back on | `systemctl --user enable --now ~/Desktop/git_folders/company_tracker/deploy/placement-tracker.service` |
| Crash messages, if any | `journalctl --user -u placement-tracker -n 50` |

**Run only one copy at a time.** Two copies can add duplicate notes to Notion pages. Before running it by hand (`python3 -m tracker.main` or a `--backfill`), stop the service. Start it again afterwards.

## How often it checks

| What | How often | Setting in `secrets/config.yaml` |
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
| `python3 -m tracker.main --setup-notion` | Re-matches Notion columns into `secrets/config.yaml`, e.g. after adding a column. |

## Accounts

| Account | Used for |
|---|---|
| Mail account (the Gmail that college mail is forwarded to) | Reading the forwarded IIITH mails (read-only) |
| Calendar account (a second Gmail) | Calendar events |
| Notion "Companies Tracker" (under IIITH) | One row per company |

**Signing in again.** Do this if you see a Google sign-in error, or after you revoke access or change your Google password:

1. Delete the token files: `rm secrets/token_*.json`
2. Stop the service (`systemctl --user stop placement-tracker`), then run `python3 -m tracker.main` in a terminal.
3. Sign in to 156 first, then 151. Press Ctrl+C, then `systemctl --user start placement-tracker`.

**Adding another calendar account.** Add it under `google: calendars:` in `secrets/config.yaml`. Then stop the service, run `python3 -m tracker.main` in a terminal, and sign in to the new account when the browser opens. Press Ctrl+C, then start the service again.

## Updating things by hand

- **Change dates in Notion, not in Google Calendar.** The calendar follows Notion; moving an event in Calendar does not update Notion.
- **To postpone a date with no new date yet,** clear that date in Notion. Its calendar event is removed within 5 minutes.
- **To get calendar events for a company,** make sure its **For Mtech** box is ticked.
- **To remove a company from your calendar,** tick its **Not Interested** box. All of its events are removed within 5 minutes. Untick it to get its upcoming events back.
- **S.NO** is filled in only when the tracker adds a new company: the highest S.NO in the table plus 1. You can renumber rows yourself; the next new company gets one more than the highest number then in the table.

## Updating the GitHub secret (TRACKER_SECRETS)

The tracker on GitHub gets its settings and sign-ins from one repository secret, `TRACKER_SECRETS`. Update it whenever any of these change on the laptop:
- `secrets/config.yaml`, for example a new column mapping, Gmail query, calendar or key;
- `secrets/credentials.json`;
- `secrets/token_*.json`, for example after signing in again or adding a calendar account.

**1. Build the secret file** in the project folder:

```bash
(cd secrets && tar czf - config.yaml credentials.json token_*.json) | base64 -w0 > secrets/github_secret.txt
chmod 600 secrets/github_secret.txt
```

- `(cd secrets && tar czf - …)` packs the secret files in `secrets/` into one compressed archive (`.tar.gz`) and sends it to the next command.
- `base64 -w0` turns the archive into a single line of text, because a GitHub secret must be text.
- `> secrets/github_secret.txt` saves that line, and `chmod 600` makes the file readable only by you.

**2. Check what's inside** (optional). This lists the files without unpacking them:

```bash
base64 -d < secrets/github_secret.txt | tar tzv
```

**3. Paste it into GitHub.** Go to the repo → **Settings → Secrets and variables → Actions → TRACKER_SECRETS → Update secret**. Paste the **whole** single line and save.

**4. Delete the local file:**

```bash
rm secrets/github_secret.txt
```

**5. Test it** (optional): **Actions → tracker → Run workflow**, then check the run's log.

**How GitHub uses it.** The workflow's "Unpack secrets" step reverses step 1 before the tracker runs:

```bash
mkdir -p secrets
echo "$TRACKER_SECRETS" | base64 -d | tar xz -C secrets
```

**base64 is not encryption.** Anyone with `secrets/github_secret.txt` can decode it and get the Notion token, Gemini keys and Google sign-in tokens. It is in `.gitignore`, so it is never committed. Delete it after pasting. On GitHub the secret is stored encrypted and hidden in logs.

## Files to keep private (never share or commit)

Everything in `secrets/` (`config.yaml`, `credentials.json`, `token_*.json`, `github_secret.txt`), and `state.db`.
The whole `secrets/` folder is in `.gitignore`, except the template `secrets/config.example.yaml`.
