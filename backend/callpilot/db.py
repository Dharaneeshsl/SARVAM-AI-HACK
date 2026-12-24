"""SQLite storage. One writer process; short synchronous statements."""

import json
import secrets
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(
  id TEXT PRIMARY KEY, created REAL NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL,
  result TEXT);
CREATE TABLE IF NOT EXISTS calls(
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id), channel TEXT NOT NULL,
  token TEXT NOT NULL UNIQUE, status TEXT NOT NULL, reason TEXT, provider_sid TEXT,
  created REAL NOT NULL, ended REAL);
CREATE TABLE IF NOT EXISTS proposals(
  id TEXT PRIMARY KEY, call_id TEXT NOT NULL REFERENCES calls(id), date TEXT NOT NULL, time TEXT NOT NULL,
  outside INTEGER NOT NULL, status TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL, call_id TEXT, ts REAL NOT NULL,
  type TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_task ON events(task_id, id);
"""
ACTIVE = ("dialing", "waiting", "live")


class DB:
    def __init__(self, path: Path | str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._c = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._c.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._c.execute("PRAGMA journal_mode=WAL")
        self._c.execute("PRAGMA foreign_keys=ON")
        self._c.executescript(SCHEMA)
        self.listeners: dict[str, set] = {}

    def q(self, sql, *a) -> sqlite3.Cursor:
        with self._lock:
            return self._c.execute(sql, a)

    def rows(self, sql, *a) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._c.execute(sql, a).fetchall()]

    def one(self, sql, *a) -> dict | None:
        r = self.rows(sql, *a)
        return r[0] if r else None

    # tasks
    def create_task(self, body: dict) -> str:
        tid = secrets.token_hex(8)
        self.q("INSERT INTO tasks VALUES(?,?,?,?,NULL)", tid, time.time(), "ready", json.dumps(body, ensure_ascii=False))
        return tid

    def task(self, tid: str) -> dict | None:
        t = self.one("SELECT * FROM tasks WHERE id=?", tid)
        if t:
            t["body"] = json.loads(t["body"])
            t["result"] = json.loads(t["result"]) if t["result"] else None
        return t

    def tasks(self) -> list[dict]:
        return [self.task(r["id"]) for r in self.rows("SELECT id FROM tasks ORDER BY created DESC LIMIT 100")]

    def delete_task(self, tid: str):
        with self._lock:
            self.q("BEGIN")
            self.q("DELETE FROM proposals WHERE call_id IN (SELECT id FROM calls WHERE task_id=?)", tid)
            for t in ("events", "calls"):
                self.q(f"DELETE FROM {t} WHERE task_id=?", tid)
            self.q("DELETE FROM tasks WHERE id=?", tid)
            self.q("COMMIT")

    # calls
    def create_call(self, tid: str, channel: str) -> dict | None:
        """Starts a call unless this task already has one in progress."""
        cid, token = secrets.token_hex(8), secrets.token_urlsafe(24)
        status = "dialing" if channel == "phone" else "waiting"
        n = self.q(
            "INSERT INTO calls SELECT ?,?,?,?,?,NULL,NULL,?,NULL WHERE NOT EXISTS("
            "SELECT 1 FROM calls WHERE task_id=? AND status IN ('dialing','waiting','live'))",
            cid, tid, channel, token, status, time.time(), tid,
        ).rowcount
        if not n:
            return None
        self.q("UPDATE tasks SET status='calling', result=NULL WHERE id=?", tid)
        return self.call(cid)

    def call(self, cid: str) -> dict | None:
        return self.one("SELECT * FROM calls WHERE id=?", cid)

    def claim_call(self, cid: str) -> bool:
        """Only the first connection to a call gets it."""
        return self.q("UPDATE calls SET status='live' WHERE id=? AND status IN ('dialing','waiting')", cid).rowcount == 1

    def finish_call(self, cid: str, status: str, reason: str, slot: dict | None = None) -> bool:
        """Ends a call once. Later attempts to end it change nothing."""
        with self._lock:
            n = self.q(
                "UPDATE calls SET status=?, reason=?, ended=? WHERE id=? AND status IN ('dialing','waiting','live')",
                status, reason, time.time(), cid,
            ).rowcount
            if not n:
                return False
            self.q("UPDATE proposals SET status='void' WHERE call_id=? AND status='pending'", cid)
            c = self.call(cid)
            res = {"outcome": status, "reason": reason, "slot": slot}
            self.q("UPDATE tasks SET status=?, result=? WHERE id=?", status, json.dumps(res), c["task_id"])
        self.event(c["task_id"], cid, "ended", res)
        return True

    # proposals
    def propose(self, cid: str, date: str, time_: str, outside: bool, expires: float) -> str:
        pid = secrets.token_hex(8)
        self.q("UPDATE proposals SET status='void' WHERE call_id=? AND status IN ('pending','approved')", cid)
        self.q("INSERT INTO proposals VALUES(?,?,?,?,?,'pending',?)", pid, cid, date, time_, int(outside), expires)
        return pid

    def void_proposals(self, cid: str):
        self.q("UPDATE proposals SET status='void' WHERE call_id=? AND status IN ('pending','approved')", cid)

    def decide(self, pid: str, cid: str, approve: bool, now: float) -> bool:
        """One decision per proposal, only while it is pending and unexpired."""
        return self.q(
            "UPDATE proposals SET status=? WHERE id=? AND call_id=? AND status='pending' AND expires>=?",
            "approved" if approve else "rejected", pid, cid, now,
        ).rowcount == 1

    def use_approval(self, pid: str) -> dict | None:
        """Spends an approval. It works exactly once."""
        with self._lock:
            if self.q("UPDATE proposals SET status='used' WHERE id=? AND status='approved'", pid).rowcount != 1:
                return None
            return self.one("SELECT * FROM proposals WHERE id=?", pid)

    # events
    def event(self, tid: str, cid: str | None, type_: str, data: dict) -> dict:
        ts = time.time()
        eid = self.q(
            "INSERT INTO events(task_id,call_id,ts,type,data) VALUES(?,?,?,?,?)",
            tid, cid, ts, type_, json.dumps(data, ensure_ascii=False),
        ).lastrowid
        e = {"id": eid, "task_id": tid, "call_id": cid, "ts": ts, "type": type_, "data": data}
        for q in list(self.listeners.get(tid, ())):
            q.put_nowait(e)
        return e

    def events(self, tid: str, after: int = 0) -> list[dict]:
        rows = self.rows("SELECT * FROM events WHERE task_id=? AND id>? ORDER BY id", tid, after)
        for r in rows:
            r["data"] = json.loads(r["data"])
        return rows

    def recover(self):
        """After a restart no call can still be running, so close them honestly."""
        for c in self.rows("SELECT id FROM calls WHERE status IN ('dialing','waiting','live')"):
            used = self.one("SELECT * FROM proposals WHERE call_id=? AND status='used'", c["id"])
            if used:
                self.finish_call(c["id"], "unverified", "server_restart", {"date": used["date"], "time": used["time"]})
            else:
                self.finish_call(c["id"], "failed", "server_restart")
