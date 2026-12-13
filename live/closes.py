"""3.62 closing prices that match the exchange (Mandeep, 13 Dec 2026, 05:47: "Ye bhi ensure karo ki closing market price
or humari app mein price same ho mujhe kai baar difference mila").

Why they differed: since 7 Dec 2026 stocks trade continuously only to 15:30 and then go through the closing auction
(15:30-15:40, order entry ends at a random moment between 15:38 and 15:40; claude/exchange_rules_348.md). A stock's
official close is its auction price and an index's official close is worked out from those, about 15:40. The app kept
the last trade before 15:30 as the day's close (chart, Live page after the close). On 11 Dec: Nifty 25,941.95 until
15:37, then 25,921.80 from 15:40; 218 stocks' last price before 15:30 vs after the auction: median 0.13% apart,
43 more than 0.3% (SIEMENS -0.91%).

Gun (this file), three moments:
  - the evening (end of the after-close recording, 15:46): every underlying's last price in the feed, after the
    auction = the provisional close (data/closes/<day>.json "provisional"), with the app's own last 1-minute close
    before 15:30 kept next to it ("app");
  - the next session's first minutes: the broker's previous close (the feed's cp) of every underlying = the official
    close of that day ("official"); it wins over the provisional one;
  - close_for(day, symbol): official, else provisional - used by the chart's last session and today's saved bars, the
    Live page's last session, and the opening doors' yesterday's close.
A report per day compares the app's old close with the best close (data/closes.json; System & logins page).
Bullets: rules/closes.json.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path

import numpy as np

RULES = Path(__file__).resolve().parents[1] / "rules" / "closes.json"
DIR, FILE = "closes", "closes.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = {"on": True, "provisional_from": "15:41", "official_from": "09:16", "flag_pct": 0.1, "report_days": 10}
_LOCK = threading.Lock()
_CACHE: dict = {}


def cfg() -> dict:
    try:
        return {**DEFAULT, **json.loads(RULES.read_text())}
    except Exception:
        return dict(DEFAULT)


def _path(data_dir, day: str) -> Path:
    return Path(data_dir) / DIR / f"{day}.json"


def load_day(data_dir, day: str) -> dict:
    f = _path(data_dir, day)
    try:
        mt = f.stat().st_mtime
    except OSError:
        return {}
    hit = _CACHE.get(str(f))
    if hit and hit[0] == mt:
        return hit[1]
    try:
        d = json.loads(f.read_text())
    except Exception:
        return {}
    _CACHE[str(f)] = (mt, d)
    return d


def save_day(data_dir, day: str, **parts) -> dict:
    """Merge parts (provisional / official / app and their notes) into the day's file."""
    with _LOCK:
        d = dict(load_day(data_dir, day))
        d["day"] = day
        for k, v in parts.items():
            if isinstance(v, dict) and isinstance(d.get(k), dict):
                d[k] = {**d[k], **v}
            else:
                d[k] = v
        f = _path(data_dir, day)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(d))
        tmp.replace(f)
        _CACHE.pop(str(f), None)
    return d


def close_for(data_dir, day: str, sym: str) -> float | None:
    d = load_day(data_dir, day)
    for k in ("official", "provisional"):
        v = (d.get(k) or {}).get(sym)
        if v:
            return float(v)
    return None


def prev_closes(data_dir, source: str, day: str) -> dict:
    """3.66 (claude/fit_audit_1213.md item 11): every symbol's previous close for `day`, the same for every reader
    (opening facts, doors, gap tests): {sym: (price, where)}. In order: the saved official close of the previous
    session, else its close after the auction, else the feed's previous close read from `day`'s first recorded minutes
    (price / (1 + day change)). A reader with neither falls back to its own last 1-minute close."""
    import pyarrow.parquet as pq
    from .session import bounds, prev_session
    prev = prev_session(dt.date.fromisoformat(str(day)[:10])).isoformat()
    d = load_day(data_dir, prev)
    out = {s: (float(v), "auction close") for s, v in (d.get("provisional") or {}).items() if v}
    out.update({s: (float(v), "official close") for s, v in (d.get("official") or {}).items() if v})
    f = Path(data_dir) / "recordings" / f"{source}_{day}_metrics.parquet"
    if f.exists():
        try:
            t0 = bounds(day)[0]
            t = pq.read_table(f, columns=["ts", "sym", "data"], filters=[("ts", ">=", t0), ("ts", "<", t0 + 180)]).to_pandas()
            for s, g in t.sort_values("ts").groupby("sym"):
                if s in out:
                    continue
                for raw in g["data"]:
                    try:
                        dd = json.loads(raw) if isinstance(raw, str) else raw
                        ch, sp = dd.get("chg_pct"), dd.get("spot")
                        if ch not in (None, 0, 0.0) and sp:
                            out[s] = (round(float(sp) / (1 + float(ch) / 100), 2), "feed's previous close")
                            break
                    except Exception:
                        continue
        except Exception:
            pass
    return out


