"""3.80 mover-timing shadow (Fable, 18 Dec 2026 - the two "list the day's movers earlier" ideas the recorded-day
research cleared on the days up to then, data/archive/fable_p2/q12_v2.json; Mandeep: "build 3.80 only as shadow").

The current in-play list is picked ONCE at 09:20 and frozen for the day (live/inplay.py: `e.inplay` is set in
`_inplay_tick`, live/nazar.py's in-play source reads that static list). The research replayed recorded days and found
two ideas that list a day's big movers clearly earlier than that:

  - **rolling refresh (c):** recompute the 09:20 in-play formula at a rolling cadence (every `rolling_min`) instead of
    once. 09:20-only listed ~1.75 of the day's top-10 movers; rolling every 15 min listed ~8.2.
  - **price-led source (i):** a nazar source = top `price_top` stocks by |return over the last `window_min` min|, at
    ANY volume. A volume-led / heat-led list is blind to ~1 in 4 of the day's big moves (27.7% ran on <=1.2x volume);
    a price-led list adds them. It raised the share of the day's top movers noticed to a break from 0.77 to 0.94.

Shadow: after the close this recomputes, from the day's own recording (data/recordings), when each of those lists
would first have listed each of the day's top movers, and how many of the moves' breaks (day high / low, the
opening range) each would have noticed in time. It records only - data/mover_shadow/<source>_<day>.json per day and
data/mover_shadow.json in all - nothing trades and no live list, alert or paper account changes. The switch (a live
rolling in-play refresh, and/or the price-led nazar source turned on) is a later, Mandeep-approved change, champion
vs challenger, only when the shadow beats the current 09:20-only / heat-only lists on recorded days.

No look-ahead: a 1-minute bar stamped at minute t is knowable only from t+60. Bullets: rules/mover_shadow.json.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

RULES = Path(__file__).resolve().parents[1] / "rules" / "mover_shadow.json"
DIR, FILE = "mover_shadow", "mover_shadow.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = {"on": True, "top_movers": 10, "inplay_top": 10, "heat_top": 6, "price_top": 6, "dhan_top": 10,
           "dhan_lists": ["price_gainers", "price_losers", "opt_volume", "fut_oi_gainers", "opt_oi_gainers"],
           "rolling_min": 15, "window_min": 30, "tick_min": 5, "lead_min": 5,
           "move_start_pct": 1.0, "min_move_pct": 1.0, "list_start": "09:15", "list_end": "15:25"}
INDICES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "NIFTYNXT50"}
_LOCK = threading.Lock()


def cfg() -> dict:
    try:
        return {**DEFAULT, **json.loads(RULES.read_text())}
    except Exception:
        return dict(DEFAULT)


def _epoch(day, hm: str) -> float:
    d = day if isinstance(day, dt.date) else dt.date.fromisoformat(str(day)[:10])
    h, m = (int(x) for x in str(hm).split(":"))
    return dt.datetime(d.year, d.month, d.day, h, m, 0, tzinfo=IST).timestamp()


def _hm(t: float) -> str:
    return dt.datetime.fromtimestamp(t, IST).strftime("%H:%M")


# ---------------------------------------------------------------- data (recorded day)
def _metrics(df) -> "object":
    """Unpack a day's recorded metrics parquet (ts, sym, data-json) into a DataFrame of the fields the lists need."""
    recs = []
    for ts, sym, data in zip(df.ts, df.sym, df.data):
        try:
            dd = json.loads(data)
        except Exception:
            continue
        recs.append([ts, sym, dd.get("chg_pct"), dd.get("rel_vol"), dd.get("ret_5m"),
                     dd.get("heat"), 1 if dd.get("is_index") else 0])
    return pd.DataFrame(recs, columns=["ts", "sym", "chg_pct", "rel_vol", "ret_5m", "heat", "is_index"])


def _close_series(bars) -> dict:
    """{sym: close series indexed at the moment it is KNOWABLE (a bar stamped at minute t reads from t+60)}."""
    out = {}
    for sym, g in bars.groupby("sym"):
        if sym in INDICES:
            continue
        s = g.set_index("t")["c"].dropna()
        s.index = s.index + 60
        out[sym] = s
    return out


