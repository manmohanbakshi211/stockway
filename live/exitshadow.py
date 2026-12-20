"""3.59 exit shadow: the five accounts' trades with a second exit, recorded only (Mandeep, 12 Dec 2026, 03:35: "Pending
wala complete karo" - the pending item of 11 Dec 19:11: half the lots booked by the account's own exit, half trailed
like the main account, next to the five accounts' exit, in shadow; claude/hold_vs_quick.md has the study behind it).

After the close (and for any earlier day not done yet), for each closed paper trade of the accounts in
rules/exit_shadow.json:
  - the booked part keeps the trade's real result (its own exit, its own costs, pro rata to its lots);
  - the trailed part is replayed minute by minute on the day's recording with the main account's base exit
    (rules/paper_exit.json style, "chand" by default: stop 1.5 x ATR(5m) of the stock / index, then a stop 2.5 x ATR
    behind its best price, the option's -40% as the only premium stop, out at exit_hhmm), the same LivePlan the paper
    trades use (lab/exits.py). The stock / index: its 1-minute bars (data/recordings/<src>_<day>_bars.parquet), the
    stop checked on the bar's far side first, then the best price on its near side. The option: the recorded bid of
    that minute (what selling would have got), entry = the ask the trade really paid; costs from live/paper.py.
  - lots split like the old "Half book · half trail" account (live/books.py split_lots): half rounded down booked,
    the rest trailed; a one-lot trade is trailed whole.
The ATR is the one saved on the alert (data.chart.atr, the same as the live trade plan); without it, the engine's own
rule on the recorded bars (closed 5-minute bars before the entry; before three of them, the 1-minute bars x sqrt 5).

Nothing is traded and no account changes: data/exit_shadow/<src>_<day>.json per day, data/exit_shadow.json in all,
shown on the Paper page. Champion vs challenger: the five keep their exit until a challenger beats it on recorded days
(Mandeep decides the switch). Minute bars, not ticks: an approximation, said on the page.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import threading
import time
from pathlib import Path

import numpy as np

RULES = Path(__file__).resolve().parents[1] / "rules" / "exit_shadow.json"
DIR, FILE = "exit_shadow", "exit_shadow.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
_LOCK = threading.Lock()
DEFAULT = {"on": True, "after": "15:50", "exit_hhmm": "15:15", "style": "chand",
           "accounts": ["five_conviction", "five_zones", "five_index", "five_inplay", "five_breakout"],
           "challengers": {"half_trail": {"book_frac": 0.5, "one_lot": "trail"}, "all_trail": {"book_frac": 0.0}}}


def cfg() -> dict:
    try:
        return {**DEFAULT, **json.loads(RULES.read_text())}
    except Exception:
        return dict(DEFAULT)


def split(lots: int, ch: dict) -> tuple[int, int]:
    """(booked lots, trailed lots), the old split account's rule: half rounded down booked, at least one lot trailed."""
    lots = max(1, int(lots or 1))
    f = float(ch.get("book_frac", 0.5))
    if f <= 0:
        return 0, lots
    if lots == 1:
        return (1, 0) if str(ch.get("one_lot") or "trail") == "book" else (0, 1)
    book = min(max(1, int(lots * f)), lots - 1)
    return book, lots - book


def due(now: dt.datetime, done: set, c: dict | None = None) -> bool:
    """Once a day: after `after` on a market day, any time on a weekend (catches up the days not done yet)."""
    c = c or cfg()
    if not c.get("on", True) or ("exit_shadow", now.date().isoformat()) in done:
        return False
    return now.weekday() >= 5 or now.strftime("%H:%M") >= str(c.get("after") or "15:50")


def _atr(bars, entry_ts: float, day: str) -> float | None:
    """The engine's rule (live/engine.py trade_plan) on the recorded 1-minute bars of the stock / index."""
    from lab import exits
    from .session import bounds                # 3.66: the day's open from the calendar
    t915 = bounds(day)[0]
    t, h, l, c = bars
    sel = (t >= t915) & (t + 60 <= entry_ts + 1)
    if sel.sum() < 5:
        return None
    t, h, l, c = t[sel], h[sel], l[sel], c[sel]
    k = ((t - t915) // 300).astype(int)
    n = int((entry_ts - t915) // 300)
    if n < 3:
        pc = np.r_[c[0], c[:-1]]
        return float(np.mean(np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))[-14:])) * math.sqrt(5)
    hh = np.array([h[k == i].max() for i in range(n) if (k == i).any()])
    ll = np.array([l[k == i].min() for i in range(n) if (k == i).any()])
    cc = np.array([c[k == i][-1] for i in range(n) if (k == i).any()])
    if len(cc) < 3:
        return None
    a = exits.atr14(hh, ll, cc)[-1]
    if not np.isfinite(a):
        pc = np.r_[cc[0], cc[:-1]]
        a = float(np.nanmean(np.maximum(hh - ll, np.maximum(abs(hh - pc), abs(ll - pc)))))
    return float(a) if a and np.isfinite(a) else None