def source_for(data_dir, day: str, sym: str) -> str | None:
    d = load_day(data_dir, day)
    if (d.get("official") or {}).get(sym):
        return "official close (broker's previous close)"
    if (d.get("provisional") or {}).get(sym):
        return "close after the closing auction"
    return None


def apply_last_close(rows: list, close: float | None) -> list:
    """A session's 1-minute bars ([t, o, h, l, c, v] ...) with the last bar closing at the official close."""
    if not rows or not close:
        return rows
    last = list(rows[-1])
    last[4] = float(close)
    last[2] = max(float(last[2]), float(close))
    last[3] = min(float(last[3]), float(close))
    return rows[:-1] + [last]


def apply_days(rows: list, data_dir, sym: str) -> list:
    """Several sessions' 1-minute bars: each saved day's last bar closes at that day's official / auction close."""
    if not rows:
        return rows
    out, last_of = list(rows), {}
    for n, r in enumerate(out):
        last_of[dt.datetime.fromtimestamp(r[0], IST).date().isoformat()] = n
    for day, n in last_of.items():
        px = close_for(data_dir, day, sym)
        if px:
            out[n] = apply_last_close([out[n]], px)[0]
    return out


def _app_close(engine, sym: str, day: dt.date) -> float | None:
    """The app's own close: the last 1-minute bar before 15:30 of the live feed."""
    try:
        from .session import bounds            # 3.66: the session's close from the calendar
        t1530 = bounds(day)[1]
        rows = [r for r in engine.charts.today_bars(sym) if r[0] < t1530
                and dt.datetime.fromtimestamp(r[0], IST).date() == day]
        return float(rows[-1][4]) if rows else None
    except Exception:
        return None


def snapshot(engine, day: str, now: dt.datetime | None = None) -> int:
    """The evening: each underlying's last price in the feed (after the closing auction) as the provisional close.
    Before provisional_from (no after-close recording that day) the prices are still the pre-auction ones: nothing is
    saved and the next session's official close fills the day."""
    c = cfg()
    if not c.get("on", True) or not getattr(engine, "uni", None) or not getattr(engine, "state", None):
        return 0
    if now is not None and now.strftime("%H:%M") < str(c.get("provisional_from") or "15:41"):
        return 0
    prov, app = {}, {}
    d = dt.date.fromisoformat(day)
    for sym, u in engine.uni.underlyings.items():
        i = engine.state.get(u.key)
        if i is not None and i.ltp:
            prov[sym] = round(float(i.ltp), 2)
        a = _app_close(engine, sym, d)
        if a:
            app[sym] = round(a, 2)
    if not prov:
        return 0
    save_day(engine.data_dir, day, provisional=prov, app=app,
             provisional_at=dt.datetime.now(IST).strftime("%H:%M"))
    build_summary(engine.data_dir)
    return len(prov)


def capture_official(engine, today: dt.date) -> int:
    """The next session: the feed's previous close (cp) of every underlying = the official close of the last session."""
    if not cfg().get("on", True) or not getattr(engine, "uni", None) or not getattr(engine, "state", None):
        return 0
    from .session import prev_session
    prev = prev_session(today).isoformat()
    off = {}
    from .session import bounds                # 3.66: the session's open from the calendar
    t0 = bounds(today)[0]
    for sym, u in engine.uni.underlyings.items():
        i = engine.state.get(u.key)
        if i is not None and i.cp and (i.t or 0) >= t0:      # ticked this session: cp is the last session's close
            off[sym] = round(float(i.cp), 2)
    if not off:
        return 0
    save_day(engine.data_dir, prev, official=off, official_at=f"{today.isoformat()} {dt.datetime.now(IST):%H:%M}")
    build_summary(engine.data_dir)
    return len(off)


