"""Fetch new mails from Gmail (read-only)."""
from __future__ import annotations

import base64
import re
from datetime import datetime, timezone
from email.utils import parseaddr
from typing import Iterator

from bs4 import BeautifulSoup
from googleapiclient.discovery import build


class GmailSource:
    def __init__(self, creds, query: str):
        self.svc = build("gmail", "v1", credentials=creds, cache_discovery=False)
        self.query = query

    def list_ids(self, since_days: int) -> list[str]:
        q = f"{self.query} newer_than:{max(1, since_days)}d".strip()
        ids, token = [], None
        while True:
            r = self.svc.users().messages().list(
                userId="me", q=q, pageToken=token, maxResults=100).execute()
            ids += [m["id"] for m in r.get("messages", [])]
            token = r.get("nextPageToken")
            if not token:
                return list(reversed(ids))  # oldest first

    def get(self, msg_id: str) -> dict:
        m = self.svc.users().messages().get(userId="me", id=msg_id, format="full").execute()
        headers = {h["name"].lower(): h["value"] for h in m["payload"].get("headers", [])}
        received = datetime.fromtimestamp(int(m["internalDate"]) / 1000, tz=timezone.utc).astimezone()
        return {
            "id": msg_id,
            "subject": headers.get("subject", ""),
            "sender": parseaddr(headers.get("from", ""))[1] + " " + headers.get("from", ""),
            "received": received,
            "body": _body_text(m["payload"]),
            "attachments": _attachments(m["payload"]),
        }

    def attachment(self, msg_id: str, att: dict) -> bytes:
        if att.get("data"):  # small attachments come inline with the message
            return base64.urlsafe_b64decode(att["data"].encode())
        r = self.svc.users().messages().attachments().get(userId="me", messageId=msg_id, id=att["id"]).execute()
        return base64.urlsafe_b64decode(r["data"].encode())

    def iter_new(self, since_days: int, seen) -> Iterator[dict]:
        for mid in self.list_ids(since_days):
            if not seen(mid):
                yield self.get(mid)


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data.encode()).decode("utf-8", errors="replace")


def _attachments(payload) -> list[dict]:
    """Files attached to the mail: [{filename, mime, size, id, data}] (data only for tiny inline ones)."""
    out = []

    def walk(p):
        body = p.get("body", {})
        if p.get("filename") and (body.get("attachmentId") or body.get("data")):
            out.append({"filename": p["filename"], "mime": p.get("mimeType", "application/octet-stream"),
                        "size": body.get("size", 0), "id": body.get("attachmentId"), "data": body.get("data")})
        for c in p.get("parts", []) or []:
            walk(c)

    walk(payload)
    return out


def _body_text(payload) -> str:
    plain, html = [], []

    def walk(p):
        mt = p.get("mimeType", "")
        data = p.get("body", {}).get("data")
        if data and mt == "text/plain":
            plain.append(_decode(data))
        elif data and mt == "text/html":
            html.append(_decode(data))
        for c in p.get("parts", []) or []:
            walk(c)

    walk(payload)
    if html:
        # HTML keeps table structure better (Label | Value rows) than Outlook's plain part
        soup = BeautifulSoup("\n".join(html), "html.parser")
        for a in soup.find_all("a", href=True):
            a.append(f" {a['href']} ")
        for tr in soup.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            tr.replace_with(soup.new_string("\n" + " : ".join(c for c in cells if c) + "\n"))
        for br in soup.find_all(["br", "p", "div", "li"]):
            br.insert_after("\n")
        text = soup.get_text()
    else:
        text = "\n".join(plain)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()