def trail_leg(bars, opt, s0: float, d: int, R: float, entry: float, entry_ts: float, end_ts: float,
              style: str = "chand", arm_ts: float | None = None) -> dict | None:
    """The trailed part: (exit time, exit price at the bid, reason) with the paper trades' own LivePlan. arm_ts: a trade
    at the open gets its chart stop at the first minute the ATR can be measured; until then only the premium stop."""
    from lab.exits import LivePlan, PREM_STOP
    t, h, l, c = bars
    ot, bid = opt
    if not len(ot) or not len(t):
        return None
    lp = LivePlan(style, float(s0), int(d), float(R), float(entry), float(arm_ts or entry_ts))

    def bid_at(ts):
        i = int(np.searchsorted(ot, ts, side="right")) - 1
        return float(bid[i]) if i >= 0 else None
    first = math.floor(entry_ts / 60) * 60 + 60          # the first whole minute after the entry
    last_px = None
    for i in np.nonzero((t >= first) & (t + 60 <= end_ts))[0]:
        te = float(t[i]) + 60
        o = bid_at(te)
        last_px = o if o else last_px
        if arm_ts and te <= arm_ts:                      # no chart stop yet: the option's -40% only
            if o and o <= entry * (1 - PREM_STOP / 100):
                return {"exit_ts": te, "exit": o, "reason": "premium stop"}
            continue
        far, near = (l[i], h[i]) if d > 0 else (h[i], l[i])
        why = lp.check(float(far), o, te) or lp.check(float(near), None, te)
        if why:
            return {"exit_ts": te, "exit": o if o else last_px, "reason": why}
    o = bid_at(end_ts)
    return {"exit_ts": end_ts, "exit": o if o else last_px, "reason": "end of day"} if (o or last_px) else None


def _facts(r: dict, d: int, rd: dict, chk_ts: float, deltas: dict, regwin: dict, sizes: dict, size_ts: float, gk, gkM: dict,
           op: dict, real: float, all_trail: float, lots: int, lot: int, e: float, x: float) -> dict:
    """3.70: one trade's facts as they were known at its entry (a reading made later is None, never a peek) and its
    three results. door: trend_with / trend_against / range (the 09:45 read, only for entries after it); delta: the last
    closed 5-minute footprint candle's delta signed with the trade; regime: with / against (a trending last half hour)
    or its label; size: the opening's size, only for entries after the first minutes; greek: the check's fails."""
    from .paper import costs
    ets = float(r["entry_ts"])
    door = None
    if rd.get("read") and ets >= chk_ts:
        door = ("trend_with" if int(rd.get("dir") or 0) == d else "trend_against") if rd["read"] == "trend" else str(rd["read"])
    cs = [dl for st_, dl in deltas.get(r["sym"], []) if st_ + 300 <= ets]
    ws = [w for w in regwin.get(r["sym"], []) if w[0] <= ets]
    reg = None
    if ws:
        reg = ("with" if int(ws[-1][2] or 0) == d else "against") if ws[-1][1] == "trending" else str(ws[-1][1])
    gf = None
    if gk is not None:
        try:
            g0 = op.get("greek")
            g0 = {**g0, **gk.verdict(g0)} if g0 else gk.facts_offline(gkM, r["sym"], ets, op, float(r["entry"]))
            gf = list(g0.get("fails") or []) if g0 else None
        except Exception:
            gf = None
    hb, ht = split(lots, {"book_frac": 0.5, "one_lot": "trail"})
    qh = ht * lot
    half = real * hb / lots + ((x - e) * qh - costs(e, x, qh) if qh else 0.0)
    gap = rd.get("gap_pct")
    return {"hm": dt.datetime.fromtimestamp(ets, IST).strftime("%H:%M"), "own": round(real, 2), "trail": round(all_trail, 2),
            "half": round(half, 2), "gap": None if gap is None else round(float(gap), 3), "dir": d, "door": door,
            "delta": round(float(cs[-1]) * d) if cs else None, "regime": reg,
            "size": (sizes.get(r["sym"]) or {}).get("size") if ets >= size_ts else None, "greek": gf}


