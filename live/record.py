"""P1: record everything, score every alert, and measure which signals work.

- Recorder: one SQLite file per day with a snapshot of every instrument each minute
- Tracker: follows each alert for 60 minutes and grades it (hit / miss / flat)
- scorecard(): hit rate by alert type, used on every new alert and on the Scorecard page
- evidence(), levels(), signal_score(): confluence, target and invalidation for an alert
"""
from __future__ import annotations

import json
import math
import sqlite3
import threading
import time
from pathlib import Path

HORIZONS = (5, 15, 60)
OPT_TARGET, OPT_STOP = 20.0, 20.0         # option +20% before -20% within 60 min = hit


# ---------------------------------------------------------------- recorder
# 2.42: what each part of a day file is keyed by (merging a later save into an earlier one never duplicates a row)
PART_KEYS = {"minutes": ["ts", "key"], "after_close": ["ts", "key"], "metrics": ["ts", "sym"], "chains": ["ts", "sym", "expiry", "strike", "side"],
             "news": ["ts", "source", "title"], "context": ["ts", "kind"], "candles": ["ts", "sym", "tf", "bar_t", "pattern"],
             "bars": ["sym", "t"], "quality": ["ts", "key", "kind", "what"]}
WINDOWED = ("minutes", "metrics", "chains", "candles", "bars", "quality")   # prices: only inside the session window


def session_window(day: str) -> tuple[float, float] | None:
    """09:00 to 15:31 IST of `day` (the pre-open and the session): prices outside it are the last close, not the day."""
    import datetime as _dt
    try:
        d = _dt.date.fromisoformat(day)
    except Exception:
        return None
    ist = _dt.timezone(_dt.timedelta(hours=5, minutes=30))
    return (_dt.datetime.combine(d, _dt.time(9, 0), ist).timestamp(), _dt.datetime.combine(d, _dt.time(15, 31), ist).timestamp())


def after_close_window(day: str) -> tuple[float, float] | None:
    """3.48: after the underlying's close until F&O stops (from 7 Dec 2026: 15:31 to 15:46 IST), when the day's session
    records after the close (rules/market_calendar.json after_close_recording); None otherwise. F&O keeps trading while
    the stocks are in the closing auction: those minutes go to their own part, so the day's minutes stay as they were."""
    import datetime as _dt
    try:
        from .session import session
        s = session(_dt.date.fromisoformat(day))
    except Exception:
        return None
    if not s or s["record_until"] <= s["close"]:
        return None
    return ((s["close"] + _dt.timedelta(minutes=1)).timestamp(), (s["record_until"] + _dt.timedelta(minutes=1)).timestamp())


def merge_write(path: Path, df, keys: list | None, log=print, merge: bool = True):
    """2.42: write a day part, merged with what is already saved for that day (never overwritten). The Mac lost the
    whole of 3 and 4 Nov this way: the app restarted after the close and its one-minute save replaced the day."""
    import time as _t
    import pandas as pd
    path = Path(path)
    if merge and path.exists():
        try:
            old = pd.read_parquet(path)
            df = pd.concat([old, df], ignore_index=True)
            k = [c for c in (keys or []) if c in df.columns]
            if k:
                df = df.drop_duplicates(subset=k, keep="last")
        except Exception as e:                         # unreadable: kept aside, never deleted
            bak = path.with_name(f"{path.stem}.{int(_t.time())}.unreadable.parquet")
            path.rename(bak)
            log(f"Recording part {path.name} could not be read ({e}); kept as {bak.name}")
    sort = [c for c in ("ts", "t") if c in df.columns][:1]
    if sort:
        df = df.sort_values(sort, kind="stable")
    tmp = path.with_name(path.name + ".tmp")
    df.to_parquet(tmp, compression="zstd", index=False)
    tmp.replace(path)
    return len(df)


