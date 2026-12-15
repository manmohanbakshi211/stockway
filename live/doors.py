"""3.60 opening doors (Mandeep, 13 Dec 2026, 04:51: "Banao" - reel 14 of claude/reels_1213.md, The Delta Kid ep. 13).

Where a symbol opens against yesterday's value area and range tells the kind of day:
  - inside yesterday's value area                  -> "balance": a two-sided, range day is expected
  - outside value but inside yesterday's range     -> "lean_up" / "lean_dn": accepted (still outside value at the
                                                      check time) = a trend that way; rejected (back in value) = balance
  - outside yesterday's whole range                -> "gap_up" / "gap_dn": runs (has not come back into the range at
                                                      the check time) = a trend that way; fills (back inside) = no trend
The read at the check time (09:45 by default): "trend" with a direction, or "range". After the close it is graded on
the day: a trend day = |close - open| at least eff_trend of the day's high - low, in the read's direction; and the
move from the check time to the close in the read's direction.

Gun (this file): yesterday's profile from the recorded 1-minute bars (data/recordings/<src>_<day>_bars.parquet): every
minute spreads its weight evenly over the price rows between its low and high; the weight is its volume when the
symbol trades (stocks), else one per minute (time at price: an index has no volume). POC = the heaviest row; the value
area grows from the POC to value_area (70%) of the weight, the heavier side first. Yesterday = the previous NSE session
(live/session.py), only when its recording exists. Bullets: rules/doors.json.
Shadow: computes and records only (data/doors/<src>_<day>.json, data/doors.json); the exit shadow uses the reads for
its "doors" challenger (live/exitshadow.py). Nothing is traded and no alert changes.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path

import numpy as np

RULES = Path(__file__).resolve().parents[1] / "rules" / "doors.json"
DIR, FILE = "doors", "doors.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = {"on": True, "value_area": 0.7, "rows": 50, "check": "09:45", "eff_trend": 0.5, "min_bars": 300}
_LOCK = threading.Lock()


def cfg() -> dict:
    try:
        return {**DEFAULT, **json.loads(RULES.read_text())}
    except Exception:
        return dict(DEFAULT)


def profile(h, l, w, rows: int = 50, va: float = 0.7) -> dict | None:
    """POC / VAL / VAH of one day's 1-minute bars (h, l arrays; w the weight of each minute)."""
    h, l, w = (np.asarray(x, float) for x in (h, l, w))
    ok = np.isfinite(h) & np.isfinite(l) & (h >= l) & (w > 0)
    if ok.sum() < 5:
        return None
    h, l, w = h[ok], l[ok], w[ok]
    lo, hi = float(l.min()), float(h.max())
    if hi <= lo:
        return None
    step = (hi - lo) / rows
    edges = lo + step * np.arange(rows + 1)
    tot = np.zeros(rows)
    i0 = np.clip(((l - lo) / step).astype(int), 0, rows - 1)
    i1 = np.clip(((h - lo) / step).astype(int), 0, rows - 1)
    for a, b, ww in zip(i0, i1, w):
        tot[a:b + 1] += ww / (b - a + 1)
    ip = int(np.argmax(tot))
    lo_i = hi_i = ip
    acc, total = tot[ip], tot.sum()
    while acc < va * total and (lo_i > 0 or hi_i < rows - 1):
        up = tot[hi_i + 1] if hi_i < rows - 1 else -1
        dn = tot[lo_i - 1] if lo_i > 0 else -1
        if up >= dn:
            hi_i += 1
            acc += tot[hi_i]
        else:
            lo_i -= 1
            acc += tot[lo_i]
    return {"poc": round(float((edges[ip] + edges[ip + 1]) / 2), 2), "val": round(float(edges[lo_i]), 2),
            "vah": round(float(edges[hi_i + 1]), 2), "h": round(hi, 2), "l": round(lo, 2)}


def door(o: float, p: dict) -> str:
    if p["val"] <= o <= p["vah"]:
        return "balance"
    if p["l"] <= o <= p["h"]:
        return "lean_up" if o > p["vah"] else "lean_dn"
    return "gap_up" if o > p["h"] else "gap_dn"