def _entry_at(kind: str, spec: dict, bars, ask, d: int, lvl: float, entry: float, entry_ts: float, end_ts: float):
    """3.73: when and at what price this entry way would have bought: (time, price, underlying then) or None (no trade).
    Only what was known by then: a 1-minute candle counts once it has closed; the option is bought at the recorded ask."""
    t, h, l, c = bars
    at, ap = ask
    if not len(t) or not len(at):
        return None

    def ask_at(ts):
        i = int(np.searchsorted(at, ts, side="right")) - 1
        return float(ap[i]) if i >= 0 and ap[i] > 0 else None

    def und_at(ts):
        i = int(np.searchsorted(t + 60, ts, side="right")) - 1
        return float(c[i]) if i >= 0 else None
    win = entry_ts + 60 * float(spec.get("within_min") or spec.get("min") or 5)
    first = math.floor(entry_ts / 60) * 60                 # the minute the alert came in (closes at first + 60)
    idx = np.nonzero((t >= first) & (t + 60 <= min(win, end_ts) + 1e-6))[0]
    if kind == "late":
        te = entry_ts + 60 * float(spec.get("min") or 2)
        px = ask_at(te) if te < end_ts else None
        return (te, px, und_at(te)) if px else None
    if kind == "confirm":                                  # the first 1-minute close beyond the level, its way
        for i in idx:
            if d * (float(c[i]) - lvl) > 0:
                te = float(t[i]) + 60
                px = ask_at(te)
                return (te, px, float(c[i])) if px else None
        return None
    if kind == "retest":                                   # back to the level, then a close beyond it, its way;
        tp = lvl * float(spec.get("touch_pct", 0.05)) / 100   # a close back through it (by fail_pct) = failed: no trade
        fail = lvl * float(spec.get("fail_pct", 0.1)) / 100
        away = lvl * float(spec.get("away_pct", 0.15)) / 100  # it has to have moved away first (a close that far past)
        touched = gone = False
        for i in idx:
            if float(t[i]) < first + 60:                  # the alert's own minute is the break itself, not a retest
                gone = gone or d * (float(c[i]) - lvl) >= away
                continue
            if not gone:
                gone = d * (float(c[i]) - lvl) >= away
                continue
            if not touched and ((d > 0 and float(l[i]) <= lvl + tp) or (d < 0 and float(h[i]) >= lvl - tp)):
                touched = True
            if touched:
                if d * (float(c[i]) - lvl) < -fail:
                    return None
                if d * (float(c[i]) - lvl) > 0:
                    te = float(t[i]) + 60
                    px = ask_at(te)
                    return (te, px, float(c[i])) if px else None
        return None
    if kind == "dip":                                      # a limit pct below the price paid, for within_min minutes
        lim = entry * (1 - float(spec.get("pct", 5)) / 100)
        sel = np.nonzero((at > entry_ts) & (at <= min(win, end_ts)) & (ap > 0) & (ap <= lim))[0]
        if not len(sel):
            return None
        te = float(at[sel[0]])
        return (te, lim, und_at(te))
    return None


def _entries(ents: dict, r: dict, d: int, bars, bid, ask, lvl: float, atr: float, end_ts: float, style: str,
             real: float, lots: int, lot: int) -> dict:
    """3.73 entry shadow: each entry way on the same trade. own = the trade's real result when the way would have taken
    it, else 0 (what the way filters); trail = bought where the way buys, then the main account's trail exit (the same
    exit for every way, so only the entry differs). {"name": {"in", "own", "trail", "at", "px"}}."""
    from lab import exits
    from .paper import costs
    out = {}
    q = lots * lot
    for name, spec in ents.items():
        try:
            got = _entry_at(str(spec.get("kind") or "late"), spec, bars, ask, d, lvl, float(r["entry"]),
                            float(r["entry_ts"]), end_ts)
        except Exception:
            got = None
        if not got or not got[1] or not got[2]:
            out[name] = {"in": False, "own": 0.0, "trail": 0.0}
            continue
        te, px, s_v = got
        R = exits.risk_pts(style, s_v, d, atr, s_v - atr, s_v + atr)
        leg = trail_leg(bars, bid, s_v, d, R, px, te, end_ts, style)
        tv = (float(leg["exit"]) - px) * q - costs(px, float(leg["exit"]), q) if leg and leg.get("exit") else 0.0
        out[name] = {"in": True, "own": round(real, 2), "trail": round(tv, 2),
                     "at": dt.datetime.fromtimestamp(te, IST).strftime("%H:%M"), "px": round(px, 2)}
    return out