class Recorder:
    def __init__(self, data_dir: Path, source: str, day: str):
        d = Path(data_dir) / "recordings"
        d.mkdir(parents=True, exist_ok=True)
        self.path = d / f"{source}_{day}.sqlite"
        self.day = day                            # 2.79: which day this recording is (the daily summary checks it)
        self.window = None if source == "sim" else session_window(day)      # 2.42: no stale night / after-close prices
        self.ac_window = None if source in ("sim", "replay") else after_close_window(day)   # 3.48: F&O after the close
        self.db = sqlite3.connect(str(self.path), check_same_thread=False)
        try:                                       # 3.46: same durability behaviour as live/store.py's live.db
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:
            pass
        self.closed = False                       # 2.48: set by close()
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS minutes (ts INTEGER, key TEXT, ltp REAL, vol REAL, oi REAL, iv REAL,
              bid REAL, ask REAL, tbq REAL, tsq REAL, cvd REAL, ntrd REAL);
            CREATE INDEX IF NOT EXISTS minutes_key ON minutes(key, ts);
            -- 3.48: every price after the underlying's close while F&O still trades (the closing auction window)
            CREATE TABLE IF NOT EXISTS after_close (ts INTEGER, key TEXT, ltp REAL, vol REAL, oi REAL, iv REAL,
              bid REAL, ask REAL, tbq REAL, tsq REAL, cvd REAL);
            CREATE TABLE IF NOT EXISTS metrics (ts INTEGER, sym TEXT, data TEXT);
            CREATE INDEX IF NOT EXISTS metrics_sym ON metrics(sym, ts);
            -- 2.31 data vault: full option chains (every strike), every headline, the market around it
            CREATE TABLE IF NOT EXISTS chains (ts INTEGER, sym TEXT, expiry TEXT, spot REAL, strike REAL, side TEXT, key TEXT,
              ltp REAL, bid REAL, ask REAL, oi REAL, oi_chg REAL, vol REAL, iv REAL, delta REAL);
            CREATE TABLE IF NOT EXISTS news (ts REAL, seen INTEGER, source TEXT, title TEXT, link TEXT, syms TEXT, tone INTEGER);
            CREATE TABLE IF NOT EXISTS context (ts INTEGER, kind TEXT, data TEXT);
            -- 2.31 candle scanner: every pattern on every timeframe as each candle closed, and the day's 1-minute candles
            CREATE TABLE IF NOT EXISTS candles (ts INTEGER, sym TEXT, tf TEXT, bar_t REAL, pattern TEXT, dir INTEGER,
              alertable INTEGER, level_atr REAL, close REAL);
            CREATE TABLE IF NOT EXISTS bars (sym TEXT, t REAL, o REAL, h REAL, l REAL, c REAL, v REAL);
            -- 2.33 data quality guard: bad prints, big moves confirmed, crossed quotes, stale instruments
            CREATE TABLE IF NOT EXISTS quality (ts INTEGER, key TEXT, sym TEXT, kind TEXT, what TEXT, a REAL, b REAL);""")
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(minutes)")}
            if "ntrd" not in cols:            # 3.77: a day file started before the trade-count column existed
                self.db.execute("ALTER TABLE minutes ADD COLUMN ntrd REAL")
                # older rows keep NULL ntrd -> that day's replayed flow is "approximate" (the stated fallback)
            self.db.commit()
        self.rows = 0
        self.counts = {"chains": 0, "chain_rows": 0, "news": 0, "context": 0, "candles": 0, "bars": 0}

    def in_window(self, ts) -> bool:
        return self.window is None or (self.window[0] <= float(ts) <= self.window[1])

    def snapshot(self, ts: int, state, metrics: dict, slim):
        if not self.in_window(ts):
            return
        with state.lock:
            rows = [(ts, i.key, i.ltp, i.vol, i.oi, i.iv, i.bid, i.ask, i.tbq, i.tsq, i.cvd, getattr(i, "ntrd", None))
                    for i in state.insts.values() if i.ltp]
        mrows = [(ts, s, json.dumps(slim(m), default=str)) for s, m in metrics.items()]
        with self.lock:
            self.db.executemany("INSERT INTO minutes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            self.db.executemany("INSERT INTO metrics VALUES (?,?,?)", mrows)
            self.db.commit()
        self.rows += len(rows)

    def snapshot_after_close(self, ts: int, state) -> int:
        """3.48: one minute of every instrument's price after the close (no metrics: the analysis has stopped)."""
        if self.ac_window is None or not (self.ac_window[0] <= float(ts) <= self.ac_window[1]) or self.closed:
            return 0
        with state.lock:
            rows = [(ts, i.key, i.ltp, i.vol, i.oi, i.iv, i.bid, i.ask, i.tbq, i.tsq, i.cvd)
                    for i in state.insts.values() if i.ltp]
        with self.lock:
            self.db.executemany("INSERT INTO after_close VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
            self.db.commit()
        self.counts["after_close"] = self.counts.get("after_close", 0) + len(rows)
        return len(rows)

    def chain(self, ts: int, res: dict):
        """One full option chain snapshot (every strike, both sides) as the app fetched it."""
        if not self.in_window(ts):
            return 0
        rows = []
        for r in res.get("rows") or []:
            for side in ("CE", "PE"):
                o = r.get(side) or {}
                if o.get("ltp") is None and o.get("oi") is None:
                    continue
                rows.append((ts, res.get("sym"), res.get("expiry"), res.get("spot"), r.get("strike"), side, o.get("key"),
                             o.get("ltp"), o.get("bid"), o.get("ask"), o.get("oi"), o.get("oi_chg"), o.get("vol"), o.get("iv"),
                             o.get("delta")))
        if not rows:
            return 0
        with self.lock:
            self.db.executemany("INSERT INTO chains VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            self.db.commit()
        self.counts["chains"] += 1
        self.counts["chain_rows"] += len(rows)
        return len(rows)

    def news(self, items: list, seen_ts: float):
        rows = [(float(n.get("ts") or seen_ts), int(seen_ts), n.get("source"), n.get("title"), n.get("link"),
                 ",".join(n.get("syms") or []), n.get("tone")) for n in items if n.get("title")]
        if rows:
            with self.lock:
                self.db.executemany("INSERT INTO news VALUES (?,?,?,?,?,?,?)", rows)
                self.db.commit()
            self.counts["news"] += len(rows)
        return len(rows)

    def context(self, ts: int, kind: str, data: dict):
        with self.lock:
            self.db.execute("INSERT INTO context VALUES (?,?,?)", (ts, kind, json.dumps(data, default=str)))
            self.db.commit()
        self.counts["context"] += 1

    def candles(self, rows: list):
        """[(ts, sym, tf, bar_t, pattern, dir, alertable, level_atr, close)]"""
        rows = [r for r in rows if self.in_window(r[0])]
        if rows:
            with self.lock:
                self.db.executemany("INSERT INTO candles VALUES (?,?,?,?,?,?,?,?,?)", rows)
                self.db.commit()
            self.counts["candles"] += len(rows)

    def quality(self, rows: list):
        """[(ts, key, sym, kind, what, a, b)] from live/dataguard.py"""
        rows = [r for r in rows if self.in_window(r[0])]
        if rows:
            with self.lock:
                self.db.executemany("INSERT INTO quality VALUES (?,?,?,?,?,?,?)", rows)
                self.db.commit()
            self.counts["quality"] = self.counts.get("quality", 0) + len(rows)

    def bars(self, by_sym: dict):
        """The day's 1-minute candles of every index and stock: {sym: [[t, o, h, l, c, v], ...]} (replaces earlier saves
        in this file; merged with an earlier save of the same day when the day is finalized).
        3.96: a minute saved before and not in this save stays. The first save after a restart held only the minutes since
        the restart and wiped the morning before the gap fill had read it."""
        return self._save_bars(by_sym, 0.0)

    def last_minute(self) -> float | None:
        """3.96: the last minute the app was recording today: how long was it away?"""
        with self.lock:
            return self.db.execute("SELECT MAX(ts) FROM minutes").fetchone()[0]

    def bars_tail(self, by_sym: dict, since: float):
        """3.96: only the candles from `since` on (every 2 minutes), so a restart finds the last minutes in the recording
        and does not have to ask Upstox for them, one stock at a time."""
        return self._save_bars(by_sym, float(since))

    def _save_bars(self, by_sym: dict, since: float):
        rows = [(s, *map(float, r[:6])) for s, rs in by_sym.items() for r in rs if r[0] >= since and self.in_window(r[0])]
        have = {(r[0], r[1]) for r in rows}
        with self.lock:
            rows += [r for r in self.db.execute("SELECT sym, t, o, h, l, c, v FROM bars WHERE t >= ?", (since,)).fetchall()
                     if (r[0], r[1]) not in have]
            self.db.execute("DELETE FROM bars WHERE t >= ?", (since,))
            self.db.executemany("INSERT INTO bars VALUES (?,?,?,?,?,?,?)", rows)
            self.db.commit()
        if not since:
            self.counts["bars"] = len(rows)
        return len(rows)

    def health(self) -> dict:
        """What today's recording holds so far (the System page's Data vault card). 2.96: counted at most once a minute:
        13 counts over the day's tables held the recording's lock (and so the live loop's saving) for 1-4 s on every
        System page refresh."""
        hit = getattr(self, "_health", None)
        if hit and time.time() - hit[0] < 60:
            return dict(hit[1])
        out = self._health_now()
        self._health = (time.time(), out)
        return dict(out)

    def _health_now(self) -> dict:
        out = {}
        with self.lock:
            for t, q in (("minute_rows", "SELECT COUNT(*) FROM minutes"), ("minutes", "SELECT COUNT(DISTINCT ts) FROM minutes"),
                         ("instruments", "SELECT COUNT(DISTINCT key) FROM minutes"), ("chain_snaps", "SELECT COUNT(DISTINCT ts || sym) FROM chains"),
                         ("chain_syms", "SELECT COUNT(DISTINCT sym) FROM chains"), ("chain_rows", "SELECT COUNT(*) FROM chains"),
                         ("news", "SELECT COUNT(*) FROM news"), ("context", "SELECT COUNT(*) FROM context"),
                         ("candles", "SELECT COUNT(*) FROM candles"), ("candle_tfs", "SELECT COUNT(DISTINCT tf) FROM candles"),
                         ("quality", "SELECT COUNT(*) FROM quality"),
                         ("first", "SELECT MIN(ts) FROM minutes"), ("last", "SELECT MAX(ts) FROM minutes")):
                try:
                    out[t] = self.db.execute(q).fetchone()[0]
                except Exception:
                    out[t] = None
        return out

    def finalize(self, keep_days: int = 365, log=print):
        """End of day: squeeze the day into compressed Parquet files (about 10x smaller) and drop old days.
        2.42: merged into the day's earlier save (a restart after the close no longer replaces the day), prices
        outside the session window dropped (a scanner started at night recorded the last close as the new day)."""
        try:
            import pandas as pd
            base = self.path.with_suffix("")
            parts = {}
            with self.lock:
                for t in ("minutes", "after_close", "metrics", "chains", "news", "context", "candles", "bars", "quality"):
                    try:
                        parts[t] = pd.read_sql(f"SELECT * FROM {t}", self.db)
                    except Exception:
                        parts[t] = None
            if self.window is not None:
                for t in WINDOWED:
                    df = parts.get(t)
                    col = "t" if t == "bars" else "ts"
                    if df is not None and len(df) and col in df.columns:
                        parts[t] = df[(df[col] >= self.window[0]) & (df[col] <= self.window[1])]
            ac = parts.get("after_close")                 # 3.48: only its own window (none: nothing kept)
            if ac is not None and len(ac):
                parts["after_close"] = ac[(ac["ts"] >= self.ac_window[0]) & (ac["ts"] <= self.ac_window[1])] \
                    if self.ac_window is not None else ac.iloc[0:0]
            total = {}
            for t, df in parts.items():
                if df is not None and len(df):
                    total[t] = merge_write(Path(f"{base}_{t}.parquet"), df, PART_KEYS.get(t), log,
                                           merge=self.window is not None)      # a simulator day is replaced, as before
            self.close()
            self.path.unlink(missing_ok=True)
            log(f"Saved the {self.day} recording ({total.get('minutes', 0):,} minute rows for the day)" if total
                else f"Nothing new to save in the {self.day} recording")
        except Exception as e:
            log(f"Compressing the recording failed (kept as is): {e}")
        import datetime as _dt
        cutoff = (_dt.date.today() - _dt.timedelta(days=keep_days)).isoformat()
        for f in self.path.parent.glob("*"):
            day = f.stem.split("_")[1] if "_" in f.stem else ""
            if day and day < cutoff:
                f.unlink(missing_ok=True)

    def last_metrics(self) -> dict:
        with self.lock:
            r = self.db.execute("SELECT sym, data FROM metrics WHERE ts = (SELECT MAX(ts) FROM metrics)").fetchall()
        return {s: json.loads(d) for s, d in r}

    def close(self):
        with self.lock:
            self.db.close()
            self.closed = True                    # 2.48: readers (Options lens) fall back to the saved Parquet files


def size_mb(data_dir: Path) -> float:
    d = Path(data_dir) / "recordings"
    return round(sum(f.stat().st_size for f in d.glob("*") if f.is_file()) / 1e6, 1) if d.exists() else 0.0


# ---------------------------------------------------------------- outcome tracking
OUTCOME_SQL = """
CREATE TABLE IF NOT EXISTS outcomes (
  alert_id INTEGER PRIMARY KEY, source TEXT, day TEXT, ts REAL, sym TEXT, kind TEXT, direction TEXT,
  severity INTEGER, is_index INTEGER, p0 REAL, o0 REAL, opt_key TEXT, thr REAL,
  r5 REAL, r15 REAL, r60 REAL, o5 REAL, o15 REAL, o60 REAL, mfe REAL, mae REAL, omax REAL, omin REAL,
  result TEXT, resolved_ts REAL, features TEXT);
CREATE INDEX IF NOT EXISTS outcomes_kind ON outcomes(source, kind);
CREATE INDEX IF NOT EXISTS outcomes_src_ts ON outcomes(source, ts);
"""


class Tracker:
    """Grades each directional alert over the next 60 minutes.
    With an option idea: hit = option +20% before -20%. Without: price moves `thr`% in the alert's
    direction before the same against it. Neither within 60 minutes = flat."""

    def __init__(self, store, source):
        self.store = store
        self.source = source
        with store.lock:
            store.db.executescript(OUTCOME_SQL)
            store.db.commit()
        self.open: dict[int, dict] = {}

    def add(self, a: dict, m: dict, state, now_ts: float, features: dict):
        if a["direction"] not in ("up", "down") or not a.get("price"):
            return
        o = a.get("option")
        oi = state.get(o["key"]) if o else None
        sig = (m or {}).get("sigma_1m") or 0.05
        thr = max(0.15 if a.get("is_index") else 0.3, sig * math.sqrt(30))
        rec = {"alert_id": a["id"], "source": self.source, "day": a["day"], "ts": now_ts, "sym": a["sym"],
               "kind": a["kind"], "direction": a["direction"], "severity": a["severity"],
               "is_index": int(bool(a.get("is_index"))), "p0": a["price"], "o0": oi.ltp if oi and oi.ltp else None,
               "opt_key": o["key"] if o else None, "thr": round(thr, 3), "mfe": 0.0, "mae": 0.0,
               "omax": 0.0, "omin": 0.0, "result": None, "features": json.dumps(features, default=str)}
        cols = list(rec)
        with self.store.lock:
            self.store.db.execute(f"INSERT OR REPLACE INTO outcomes({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                                  [rec[c] for c in cols])
            self.store.db.commit()
        rec["und_key"] = a.get("und_key")
        self.open[a["id"]] = rec

    PROGRESS = ("alert_id", "r5", "r15", "r60", "o5", "o15", "o60", "mfe", "mae", "omax", "omin", "result", "resolved_ts")

    def waiting(self, day: str, now_ts: float) -> list:
        """3.96: the alerts of the last hour whose grading an app restart cut off, each with how far it had come."""
        with self.store.lock:
            rows = self.store.db.execute(
                f"SELECT {', '.join(self.PROGRESS)} FROM outcomes WHERE day=? AND source=? AND ts > ? AND r60 IS NULL ORDER BY ts, alert_id",
                (day, self.source, now_ts - 3600)).fetchall()
        return [dict(zip(self.PROGRESS, r)) for r in rows]

    def resume(self, rows: list, key_of) -> int:
        """3.96: go on grading them. Until 3.95 a restart left them without a result for good (274 on 23 Dec, 286 on 22 Dec).
        A tick replay is given the same rows: its copy of live.db only knows how they ended."""
        n = 0
        for given in rows:
            aid = given["alert_id"]
            with self.store.lock:
                cur = self.store.db.execute("SELECT * FROM outcomes WHERE alert_id=? AND source=?", (aid, self.source))
                row = cur.fetchone()
                cols = [c[0] for c in cur.description]
                if row is None or aid in self.open:
                    continue
                r = dict(zip(cols, row))
                if any(r[k] != v for k, v in given.items()):
                    self.store.db.execute(f"UPDATE outcomes SET {', '.join(k + '=?' for k in given)} WHERE alert_id=?", [*given.values(), aid])
                    self.store.db.commit()
            r.update(given)
            r.update({k: r[k] or 0.0 for k in ("mfe", "mae", "omax", "omin")}, und_key=key_of(r["sym"]))
            self.open[aid] = r
            n += 1
        return n

    def update(self, state, now_ts: float, force=False):
        done = []
        for aid, r in list(self.open.items()):
            u = state.get(r["und_key"]) if r.get("und_key") else None
            px = u.ltp if u and u.ltp else None
            sgn = 1 if r["direction"] == "up" else -1
            mins = (now_ts - r["ts"]) / 60
            ch = {}
            if px:
                mv = (px / r["p0"] - 1) * 100 * sgn
                r["mfe"], r["mae"] = max(r["mfe"], mv), min(r["mae"], mv)
                r["_mv"] = mv
            if r["o0"]:
                oi = state.get(r["opt_key"])
                if oi and oi.ltp:
                    om = (oi.ltp / r["o0"] - 1) * 100
                    r["omax"], r["omin"] = max(r["omax"], om), min(r["omin"], om)
                    r["_om"] = om
            for h in HORIZONS:
                if mins >= h and r.get(f"r{h}") is None:
                    r[f"r{h}"] = round(r.get("_mv", 0.0), 3)
                    r[f"o{h}"] = round(r["_om"], 2) if r.get("_om") is not None else None
                    ch[f"r{h}"], ch[f"o{h}"] = r[f"r{h}"], r[f"o{h}"]
            if r["result"] is None:
                if r["o0"]:
                    if r["omax"] >= OPT_TARGET:
                        r["result"] = "hit"
                    elif r["omin"] <= -OPT_STOP:
                        r["result"] = "miss"
                else:
                    if r["mfe"] >= r["thr"]:
                        r["result"] = "hit"
                    elif r["mae"] <= -r["thr"]:
                        r["result"] = "miss"
                if r["result"]:
                    r["resolved_ts"] = now_ts
                    ch.update(result=r["result"], resolved_ts=now_ts)
            final = mins >= 60 or force
            if final and r["result"] is None:
                r["result"], r["resolved_ts"] = "flat", now_ts
                ch.update(result="flat", resolved_ts=now_ts)
            ch.update(mfe=round(r["mfe"], 3), mae=round(r["mae"], 3), omax=round(r["omax"], 2), omin=round(r["omin"], 2))
            if final:
                for h in HORIZONS:          # session ended early: fill what we have
                    if r.get(f"r{h}") is None:
                        ch[f"r{h}"] = round(r.get("_mv", 0.0), 3)
                        ch[f"o{h}"] = round(r["_om"], 2) if r.get("_om") is not None else None
                done.append(aid)
            with self.store.lock:
                self.store.db.execute(f"UPDATE outcomes SET {', '.join(k + '=?' for k in ch)} WHERE alert_id=?",
                                      [*ch.values(), aid])
        if self.open:
            with self.store.lock:
                self.store.db.commit()
        for aid in done:
            self.open.pop(aid, None)
        return done


def outcomes(store, source=None, day=None, limit=5000, cols: str = "*") -> list:
    q, args = f"SELECT {cols} FROM outcomes WHERE 1=1", []
    if source:
        q += " AND source=?"
        args.append(source)
    if day:
        q += " AND day=?"
        args.append(day)
    q += " ORDER BY ts DESC LIMIT ?"
    args.append(limit)
    if getattr(store, "rdb", None) is not None:
        # 2.99: on a reader connection, not under the store's lock: the 5-minute scorecard read 5,000 rows here holding
        # the lock for ~2.8 s, and the alert tracker (and every alert and paper write) waited behind it
        try:
            return [dict(r) for r in store._read(q, args)]
        except sqlite3.OperationalError:
            return []
    with store.lock:
        try:
            return [dict(r) for r in store.db.execute(q, args).fetchall()]
        except sqlite3.OperationalError:
            return []


SCORECARD_COLS = "kind, is_index, severity, result, o15, o60, r15"     # 2.81: only what the scorecard reads


def scorecard_span(store, source, limit: int = 5000) -> dict:
    """3.74: which days the scorecard's table covers (the same latest `limit` outcomes scorecard() reads, graded
    ones only), so the page can say "Fri 11 Dec – Tue 15 Dec, 4 days" instead of an undated count."""
    q, args = "SELECT day, result FROM outcomes WHERE 1=1", []
    if source:
        q += " AND source=?"
        args.append(source)
    q += " ORDER BY ts DESC LIMIT ?"
    args.append(limit)
    try:
        if getattr(store, "rdb", None) is not None:
            rows = [tuple(r) for r in store._read(q, args)]
        else:
            with store.lock:
                rows = [tuple(r) for r in store.db.execute(q, args).fetchall()]
    except Exception:
        return {}
    days = sorted({str(d) for d, res in rows if res and d})
    return {"first": days[0], "last": days[-1], "days": len(days)} if days else {}


def scorecard(store, source) -> dict:
    """Hit rates by alert type. Keys: (kind, is_index) and (kind, is_index, severity).
    2.81: reads only the columns it uses (the same rows in the same order; the stored facts of each alert, ~1 KB a row,
    are no longer loaded and sorted every 5 minutes)."""
    rows = [r for r in outcomes(store, source, cols=SCORECARD_COLS) if r["result"]]
    groups = {}
    for r in rows:
        for k in ((r["kind"], r["is_index"]), (r["kind"], r["is_index"], r["severity"]), (r["kind"],)):
            g = groups.setdefault(k, {"n": 0, "hits": 0, "misses": 0, "o15": [], "o60": [], "r15": [], "recent": [], "money": []})
            g["n"] += 1
            g["hits"] += r["result"] == "hit"
            g["misses"] += r["result"] == "miss"
            mv = money_of(r)                         # 3.64: the money grade (+20 / -20 / the 60-minute change)
            if mv is not None:
                g["money"].append(mv)
            for f in ("o15", "o60", "r15"):
                if r.get(f) is not None:
                    g[f].append(r[f])
            if len(g["recent"]) < 20 and r["result"] in ("hit", "miss"):
                g["recent"].append(r["result"] == "hit")
    out = {}
    for k, g in groups.items():
        avg = lambda xs: round(sum(xs) / len(xs), 2) if xs else None
        dec = g["hits"] + g["misses"]
        # hit rate among decided alerts (option +20% first vs -20% first); flat hours are not counted as failures
        out[k] = {"n": g["n"], "decided": dec, "hits": g["hits"], "misses": g["misses"],
                  "flat_pct": round((g["n"] - dec) / g["n"] * 100) if g["n"] else None,
                  "hit_rate": round(g["hits"] / dec * 100) if dec else None,
                  "avg_o15": avg(g["o15"]), "avg_o60": avg(g["o60"]), "avg_r15": avg(g["r15"]),
                  "recent_rate": round(sum(g["recent"]) / len(g["recent"]) * 100) if g["recent"] else None,
                  "recent_n": len(g["recent"]),
                  # 3.64 (claude/fit_audit_1213.md): worked / failed / neither out of ALL graded, and the money grade
                  "worked_pct": round(g["hits"] / g["n"] * 100) if g["n"] else None,
                  "failed_pct": round(g["misses"] / g["n"] * 100) if g["n"] else None,
                  "money": avg(g["money"]), "money_n": len(g["money"])}
    return out


def money_of(r: dict) -> float | None:
    """3.64 money grade of one graded alert with an option: +20 when +20% came first, -20 when -20% came first,
    else the option's change at 60 minutes (% of the premium). None without an option result."""
    res = r.get("result")
    has_opt = r.get("o60") is not None or r.get("o15") is not None
    if not has_opt:
        return None
    if res == "hit":
        return OPT_TARGET
    if res == "miss":
        return -OPT_STOP
    return float(r["o60"]) if res == "flat" and r.get("o60") is not None else None


# ---------------------------------------------------------------- confluence, levels, score
def evidence(m: dict, direction: str, market: dict | None = None) -> list:
    """Independent facts that agree (+1) or disagree (-1) with the alert direction."""
    if direction not in ("up", "down") or not m:
        return []
    s = 1 if direction == "up" else -1
    ev = []
    def add(val, label_up, label_down, neutral_band=0.0):
        if val is None or abs(val) <= neutral_band:
            return
        agree = (val > 0) == (s > 0)
        ev.append({"label": label_up if val > 0 else label_down, "agree": agree})
    add(m.get("vs_vwap_pct"), "above VWAP", "below VWAP", 0.05)
    f = m.get("fut") or {}
    if f.get("buildup_sign"):
        add(f["buildup_sign"], (f.get("buildup_label") or "").lower(), (f.get("buildup_label") or "").lower())
    add(m.get("ret_15m"), "rising 15 min", "falling 15 min", 0.1)
    if m.get("or_high") and m.get("spot"):
        if m["spot"] > m["or_high"]:
            add(1, "above opening range", "")
        elif m["spot"] < m["or_low"]:
            add(-1, "", "below opening range")
    fl = m.get("flow") or {}
    add(fl.get("delta_pct_5m"), "buyers aggressive (order flow)", "sellers aggressive (order flow)", 15)
    un = [u for u in (m.get("opt") or {}).get("unusual") or []]
    if un:
        d = sum(1 if u["direction"] == "up" else -1 for u in un)
        add(d, "option flow bullish", "option flow bearish")
    if market and not m.get("is_index") and market.get("ret_15m") is not None:
        add(market["ret_15m"], "market rising", "market falling", 0.08)
    if (m.get("rel_vol") or 0) >= 1.5:
        ev.append({"label": f"volume {m['rel_vol']:.1f}× normal", "agree": True})
    return ev


def levels(m: dict, direction: str, state) -> dict:
    """Invalidation (where the idea is wrong) and a first target, from real levels on the chart."""
    spot = m.get("spot")
    if not spot or direction not in ("up", "down"):
        return {}
    sig = (m.get("sigma_1m") or 0.05) / 100
    o = m.get("opt") or {}
    bars = state.bars.get(m["sym"])
    recent = list(bars.bars)[-15:] if bars else []
    lo15 = min(b[3] for b in recent) if recent else None
    hi15 = max(b[2] for b in recent) if recent else None
    gap = 0.0015
    if direction == "up":
        below = [x for x in (m.get("vwap"), m.get("or_high") if (m.get("or_high") or 1e18) < spot else None,
                             o.get("support"), lo15) if x and x < spot * (1 - gap)]
        stop = max(below) if below else spot * (1 - sig * math.sqrt(30))
        above = [x for x in (o.get("resistance"), m.get("day_h")) if x and x > spot * (1 + 0.002)]
        target = min(above) if above else spot * (1 + 1.5 * sig * math.sqrt(60))
    else:
        above = [x for x in (m.get("vwap"), m.get("or_low") if (m.get("or_low") or 0) > spot else None,
                             o.get("resistance"), hi15) if x and x > spot * (1 + gap)]
        stop = min(above) if above else spot * (1 + sig * math.sqrt(30))
        below = [x for x in (o.get("support"), m.get("day_l")) if x and x < spot * (1 - 0.002)]
        target = max(below) if below else spot * (1 - 1.5 * sig * math.sqrt(60))
    # sanity: a stop inside the noise of the next 15 minutes is hit by chance, and a target beyond what the rest of
    # the session can usually travel is a wish. Both made reward:risk numbers like 18 that meant nothing.
    d = 1 if direction == "up" else -1
    min_stop = max(0.003, sig * math.sqrt(15))
    max_tgt = max(0.004, 1.5 * sig * math.sqrt(120))
    if abs(spot - stop) / spot < min_stop:
        stop = spot * (1 - d * min_stop)
    elif abs(spot - stop) / spot > max_tgt:          # the nearest level is too far: use a volatility stop instead
        stop = spot * (1 - d * max(min_stop, sig * math.sqrt(30)))
    if abs(target - spot) / spot > max_tgt:
        target = spot * (1 + d * max_tgt)
    risk, reward = abs(spot - stop), abs(target - spot)
    return {"stop": round(stop, 2), "target": round(target, 2), "rr": round(reward / risk, 2) if risk else None,
            "stop_pct": round(risk / spot * 100, 2), "target_pct": round(reward / spot * 100, 2)}


def signal_score(sev: int, ev: list, stats: dict | None, regime_adj: int = 0, model_p: float | None = None) -> int:
    agree = sum(e["agree"] for e in ev)
    against = sum(not e["agree"] for e in ev)
    s = 35 + 8 * sev + 7 * agree - 9 * against + regime_adj
    if stats and stats.get("decided", 0) >= 15 and stats.get("hit_rate") is not None:
        s += (stats["hit_rate"] - 55) * 0.6
    if model_p is not None:
        s = 0.5 * s + 0.5 * model_p * 100
    return int(max(1, min(99, round(s))))
