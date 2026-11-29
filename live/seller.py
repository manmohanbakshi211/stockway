"""3.15 seller engine (gun): the Nifty expiry-day straddle sell, on paper only.

Mandeep, 29 Nov 2026: "tum apni taraf se system ki profitability par kyu kaam nahi kar rhe ... think like a best of
world trader" -> "okay go" (paper only; never a real order). The research behind it is in rules/seller.json: on 5 years
of 1-minute option prices (the Lab's own simulation, every cost) the one edge that held on days it never saw is
selling the ATM straddle on the index's expiry day around 10:15 with a stop on each leg, out by 15:15.

  signal(...)   on the closed entry bar of an expiry day (rules/seller.json entry_tod; a few bars late at most):
                the ATM strike, both legs' prices, the 10:15 day-type read, and whether each account takes it.
  Books.offer_seller (live/books.py) sells both legs on the paper accounts with pick.seller (1 lot each, the stop,
  out at the day's exit time); an account with pick.skip_trend skips the days the read calls likely trend.

Bullets (indexes, entry time, stop, lots, the challenger's threshold) live in rules/seller.json. It never sends a
Telegram message or a real order; the alert stays below Focus ("All alerts") like the range-day sell.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / "rules" / "seller.json"
DEFAULT = {"on": True, "syms": ["NIFTY"], "record_syms": [], "entry_tod": 60, "late_bars": 1, "stop_pct": 50, "lots": 1,
           "skip_trend_p": 45, "severity": 2}
_C: dict = {"m": None, "v": None}


def cfg() -> dict:
    try:
        m = RULES.stat().st_mtime
        if _C["m"] != m:
            v = json.loads(RULES.read_text())
            _C.update(m=m, v={**DEFAULT, **{k: v[k] for k in DEFAULT if k in v}})
        return _C["v"]
    except Exception:
        return dict(DEFAULT)


def is_expiry_day(u, today: dt.date) -> bool:
    """The underlying's nearest expiry is today (its weekly or monthly contract expires this session)."""
    try:
        return u is not None and u.near_expiry(today) == today
    except Exception:
        return False


def entry_slot(c: dict | None = None) -> int:
    """The scan slot (closed 5-minute bars so far) at which the entry bar has just closed."""
    c = c or cfg()
    return int(c["entry_tod"]) // 5


def due(slot: int, c: dict | None = None) -> bool:
    c = c or cfg()
    s0 = entry_slot(c)
    return s0 <= slot <= s0 + int(c.get("late_bars") or 0)


def legs(u, state, spot: float, today: dt.date) -> dict | None:
    """The ATM call and put of today's expiry: keys, lot, bid / ask / last. None when the chain or prices are missing."""
    exp = u.near_expiry(today) if u else None
    ch = (u.chains.get(exp) or {}) if exp else {}
    if not ch or not spot:
        return None
    k = min(ch, key=lambda x: abs(x - spot))
    out = {"expiry": exp.isoformat(), "strike": float(k), "legs": {}}
    for side in ("CE", "PE"):
        o = ch[k].get(side)
        i = state.get(o.key) if (o and state is not None) else None
        if not o or not i or not i.ltp:
            return None
        out["legs"][side] = {"key": o.key, "lot": int(o.lot), "ltp": float(i.ltp), "bid": float(i.bid or i.ltp),
                             "ask": float(i.ask or i.ltp), "label": f"{u.symbol} {k:g} {side} {exp:%d %b}"}
    out["credit"] = round(sum(x["bid"] for x in out["legs"].values()), 2)
    return out


def day_read(sym: str, day: str) -> dict | None:
    """Today's day-type read at the entry checkpoint (lab/daytype.py, set by the 5-minute scan just before)."""
    try:
        from lab import daytype as DT
        r = DT.NOW.get(sym)
        if r and r.get("day") == day:
            return {"at": r.get("at"), "p_trend": r.get("p"), "trend_call": bool(r.get("trend"))}
    except Exception:
        pass
    return None


def takes(read: dict | None, skip_trend: bool, c: dict | None = None) -> tuple[bool, str]:
    """(take?, why) for one account: the challenger skips a day the read calls likely trend (p >= skip_trend_p);
    without a read both accounts take it (marked)."""
    c = c or cfg()
    if not skip_trend:
        return True, "expiry day"
    if not read or read.get("p_trend") is None:
        return True, "expiry day; no day-type read yet (taken as the plain account)"
    p = float(read["p_trend"])
    if p >= float(c["skip_trend_p"]):
        return False, f"day-type read {read.get('at')}: trend {p:.0f}% (skips at {c['skip_trend_p']}%+)"
    return True, f"expiry day; day-type read {read.get('at')}: trend {p:.0f}%"


def signal(u, state, spot: float, now: dt.datetime, slot: int, done: set) -> dict | None:
    """The alert for this index today, once, on the closed entry bar of its expiry day. done: (sym, day) already raised."""
    c = cfg()
    if not c.get("on") or u is None:
        return None
    sym = u.symbol
    day = now.date().isoformat()
    if sym not in (c["syms"] + list(c.get("record_syms") or [])) or (sym, day) in done:
        return None
    if not due(slot, c) or not is_expiry_day(u, now.date()):
        return None
    lg = legs(u, state, spot, now.date())
    if not lg:
        return None
    done.add((sym, day))
    rd = day_read(sym, day)
    paper = sym in c["syms"]
    hm = now.strftime("%H:%M")
    words = (f"{sym} expiry day: sell the {lg['strike']:g} straddle (credit {lg['credit']:.1f} pts), {c['stop_pct']}% stop on "
             f"each leg, out by 15:15. " + (f"Day-type read {rd['at']}: trend {rd['p_trend']:.0f}%. " if rd and rd.get("p_trend") is not None else "")
             + ("Paper only (Seller accounts)." if paper else "Recorded only (no paper: too few expiry days to trust yet)."))
    return {"sym": sym, "kind": "expiry_sell", "direction": "neutral", "severity": int(c.get("severity") or 2),
            "title": f"{sym} expiry-day straddle sell · paper only (on trial)", "detail": words, "price": spot,
            "data": {"seller": {**lg, "stop_pct": c["stop_pct"], "lots": c["lots"], "read": rd, "at": hm, "paper": paper}}}