def day_rows(db_path, data_dir, source: str, day: str, c: dict | None = None, rec_source: str | None = None,
             with_facts: bool = False) -> list:
    """Every closed trade of the listed accounts on `day`, with each challenger's result next to its real one.
    rec_source (3.69): the recording's source when the trades are another source's (a replay of an upstox day).
    with_facts (3.70): each row also gets "f", the trade's facts as known at its entry and its three results (own exit,
    all trail, half trail), so any stack of gates and exits (live/stacks.py) can be scored later without a replay."""
    rsrc = rec_source or source
    from . import store as _store
    from .paper import costs
    from lab import exits
    c = c or cfg()
    accts = list(c.get("accounts") or [])
    srcs = [f"{source}#{a}" for a in accts]
    if not srcs:
        return []
    con = _store.db_ro(db_path)
    try:
        cols = ["id", "source", "sym", "opt_key", "side", "lot", "lots", "entry", "exit", "net", "entry_ts", "exit_ts",
                "und_entry", "alert_id", "dir", "manual", "mode"]
        rows = [dict(zip(cols, r)) for r in con.execute(
            f"SELECT {','.join(cols)} FROM paper WHERE status='closed' AND day=? AND source IN ({','.join('?' * len(srcs))}) "
            "AND entry_ts IS NOT NULL AND exit_ts IS NOT NULL", (day, *srcs))]
        ids = sorted({r["alert_id"] for r in rows if r.get("alert_id")})
        adata, aopt = {}, {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for aid, data, opt in con.execute(f"SELECT id, data, option FROM alerts WHERE id IN ({','.join('?' * len(part))})", part):
                try:
                    adata[aid] = json.loads(data or "{}")
                except Exception:
                    adata[aid] = {}
                try:                                      # 3.63: the alert's option idea (expiry, strike, Greek check)
                    aopt[aid] = json.loads(opt or "{}") or {}
                except Exception:
                    aopt[aid] = {}
    finally:
        con.close()
    rows = [r for r in rows if int(r.get("dir") or 1) == 1 and int(r.get("manual") or 0) in (0, 3)    # automatic buys
            and not str(r.get("mode") or "").startswith("leg:")]
    if not rows:
        return []
    rec = Path(data_dir) / "recordings"
    fm, fb = rec / f"{rsrc}_{day}_minutes.parquet", rec / f"{rsrc}_{day}_bars.parquet"
    if not fm.exists() or not fb.exists():
        return []
    import pyarrow.parquet as pq
    keys = sorted({r["opt_key"] for r in rows if r.get("opt_key")})
    syms = sorted({r["sym"] for r in rows})
    ents = dict(c.get("entries") or {})                  # 3.73: the entry shadow needs the ask the option was offered at
    mcols = ["ts", "key", "ltp", "bid"] + (["ask"] if ents and "ask" in pq.read_schema(fm).names else [])
    tm = pq.read_table(fm, columns=mcols, filters=[("key", "in", keys)]).to_pandas()
    tb = pq.read_table(fb, columns=["sym", "t", "h", "l", "c"], filters=[("sym", "in", syms)]).to_pandas()
    O, A = {}, {}
    for k, g in tm.sort_values("ts").groupby("key"):
        g = g[g.ltp > 0]
        O[k] = (g.ts.to_numpy(float), np.where(g.bid.to_numpy(float) > 0, g.bid.to_numpy(float), g.ltp.to_numpy(float) * 0.99))
        if ents:
            ak = g.ask.to_numpy(float) if "ask" in g else np.zeros(len(g))
            A[k] = (g.ts.to_numpy(float), np.where(ak > 0, ak, g.ltp.to_numpy(float) * 1.01))
    B = {s: (g.t.to_numpy(float), g.h.to_numpy(float), g.l.to_numpy(float), g.c.to_numpy(float))
         for s, g in tb.sort_values("t").groupby("sym")}
    hh, mm = (int(x) for x in str(c.get("exit_hhmm") or "15:15").split(":"))
    end_ts = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hh, mm), IST).timestamp()
    reads, chk_ts = {}, end_ts
    kinds = {str((v or {}).get("kind") or "split") for v in (c.get("challengers") or {}).values()}
    if with_facts:                                        # 3.70: every reading, whatever the challengers are
        kinds |= {"doors", "gap_wait", "delta", "regime", "size15", "greek"}
    if kinds & {"doors", "gap_wait"}:                     # 3.60: the opening doors of the day (live/doors.py)
        from . import doors as _dr
        reads = _dr.reads_for(data_dir, rsrc, day)
        for sym_, g_ in _dr.gaps_from_metrics(data_dir, rsrc, day).items():   # gap known without a door read
            if sym_ not in reads:
                reads[sym_] = {"gap_pct": g_, "gap_from": "metrics"}
        ch, cm = (int(x) for x in str(_dr.cfg().get("check") or "09:45").split(":"))
        chk_ts = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(ch, cm), IST).timestamp()

    deltas, regwin = {}, {}
    if "delta" in kinds:                                  # 3.61: each 5-minute footprint candle's delta (live/effort.py)
        from . import effort as _ef
        deltas = _ef.candle_deltas(data_dir, day)
    if "regime" in kinds:                                 # 3.61: each half-hour window's regime (live/regime.py)
        from . import regime as _rg
        regwin = _rg.windows_for(data_dir, rsrc, day)
    sizes, size_ts = {}, end_ts
    if "size15" in kinds:                                 # 3.63: the opening size read (live/openfacts.py)
        from . import openfacts as _of
        sizes = _of.sizes_for(data_dir, rsrc, day)
        from .session import bounds            # 3.66: the day's open from the calendar
        size_ts = bounds(day)[0] + 60 * int(_of.cfg()["first_min"])
    gk, gkM = None, {}
    if "greek" in kinds:                                  # 3.63: the Greek check at entry (live/greekcheck.py)
        from . import greekcheck as gk
        gkM = gk.metrics_at(data_dir, rsrc, day, syms)

    def wait_ts(chs):
        wh, wm = (int(x) for x in str(chs.get("until") or "09:45").split(":"))
        return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(wh, wm), IST).timestamp()
    style = str(c.get("style") or "chand")
    out = []
    for r in rows:
        base = {"id": r["id"], "acct": r["source"].split("#", 1)[1], "sym": r["sym"], "lots": int(r["lots"] or 1),
                "actual": round(float(r["net"] or 0), 2)}
        if r["sym"] not in B or r.get("opt_key") not in O or not r.get("und_entry") or not r.get("entry"):
            out.append({**base, "skipped": "not in the recording"})
            continue
        d = 1 if str(r.get("side") or "CE") == "CE" else -1
        ch = (adata.get(r.get("alert_id")) or {}).get("chart") or {}
        atr = float(ch["atr"]) if ch.get("atr") else _atr(B[r["sym"]], float(r["entry_ts"]), day)
        arm = None
        if not atr:                                       # a trade at the open: the ATR from the first minute it can be
            for m in range(1, 31):                        # measured (5 one-minute bars), nothing later than that minute
                ts_m = math.floor(float(r["entry_ts"]) / 60) * 60 + 60 * m
                atr = _atr(B[r["sym"]], ts_m, day)
                if atr:
                    arm = ts_m
                    break
        if not atr or atr <= 0:
            out.append({**base, "skipped": "no ATR within 30 minutes of entry"})
            continue
        s0 = float(r["und_entry"])
        R = exits.risk_pts(style, s0, d, atr, s0 - atr, s0 + atr)
        leg = trail_leg(B[r["sym"]], O[r["opt_key"]], s0, d, R, float(r["entry"]), float(r["entry_ts"]), end_ts, style, arm)
        if not leg or not leg.get("exit"):
            out.append({**base, "skipped": "no option price after entry"})
            continue
        lot, lots, e, x = int(r["lot"] or 1), int(r["lots"] or 1), float(r["entry"]), float(leg["exit"])
        real = float(r["net"] or 0)
        q_all = lots * lot
        all_trail = (x - e) * q_all - costs(e, x, q_all)
        rd = (reads or {}).get(r["sym"]) or {}
        res, notes = {}, {}
        for name, chs in (c.get("challengers") or {}).items():
            kind = str(chs.get("kind") or "split")
            if kind == "doors":                    # 3.60: trail the whole trade when the opening door reads a trend
                on = rd.get("read") == "trend" and int(rd.get("dir") or 0) == d and float(r["entry_ts"]) >= chk_ts
                res[name] = round(all_trail if on else real, 2)
                notes[name] = "trail (door: trend)" if on else ("own exit" if rd.get("door") else "own exit (no door read)")
                continue
            if kind == "delta":                    # 3.61: not taken when the last closed 5-minute candle before the
                cs = [dl for st_, dl in deltas.get(r["sym"], []) if st_ + 300 <= float(r["entry_ts"])]   # entry had
                if not cs:                                                                    # delta against it
                    res[name], notes[name] = round(real, 2), "taken (no footprint)"
                    continue
                against = cs[-1] * d < -float(chs.get("min_abs", 0))
                res[name] = 0.0 if against else round(real, 2)
                notes[name] = f"skipped (delta {cs[-1]:+,.0f})" if against else f"taken (delta {cs[-1]:+,.0f})"
                continue
            if kind == "regime":                   # 3.61: trail the whole trade when its symbol's last half hour
                ws = [w for w in regwin.get(r["sym"], []) if w[0] <= float(r["entry_ts"])]   # was trending its way
                on = bool(ws) and ws[-1][1] == "trending" and int(ws[-1][2] or 0) == d
                res[name] = round(all_trail if on else real, 2)
                notes[name] = "trail (trending)" if on else (f"own exit ({ws[-1][1]})" if ws else "own exit (no regime read)")
                continue
            if kind == "size15":                   # 3.63: trail the whole trade when the first 15 minutes were big
                sz = (sizes.get(r["sym"]) or {}).get("size")
                on = sz == "big" and float(r["entry_ts"]) >= size_ts
                res[name] = round(all_trail if on else real, 2)
                notes[name] = "trail (big opening)" if on else (f"own exit ({sz} opening)" if sz else "own exit (no size read)")
                continue
            if kind == "greek":                    # 3.63: not taken when the Greek check fails at entry
                op = aopt.get(r.get("alert_id")) or {}
                f = op.get("greek")
                f = {**f, **gk.verdict(f)} if f else gk.facts_offline(gkM, r["sym"], float(r["entry_ts"]), op, float(r["entry"]))
                if not f:
                    res[name], notes[name] = round(real, 2), "taken (no option facts)"
                    continue
                res[name] = round(real, 2) if f["pass"] else 0.0
                notes[name] = "taken (pass)" if f["pass"] else "skipped (" + ", ".join(gk.NAMES[x] for x in f["fails"]) + ")"
                continue
            if kind == "gap_wait":                 # 3.60: no buy before `until` when the symbol opened with a big gap
                gap = rd.get("gap_pct")
                skip = gap is not None and abs(float(gap)) >= float(chs.get("gap_pct", 0.6)) and float(r["entry_ts"]) < wait_ts(chs)
                res[name] = 0.0 if skip else round(real, 2)
                notes[name] = f"skipped (gap {float(gap):+.2f}%)" if skip else ("taken" if gap is not None else "taken (no gap known)")
                continue
            bk, tr = split(lots, chs)
            q = tr * lot
            trail = (x - e) * q - costs(e, x, q) if q else 0.0
            res[name] = round(real * bk / lots + trail, 2)
        if ents and r.get("opt_key") in A:                # 3.73: the same trade bought another way
            lvl = (adata.get(r.get("alert_id")) or {}).get("level")
            try:
                lvl = float(lvl) if lvl else float(r["und_entry"])
            except Exception:
                lvl = float(r["und_entry"])
            res["en"] = _entries(ents, r, d, B[r["sym"]], O[r["opt_key"]], A[r["opt_key"]], lvl, atr, end_ts, style,
                                 real, lots, lot)
        if with_facts:                                    # 3.70: the facts as known at the entry, for live/stacks.py
            res["f"] = _facts(r, d, rd, chk_ts, deltas, regwin, sizes, size_ts, gk, gkM, aopt.get(r.get("alert_id")) or {},
                              real, all_trail, lots, lot, e, x)
        out.append({**base, **res, "notes": notes, "trail_exit": dt.datetime.fromtimestamp(leg["exit_ts"], IST).strftime("%H:%M"),
                    "trail_reason": leg["reason"], "trail_px": round(x, 2), "atr": round(atr, 4),
                    **({"atr_from": dt.datetime.fromtimestamp(arm, IST).strftime("%H:%M")} if arm else {})})
    return out


