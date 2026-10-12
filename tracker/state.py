"""Local SQLite memory: which mails are done, which Notion row / calendar event belongs to what."""
from __future__ import annotations

import sqlite3


class State:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS seen(id TEXT PRIMARY KEY, placement INTEGER, at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS pages(company_key TEXT PRIMARY KEY, page_id TEXT);
        CREATE TABLE IF NOT EXISTS events(key TEXT PRIMARY KEY, event_id TEXT, start TEXT);
        CREATE TABLE IF NOT EXISTS companies(key TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE IF NOT EXISTS stages(page_id TEXT PRIMARY KEY, stage TEXT);
        CREATE TABLE IF NOT EXISTS files(page_id TEXT, sha TEXT, PRIMARY KEY(page_id, sha));
        """)

    def seen(self, mid: str) -> bool:
        return self.db.execute("SELECT 1 FROM seen WHERE id=?", (mid,)).fetchone() is not None

    def mark_seen(self, mid: str, placement: bool):
        self.db.execute("INSERT OR REPLACE INTO seen(id, placement) VALUES(?,?)", (mid, int(placement)))
        self.db.commit()

    def page(self, key):
        r = self.db.execute("SELECT page_id FROM pages WHERE company_key=?", (key,)).fetchone()
        return r[0] if r else None

    def set_page(self, key, pid):
        self.db.execute("INSERT OR REPLACE INTO pages VALUES(?,?)", (key, pid))
        self.db.commit()

    def event(self, key):
        return self.db.execute("SELECT event_id, start FROM events WHERE key=?", (key,)).fetchone()

    def set_event(self, key, eid, start):
        self.db.execute("INSERT OR REPLACE INTO events VALUES(?,?,?)", (key, eid, start))
        self.db.commit()

    def all_events(self) -> dict:
        return {k: (e, s) for k, e, s in self.db.execute("SELECT key, event_id, start FROM events")}

    def drop_event(self, key):
        self.db.execute("DELETE FROM events WHERE key=?", (key,))
        self.db.commit()

    def stage(self, page_id):
        r = self.db.execute("SELECT stage FROM stages WHERE page_id=?", (page_id,)).fetchone()
        return r[0] if r else None

    def set_stage(self, page_id, stage):
        self.db.execute("INSERT OR REPLACE INTO stages VALUES(?,?)", (page_id, stage))
        self.db.commit()

    def has_file(self, page_id, sha) -> bool:
        return self.db.execute("SELECT 1 FROM files WHERE page_id=? AND sha=?", (page_id, sha)).fetchone() is not None

    def add_file(self, page_id, sha):
        self.db.execute("INSERT OR IGNORE INTO files VALUES(?,?)", (page_id, sha))
        self.db.commit()

    def canonical(self, name: str) -> str:
        """Return the name already used for this company ("Accenture Solutions" == "Accenture")."""
        import re
        key = re.sub(r"[^a-z0-9]", "", name.lower())
        if len(key) >= 3:
            for k, n in self.db.execute("SELECT key, name FROM companies"):
                if len(k) >= 3 and (key.startswith(k) or k.startswith(key)):
                    return n
        self.db.execute("INSERT OR IGNORE INTO companies VALUES(?,?)", (key, name))
        self.db.commit()
        return name
