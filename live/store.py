"""SQLite storage for alerts, paper trades and small cached values."""
from __future__ import annotations

from . import tape

import contextlib
import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, day TEXT, source TEXT,
  sym TEXT, kind TEXT, direction TEXT, severity INTEGER, title TEXT, detail TEXT,
  price REAL, data TEXT, option TEXT, ai TEXT);
CREATE INDEX IF NOT EXISTS alerts_day ON alerts(day);
CREATE INDEX IF NOT EXISTS alerts_src_sym_ts ON alerts(source, sym, ts);
CREATE TABLE IF NOT EXISTS paper (
  id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id INTEGER, source TEXT, day TEXT,
  sym TEXT, kind TEXT, opt_key TEXT, label TEXT, side TEXT, lot INTEGER, lots INTEGER,
  entry_ts REAL, entry REAL, target REAL, stop REAL, peak REAL, last REAL,
  exit_ts REAL, exit REAL, reason TEXT, status TEXT, gross REAL, costs REAL, net REAL, manual INTEGER);
CREATE INDEX IF NOT EXISTS paper_status ON paper(status);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT, ts REAL, alert_id INTEGER, source TEXT,
  sym TEXT, kind TEXT, direction TEXT, book TEXT, why TEXT);
CREATE INDEX IF NOT EXISTS decisions_day ON decisions(day, alert_id);
"""

ALERT_COLS = ("id", "ts", "day", "source", "sym", "kind", "direction", "severity", "title", "detail",
              "price", "data", "option", "ai", "story")


@contextlib.contextmanager
def reading(store):
    """2.99: a connection for reads: the thread's own reader connection (WAL), without the store's writer lock; else the
    shared connection under the lock (a store on a disk without WAL, or a test's stand-in). Pages and reports that read
    held the writer lock while they read (the Alerts page's shadow Focus picks ~2.4 s a call), and every alert, paper
    trade and grade written in that time waited."""
    if getattr(store, "rdb", None) is not None and hasattr(store, "_rconn"):
        yield store._rconn()
    else:
        with store.lock:
            yield store.db


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = Path(path)
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        # 2.96 (Mandeep, 23 Nov, market open: "clash bhi hai or delay bhi"): live.db was in SQLite's old journal mode,
        # so every commit (alerts, paper marks, outcomes, several a second) wrote and synced a journal file while holding
        # the one lock every screen and the paper-exit watcher wait for (the watcher's 0.25 s check took 2.5-4 s). WAL:
        # a commit appends to one log (synced at checkpoints; a crash of the app loses nothing; only a power cut can lose
        # the last moments), and the screens read on their own connection without waiting for the writer.
        self.wal = False
        try:
            self.wal = str(self.db.execute("PRAGMA journal_mode=WAL").fetchone()[0]).lower() == "wal"
            if self.wal:
                self.db.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:
            self.wal = False
        self.rlock = threading.Lock()                 # kept for older callers; 2.99: reads no longer queue on it
        self.rdb = None
        self._tl = threading.local()
        self._pver = 0                                # 2.99: paper rows' version (every write through the store)
        self._tcache: dict = {}
        if self.wal:
            self.rdb = self._rconn()
        with self.lock:
            self.db.executescript(SCHEMA)
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(alerts)").fetchall()}
            if "story" not in cols:
                self.db.execute("ALTER TABLE alerts ADD COLUMN story INTEGER")
            pcols = {r[1] for r in self.db.execute("PRAGMA table_info(paper)").fetchall()}
            for c, t in (("dir", "INTEGER DEFAULT 1"), ("und_key", "TEXT"), ("und_entry", "REAL"), ("und_exit", "REAL"),
                         ("und_last", "REAL"), ("mode", "TEXT"), ("hold_max", "INTEGER"), ("trail", "TEXT"),
                         ("plan", "TEXT"),                  # 2.18: chart-level exit (lab/exits.py) for Strategy Lab rules
                         ("qty", "INTEGER"), ("capital", "REAL"), ("acct_capital", "REAL")):   # 2.38: quantity, money used, account size
                if c not in pcols:                     # 2.14: short positions, underlying price, how the trade was taken
                    self.db.execute(f"ALTER TABLE paper ADD COLUMN {c} {t}")
            self.db.commit()

    def _rconn(self):
        """2.99: each thread reads on its own connection (WAL readers never wait for each other or for the writer).
        2.96 had one read connection and one lock: the Alerts page reading 5,000 alerts held the paper-exit watcher and
        Paper trades behind it (seen in the running app: the watcher waiting on that lock ~40% of the time)."""
        c = getattr(self._tl, "c", None)
        if c is None:
            c = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
            c.row_factory = sqlite3.Row
            try:
                c.execute("PRAGMA cache_size=-1024")      # 1 MB a reader (the OS keeps the file's pages anyway)
            except sqlite3.Error:
                pass
            self._tl.c = c
        return c

    def _read(self, q, args=(), one=False):
        """2.96: screens read on their own connection (WAL), never waiting for a commit; else the shared one."""
        if self.rdb is not None:
            cur = self._rconn().execute(q, args)
            return cur.fetchone() if one else cur.fetchall()
        with self.lock:
            cur = self.db.execute(q, args)
            return cur.fetchone() if one else cur.fetchall()

    def paper_changed(self):
        """2.99: paper rows changed (the store's own writes call this; so must any code that writes them directly)."""
        self._pver += 1

    # ---------------- kv
    def get(self, k, default=None):
        r = self._read("SELECT v FROM kv WHERE k=?", (k,), one=True)
        return json.loads(r[0]) if r else default

    def put(self, k, v):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)", (k, json.dumps(v)))
            if k == "nazar:state":
                tape.emit(self, "nazar", v)
            elif isinstance(k, str) and k.startswith(("expmove:fc:", "opengap:", "daytype:", "doors:", "moments:")):
                tape.emit(self, "forecast", [k, v])
            self.db.commit()

    # ---------------- decisions (3.81)
    def add_decisions(self, a: dict, rows: list):
        """3.81 (Mandeep, 18 Dec 2026: replay vs live - why did an account not take an alert?): every paper account's answer
        to one directional alert - "taken" or the reason it said no - one row per account. Record only."""
        if not rows:
            return
        with self.lock:
            self.db.executemany(
                "INSERT INTO decisions(day, ts, alert_id, source, sym, kind, direction, book, why) VALUES (?,?,?,?,?,?,?,?,?)",
                [(a.get("day"), a.get("ts"), a.get("id"), a.get("source"), a.get("sym"), a.get("kind"), a.get("direction"),
                  str(book), str(why)[:200]) for book, why in rows])
            self.db.commit()
            tape.emit(self, "decision", [a.get("id"), list(rows)])

    def decisions(self, day: str, alert_id: int | None = None) -> list:
        q, args = "SELECT * FROM decisions WHERE day=?", [day]
        if alert_id is not None:
            q, args = q + " AND alert_id=?", args + [alert_id]
        return [dict(r) for r in self._read(q + " ORDER BY id", tuple(args))]

    def prune_decisions(self, before_day: str) -> int:
        with self.lock:
            n = self.db.execute("DELETE FROM decisions WHERE day < ?", (before_day,)).rowcount
            self.db.commit()
        return n

    # ---------------- alerts
    def add_alert(self, a: dict) -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO alerts(ts, day, source, sym, kind, direction, severity, title, detail, price, data, option) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (a["ts"], a["day"], a.get("source"), a["sym"], a["kind"], a["direction"], a["severity"], a["title"],
                 a["detail"], a.get("price"), json.dumps(a.get("data") or {}, default=str),
                 json.dumps(a.get("option"), default=str) if a.get("option") else None))
            self.db.commit()
            if getattr(self, "_tape", None):
                tape.emit(self, "alert", dict(a, id=cur.lastrowid))
            return cur.lastrowid

    def set_alert_story(self, alert_id: int, story: int):
        with self.lock:
            self.db.execute("UPDATE alerts SET story=? WHERE id=?", (story, alert_id))
            self.db.commit()

    def set_alert_ai(self, alert_id: int, text: str):
        with self.lock:
            self.db.execute("UPDATE alerts SET ai=? WHERE id=?", (text, alert_id))
            self.db.commit()

    def _alert(self, r):
        d = dict(r)
        d["data"] = json.loads(d["data"]) if d.get("data") else {}
        d["option"] = json.loads(d["option"]) if d.get("option") else None
        return d

    def alerts(self, day=None, sym=None, since_id=0, limit=300, min_sev=1, source=None):
        q, args = "SELECT * FROM alerts WHERE id > ? AND severity >= ?", [since_id, min_sev]
        if day:
            q += " AND day = ?"
            args.append(day)
        if sym:
            q += " AND sym = ?"
            args.append(sym)
        if source:
            q += " AND source = ?"
            args.append(source)
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        rows = self._read(q, args)
        return [self._alert(r) for r in rows]

    def alert(self, alert_id):
        r = self._read("SELECT * FROM alerts WHERE id=?", (alert_id,), one=True)
        return self._alert(r) if r else None

    def alert_days(self, limit=30):
        rows = self._read("SELECT day, COUNT(*) n FROM alerts GROUP BY day ORDER BY day DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    # ---------------- paper trades
    def add_trade(self, t: dict) -> int:
        cols = [c for c in t if c != "id"]
        with self.lock:
            cur = self.db.execute(f"INSERT INTO paper({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                                  [t[c] for c in cols])
            self.db.commit()
            self._pver += 1
            if getattr(self, "_tape", None):
                tape.emit(self, "trade", dict(t, id=cur.lastrowid))
            return cur.lastrowid

    def update_trade(self, tid: int, **f):
        with self.lock:
            self.db.execute(f"UPDATE paper SET {', '.join(k + '=?' for k in f)} WHERE id=?", [*f.values(), tid])
            self.db.commit()
            tape.emit(self, "change", [tid, f])
            if any(k in f for k in ("status", "source", "day", "id")):
                self._pver += 1                       # which rows a query returns may change: read them again
            else:                                     # 3.13: only values changed (peak, plan, last), every 0.25 s on an
                for hit in list(self._tcache.values()):   # open trade: the cached rows are patched, not read again (the
                    for r in hit[2]:                  # paper watcher re-read every account each time: 13-17% of a core)
                        if r.get("id") == tid:
                            r.update(f)

    def trades(self, status=None, limit=500, source=None):
        q, args = "SELECT * FROM paper WHERE 1=1", []
        if status:
            q += " AND status=?"
            args.append(status)
        if source:
            q += " AND source=?"
            args.append(source)
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        # 2.99: the same rows again until a paper row changes (or 2 s at most): the paper-exit watcher asked for every
        # account's open trades every 0.25 s (10 queries), and each page's paper card read up to 2,000 rows again
        key = (status, source, int(limit))
        v, now = self._pver, time.monotonic()
        hit = self._tcache.get(key)
        if hit is not None and hit[0] == v and now - hit[1] < 2.0:
            return [dict(r) for r in hit[2]]
        rows = [dict(r) for r in self._read(q, args)]
        if len(self._tcache) > 64:
            self._tcache.clear()
        self._tcache[key] = (v, now, rows)
        return [dict(r) for r in rows]

    def clear_source(self, source):
        """Remove simulator data so it never mixes with real results."""
        with self.lock:
            self.db.execute("DELETE FROM alerts WHERE source=?", (source,))
            self.db.execute("DELETE FROM paper WHERE source=?", (source,))
            self.db.commit()
            self._pver += 1


def recording_ro(path) -> "sqlite3.Connection":
    """3.46: a read-only connection to a day's recording, for the live process.

    Opened read-only, so it can never hold the recorder's write lock or touch its
    journal/WAL while it reads (a read-write connection opened on a file that another
    thread in this process is writing can). Callers close it when done.
    """
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        c.execute("PRAGMA cache_size=-1024")
    except sqlite3.Error:
        pass
    return c


def db_ro(path) -> "sqlite3.Connection":
    """3.46: a read-only connection to one of the app's database files (live.db, bench.db, ...),
    for code that only needs to read it. Read-only means it can never break the file's WAL
    state from this process; close it when done.
    """
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    return c