def aggregate(rows: list, c: dict | None = None) -> dict:
    c = c or cfg()
    names = list((c.get("challengers") or {}).keys())
    acc = {}
    for r in rows:
        a = acc.setdefault(r["acct"], {"acct": r["acct"], "trades": 0, "skipped": 0, "days": set(), "actual": 0.0,
                                       **{n: 0.0 for n in names}, "by_day": {}})
        if r.get("skipped"):
            a["skipped"] += 1
            continue
        a["trades"] += 1
        a["days"].add(r["day"])
        a["actual"] += r["actual"]
        bd = a["by_day"].setdefault(r["day"], {"actual": 0.0, **{n: 0.0 for n in names}})
        bd["actual"] += r["actual"]
        for n in names:
            a[n] += r.get(n, 0.0)
            bd[n] += r.get(n, 0.0)
    out = []
    for a in acc.values():
        bd = a.pop("by_day")
        a["dates"] = sorted(a["days"])                   # 3.74: which days, not only how many
        a["days"] = len(a["days"])
        a["better_days"] = {n: sum(1 for v in bd.values() if v[n] > v["actual"]) for n in names}
        out.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in a.items()})
    order = list(c.get("accounts") or [])
    out.sort(key=lambda x: order.index(x["acct"]) if x["acct"] in order else 99)
    tot = {"trades": sum(a["trades"] for a in out), "actual": round(sum(a["actual"] for a in out), 2),
           **{n: round(sum(a[n] for a in out), 2) for n in names},
           "dates": sorted({d for a in out for d in a.get("dates") or []})}
    return {"accounts": out, "total": tot, "challengers": names}


