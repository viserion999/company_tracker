"""Upsert one row per company into an existing Notion database.

The tool reads your database's columns and only writes to the ones you mapped in
config.yaml, converting values to each column's type. Existing values are never
blanked: a field is only written when the new mail actually contains it.
"""
from __future__ import annotations

import hashlib
import logging
import re
import time

import requests

from .parser import Placement

log = logging.getLogger(__name__)
API = "https://api.notion.com/v1"


def company_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


class NotionSync:
    def __init__(self, cfg: dict, state):
        self.cfg = cfg
        self.state = state
        self.db_id = _db_id(cfg["database_id"])
        self.h = {
            "Authorization": f"Bearer {cfg['token']}",
            "Notion-Version": cfg.get("api_version", "2022-06-28"),
            "Content-Type": "application/json",
        }
        self.schema = self._schema()
        self.title_col = next(n for n, p in self.schema.items() if p["type"] == "title")
        self.cols = cfg.get("columns", {})
        missing = [c for c in self.cols.values() if c and c not in self.schema]
        if missing:
            log.warning("Notion columns not found in your database (skipped): %s. Existing: %s",
                        missing, list(self.schema))

    def _req(self, method, path, **kw):
        r = requests.request(method, API + path, headers=self.h, timeout=30, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"Notion {method} {path} -> {r.status_code}: {r.text[:400]}")
        return r.json()

    def _schema(self):
        return self._req("GET", f"/databases/{self.db_id}")["properties"]

    def _find(self, company: str):
        key = company_key(company)
        pid = self.state.page(key)
        if pid:
            return pid
        r = self._req("POST", f"/databases/{self.db_id}/query", json={
            "filter": {"property": self.title_col, "title": {"equals": company}}, "page_size": 5})
        if not r["results"]:  # looser match, e.g. "Infosys" vs "Infosys Ltd"
            r = self._req("POST", f"/databases/{self.db_id}/query", json={
                "filter": {"property": self.title_col, "title": {"contains": company.split()[0]}},
                "page_size": 10})
            r["results"] = [p for p in r["results"] if company_key(_title(p, self.title_col)).startswith(key[:6])]
        if r["results"]:
            pid = r["results"][0]["id"]
            self.state.set_page(key, pid)
            return pid
        return None

    def _value(self, col: str, val):
        t = self.schema[col]["type"]
        if t == "title":
            return {"title": [{"text": {"content": str(val)[:1900]}}]}
        if t == "rich_text":
            return {"rich_text": [{"text": {"content": str(val)[:1900]}}]}
        if t == "date":
            return {"date": {"start": val.isoformat() if hasattr(val, "isoformat") else str(val),
                             "time_zone": self.cfg.get("timezone", "Asia/Kolkata")}}
        if t == "url":
            return {"url": str(val)}
        if t == "select":  # only existing options; never invent new ones in your database
            opts = [o["name"] for o in self.schema[col]["select"].get("options", [])]
            name = next((o for o in opts if o.lower() == str(val).lower()), None)
            return {"select": {"name": name}} if name or not opts else None
        if t == "multi_select":
            return {"multi_select": [{"name": s.strip()[:100]} for s in re.split(r"[,/]", str(val)) if s.strip()][:10]}
        if t == "status":
            opts = [o["name"] for o in self.schema[col]["status"]["options"]]
            return {"status": {"name": val}} if val in opts else None
        if t == "number":
            m = re.search(r"\d+(?:\.\d+)?", str(val).replace(",", ""))
            return {"number": float(m.group())} if m else None
        if t == "checkbox":
            return {"checkbox": val} if isinstance(val, bool) else None
        if t in ("email", "phone_number"):
            return {t: str(val)}
        return None

    def upsert(self, p: Placement, dry_run=False) -> str:
        values = {
            "role": p.role, "ctc": p.ctc, "eligibility": p.eligibility, "location": p.location,
            "link": p.link, "ppt_link": p.ppt_link, "deadline": p.deadline, "test_date": p.test_date,
            "interview_date": p.interview_date, "ppt_date": p.ppt_date, "email_date": p.email_date,
            "cgpa": p.cgpa, "for_mtech": p.for_mtech, "type": p.opp_type,
            "latest_update": f"{p.email_date:%d %b} · {p.update_type}: {p.extra.get('summary') or p.subject}"
                             if p.email_date else p.subject,
            "summary": p.extra.get("summary"),
            "status": self.cfg.get("status_map", {}).get(p.update_type),
        }
        props = {}
        for field, val in values.items():
            col = self.cols.get(field)
            if not col or col not in self.schema or val in (None, ""):
                continue
            v = self._value(col, val)
            if v:
                props[col] = v
        pid = None if dry_run else self._find(p.company)
        if dry_run:
            log.info("[dry-run] Notion %s: %s", p.company, {k: list(v.values())[0] for k, v in props.items()})
            for f in p.files:
                log.info("[dry-run] Notion %s: would attach %s (%d KB)%s", p.company, f["filename"], f["size"] // 1024,
                         "" if f["data"] else " - too large or not downloadable, would note it instead")
            return "dry-run"
        if pid:
            self._req("PATCH", f"/pages/{pid}", json={"properties": props})
            log.info("Notion: updated %s", p.company)
        else:
            props[self.title_col] = self._value(self.title_col, p.company)
            serial = self.cols.get("serial")
            if serial and self.schema.get(serial, {}).get("type") == "number":
                props[serial] = {"number": self.next_serial(serial)}
            new = self._req("POST", "/pages", json={"parent": {"database_id": self.db_id}, "properties": props})
            pid = new["id"]
            self.state.set_page(company_key(p.company), pid)
            self._titles_at = 0
            log.info("Notion: added %s", p.company)
        if self.cfg.get("page_notes", True):
            try:
                self._append_notes(pid, p)
            except Exception as e:  # notes are a bonus; never fail the row update over them
                log.warning("Notion: couldn't add notes to %s page (%s)", p.company, str(e)[:150])
        return pid

    def next_serial(self, col: str) -> int:
        """Highest number in the serial column + 1, read fresh each time so manual edits are respected."""
        r = self._req("POST", f"/databases/{self.db_id}/query", json={
            "filter": {"property": col, "number": {"is_not_empty": True}},
            "sorts": [{"property": col, "direction": "descending"}], "page_size": 1})
        top = r["results"][0]["properties"][col]["number"] if r["results"] else 0
        return int(top) + 1

    def set_property(self, pid: str, col: str, val):
        v = self._value(col, val)
        if v:
            self._req("PATCH", f"/pages/{pid}", json={"properties": {col: v}})

    def _append_notes(self, pid: str, p: Placement):
        """Add a dated section to the bottom of the company page. Existing content is never changed."""
        rt = lambda text, bold=False, link=None: {"type": "text", "text": {
            "content": text[:1900], **({"link": {"url": link}} if link else {})}, "annotations": {"bold": bold}}
        when = f"{p.email_date:%d %b %Y}" if p.email_date else ""
        blocks = [{"type": "heading_3", "heading_3": {"rich_text": [rt(f"📩 {when} · {p.update_type}")]}}]
        if p.extra.get("summary"):
            blocks.append({"type": "paragraph", "paragraph": {"rich_text": [rt(p.extra["summary"])]}})
        lines = list(p.details)
        for label, v in (("Registration deadline", p.deadline), ("PPT", p.ppt_date),
                         ("Online test", p.test_date), ("Interview", p.interview_date)):
            if v:
                lines.append(f"{label}: {v:%d %b %Y, %I:%M %p}")
        for ln in lines:
            label, _, rest = ln.partition(":")
            parts = [rt(label + ":", True), rt(rest)] if rest and len(label) < 40 else [rt(ln)]
            blocks.append({"type": "bulleted_list_item", "bulleted_list_item": {"rich_text": parts}})
        if p.link:
            blocks.append({"type": "bulleted_list_item", "bulleted_list_item": {
                "rich_text": [rt("Link: ", True), rt(p.link, link=p.link)]}})
        if p.ppt_link:
            blocks.append({"type": "bulleted_list_item", "bulleted_list_item": {
                "rich_text": [rt("PPT link: ", True), rt(p.ppt_link, link=p.ppt_link)]}})
        uploaded = []
        if p.files:
            blocks.append({"type": "paragraph", "paragraph": {"rich_text": [rt("📎 Attachments", True)]}})
        for f in p.files:
            sha = hashlib.sha256(f["data"]).hexdigest() if f["data"] else None
            if sha and self.state.has_file(pid, sha):
                blocks.append({"type": "bulleted_list_item", "bulleted_list_item": {
                    "rich_text": [rt(f"{f['filename']}: already attached earlier on this page")]}})
                continue
            if not f["data"]:
                mb = f["size"] / 1024 / 1024
                blocks.append({"type": "bulleted_list_item", "bulleted_list_item": {"rich_text": [rt(
                    f"{f['filename']} ({mb:.1f} MB): too large for Notion's upload limit; open it from the mail")]}})
                continue
            try:
                fid = self.upload(f["filename"], f["mime"], f["data"])
            except Exception as e:
                log.warning("Notion: couldn't upload %s for %s (%s)", f["filename"], p.company, str(e)[:150])
                blocks.append({"type": "bulleted_list_item", "bulleted_list_item": {
                    "rich_text": [rt(f"{f['filename']}: upload failed; open it from the mail")]}})
                continue
            kind = "pdf" if f["filename"].lower().endswith(".pdf") else "file"  # PDFs get an inline preview
            blocks.append({"type": kind, kind: {"type": "file_upload", "file_upload": {"id": fid},
                                                "caption": [rt(f["filename"])]}})
            uploaded.append((f["filename"], sha))
        blocks.append({"type": "paragraph", "paragraph": {"rich_text": [
            {**rt(f"From mail: {p.subject}"), "annotations": {"italic": True, "color": "gray"}}]}})
        self._req("PATCH", f"/blocks/{pid}/children", json={"children": blocks[:90]})
        for name, sha in uploaded:
            self.state.add_file(pid, sha)
            log.info("Notion: attached %s to %s", name, p.company)

    def upload(self, filename: str, mime: str, data: bytes) -> str:
        """Upload a file to Notion (single part, up to the workspace's file size limit); returns its upload id."""
        mime = mime if mime and mime != "application/octet-stream" else _mime(filename)
        r = self._req("POST", "/file_uploads", json={"filename": filename, "content_type": mime})
        h = {k: v for k, v in self.h.items() if k != "Content-Type"}  # multipart sets its own
        up = requests.post(f"{API}/file_uploads/{r['id']}/send", headers=h,
                           files={"file": (filename, data, mime)}, timeout=120)
        if up.status_code >= 400:
            raise RuntimeError(f"Notion upload {filename} -> {up.status_code}: {up.text[:300]}")
        return r["id"]


    # ------------------------------------------------------------ reading (for AI context + calendar mirror)
    def all_pages(self) -> list[dict]:
        pages, cursor = [], None
        while True:
            body = {"page_size": 100}
            if cursor:
                body["start_cursor"] = cursor
            r = self._req("POST", f"/databases/{self.db_id}/query", json=body)
            pages += r["results"]
            if not r.get("has_more"):
                return pages
            cursor = r["next_cursor"]

    def titles(self, max_age=600) -> list[str]:
        now = time.time()
        if getattr(self, "_titles_at", 0) + max_age < now:
            self._titles = [t for t in (_title(p, self.title_col) for p in self.all_pages()) if t]
            self._titles_at = now
        return self._titles

    def match_title(self, company: str) -> str | None:
        key = company_key(company)
        if len(key) < 3:
            return None
        for t in self.titles():
            k = company_key(t)
            if len(k) >= 3 and (k == key or key.startswith(k) or k.startswith(key)):
                return t
        return None

    def row(self, company: str) -> dict:
        """Current values of the mapped columns for this company, as plain text (for the AI)."""
        pid = self._find(company)
        if not pid:
            return {}
        page = self._req("GET", f"/pages/{pid}")
        out = {}
        for field, col in self.cols.items():
            if col and col in page["properties"]:
                v = plain(page["properties"][col])
                if v:
                    out[field] = v
        return out


def _mime(filename: str) -> str:
    import mimetypes
    return mimetypes.guess_type(filename)[0] or "application/octet-stream"


def plain(prop: dict):
    t = prop.get("type")
    v = prop.get(t)
    if v is None:
        return None
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in v) or None
    if t == "date":
        return v.get("start")
    if t in ("select", "status"):
        return v.get("name")
    if t == "multi_select":
        return ", ".join(x["name"] for x in v) or None
    if t in ("url", "number", "email", "phone_number", "checkbox"):
        return v
    return None


def _title(page, col):
    return "".join(t.get("plain_text", "") for t in page["properties"][col]["title"])


def _db_id(s: str) -> str:
    m = re.search(r"([0-9a-f]{32})", s.replace("-", ""))
    if not m:
        raise SystemExit("notion.database_id must be the database ID or its URL")
    return m.group(1)
