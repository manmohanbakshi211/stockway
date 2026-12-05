"""Moment record (3.35): every 5 minutes, what the app's reads said about the market and every F&O stock, kept per day.

Mandeep, 5 Dec 2026: "saare combinations note bhi karna alerts ke, market, news and chart analysis ke, trades ke taaki
har month jaise jaise data badha hota jaaye vaise vaise hum starting se lekar latest tak sab fusions test kar sakein ...
everymoment sharp record". The minute prices, chains, news, metrics, alerts, paper trades and chart-read grades were
already recorded; the newer reads (the market's temperature and heat, each stock's pace vs its typical day, the odds
that its day's high / low is in, the in-play rank, today's expected size) lived only in memory. This keeps them:
data/moments/<source>_<day>.parquet, one market row ("_MARKET") and one row per stock every 5 minutes, rewritten every
15 minutes (a restart loses at most that), read by the Fusion Lab (lab/fusionlab.py, facts "t_"). Information only.
"""
from __future__ import annotations

import datetime as dt
import statistics
import time
from pathlib import Path

from .clock import IST


class Moments:
    def __init__(self, engine, every_s: int = 300, flush_s: int = 900):
        self.e, self.every_s, self.flush_s = engine, every_s, flush_s
        self.rows, self.day, self.last, self.flushed = [], None, 0.0, 0.0

    def path(self, day: str) -> Path:
        src = getattr(self.e, "source", None) or "upstox"
        return Path(self.e.data_dir) / "moments" / f"{src}_{day}.parquet"

    def tick(self, now: dt.datetime) -> int:
        t = now.timestamp()
        if t - self.last < self.every_s:
            return 0
        hm = now.astimezone(IST).strftime("%H:%M")
        if not ("09:15" <= hm <= "15:30"):
            return 0
        day = now.astimezone(IST).date().isoformat()
        if day != self.day:
            self.flush()
            self.day, self.rows = day, self._load(day)
        self.last = t
        new = self.snapshot(now)
        self.rows += new
        if t - self.flushed >= self.flush_s:
            self.flush()
        return len(new)

    def _load(self, day: str) -> list:
        p = self.path(day)
        if not p.exists():
            return []
        try:
            import pandas as pd
            return pd.read_parquet(p).to_dict("records")
        except Exception:
            return []

    def snapshot(self, now: dt.datetime) -> list:
        from lab import reach as R
        e = self.e
        t = round(now.timestamp())
        day = now.astimezone(IST).date()
        tp = getattr(e, "temperature", None) or {}
        em = (getattr(e, "_em_cache", None) or {}).get("out") or {}
        rows = [{"ts": t, "sym": "_MARKET", "temp": tp.get("temp"), "heat": tp.get("heat"), "act": tp.get("act"),
                 "em_x": (em.get("NIFTY") or {}).get("x_normal"),
                 **{f"p_{k}": v for k, v in (tp.get("parts") or {}).items()}}]
        rv = R.view(e.data_dir)
        mins = int((t - dt.datetime.combine(day, dt.time(9, 15), tzinfo=IST).timestamp()) // 60)
        inplay = getattr(e, "inplay", None) or {}
        for sym, m in list((getattr(e, "metrics", {}) or {}).items()):
            try:
                rows_d = [r for r in (((e.daily or {}).get(sym) or {}).get("d_ohlc") or []) if r and r[1] and str(r[0])[:10] < day.isoformat()]
                md = statistics.median([(float(r[2]) - float(r[3])) / float(r[1]) for r in rows_d[-20:]]) if len(rows_d) >= 10 else None
                b = e.state.bars.get(sym) if getattr(e, "state", None) else None
                cl = b.closes(31) if b else []
                act = ((max(cl) - min(cl)) / cl[-1] / md) if md and len(cl) >= 31 and cl[-1] else None
                o, sp = m.get("day_o"), m.get("spot")
                ex = R.day_extreme_in(rv, mins, ((sp / o - 1) / md) if o and sp and md else None) if rv.get("ok") else None
                rows.append({"ts": t, "sym": sym, "act": round(act, 3) if act is not None else None,
                             "hi_in": (ex or {}).get("high_in"), "lo_in": (ex or {}).get("low_in"),
                             "inplay": inplay.get(sym)})
            except Exception:
                continue
        return rows

    def flush(self) -> int:
        if not self.rows or not self.day:
            return 0
        try:
            import pandas as pd
            p = self.path(self.day)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            pd.DataFrame(self.rows).to_parquet(tmp, index=False)
            tmp.replace(p)
            self.flushed = time.time()
            return len(self.rows)
        except Exception:
            return 0


def read(data_dir, source: str, day: str):
    p = Path(data_dir) / "moments" / f"{source}_{day}.parquet"
    if not p.exists():
        return None
    try:
        import pandas as pd
        return pd.read_parquet(p)
    except Exception:
        return None


def facts_at(df, sym: str, t: float, direction: str) -> dict:
    """The moment facts ("t_") of one signal: the market row and the stock's row at or before t (within 10 minutes)."""
    if df is None or not len(df):
        return {}
    sg = 1.0 if direction == "up" else -1.0
    out = {}
    for who in ("_MARKET", sym):
        g = df[(df["sym"] == who) & (df["ts"] <= t) & (df["ts"] >= t - 600)]
        if not len(g):
            continue
        r = g.iloc[-1].to_dict()
        if who == "_MARKET":
            if r.get("temp") is not None and r["temp"] == r["temp"]:
                out["t_temp_al"] = float(r["temp"]) * sg
            for k in ("heat", "em_x"):
                if r.get(k) is not None and r[k] == r[k]:
                    out["t_" + k] = float(r[k])
        else:
            if r.get("act") is not None and r["act"] == r["act"]:
                out["t_act"] = float(r["act"])
            end = r.get("hi_in") if direction == "up" else r.get("lo_in")
            if end is not None and end == end:
                out["t_end_in"] = float(end)
            if r.get("inplay") is not None and r["inplay"] == r["inplay"]:
                out["t_inplay"] = 1.0
    return out


def live_facts(engine, sym: str, direction: str, now: dt.datetime) -> dict:
    """The same "t_" facts at offer time, from the moment record's newest rows in memory."""
    mo = getattr(engine, "_moments", None)
    if mo is None or not mo.rows:
        return {}
    try:
        import pandas as pd
        return facts_at(pd.DataFrame(mo.rows[-600:]), sym, now.timestamp(), direction)
    except Exception:
        return {}