def aggregate_entries(rows: list, c: dict | None = None) -> dict:
    """3.73: the entry ways per account: trades each would have taken, their real result (own), and bought its way then
    trailed (trail), next to the real entry trailed (all_trail) and the real result (actual); better days for both."""
    c = c or cfg()
    names = list((c.get("entries") or {}).keys())
    if not names:
        return {}
    acc = {}
    for r in rows:
        if r.get("skipped") or not r.get("en"):
            continue
        a = acc.setdefault(r["acct"], {"acct": r["acct"], "trades": 0, "days": set(), "actual": 0.0, "all_trail": 0.0,
                                       "ways": {n: {"taken": 0, "own": 0.0, "trail": 0.0} for n in names}, "by_day": {}})
        a["trades"] += 1
        a["days"].add(r["day"])
        a["actual"] += r["actual"]
        a["all_trail"] += r.get("all_trail", 0.0)
        bd = a["by_day"].setdefault(r["day"], {"actual": 0.0, "all_trail": 0.0, **{n: [0.0, 0.0] for n in names}})
        bd["actual"] += r["actual"]
        bd["all_trail"] += r.get("all_trail", 0.0)
        for n in names:
            w = (r["en"] or {}).get(n) or {}
            a["ways"][n]["taken"] += 1 if w.get("in") else 0
            a["ways"][n]["own"] += float(w.get("own") or 0)
            a["ways"][n]["trail"] += float(w.get("trail") or 0)
            bd[n][0] += float(w.get("own") or 0)
            bd[n][1] += float(w.get("trail") or 0)
    out = []
    for a in acc.values():
        bd = a.pop("by_day")
        a["dates"] = sorted(a["days"])                   # 3.74
        a["days"] = len(a["days"])
        for n in names:
            w = a["ways"][n]
            w["own"], w["trail"] = round(w["own"], 2), round(w["trail"], 2)
            w["better_own"] = sum(1 for v in bd.values() if v[n][0] > v["actual"])
            w["better_trail"] = sum(1 for v in bd.values() if v[n][1] > v["all_trail"])
        a["actual"], a["all_trail"] = round(a["actual"], 2), round(a["all_trail"], 2)
        out.append(a)
    order = list(c.get("accounts") or [])
    out.sort(key=lambda x: order.index(x["acct"]) if x["acct"] in order else 99)
    tot = {"trades": sum(a["trades"] for a in out), "actual": round(sum(a["actual"] for a in out), 2),
           "all_trail": round(sum(a["all_trail"] for a in out), 2),
           "dates": sorted({d for a in out for d in a.get("dates") or []}),
           "ways": {n: {k: round(sum(a["ways"][n][k] for a in out), 2) for k in ("taken", "own", "trail")} for n in names}}
    return {"accounts": out, "total": tot, "ways": names}


