"""Google Calendar mirrors the date columns of your Notion placement database.

Notion is the source of truth. Every few minutes (and right after the tool writes
to Notion) each row's Registration Deadline / Test Date / Interview Date becomes a
calendar event with reminders:
  - date added in Notion      -> event created
  - date changed in Notion    -> event moved
  - date cleared / row gone   -> event removed
  - you deleted the event yourself -> left deleted until the date changes again
  - time has passed               -> event renamed "✅ …" and greyed out
  - google.only_for_mtech: true   -> only rows with "For Mtech" ticked get events
  - "Not Interested" ticked        -> all of that company's events are removed (back when unticked)
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from .notion_sync import plain

log = logging.getLogger(__name__)

# field in config.notion.columns -> (title prefix, minutes long, default time for date-only values)
# A deadline is a moment, not a slot: a zero-length event at the closing time, titled "Register by <time>".
KINDS = {
    "deadline": ("⏰ Register by", 0, (23, 59)),
    "test_date": ("📝 OA", 90, (10, 0)),
    "ppt_date": ("📢 PPT", 60, (10, 0)),
    "interview_date": ("🧑‍💼 Interview", 60, (10, 0)),
}
DONE_PREFIX, DONE_COLOR = "✅ ", "8"  # 8 = Graphite (grey)
DONE_KEEP_DAYS = 14  # past events stay tracked this long, so they get marked ✅ even after the laptop was off


def when_of(field: str, value, tz):
    """(start, end) of a Notion date as the calendar shows it."""
    prefix, dur, dflt = KINDS[field]
    when = _parse(value, dflt, tz)
    if not when:
        return None
    return when, when + timedelta(minutes=dur)


class CalendarMirror:
    def __init__(self, creds, gcfg: dict, ncols: dict, state, label: str = "", acct: dict | None = None):
        """label/acct: one entry of google.calendars (its own calendar_id / reminder settings).
        Each label keeps its own event list, so several accounts can mirror the same Notion rows."""
        acct = acct or {}
        self.svc = build("calendar", "v3", credentials=creds, cache_discovery=False)
        self.cal = acct.get("calendar_id", gcfg.get("calendar_id", "primary"))
        self.tz = gcfg.get("timezone", "Asia/Kolkata")
        self.reminders = acct.get("reminder_minutes", gcfg.get("reminder_minutes", [1440, 180, 30]))
        self.email_reminder = acct.get("email_reminder", gcfg.get("email_reminder", True))
        self.only_mtech = acct.get("only_for_mtech", gcfg.get("only_for_mtech", False))
        self.cols = ncols
        self.state = state
        self.label = label
        self.ns = f"{label}|" if label else ""

    def account(self) -> str:
        """The signed-in calendar's name (for a main calendar this is the Gmail address)."""
        try:
            return self.svc.events().list(calendarId=self.cal, maxResults=1).execute().get("summary", "?")
        except Exception as e:
            return f"unreachable ({str(e)[:80]})"

    def wanted_events(self, pages: list[dict], title_col: str) -> dict[str, tuple[dict, bool]]:
        """Turn Notion rows into {key: (event body, done)} for upcoming and recently passed dates."""
        tz = ZoneInfo(self.tz)
        out, now = {}, datetime.now(tz).replace(tzinfo=None)
        get = lambda props, field: plain(props[self.cols[field]]) \
            if self.cols.get(field) in props else None
        for page in pages:
            if page.get("archived") or page.get("in_trash"):
                continue
            props = page["properties"]
            if self.only_mtech and self.cols.get("for_mtech") in props and get(props, "for_mtech") is not True:
                continue
            if get(props, "skip_calendar") is True:
                continue  # "Not Interested" ticked: its events are removed below
            company = plain(props[title_col]) or "Company"
            role, link, ctc = get(props, "role"), get(props, "link"), get(props, "ctc")
            ppt_link = get(props, "ppt_link")
            for field, (prefix, dur, dflt) in KINDS.items():
                span = when_of(field, get(props, field), tz)
                if not span or span[1] < now - timedelta(days=DONE_KEEP_DAYS):
                    continue
                start, end = span
                done = end < now
                deadline = field == "deadline"
                head = f"{prefix} {_clock(start)}" if deadline else prefix
                body = {
                    "summary": (DONE_PREFIX if done else "") + f"{head}: {company}" + (f" ({role})" if role else ""),
                    "description": "\n".join(x for x in [
                        f"Registration closes {start:%d %b}, {_clock(start)}. Register any time before then.\n"
                        if deadline else "",
                        f"Join PPT: {ppt_link}\n" if field == "ppt_date" and ppt_link else "",
                        f"Role: {role}" if role else "", f"CTC: {ctc}" if ctc else "",
                        f"Registration link: {link}" if link else "", f"Notion: {page.get('url', '')}",
                    ] if x),
                    "start": {"dateTime": start.isoformat(timespec="seconds"), "timeZone": self.tz},
                    "end": {"dateTime": end.isoformat(timespec="seconds"), "timeZone": self.tz},
                    "reminders": {"useDefault": False, "overrides":
                                  [{"method": "popup", "minutes": m} for m in self.reminders][:4] +
                                  ([{"method": "email", "minutes": self.reminders[0]}]
                                   if self.email_reminder else [])},
                }
                if field == "ppt_date":
                    body["location"] = ppt_link or ""  # shows as a tap-to-join link in Google Calendar
                if done:
                    body["colorId"] = DONE_COLOR
                out[f"{self.ns}{page['id']}:{field}"] = (body, done)
        return out

    def sync(self, pages: list[dict], title_col: str, dry_run=False):
        wanted = self.wanted_events(pages, title_col)
        existing = {k: v for k, v in self.state.all_events().items()  # key -> (event_id, signature)
                    if (k.startswith(self.ns) if self.ns else "|" not in k)}
        for key, (body, done) in wanted.items():
            sig = _sig(body)
            cur = existing.get(key)
            if cur and cur[1] == sig:
                continue  # unchanged
            if done and (not cur or cur[0] == "DISMISSED"):
                continue  # never create events in the past; only mark ones we made
            if dry_run:
                log.info("[dry-run] Calendar%s %s at %s", self._tag(), body["summary"], body["start"]["dateTime"])
                continue
            if cur and cur[0] == "DISMISSED" and _start(cur[1]) == body["start"]["dateTime"]:
                continue  # you deleted it; date hasn't changed
            if cur and cur[0] != "DISMISSED":
                try:
                    self.svc.events().patch(calendarId=self.cal, eventId=cur[0], body=body).execute()
                    self.state.set_event(key, cur[0], sig)
                    log.info("Calendar%s: %s %s -> %s", self._tag(), "marked done" if done else "updated",
                             body["summary"], body["start"]["dateTime"])
                    continue
                except HttpError as e:
                    if e.resp.status not in (404, 410):
                        raise
                    if _start(cur[1]) == body["start"]["dateTime"]:
                        self.state.set_event(key, "DISMISSED", sig)  # user removed it by hand
                        continue
            ev = self.svc.events().insert(calendarId=self.cal, body=body).execute()
            self.state.set_event(key, ev["id"], sig)
            log.info("Calendar%s: added %s at %s", self._tag(), body["summary"], body["start"]["dateTime"])

        # dates cleared in Notion, rows deleted, "For Mtech" unticked, "Not Interested" ticked -> remove;
        # long past -> just forget
        for key, (eid, sig) in existing.items():
            if key in wanted:
                continue
            if not self._past(sig) and eid != "DISMISSED":
                if dry_run:
                    log.info("[dry-run] Calendar%s would remove %s", self._tag(), sig.split("|", 2)[-1])
                    continue
                try:
                    self.svc.events().delete(calendarId=self.cal, eventId=eid).execute()
                    log.info("Calendar%s: removed %s (date cleared, not for MTech, not interested, or row deleted in Notion)",
                             self._tag(), sig.split("|", 2)[-1])
                except HttpError as e:
                    if e.resp.status not in (404, 410):
                        raise
            if not dry_run:
                self.state.drop_event(key)


    def _tag(self):
        return f" [{self.label}]" if self.label else ""

    def _past(self, sig: str) -> bool:
        """Started before the done-window, so it left `wanted` by age, not because Notion changed."""
        try:
            now = datetime.now(ZoneInfo(self.tz)).replace(tzinfo=None)
            return datetime.fromisoformat(_start(sig)) < now - timedelta(days=DONE_KEEP_DAYS)
        except ValueError:
            return False


def _sig(body):
    h = hashlib.md5(f"{body['summary']}{body['description']}".encode()).hexdigest()[:8]
    return f"{body['start']['dateTime']}|{h}|{body['summary']}"


def _clock(t: datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


def _start(sig: str) -> str:
    return sig.split("|")[0]


def _parse(v, dflt, tz):
    """Notion date -> naive datetime in the calendar's timezone. Date-only values get a default time."""
    if not v:
        return None
    try:
        if len(v) == 10:
            d = datetime.fromisoformat(v)
            return d.replace(hour=dflt[0], minute=dflt[1])
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return d.astimezone(tz).replace(tzinfo=None) if d.tzinfo else d
    except ValueError:
        return None