def read(dr: str, px: float, p: dict) -> tuple[str, int, str]:
    """(read, direction, what happened) at the check time."""
    if dr == "lean_up":
        return ("trend", 1, "accepted") if px > p["vah"] else ("range", 0, "rejected")
    if dr == "lean_dn":
        return ("trend", -1, "accepted") if px < p["val"] else ("range", 0, "rejected")
    if dr == "gap_up":
        return ("trend", 1, "runs") if px > p["h"] else ("range", 0, "fills")
    if dr == "gap_dn":
        return ("trend", -1, "runs") if px < p["l"] else ("range", 0, "fills")
    return "range", 0, "balance"


from .session import prev_session          # 3.66: lives in the calendar now (live/session.py); kept importable here


def _session_bars(df, day: str):
    from .session import bounds                # 3.66: the day's window from the calendar
    t915, t1530 = bounds(day)
    return df[(df.t >= t915) & (df.t < t1530)].sort_values("t"), t915


def day_reads(data_dir, source: str, day: str, c: dict | None = None) -> dict:
    """{symbol: read} for one recorded day (needs the previous session's recording too)."""
    import pandas as pd
    c = c or cfg()
    rec = Path(data_dir) / "recordings"
    prev = prev_session(dt.date.fromisoformat(day)).isoformat()
    fb, fp = rec / f"{source}_{day}_bars.parquet", rec / f"{source}_{prev}_bars.parquet"
    if not fb.exists() or not fp.exists():
        return {}
    cols = ["sym", "t", "o", "h", "l", "c", "v"]
    td, yd = pd.read_parquet(fb, columns=cols), pd.read_parquet(fp, columns=cols)
    hh, mm = (int(x) for x in str(c.get("check") or "09:45").split(":"))
    chk = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hh, mm), IST).timestamp()
    out = {}
    from . import closes as _cl                           # 3.66: the one previous close for every reader
    pcs = _cl.prev_closes(data_dir, source, day)
    ygroups = {s: g for s, g in yd.groupby("sym")}
    for s, g in td.groupby("sym"):
        if s not in ygroups:
            continue
        y, _ = _session_bars(ygroups[s], prev)
        t, t915 = _session_bars(g, day)
        if len(y) < int(c.get("min_bars", 300)) or len(t) < 30:
            continue
        w = y.v.to_numpy(float) if float(y.v.sum()) > 0 else np.ones(len(y))
        p = profile(y.h.to_numpy(), y.l.to_numpy(), w, int(c.get("rows", 50)), float(c.get("value_area", 0.7)))
        if not p:
            continue
        p["c"] = round(float((pcs.get(s) or (None,))[0] or y.c.iloc[-1]), 2)   # 3.62 / 3.66: official, feed, last bar
        o = float(t.o.iloc[0])
        before = t[t.t + 60 <= chk]
        if not len(before):
            continue
        px = float(before.c.iloc[-1])
        dr = door(o, p)
        rd, di, what = read(dr, px, p)
        r = {"sym": s, "prev": p, "open": round(o, 2), "gap_pct": round((o / p["c"] - 1) * 100, 3), "door": dr, "v": 2,
             "check_px": round(px, 2), "what": what, "read": rd, "dir": di,
             "by_volume": bool(float(y.v.sum()) > 0)}
        if len(t) >= int(c.get("min_bars", 300)) * 0.9:          # the whole session: grade it
            H, L, C = float(t.h.max()), float(t.l.min()), float(t.c.iloc[-1])
            eff = abs(C - o) / (H - L) if H > L else 0.0
            sd = 1 if C > o else -1 if C < o else 0
            r["graded"] = {"eff": round(eff, 3), "day_dir": sd, "trend_day": bool(eff >= float(c.get("eff_trend", 0.5))),
                           "after_pct": round((C / px - 1) * 100, 3)}
        out[s] = r
    return out