def _days(db_path, source: str, c: dict) -> list:
    from . import store as _store
    srcs = [f"{source}#{a}" for a in (c.get("accounts") or [])]
    if not srcs:
        return []
    con = _store.db_ro(db_path)
    try:
        return [d for (d,) in con.execute(f"SELECT DISTINCT day FROM paper WHERE status='closed' AND source IN "
                                          f"({','.join('?' * len(srcs))}) AND day >= ? ORDER BY day",
                                          (*srcs, str(c.get("valid_from") or "2000-01-01")))]
    finally:
        con.close()


def _cache_fp(db_path, source: str, day: str, c: dict) -> str:
    """3.78: the fingerprint of the day's counted set — the (id, status) of every paper row of the shadow accounts. When a
    trade becomes void, it changes, so the day's cache (built from closed trades only) is remade and the void drops out."""
    import hashlib
    from . import store as _store
    srcs = [f"{source}#{a}" for a in (c.get("accounts") or [])]
    if not srcs:
        return ""
    con = _store.db_ro(db_path)
    try:
        rows = con.execute(f"SELECT id, status FROM paper WHERE day=? AND source IN ({','.join('?' * len(srcs))}) "
                           "ORDER BY id", (day, *srcs)).fetchall()
    finally:
        con.close()
    return hashlib.md5("|".join(f"{i}:{s}" for i, s in rows).encode()).hexdigest()