def focus_events(data_dir, day) -> dict:
    """The nazar focus source, read the way it works live (live/nazar.py watchlist.picks, the alert branch): that
    day's focus-flagged directional alerts as {sym: [ts]}. Read-only on the app's own alerts table (like
    live/exitshadow.py); {} for a day without live.db (replay / test days) - the nazar base then runs without focus."""
    import sqlite3
    db = Path(data_dir) / "live.db"
    if not db.exists():
        return {}
    from . import store as _store
    con = _store.db_ro(db)
    out = {}
    try:
        for sym, ts, data in con.execute(
                "SELECT sym, ts, data FROM alerts WHERE day=? AND direction IN ('up','down')", (str(day),)):
            if data and ('"focus": true' in data or '"focus":true' in data):
                out.setdefault(sym, []).append(float(ts))
    except Exception:
        pass
    finally:
        con.close()
    return out


def _nazar_weights(c: dict | None = None) -> tuple:
    """The live nazar list's own source weights and cap (rules/nazar.json): in-play w, movers w, focus w, max_stocks -
    so the recorded nazar list is the live list, not a re-derivation."""
    try:
        nz = json.loads((RULES.parent / "nazar.json").read_text())
        src = nz.get("sources") or {}
        return (float((src.get("inplay") or {}).get("w", 3)), float((src.get("movers") or {}).get("w", 2)),
                float((src.get("focus") or {}).get("w", 2)), int(nz.get("max_stocks", 15)))
    except Exception:
        return 3.0, 2.0, 2.0, 15


# ---------------------------------------------------------------- the day's movers + their move start
def mover_stats(bars, day, c: dict) -> list:
    """The day's top-`top_movers` by post-09:20 range (% of open), and each move's START: the first minute it was
    `move_start_pct`% away from the preceding 30-minute base, in the direction of its big move. No look-ahead."""
    c = c or cfg()
    topn = int(c.get("top_movers", 10))
    t_at = _epoch(day, "09:20")
    b = bars[bars.t >= t_at]
    span = {}
    for sym, g in b.groupby("sym"):
        if sym in INDICES or len(g) < 5:
            continue
        h, l, o = g["h"].max(), g["l"].min(), g["o"].iloc[0]
        if o and o > 0:
            span[sym] = (h - l) / o * 100.0
    movers = []
    for sym, rng in sorted(span.items(), key=lambda kv: -kv[1])[:topn]:
        g = bars[bars.sym == sym].sort_values("t").reset_index(drop=True)
        o0, up = g["o"].iloc[0], (g["c"].iloc[-1] >= g["o"].iloc[0])
        day_h, day_l = g["h"].max(), g["l"].min()
        t_h, t_l = g.loc[g["h"].idxmax(), "t"], g.loc[g["l"].idxmin(), "t"]
        extreme, t_ext = (day_h, t_h) if up else (day_l, t_l)
        base_t, t_start = None, None
        thr = float(c.get("move_start_pct", 1.0)) / 100
        for i in range(31, len(g)):
            w = g.iloc[i - 30:i]
            base = w["l"].min() if up else w["h"].max()
            if base is None or base <= 0:
                continue
            if up and g["h"].iloc[i] >= base * (1 + thr):
                base_t, t_start = base, g["t"].iloc[i]
                break
            if not up and g["l"].iloc[i] <= base * (1 - thr):
                base_t, t_start = base, g["t"].iloc[i]
                break
        if t_start is None:                                  # never 1% off its base: the extreme itself started it
            base_t, t_start = g["c"].iloc[-1], t_ext
        o2 = bars[(bars.sym == sym) & (bars.t >= _epoch(day, "09:15")) & (bars.t < _epoch(day, "10:00"))]   # the
        movers.append({"sym": sym, "range_pct": round(float(rng), 2), "dir": "up" if up else "down", "open": o0,
                       "extreme": float(extreme), "t_extreme": int(t_ext), "base": float(base_t) if base_t else None,
                       "t_start": int(t_start),               # stock's OWN opening range (09:15-10:00), like nazar's orb_break
                       "orb_high": float(o2["h"].max()) if len(o2) else None,
                       "orb_low": float(o2["l"].min()) if len(o2) else None})
    # only the day's real movers: drop any below min_move_pct (a flat day has no movers, day_replay records nothing)
    min_mv = float(c.get("min_move_pct", 1.0))
    movers = [m for m in movers if m["range_pct"] >= min_mv]
    return movers


