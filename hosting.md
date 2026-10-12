# Hosting on GitHub Actions (free, no card)

The tracker runs **once an hour on GitHub's servers**, so the laptop can be off.
Repo: <https://github.com/viserion999/company_tracker> (private).

## How it works

- `.github/workflows/tracker.yml` runs every hour at about :37. GitHub may start it a few minutes late, and sometimes skips a run when it is busy; see "Backup trigger" below. Each run:
  1. installs Python and the requirements;
  2. unpacks your secrets (config, Google client, sign-in tokens) from the `TRACKER_SECRETS` secret;
  3. restores the tracker's memory (`state.db`) from the `state` branch;
  4. runs `python -m tracker.main --once`, which checks mail and updates Notion, Calendar and Stage once;
  5. saves `state.db` back to the `state` branch. That branch holds a single commit, overwritten after each run.
- Cost: about 1 minute per run, roughly 720 minutes a month. The free plan for private repos includes 2,000.
- Secrets are never in the code. `config.yaml`, `credentials.json`, `token_*.json`, `state.db` and `github_secret.txt` are in `.gitignore`.

## One-time setup

1. **Add the secret.**
   - In the repo, open **Settings → Secrets and variables → Actions → New repository secret**.
   - Name: `TRACKER_SECRETS`
   - Value: the whole content of `github_secret.txt` from the project folder. It's one long line; copy all of it.
   - After saving it, delete the local file: `rm github_secret.txt`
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

- **See what it did:** open the repo's **Actions** tab. Each hourly run has its log.
- **Run it now** instead of waiting for the next hour: **Actions → tracker → Run workflow**.
- **Change a setting** in `config.yaml`: edit it on the laptop, rebuild the secret, and replace `TRACKER_SECRETS` with the new value:
  ```
  tar czf - config.yaml credentials.json token_*.json | base64 -w0 > github_secret.txt
  ```
- **Change the code:** commit and `git push`. The next run uses the new code.
- **Pause it:** **Actions → tracker → ⋯ → Disable workflow**. Enable it the same way.

## If a run fails

| Message in the log | What to do |
|---|---|
| `Add the TRACKER_SECRETS repository secret` | Do setup step 1. |
| `Google sign-in missing or expired` | On the laptop, delete `token_*.json` and run `python3 -m tracker.main`. Sign in to 156, then 151, then press Ctrl+C. Rebuild the secret (see "Change a setting") and update `TRACKER_SECRETS`. |
| `Couldn't reach the state branch` | A temporary GitHub problem. The run stopped on purpose so it wouldn't create duplicates. The next run normally works. |
| `Notion … 401` | The Notion token changed or was removed. Put the new token in `config.yaml` and rebuild the secret. |

GitHub emails you when a scheduled run fails.

## Going back to the laptop

1. Disable the workflow (see "Pause it" above).
2. Copy the latest memory to the laptop, so nothing is processed twice:
   ```
   git fetch origin state && git show origin/state:state.db > state.db
   ```
3. Turn the laptop service back on: `systemctl --user enable --now ~/Desktop/git_folders/placement-tracker/placement-tracker.service`

## Backup trigger: cron-job.org (free, no card)

Use this if the **Actions** tab shows no "Scheduled" runs for a few hours. GitHub's own scheduler sometimes skips runs. With this backup, cron-job.org presses "Run workflow" for you every hour. Runs never overlap, and an extra run does no harm.

1. **Create a GitHub token for it.** GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate:
   - Repository access: **only company_tracker**
   - Permissions: **Actions: Read and write** (nothing else)
   - Expiration: the longest offered. Set a reminder to renew it.
2. **Create the job.** Sign up at **cron-job.org** (free), then **Create cronjob**:
   - URL: `https://api.github.com/repos/viserion999/company_tracker/actions/workflows/tracker.yml/dispatches`
   - Schedule: every hour, at minute 37
   - **Advanced** tab:
     - Request method: **POST**
     - Request body: `{"ref":"main"}`
     - Headers:
       - `Authorization: Bearer <the token from step 1>`
       - `Accept: application/vnd.github+json`
       - `X-GitHub-Api-Version: 2022-11-28`
       - `User-Agent: cron-job.org`
3. **Test it.** Click **Test run**. It should return status **204**, and a new "tracker" run appears in the Actions tab.

If both GitHub's schedule and cron-job.org work, you get two runs an hour. That's fine: about 1,440 of the 2,000 free minutes a month. To keep it to one, remove the `schedule:` lines from the workflow.

## Limitations of hourly runs

- A new mail can take **up to about an hour**, sometimes a bit more, to reach Notion and Calendar. If a deadline is less than an hour after the mail arrives, the calendar event may come too late.
- Your own edits in Notion (dates, For Mtech, Not Interested) also reach the calendar at the next hourly run.
- Calendar reminders are not affected. They come from Google Calendar itself.
