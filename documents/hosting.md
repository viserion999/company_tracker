# Hosting on GitHub Actions (free, no card)

The tracker runs **every 15 minutes on GitHub's servers**, so the laptop can be off.
Repo: <https://github.com/viserion999/company_tracker> (**public**, so Actions minutes are free and unlimited).

## How it works

- **A Google Apps Script trigger starts it every 15 minutes** by pressing "Run workflow" through GitHub's API (see "The 15-minute trigger" below). GitHub's own cron schedule didn't run reliably for this repo, so the workflow has no `schedule:`. Each run of `.github/workflows/tracker.yml`:
  1. installs Python and the requirements;
  2. unpacks your secrets (config, Google client, sign-in tokens) from the `TRACKER_SECRETS` secret;
  3. restores the tracker's memory from the `state` branch (`state.db.enc`, decrypted with the `STATE_KEY` secret);
  4. runs `python -m tracker.main --once`, which checks mail and updates Notion, Calendar and Stage once;
  5. encrypts `state.db` and saves it back to the `state` branch. That branch holds a single commit, overwritten after each run.
- Cost: nothing. Public repos have unlimited free Actions minutes. (As a private repo it used up the 2,000 free minutes a month.)
- **Public repo, so:** the code, the docs, the `state` branch and every run's log can be read by anyone.
  - The memory on the `state` branch is encrypted (AES-256); without `STATE_KEY` it's unreadable.
  - The workflow sets `TRACKER_PUBLIC_LOG=1`: the run log shows only warnings and errors, with company names,
    subjects and error text replaced by `[hidden]`. To see the details, run the tracker on the laptop.
  - Never commit personal data: email addresses, Notion IDs, real mails or their links (samples must be made up).
    Private notes go in `CLAUDE.local.md` (git-ignored).
- Secrets are never in the code. Everything in `secrets/` (except the template `config.example.yaml`) and `state.db` are in `.gitignore`. On GitHub the secret is unpacked into `secrets/` at the start of each run.

## One-time setup

1. **Add the secrets.** In the repo, open **Settings → Secrets and variables → Actions → New repository secret**.
   - Name `TRACKER_SECRETS`, value: the whole content of `secrets/github_secret.txt`. It's one long line; copy all of it.
     After saving it, delete the local file: `rm secrets/github_secret.txt`
   - Name `STATE_KEY`, value: the content of `secrets/state_key.txt` (made with `openssl rand -base64 32`).
     Keep that file: without it the saved memory can't be read. If it's lost, make a new key; the next run then
     starts with empty memory (copy a decrypted `state.db` to the `state` branch first to avoid duplicates).
2. **Push the code and the memory** from the project folder:
   ```
   git push -u origin main state
   ```
   GitHub asks for your username and a **personal access token**; passwords don't work. To create one: GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate. Set Repository access to **only company_tracker**, and under Permissions give **Contents: Read and write** and **Workflows: Read and write**.
3. **Turn the laptop tracker off,** so only one copy runs:
   ```
   systemctl --user disable --now placement-tracker
   ```
4. **First run.** In the repo, open **Actions → tracker → Run workflow**. Open the run to see its log. It should end with "Watching Gmail …" and no errors.

## Day to day

- **See what it did:** open the repo's **Actions** tab. Each run has its log.
- **Run it now** instead of waiting for the next run: **Actions → tracker → Run workflow**.
- **Change a setting** in `secrets/config.yaml`: edit it on the laptop, rebuild the secret, and replace `TRACKER_SECRETS` with the new value:
  ```
  (cd secrets && tar czf - config.yaml credentials.json token_*.json) | base64 -w0 > secrets/github_secret.txt
  ```
- **Change the code:** commit and `git push`. The next run uses the new code.
- **Pause it:** in Apps Script, delete the trigger (⏰ Triggers). Add it again to resume. Don't disable the workflow on GitHub instead: the trigger would then fail every 15 minutes, and Google would email you each time.

## If a run fails

| Message in the log | What to do |
|---|---|
| `Add the TRACKER_SECRETS repository secret` | Do setup step 1. |
| `Google sign-in missing or expired` | On the laptop, delete `secrets/token_*.json` and run `python3 -m tracker.main`. Sign in to 156, then 151, then press Ctrl+C. Rebuild the secret (see "Change a setting") and update `TRACKER_SECRETS`. |
| `Couldn't reach the state branch` | A temporary GitHub problem. The run stopped on purpose so it wouldn't create duplicates. The next run normally works. |
| `Notion … 401` | The Notion token changed or was removed. Put the new token in `secrets/config.yaml` and rebuild the secret. |

GitHub emails you when a run fails. Google emails you if the Apps Script trigger itself fails, for example when the GitHub token has expired.

## Going back to the laptop

1. Delete the Apps Script trigger (see "Pause it" above).
2. Copy the latest memory to the laptop and decrypt it, so nothing is processed twice:
   ```
   git fetch origin state && git show origin/state:state.db.enc \
     | STATE_KEY=$(cat secrets/state_key.txt) openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:STATE_KEY > state.db
   ```
3. Turn the laptop service back on: `systemctl --user enable --now ~/Desktop/git_folders/company_tracker/deploy/placement-tracker.service`

## The 15-minute trigger (Google Apps Script)

A small Apps Script project, **"tracker trigger"** at script.google.com, calls GitHub every 15 minutes to start the workflow.

- **Code:** one function, `triggerTracker()`, that POSTs `{"ref":"main"}` to
  `https://api.github.com/repos/viserion999/company_tracker/actions/workflows/tracker.yml/dispatches`.
  It throws an error unless GitHub answers 204, so Google emails you if it fails.
- **GitHub token:** stored in **Project Settings → Script properties** as `GH_TOKEN`, not in the code. It is a fine-grained token for **company_tracker** only, with **Actions: Read and write**.
- **Schedule:** ⏰ **Triggers** → `triggerTracker`, Time-driven, **Minutes timer → Every 15 minutes**. Google keeps a fixed offset (in practice :04, :19, :34, :49).
  Free: the repo is public, so Actions minutes are unlimited. (As a private repo, 15-minute runs used up the free minutes.)
- **When the GitHub token expires,** Google's failure emails start. Create a new token with the same settings and replace `GH_TOKEN`.

**Alternative: cron-job.org** (free, no card, exact minute). Create a cronjob with:
- the URL above, method **POST**, body `{"ref":"main"}`;
- headers `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28` and `User-Agent: cron-job.org`.

Use only one trigger at a time. Two triggers would start twice as many runs (the concurrency setting queues them, but it is wasted work).

## Limitations of 15-minute runs

- A new mail can take **up to about 15–20 minutes** (trigger interval plus a minute or so for the run) to reach Notion and Calendar. If a deadline is less than that after the mail arrives, the calendar event may come too late.
- Your own edits in Notion (dates, For Mtech, Not Interested) also reach the calendar at the next run, within 15 minutes.
- Calendar reminders are not affected. They come from Google Calendar itself.