def _mover_breaks(m: dict, bars) -> list:
    """The breaks this move makes (only levels actually crossed), with the exact first-crossing minute: its day
    high / low (the extreme) and the opening range on its side."""
    g = bars[bars.sym == m["sym"]].sort_values("t")
    out = []
    if m["dir"] == "up":
        out.append(("day_high", float(m["t_extreme"])))
        if m["orb_high"] is not None:
            b2 = g[g.h > m["orb_high"]]
            if len(b2):
                out.append(("orb_high", float(b2.t.min())))
    else:
        out.append(("day_low", float(m["t_extreme"])))
        if m["orb_low"] is not None:
            b2 = g[g.l < m["orb_low"]]
            if len(b2):
                out.append(("orb_low", float(b2.t.min())))
    return out


# ---------------------------------------------------------------- the lists (the two ideas)
def _pct_rank(vals: dict) -> dict:
    """value -> its rank among all as a fraction (highest value -> ~1.0)."""
    xs = sorted((v, k) for k, v in vals.items() if v is not None)
    n = len(xs)
    return {k: (i + 1) / n for i, (v, k) in enumerate(xs)} if n else {}


def _latest(met, t: float) -> dict:
    sel = met[(met.ts <= t) & (met.ts >= t - 61)]
    if not len(sel):
        return {}
    latest = sel.loc[sel.groupby("sym").ts.idxmax()]
    return {r.sym: r for r in latest.itertuples() if not r.is_index and r.chg_pct is not None}


def inplay_top(met, t: float, top: int) -> set:
    """The app's in-play formula (live/inplay.py) as of time t: top `top` by |chg%| + volume pace + |last 5 min|,
    each a % rank - the 09:20 formula recomputed at t (the rolling refresh) or fixed at 09:20 (the current list)."""
    rows = _latest(met, t)
    if not rows:
        return set()

    def num(v):
        return 0.0 if (v is None or v != v) else float(v)   # NaN (a missing metric) ranks as 0, like the live app
    a = _pct_rank({k: abs(num(v.chg_pct)) for k, v in rows.items()})
    b = _pct_rank({k: num(v.rel_vol) for k, v in rows.items()})
    d = _pct_rank({k: abs(num(v.ret_5m)) for k, v in rows.items()})
    sc = {k: a.get(k, 0) + b.get(k, 0) + d.get(k, 0) for k in rows}
    return set(sorted(sc, key=lambda k: -sc[k])[:top])


def heat_movers(met, t: float, top: int) -> set:
    """The nazar movers source: the `top` F&O stocks by heat as of t (live/nazar.py's movers source, metric-based)."""
    rows = _latest(met, t)
    rows = {k: v for k, v in rows.items() if v.heat is not None and v.heat == v.heat}   # a NaN heat is no heat
    if not rows:
        return set()
    return set(sorted(rows, key=lambda k: -float(rows[k].heat))[:top])


def price_led(close: dict, t: float, top: int, window_min: int) -> set:
    """The price-led idea: the `top` stocks by |return over the last `window_min` min|, at any volume."""
    out = {}
    for sym, s in close.items():
        a, b = s.loc[: t - 60 * window_min], s.loc[: t]
        if len(a) and len(b) and a.iloc[-1] and a.iloc[-1] > 0:
            out[sym] = abs(float(b.iloc[-1]) / float(a.iloc[-1]) - 1) * 100
    return set(sorted(out, key=lambda k: -out[k])[:top])


# ---------------------------------------------------------------- per-day replay
VARIANTS = ["inplay_static", "inplay_rolling", "price_led", "nazar_base", "nazar_priceled", "dhan_movers"]


def dhan_records(data_dir, day) -> list:
    """3.84: the day's Dhan market-mover refreshes (live/dhanintel.py records each one): [(ts, {list: [sym, ...]})]."""
    f = Path(data_dir) / "dhan_movers" / f"{day}.jsonl"
    out = []
    if not f.exists():
        return out
    for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            r = json.loads(line)
            out.append((float(r["ts"]), r.get("lists") or {}))
        except Exception:
            continue
    out.sort(key=lambda x: x[0])
    return out


def dhan_listed(recs: list, t: float, lists: list, top: int) -> set:
    """3.84: what Dhan's market movers showed at t (the last refresh received by then - no look-ahead): the lists taken
    in turn, rank by rank, until `top` names (a list as long as the others, not five lists' worth)."""
    last = None
    for ts, ls in recs:
        if ts > t:
            break
        last = ls
    if not last:
        return set()
    out, rank = [], 0
    cols = [[str(x).upper() for x in (last.get(k) or [])] for k in lists]
    while len(out) < top and any(rank < len(c_) for c_ in cols):
        for c_ in cols:
            if rank < len(c_) and c_[rank] not in out and c_[rank] not in INDICES:
                out.append(c_[rank])
                if len(out) >= top:
                    break
        rank += 1
    return set(out)