def day_cache_rows(path) -> list:
    """3.78: the rows of one day's cache file, for either shape - the 3.78 `{"fp": ..., "rows": [...]}` (the cache knows
    the set of trades it was built from) or the older plain list. App code never reads these files directly; this
    reader is for the tests and any tooling. A missing / broken file gives [] (the day will be remade)."""
    try:
        old = json.loads(Path(path).read_text())
        return (old.get("rows") or []) if isinstance(old, dict) else (old or [])
    except Exception:
        return []


def build(data_dir, source: str = "upstox", log=print, today: str | None = None) -> dict:
    """Every day not done yet (today's again once the session is over), then data/exit_shadow.json."""
    data_dir = Path(data_dir)
    db = data_dir / "live.db"
    c = cfg()
    if not db.exists() or not c.get("on", True):
        return {}
    with _LOCK:
        cache = data_dir / DIR
        cache.mkdir(parents=True, exist_ok=True)
        rows, made = [], 0
        for day in _days(db, source, c):
            fp = cache / f"{source}_{day}.json"
            cur = _cache_fp(db, source, day, c)
            if fp.exists() and day != today:
                try:
                    old = json.loads(fp.read_text())
                    old_rows, old_fp = (old.get("rows") or [], old.get("fp") or "") if isinstance(old, dict) else (old, "")
                    if old_fp == cur and (not c.get("entries") or any(r.get("en") for r in old_rows)
                                          or all(r.get("skipped") for r in old_rows)):
                        rows += old_rows            # 3.73: a day made before the entry shadow is made again
                        continue
                except Exception:
                    pass
            try:
                rr = [{**r, "day": day} for r in day_rows(db, data_dir, source, day, c)]
            except Exception as e:
                log(f"Exit shadow: {day} skipped: {e}")
                continue
            if rr:
                fp.write_text(json.dumps({"fp": cur, "rows": rr}))       # 3.78: the cache knows the set it counts
                made += 1
            rows += rr
        out = {"made": time.time(), "source": source, "style": c.get("style"), **aggregate(rows, c),
               "entries": aggregate_entries(rows, c)}           # 3.73
        (data_dir / FILE).write_text(json.dumps(out))
    if made:
        t = out["total"]
        log(f"Exit shadow: {made} day(s), {t['trades']} trades of the five accounts: own exit Rs{t['actual']:,.0f}, "
            + ", ".join(f"{n} Rs{t[n]:,.0f}" for n in out["challengers"]))
    return out


def build_all(data_dir, source: str = "upstox", log=print, today: str | None = None) -> dict:
    """3.60: the after-close shadow tests in order: opening doors (live/doors.py), effort vs result (live/effort.py),
    then the exit shadow (which uses the doors). Each runs on its own: one failing does not stop the others."""
    from . import doors as _dr, effort as _ef, greekcheck as _gk, openfacts as _of, regime as _rg
    from . import mover_shadow as _mv
    for name, fn in (("Doors", _dr.build), ("Regime", _rg.build), ("Effort vs result", _ef.build),
                     ("Opening facts", _of.build), ("Greek check", _gk.build), ("Mover shadow", _mv.build)):      # 3.63, 3.80
        try:
            fn(data_dir, source, log, today)
        except Exception as e:
            log(f"{name} not built: {e}")
    result = build(data_dir, source, log, today)
    if result:
        try:
            from . import trendexit
            trendexit.build(data_dir, source, log)
        except Exception as exc:
            log(f"Trend exit shadow skipped ({type(exc).__name__})")
    return result


def summary(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / FILE).read_text())
    except Exception:
        return {}
