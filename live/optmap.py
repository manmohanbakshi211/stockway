"""Option buyer's map (3.32): for one index or stock, everything that says how far and how fast it can go from here.

Mandeep, 5 Dec 2026: "kis level par tez move up ya down move aa sakta hai, kya range zone ya no trade ya trap zones hain.
Day ka high ya low jo already hai vo lag gya hai ya nahi. Target tak jaana kitna aasaan or kitna mushkil. Or reversals.
Or bhi jo best hai option buyers ke liye". The pieces existed in separate panels (levels, the gamma flip, the first-hour
range, the 11:00 check for two indices, the big-move score); this joins them, with odds from our own history:
  * the nearest levels up and down, how many sources agree, and the chance of reaching each within the hour
    (lab/reach.py: distance in typical days, time of day, how active the symbol is);
  * where moves speed up: below the gamma flip dealers chase moves (indices with a chain), outside the first-hour range;
  * the no-trade zone: inside the first-hour range after it is set, a tight last-hour box, a cold market;
  * the day's high / low already in (any symbol, any time);
  * the market's temperature and, for the two indices, today's expected size.
Information only: no alert, score or trade depends on it.
"""
from __future__ import annotations

import datetime as dt
import math
import statistics

from .clock import IST


def _md(daily_rows: list, day: dt.date) -> float | None:
    rows = [r for r in (daily_rows or []) if r and r[1] and str(r[0])[:10] < day.isoformat()]
    if len(rows) < 10:
        return None
    return statistics.median([(float(r[2]) - float(r[3])) / float(r[1]) for r in rows[-20:]])