def summarise(rows: list, c: dict | None = None) -> dict:
    """By door and by read: how many, trend days, and the move after the check time in the read's direction."""
    g = [r for r in rows if r.get("graded")]
    if not g:
        return {"n": 0}
    base = sum(1 for r in g if r["graded"]["trend_day"]) / len(g)

    def stats(xs):
        if not xs:
            return {"n": 0}
        td = [r for r in xs if r["graded"]["trend_day"]]
        out = {"n": len(xs), "trend_day_pct": round(100 * len(td) / len(xs), 1)}
        tr = [r for r in xs if r["read"] == "trend"]
        if tr:
            right = [r for r in tr if r["graded"]["trend_day"] and r["graded"]["day_dir"] == r["dir"]]
            follow = [r["graded"]["after_pct"] * r["dir"] for r in tr]
            out.update({"trend_reads": len(tr), "trend_right_pct": round(100 * len(right) / len(tr), 1),
                        "follow_pct": round(100 * sum(1 for f in follow if f > 0) / len(tr), 1),
                        "after_avg_pct": round(float(np.mean(follow)), 3)})
        return out
    doors_ = sorted({r["door"] for r in g})
    by_door = {d: stats([r for r in g if r["door"] == d]) for d in doors_}
    by_what = {w: stats([r for r in g if r["what"] == w]) for w in sorted({r["what"] for r in g})}
    ix = [r for r in g if not r["by_volume"]]
    return {"n": len(g), "days": len({r["day"] for r in g}), "dates": sorted({str(r["day"]) for r in g}),   # 3.74
            "base_trend_day_pct": round(100 * base, 1),
            "all": stats(g), "by_door": by_door, "by_what": by_what, "index": stats(ix)}


def _days(data_dir, source: str) -> list:
    rec = Path(data_dir) / "recordings"
    return sorted(f.name[len(source) + 1:len(source) + 11] for f in rec.glob(f"{source}_????-??-??_bars.parquet")) \
        if rec.exists() else []


def build(data_dir, source: str = "upstox", log=print, today: str | None = None) -> dict:
    """Every recorded day not read yet (today's again), then data/doors.json."""
    c = cfg()
    if not c.get("on", True):
        return {}
    data_dir = Path(data_dir)
    with _LOCK:
        d = data_dir / DIR
        d.mkdir(parents=True, exist_ok=True)
        rows, made = [], 0
        for day in _days(data_dir, source):
            f = d / f"{source}_{day}.json"
            if f.exists() and day != today:
                try:
                    rr0 = json.loads(f.read_text())
                    if not rr0 or all(r.get("v") == 2 for r in rr0):    # 3.66: older files are made again (one close)
                        rows += rr0
                        continue
                except Exception:
                    pass
            try:
                rr = [{**r, "day": day} for r in day_reads(data_dir, source, day, c).values()]
            except Exception as e:
                log(f"Doors: {day} skipped: {e}")
                continue
            if rr:
                f.write_text(json.dumps(rr))
                made += 1
            rows += rr
        out = {"made": time.time(), "source": source, "check": c.get("check"), **summarise(rows, c)}
        (data_dir / FILE).write_text(json.dumps(out))
    if made:
        log(f"Doors: {made} day(s) read; {out.get('n', 0)} symbol-days graded")
    return out


def gaps_from_metrics(data_dir, source: str, day: str) -> dict:
    """{symbol: opening gap %} from the day's recorded metrics (change from yesterday's close in the first minutes after
    09:15): for days whose previous session was not recorded."""
    import pyarrow.parquet as pq
    f = Path(data_dir) / "recordings" / f"{source}_{day}_metrics.parquet"
    if not f.exists():
        return {}
    from .session import bounds                # 3.66: the day's open from the calendar
    t915 = bounds(day)[0]
    t = pq.read_table(f, columns=["ts", "sym", "data"], filters=[("ts", ">=", t915), ("ts", "<", t915 + 180)]).to_pandas()
    out = {}
    for s, g in t.sort_values("ts").groupby("sym"):
        for raw in g["data"]:
            try:
                dd = json.loads(raw) if isinstance(raw, str) else raw
                if dd.get("chg_pct") not in (None, 0, 0.0) and dd.get("spot"):
                    out[s] = round(float(dd["chg_pct"]), 3)
                    break
            except Exception:
                continue
    return out


def reads_for(data_dir, source: str, day: str) -> dict:
    """The saved reads of one day ({symbol: read}); computed now if not saved yet."""
    f = Path(data_dir) / DIR / f"{source}_{day}.json"
    try:
        return {r["sym"]: r for r in json.loads(f.read_text())}
    except Exception:
        try:
            return day_reads(data_dir, source, day)
        except Exception:
            return {}


def summary(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / FILE).read_text())
    except Exception:
        return {}
