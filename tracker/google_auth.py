"""Google sign-in for Gmail (read-only) and Calendar (events).

Same account for both  -> one sign-in, saved in token.json.
Different account      -> two sign-ins (google.separate_calendar_account: true).
Several calendars      -> google.calendars list; one sign-in per calendar account.
"""
from __future__ import annotations

import os
import re

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

GMAIL = "https://www.googleapis.com/auth/gmail.readonly"
CALENDAR = "https://www.googleapis.com/auth/calendar.events"
SCOPES = [GMAIL, CALENDAR]


def get_credentials(client_secret_path: str, token_path: str, scopes=SCOPES, who: str = "") -> Credentials:
    creds = None
    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, scopes)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception:
            creds = None
    if not creds or not creds.valid:
        if os.environ.get("CI"):  # GitHub Actions has no browser to sign in with
            raise SystemExit(
                f"Google sign-in missing or expired ({os.path.basename(token_path)}). Sign in on the laptop "
                "(python -m tracker.main), then update the TRACKER_SECRETS secret (see documents/run_instruction.md).")
        if not os.path.exists(client_secret_path):
            raise SystemExit(
                f"Missing {client_secret_path}. Download the OAuth client JSON from "
                "Google Cloud Console (see README, step 2).")
        if who:
            print(f"\n>>> A browser window will open. Sign in with the account {who}.\n")
        flow = InstalledAppFlow.from_client_secrets_file(client_secret_path, scopes)
        creds = flow.run_local_server(port=0, prompt="select_account consent")
    with open(token_path, "w") as f:
        f.write(creds.to_json())
    return creds


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or "cal"


def get_all(cfg: dict, here: str):
    """here: the folder holding credentials.json and the token_*.json files (secrets/)."""
    """Returns (gmail_creds, [(label, calendar_creds, calendar_cfg), ...]).

    google.calendars: a list of calendar accounts, each signed in once (token_calendar_<label>.json).
    Without it: one calendar, in the Gmail account or (separate_calendar_account) another account.
    """
    secret = os.path.join(here, cfg.get("client_secret", "credentials.json"))
    cals = [c for c in (cfg.get("calendars") or []) if c]
    if cals:
        shared = any(c.get("same_as_gmail") for c in cals)
        gm = (get_credentials(secret, os.path.join(here, "token.json"), SCOPES,
                              "that RECEIVES the forwarded placement mails (Gmail)") if shared else
              get_credentials(secret, os.path.join(here, "token_gmail.json"), [GMAIL],
                              "that RECEIVES the forwarded placement mails (Gmail)"))
        out, seen = [], set()
        for c in cals:
            label = str(c.get("label") or f"calendar{len(out) + 1}")
            if _slug(label) in seen:
                raise SystemExit(f"google.calendars: label {label!r} is used twice; give each a different label")
            seen.add(_slug(label))
            creds = gm if c.get("same_as_gmail") else get_credentials(
                secret, os.path.join(here, f"token_calendar_{_slug(label)}.json"), [CALENDAR],
                f"for the calendar '{label}'")
            out.append((label, creds, c))
        return gm, out
    if not cfg.get("separate_calendar_account"):
        c = get_credentials(secret, os.path.join(here, "token.json"))
        return c, [("", c, {})]
    gm = get_credentials(secret, os.path.join(here, "token_gmail.json"), [GMAIL],
                         "that RECEIVES the forwarded placement mails (Gmail)")
    cal = get_credentials(secret, os.path.join(here, "token_calendar.json"), [CALENDAR],
                          "whose CALENDAR should get the events")
    return gm, [("", cal, {})]