def day_replay(data_dir, source: str, day, c: dict | None = None) -> dict | None:
    """Replay one recorded day: when each list first listed each of the day's movers, and which breaks each would
    have noticed in time. Recorded only. None when the day has no recording or no movers."""
    c = c or cfg()
    rec = Path(data_dir) / "recordings"
    fb, fm = rec / f"{source}_{day}_bars.parquet", rec / f"{source}_{day}_metrics.parquet"
    if not fb.exists() or not fm.exists():
        return None
    bars = pd.read_parquet(fb).sort_values(["sym", "t"])
    met = _metrics(pd.read_parquet(fm))
    close = _close_series(bars)
    movers = mover_stats(bars, day, c)
    if not movers:
        return None
    movers = [{**m, "breaks": _mover_breaks(m, bars)} for m in movers]

    top_ip = int(c.get("inplay_top", 10))
    top_hm, top_pl, win = int(c.get("heat_top", 6)), int(c.get("price_top", 6)), int(c.get("window_min", 30))
    ip_static = inplay_top(met, _epoch(day, "09:20"), top_ip)     # the current (frozen) list
    lead = float(c.get("lead_min", 5)) * 60
    t920 = _epoch(day, "09:20")
    roll_step = max(60, int(float(c.get("rolling_min", 15))) * 60)
    w_ip, w_mv, w_fs, max_stocks = _nazar_weights()
    foc_ts = focus_events(data_dir, day)
    drecs = dhan_records(data_dir, day)                              # 3.84: Dhan's market movers as they came
    d_lists, d_top = list(c.get("dhan_lists") or DEFAULT["dhan_lists"]), int(c.get("dhan_top", 10))

    def focus(t: float) -> set:
        """The nazar focus source exactly as live: names with a focus-flagged directional alert within 90 min."""
        return set(s for s, tss in foc_ts.items() if any(t - 90 * 60 <= x <= t for x in tss))

    def nazar_scored(t: float, priceled: bool) -> set:
        """The nazar live list's own scoring (rules/nazar.json): frozen 09:20 in-play at the in-play weight, heat
        movers and focus at theirs, and - with the price-led idea - price movers at the movers' weight; the top
        max_stocks by score (the live list's cap), the rest dropped."""
        sc = {}
        for s in (ip_static if t >= t920 else set()):
            sc[s] = sc.get(s, 0.0) + w_ip
        for s in heat_movers(met, t, top_hm):
            sc[s] = sc.get(s, 0.0) + w_mv
        for s in focus(t):
            sc[s] = sc.get(s, 0.0) + w_fs
        if priceled:
            for s in price_led(close, t, top_pl, win):
                sc[s] = sc.get(s, 0.0) + w_mv
        return set(sorted(sc, key=lambda s: (-sc[s], s))[:max_stocks])

    def listed_by(variant: str, t: float) -> set:
        if variant == "inplay_static":
            return ip_static if t >= t920 else set()
        if variant == "inplay_rolling":
            if t < t920:
                return set()
            # idea (c): the 09:20 formula recomputed on the rolling_min cadence (anchored at 09:20), the list held
            # until the next recompute - what a live rolling refresh would show at this minute
            return inplay_top(met, t920 + int((t - t920) // roll_step) * roll_step, top_ip)
        if variant == "price_led":
            return price_led(close, t, top_pl, win)                 # idea (i)
        if variant == "nazar_base":
            return nazar_scored(t, False)
        if variant == "dhan_movers":
            return dhan_listed(drecs, t, d_lists, d_top)            # 3.84: Dhan's own market movers
        return nazar_scored(t, True)                                 # nazar_priceled: the price-led idea on top

    variants = [v for v in VARIANTS if v != "dhan_movers" or drecs]   # 3.84: only a day Dhan's movers were recorded
    t0 = _epoch(day, c.get("list_start", "09:15"))
    t1 = _epoch(day, c.get("list_end", "15:25"))
    step = max(60, int(float(c.get("tick_min", 5))) * 60)
    first_list = {v: {} for v in variants}
    for t in range(int(t0), int(t1) + 1, step):
        for v in variants:
            for s in listed_by(v, float(t)):
                if s not in first_list[v]:
                    first_list[v][s] = t

    out = {"day": str(day), "movers": [], "variants": {}, "lists": variants}
    for m in movers:
        sym, base, extreme = m["sym"], m["base"], m["extreme"]
        base = base if base is not None else m["open"]
        vrow = {}
        for v in variants:
            tl = first_list[v].get(sym)
            left = None
            if tl is not None:
                s = close.get(sym)
                # the price the LISTING actually knows: the last bar that has CLOSED by then (no look-ahead)
                px = float(s.loc[: tl].iloc[-1]) if s is not None and len(s.loc[: tl]) else base
                if m["dir"] == "up" and extreme > base:
                    left = round(max(0.0, (extreme - px) / (extreme - base)), 3)
                elif m["dir"] == "down" and base > extreme:
                    left = round(max(0.0, (px - extreme) / (base - extreme)), 3)
            noticed = sum(1 for _n, bt in m["breaks"] if tl is not None and tl <= bt - lead)
            vrow[v] = {"listed": tl is not None, "list_hm": _hm(tl) if tl is not None else None,
                       "min_from_start": round((tl - m["t_start"]) / 60, 1) if tl is not None else None,
                       "left_at_list": left, "breaks_noticed": noticed, "breaks_total": len(m["breaks"])}
        out["movers"].append({"sym": sym, **{k: m[k] for k in ("range_pct", "dir", "open", "extreme", "t_extreme")},
                              "start_hm": _hm(m["t_start"])})
        out["variants"][sym] = vrow
    return out


def summarise(rows: list, c: dict | None = None) -> dict:
    c = c or cfg()
    out = {}
    for v in VARIANTS:
        listed, mins, left, noticed, total = [], [], [], 0, 0
        vrows = [r for r in rows if v in (r.get("lists") or VARIANTS[:5])]   # 3.84: days that had this list
        if not vrows:
            continue
        for r in vrows:
            for sym, vr in (r.get("variants") or {}).items():
                x = vr.get(v) or {}
                if x.get("listed"):
                    listed.append(1)
                    if x.get("min_from_start") is not None:
                        mins.append(x["min_from_start"])
                    if x.get("left_at_list") is not None:
                        left.append(x["left_at_list"])
                noticed += int(x.get("breaks_noticed") or 0)
                total += int(x.get("breaks_total") or 0)
        n = len(vrows) or 1
        out[v] = {"days": len(vrows), "movers_listed_per_day": round(sum(listed) / n, 2) if listed else 0.0,
                  "mean_minutes_start_to_listing": round(float(np.mean(mins)), 1) if mins else None,
                  "mean_move_left_at_listing": round(float(np.mean(left)), 3) if left else None,
                  "breaks_noticed": noticed, "breaks_total": total,
                  "breaks_noticed_share": round(noticed / total, 3) if total else None}
    out["days"] = len(rows)
    out["dates"] = sorted({str(r["day"]) for r in rows})
    return out


def _days(data_dir, source: str) -> list:
    from lab import histwin as _hw
    rec = Path(data_dir) / "recordings"
    ds = sorted(f.name[len(source) + 1:len(source) + 11] for f in rec.glob(f"{source}_????-??-??_bars.parquet")) if rec.exists() else []
    return [d for d in ds if d >= _hw.since().isoformat()]


def build(data_dir, source: str = "upstox", log=print, today: str | None = None) -> dict:
    """Every recorded day not read yet (today's again), each replayed from its own recording - then data/mover_shadow.json."""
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
                    rows += json.loads(f.read_text())
                    continue
                except Exception:
                    pass
            try:
                r = day_replay(data_dir, source, day, c)
            except Exception as e:
                log(f"Mover shadow: {day} skipped: {e}")
                continue
            if r:
                f.write_text(json.dumps([r]))
                made += 1
                rows += [r]
        out = {"made": time.time(), "source": source, **summarise(rows, c)}
        (data_dir / FILE).write_text(json.dumps(out))
    if made:
        a, r = out["inplay_static"], out["inplay_rolling"]
        log(f"Mover shadow: {made} day(s); in-play static lists {a['movers_listed_per_day']} of the day's top "
            f"{c.get('top_movers')} movers, rolling {r['movers_listed_per_day']} (recorded only)")
    return out


def summary(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / FILE).read_text())
    except Exception:
        return {}
