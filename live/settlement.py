"""3.48: the final settlement price of an expiring index contract, by the exchange's rule that day (gun).

The rule is dated data (rules/market_calendar.json "eras", read through live/session.py):
  - close            (before 3 Aug 2026): the index's close.
  - cas_close        (3 Aug - 6 Dec 2026): the index's close from its stocks' closing-auction prices.
  - vwap_1500_1530   (from 7 Dec 2026, SEBI circular 15 Oct 2026): the index value from its stocks' VWAPs over
                     15:00-15:30, which can differ from the index's own close.

For vwap_1500_1530 the estimate is built the way the exchange builds it, from the app's own 1-minute bars: each member
stock's VWAP over 15:00-15:30 against its previous close, weighted by its index weight (rules/index_members.json,
lab/idxflow.py), applied to the index's previous close. With less than MIN_COVER of the weight priced it falls back to
the average of the index's own 1-minute closes over 15:00-15:30. Every answer says how it was made. Paper only: used to
settle the expiry desk's paper trades and shown as information; nothing here trades.
"""
from __future__ import annotations

import datetime as dt

from .clock import IST

MIN_COVER = 0.9
FROM_T, TO_T = dt.time(15, 0), dt.time(15, 30)


def _window(day: dt.date) -> tuple[float, float]:
    return (dt.datetime.combine(day, FROM_T, IST).timestamp(), dt.datetime.combine(day, TO_T, IST).timestamp())


def vwap(rows, a: float, b: float) -> float | None:
    """VWAP of 1-minute rows [minute_epoch, o, h, l, c, vol] whose minute starts in [a, b); None without volume."""
    pv = vol = 0.0
    for r in rows or ():
        t = float(r[0])
        if a <= t < b and r[5] and float(r[5]) > 0:
            typ = (float(r[2]) + float(r[3]) + float(r[4])) / 3.0
            pv += typ * float(r[5])
            vol += float(r[5])
    return pv / vol if vol > 0 else None


def average_close(rows, a: float, b: float, min_bars: int = 20) -> float | None:
    xs = [float(r[4]) for r in rows or () if a <= float(r[0]) < b and r[4]]
    return sum(xs) / len(xs) if len(xs) >= min_bars else None


def from_members(weights: dict, bars: dict, prev_close: dict, index_prev: float, a: float, b: float) -> tuple[float | None, float]:
    """(estimate, weight covered): index_prev x sum(w x VWAP / previous close) over the priced members / their weight."""
    num = cov = 0.0
    for s, w in (weights or {}).items():
        v, pc = vwap(bars.get(s), a, b), prev_close.get(s)
        if v and pc:
            num += float(w) * v / float(pc)
            cov += float(w)
    if cov <= 0 or not index_prev:
        return None, cov
    return float(index_prev) * num / cov, cov


def estimate(engine, sym: str, day: dt.date) -> dict:
    """{"price", "how", "rule"} for `sym` expiring on `day`; price None when it cannot be told (then "how" says why)."""
    from . import session as SESSION
    ses = SESSION.session(day)
    rule = (ses or {}).get("settlement") or "close"
    u = engine.uni.underlyings.get(sym) if getattr(engine, "uni", None) else None
    st = getattr(engine, "state", None)
    i = st.get(u.key) if (u and st) else None
    if rule != "vwap_1500_1530":
        px = i.ltp if i and i.ltp else None
        return {"price": px, "rule": rule, "how": "the index's close" + (" (closing auction prices of its stocks)" if rule == "cas_close" else "")
                if px else "no index price"}
    a, b = _window(day)
    bars = {s: tuple(x.bars) for s, x in list((st.bars if st else {}).items())} if st else {}
    try:
        from lab import idxflow
        w = idxflow.members(sym, day)
    except Exception:
        w = {}
    prev = {}
    for s in w:
        us = engine.uni.underlyings.get(s) if getattr(engine, "uni", None) else None
        ins = st.get(us.key) if (us and st) else None
        if ins and ins.cp:
            prev[s] = float(ins.cp)
    est, cov = from_members(w, bars, prev, float(i.cp) if i and i.cp else 0.0, a, b)
    if est is not None and cov >= MIN_COVER:
        return {"price": round(est, 2), "rule": rule, "cover": round(cov, 3),
                "how": f"VWAP of its stocks 15:00-15:30 ({cov * 100:.0f}% of the weight priced; the exchange's rule from 7 Dec 2026)"}
    avg = average_close(bars.get(sym), a, b)
    if avg is not None:
        return {"price": round(avg, 2), "rule": rule, "cover": round(cov, 3),
                "how": "average of the index 15:00-15:30 (its stocks' VWAPs not available; the exchange uses those)"}
    return {"price": None, "rule": rule, "how": "no 15:00-15:30 prices for the index or its stocks"}