def build(e, sym: str, now: dt.datetime | None = None) -> dict:
    from lab import reach as R
    now = now or e.clock.now()
    day = now.astimezone(IST).date()
    m = (getattr(e, "metrics", {}) or {}).get(sym) or {}
    spot = m.get("spot")
    out = {"sym": sym, "spot": spot, "at": now.astimezone(IST).strftime("%H:%M")}
    if not spot:
        out["why"] = "no live price for it now"
        return out
    md = _md(((e.daily or {}).get(sym) or {}).get("d_ohlc"), day)
    out["typical_day_pct"] = round(100 * md, 2) if md else None
    t0 = dt.datetime.combine(day, dt.time(9, 15), tzinfo=IST).timestamp()
    mins = int((now.timestamp() - t0) // 60)
    b = e.state.bars.get(sym) if getattr(e, "state", None) else None
    cl = b.closes(31) if b else []
    act = ((max(cl) - min(cl)) / cl[-1] / md) if md and len(cl) >= 31 else None
    rv = R.view(e.data_dir)
    # levels with odds of reaching them within the hour
    lv = {}
    try:
        lv = (e.card_extras(sym, spot, m.get("opt"), m.get("day_h"), m.get("day_l")) or {}).get("levels") or {}
    except Exception:
        lv = {}
    def with_odds(rows, side):
        res = []
        for z in (rows or [])[:3]:
            px = float(z["price"])
            dn = abs(px / spot - 1) / md if md else None
            p = R.odds(rv, mins, act, dn, side) if dn is not None else None
            res.append({"price": round(px, 2), "names": z.get("names"), "strength": z.get("strength"),
                        "dist_pct": round(100 * abs(px / spot - 1), 2), "dist_days": round(dn, 2) if dn is not None else None,
                        "reach_1h": round(100 * p) if p is not None else None,
                        "ease": None if p is None else "easy" if p >= 0.5 else "possible" if p >= 0.25 else "hard"})
        return res
    out["up"] = with_odds(lv.get("resistance"), "up")
    out["down"] = with_odds(lv.get("support"), "down")
    # where moves speed up / slow down
    fast = []
    g = (getattr(e, "gex", {}) or {}).get(sym)
    if g and g.get("flip"):
        fl = float(g["flip"])
        below = spot < fl
        fast.append({"what": "gamma flip", "price": round(fl, 2),
                     "says": (f"below {fl:,.0f} dealers chase moves: falls and rallies speed up" if below else
                              f"above {fl:,.0f} dealers damp moves: price tends to pin; a break below {fl:,.0f} can speed up"),
                     "now": "fast zone" if below else "damped zone"})
    z = e._zones_of(sym) if hasattr(e, "_zones_of") else None
    no_trade = []
    if z:
        ib = z.get("ib") or {}
        if ib.get("done"):
            if z.get("inside_ib"):
                no_trade.append(f"inside the first-hour range {ib['l']:,}-{ib['h']:,}: no-trade zone for buyers until it breaks")
            fast.append({"what": "first-hour range", "price": None,
                         "says": f"a break above {ib['h']:,} (targets {ib.get('up_half', '–')}, {ib.get('up_1x', '–')}) or below "
                                 f"{ib['l']:,} (targets {ib.get('dn_half', '–')}, {ib.get('dn_1x', '–')}) is where moves start",
                         "now": "inside" if z.get("inside_ib") else "outside"})
        bx = z.get("box") or {}
        if bx.get("kind") == "tight" or z.get("calm"):
            no_trade.append(f"the last {bx.get('minutes', 60)} minutes sat in a tight {bx.get('pct')}% box ({bx.get('l'):,}-{bx.get('h'):,}): "
                            f"wait for a close outside it")
    tp = getattr(e, "temperature", None) or {}
    if tp.get("heat_word") in ("cold",):
        no_trade.append("the whole market is cold: small moves, premiums decay")
    out["fast"], out["no_trade"] = fast, no_trade
    # traps: a sweep of yesterday's high / low that came back (the MindGame and SMC pieces say more on the chart)
    traps = []
    prev = ((e.daily or {}).get(sym) or {}).get("prev") or {}
    dh, dl = m.get("day_h"), m.get("day_l")
    if prev.get("h") and dh and dh > prev["h"] and spot < prev["h"]:
        traps.append(f"went above yesterday's high {prev['h']:,} and came back below: a trap for late call buyers")
    if prev.get("l") and dl and dl < prev["l"] and spot > prev["l"]:
        traps.append(f"went below yesterday's low {prev['l']:,} and came back above: a trap for late put buyers")
    out["traps"] = traps
    # day high / low already in
    o = m.get("day_o")
    mv = ((spot / o - 1) / md) if o and md else None
    ex = R.day_extreme_in(rv, mins, mv)
    if ex:
        out["day"] = {"high_in": round(100 * ex["high_in"]), "low_in": round(100 * ex["low_in"]), "high": dh, "low": dl,
                      "says": ("calls: today's high is probably already in" if ex["high_in"] >= 0.75 else
                               "puts: today's low is probably already in" if ex["low_in"] >= 0.75 else
                               "neither end of the day is settled yet")}
    out["heat_here"] = None if act is None else round(act, 2)
    try:                                                   # the big-move score now (shadow model)
        bm = getattr(e, "_bigmove", None)
        if bm is None:
            from .bigmove import BigMove
            bm = e._bigmove = BigMove(e)
        out["bigmove"] = bm.score(sym, now)
    except Exception:
        out["bigmove"] = None
    if sym in ("NIFTY", "BANKNIFTY"):
        try:
            out["expected_day"] = (e.expmove_now(now) or {}).get(sym)
        except Exception:
            out["expected_day"] = None
    out["temperature"] = {k: tp.get(k) for k in ("temp", "heat", "text")} if tp else None
    return out


def target_odds(e, a: dict, now: dt.datetime) -> dict | None:
    """For an alert with levels: the chance its target is reached and its stop is hit within the hour, and whether the
    day's high (call) / low (put) is already in. Kept on the alert (data.reach), information only."""
    from lab import reach as R
    lv = (a.get("data") or {}).get("levels") or {}
    sym, px = a.get("sym"), a.get("price")
    if not px or a.get("direction") not in ("up", "down"):
        return None
    day = now.astimezone(IST).date()
    md = _md(((e.daily or {}).get(sym) or {}).get("d_ohlc"), day)
    rv = R.view(e.data_dir)
    if not md or not rv.get("ok"):
        return None
    mins = int((now.timestamp() - dt.datetime.combine(day, dt.time(9, 15), tzinfo=IST).timestamp()) // 60)
    b = e.state.bars.get(sym) if getattr(e, "state", None) else None
    cl = b.closes(31) if b else []
    act = ((max(cl) - min(cl)) / cl[-1] / md) if len(cl) >= 31 else None
    up = a["direction"] == "up"
    out = {}
    tg, sp = lv.get("target"), lv.get("stop")
    if tg:
        p = R.odds(rv, mins, act, abs(float(tg) / px - 1) / md, "up" if up else "down")
        out["target_1h"] = round(100 * p) if p is not None else None
    if sp:
        p = R.odds(rv, mins, act, abs(float(sp) / px - 1) / md, "down" if up else "up")
        out["stop_1h"] = round(100 * p) if p is not None else None
    m = (getattr(e, "metrics", {}) or {}).get(sym) or {}
    o = m.get("day_o")
    ex = R.day_extreme_in(rv, mins, ((px / o - 1) / md) if o else None)
    if ex:
        out["end_in"] = round(100 * (ex["high_in"] if up else ex["low_in"]))
    return out or None
