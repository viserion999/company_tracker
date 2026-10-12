"""Notion "Stage" column that follows the dates: Upcoming -> Registration closed -> Completed.

Computed from the same date columns (and default times) the calendar uses. The tool only writes
when the computed stage changes, so a stage you set by hand stays until the dates move it on.
"""
from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from .calendar_sync import KINDS, when_of
from .notion_sync import plain

log = logging.getLogger(__name__)

UPCOMING, CLOSED, COMPLETED = "Upcoming", "Registration closed", "Completed"


def stage_for(props: dict, cols: dict, tz: str, now: datetime | None = None) -> str | None:
    zone = ZoneInfo(tz)
    now = now or datetime.now(zone).replace(tzinfo=None)
    spans = {}
    for field in KINDS:
        col = cols.get(field)
        if col in props:
            span = when_of(field, plain(props[col]), zone)
            if span:
                spans[field] = span
    if not spans:
        return None  # no dates yet: leave the column alone
    if all(end < now for _, end in spans.values()):
        return COMPLETED
    if "deadline" in spans and spans["deadline"][1] < now:
        return CLOSED
    return UPCOMING


def update_stages(notion, pages: list[dict], dry_run=False):
    col = notion.cols.get("stage")
    if not col or col not in notion.schema:
        return
    tz = notion.cfg.get("timezone", "Asia/Kolkata")
    for page in pages:
        if page.get("archived") or page.get("in_trash"):
            continue
        props = page["properties"]
        new = stage_for(props, notion.cols, tz)
        if not new or new == notion.state.stage(page["id"]):
            continue  # nothing new from the dates; keep whatever is in Notion (including your edits)
        name = plain(props[notion.title_col]) or page["id"]
        if plain(props.get(col, {})) != new:
            if dry_run:
                log.info("[dry-run] Notion %s: Stage -> %s", name, new)
                continue
            notion.set_property(page["id"], col, new)
            log.info("Notion: %s Stage -> %s", name, new)
        if not dry_run:
            notion.state.set_stage(page["id"], new)
