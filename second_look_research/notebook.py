"""A local SQLite research notebook in data/private/ (gitignored): runs, saved findings and the user's own notes."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path

from . import PRIVATE

DB = PRIVATE / "research_notebook.sqlite"

SCHEMA = """
create table if not exists runs (id text primary key, created real, question text, status text, plan text, report text,
                                 events text, error text, consent text);
create table if not exists saved (id text primary key, created real, run_id text, finding text, note text);
create table if not exists settings (key text primary key, value text);
"""


class Notebook:
    def __init__(self, path: Path = DB):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._c() as c:
            c.executescript(SCHEMA)

    def _c(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def new_run(self, question: str, consent: dict) -> str:
        rid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        with self._c() as c:
            c.execute("insert into runs values (?,?,?,?,?,?,?,?,?)",
                      (rid, time.time(), question, "running", None, None, "[]", None, json.dumps(consent)))
        return rid

    def finish(self, rid: str, events: list, plan=None, report=None, error=None):
        with self._c() as c:
            c.execute("update runs set status=?, plan=?, report=?, events=?, error=? where id=?",
                      ("error" if error else "done", json.dumps(plan) if plan else None,
                       json.dumps(report) if report else None, json.dumps(events), error, rid))

    def runs(self, limit: int = 50) -> list[dict]:
        with self._c() as c:
            rows = c.execute("select id, created, question, status, report, consent from runs order by created desc limit ?", (limit,)).fetchall()
        out = []
        for r in rows:
            rep = json.loads(r["report"]) if r["report"] else {}
            out.append({"id": r["id"], "created": r["created"], "question": r["question"], "status": r["status"],
                        "mode": (json.loads(r["consent"] or "{}")).get("mode", "standard"),
                        "n_findings": len(rep.get("findings", [])), "n_trials": len(rep.get("trials", []))})
        return out

    def run(self, rid: str) -> dict | None:
        with self._c() as c:
            r = c.execute("select * from runs where id=?", (rid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        for k in ("plan", "report", "events", "consent"):
            d[k] = json.loads(d[k]) if d[k] else None
        return d

    def seen_source_ids(self) -> set[str]:
        """Every source id read in an earlier finished investigation, for 'new since last time'."""
        with self._c() as c:
            rows = c.execute("select report from runs where status='done' and report is not null").fetchall()
        return {s["id"] for r in rows for s in json.loads(r["report"]).get("sources", [])}

    def save_finding(self, run_id: str, finding: dict, note: str = "") -> str:
        sid = uuid.uuid4().hex[:10]
        with self._c() as c:
            c.execute("insert into saved values (?,?,?,?,?)", (sid, time.time(), run_id, json.dumps(finding), note))
        return sid

    def saved(self) -> list[dict]:
        with self._c() as c:
            rows = c.execute("select * from saved order by created desc").fetchall()
        return [{**dict(r), "finding": json.loads(r["finding"])} for r in rows]

    def delete_saved(self, sid: str):
        with self._c() as c:
            c.execute("delete from saved where id=?", (sid,))

    def settings(self) -> dict:
        with self._c() as c:
            return {r["key"]: r["value"] for r in c.execute("select * from settings")}

    def set_settings(self, values: dict):
        with self._c() as c:
            for k, v in values.items():
                c.execute("insert into settings values (?,?) on conflict(key) do update set value=excluded.value", (k, v))