def from_recording(data_dir, source: str, day: str, key_sym: dict, c: dict | None = None) -> dict:
    """A recorded day (3.48+: <source>_<day>_after_close.parquet): each underlying's last price at or after
    provisional_from = its close after the auction; the app's old close = the day's last recorded 1-minute bar before
    15:30. Returns {"provisional": {...}, "app": {...}} (empty when the day has no after-close recording)."""
    import pandas as pd
    c = c or cfg()
    rec = Path(data_dir) / "recordings"
    fa = rec / f"{source}_{day}_after_close.parquet"
    if not fa.exists() or not key_sym:
        return {}
    d0 = dt.date.fromisoformat(day)
    hh, mm = map(int, str(c.get("provisional_from") or "15:41").split(":"))
    t_from = dt.datetime.combine(d0, dt.time(hh, mm), IST).timestamp()
    a = pd.read_parquet(fa, columns=["ts", "key", "ltp"])
    a = a[a.key.isin(set(key_sym)) & (a.ts >= t_from) & (a.ltp > 0)].sort_values("ts")
    prov = {key_sym[k]: round(float(v), 2) for k, v in a.groupby("key").ltp.last().items()}
    app = {}
    fb = rec / f"{source}_{day}_bars.parquet"
    if fb.exists() and prov:
        from .session import bounds
        t915, t1530 = bounds(d0)
        b = pd.read_parquet(fb, columns=["sym", "t", "c"])
        b = b[b.sym.isin(set(prov)) & (b.t < t1530) & (b.t >= t915)].sort_values("t")
        app = {s: round(float(v), 2) for s, v in b.groupby("sym").c.last().items()}
    return {"provisional": prov, "app": app} if prov else {}


def backfill(engine, days: int = 10) -> int:
    """Recorded days of the last `days` with an after-close recording and no saved close yet (the app was closed at
    15:46, or the day came before 3.62)."""
    if not cfg().get("on", True) or not getattr(engine, "uni", None):
        return 0
    key_sym = {u.key: s for s, u in engine.uni.underlyings.items()}
    rec = Path(engine.data_dir) / "recordings"
    src = engine.source if engine.source in ("upstox", "kite") else "upstox"
    n = 0
    for f in sorted(rec.glob(f"{src}_????-??-??_after_close.parquet"))[-int(days):]:
        day = f.name[len(src) + 1:len(src) + 11]
        have = load_day(engine.data_dir, day)
        if have.get("provisional") or have.get("official"):
            continue
        r = from_recording(engine.data_dir, src, day, key_sym)
        if r:
            save_day(engine.data_dir, day, **r, provisional_at="from the recording")
            n += 1
    if n:
        build_summary(engine.data_dir)
    return n


def patch_metrics(engine, day: str) -> int:
    """The Live page's last session: each symbol's price and day change at its close after the auction."""
    n = 0
    for sym, m in list((getattr(engine, "metrics", None) or {}).items()):
        px = close_for(engine.data_dir, day, sym)
        if not px or not isinstance(m, dict):
            continue
        m["spot"] = px
        cp = m.get("cp")
        if cp:
            m["chg_pct"] = round((px / float(cp) - 1) * 100, 2)
        if m.get("day_h") is not None and px > float(m["day_h"]):
            m["day_h"] = px
        if m.get("day_l") is not None and px < float(m["day_l"]):
            m["day_l"] = px
        n += 1
    return n


def report_day(d: dict, c: dict | None = None) -> dict | None:
    """The app's old close (last trade before 15:30) against the best close of the day."""
    c = c or cfg()
    best = {**(d.get("provisional") or {}), **(d.get("official") or {})}
    app = d.get("app") or {}
    rows = [(s, float(app[s]), float(best[s])) for s in app if s in best and app[s] and best[s]]
    if not rows:
        return None
    diff = np.array([(b / a - 1) * 100 for _, a, b in rows])
    worst = sorted(rows, key=lambda r: -abs(r[2] / r[1] - 1))[:8]
    idx = {s: {"app": a, "close": b, "diff": round(b - a, 2)} for s, a, b in rows
           if s in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX")}
    return {"day": d.get("day"), "n": len(rows), "official": bool(d.get("official")),
            "median_pct": round(float(np.median(np.abs(diff))), 3),
            "over": int((np.abs(diff) > float(c["flag_pct"])).sum()), "flag_pct": c["flag_pct"],
            "worst": [{"sym": s, "app": a, "close": b, "pct": round((b / a - 1) * 100, 2)} for s, a, b in worst],
            "index": idx}


def build_summary(data_dir) -> dict:
    c = cfg()
    d = Path(data_dir) / DIR
    days = sorted(f.stem for f in d.glob("????-??-??.json")) if d.exists() else []
    reps = [r for r in (report_day(load_day(data_dir, x), c) for x in days[-int(c["report_days"]):]) if r]
    out = {"made": time.time(), "days": reps, "last": reps[-1] if reps else None}
    (Path(data_dir) / FILE).write_text(json.dumps(out))
    return out


def summary(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / FILE).read_text())
    except Exception:
        return {}


def due_official(now: dt.datetime, done: set, running: bool, c: dict | None = None) -> bool:
    c = c or cfg()
    return bool(c.get("on", True)) and running and ("closes_official", now.date().isoformat()) not in done \
        and now.strftime("%H:%M") >= str(c.get("official_from") or "09:16")
