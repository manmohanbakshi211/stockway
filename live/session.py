"""NSE F&O trading calendar (gun, 2.48): is there a session today, is it open now, when does the next one start?

Mandeep, 10 Nov 2026: "today is holiday still system took trades made loss" and "the system should auto start live
market ... sometimes market is open for few hours only like on Diwali but system did not start live".

Bullets (dated data): rules/market_calendar.json (regular hours, special sessions such as the Diwali Muhurat with the
exchange circular, extra holidays) and the NSE holiday list in rules/health.json. The live scanner starts and stops by
this calendar, and nothing (alert, paper trade, test-bench fill) is made outside an open session.

A quote is also checked by its own exchange time: a price whose last trade happened before today's session opened
(the snapshot Upstox sends on a reconnect, a holiday's old quote) is never used to open a trade.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .clock import IST

FILE = Path(__file__).resolve().parents[1] / "rules" / "market_calendar.json"
_C: dict = {}
DEFAULT = {"regular": {"start_scanner": "09:00", "open": "09:15", "close": "15:30", "weekdays": [0, 1, 2, 3, 4]},
           "extra_holidays": {}, "special_sessions": [], "paper_in_special": False, "eras": [], "after_close_recording": False}
ERA0 = {"from": "2000-01-01", "fo_close": "15:30", "expiring_index_close": "15:30", "cash_close": "15:30",
        "cas_stocks_close": "15:30", "cas": None, "settlement": "close", "source": None}


def cfg() -> dict:
    try:
        mt = FILE.stat().st_mtime
        if _C.get("mt") != mt:
            _C.update(mt=mt, cfg={**DEFAULT, **json.loads(FILE.read_text())}, error=None)
    except Exception as e:
        _C.update(error=str(e), cfg=_C.get("cfg") or DEFAULT)
    return _C["cfg"]


def _t(hhmm: str) -> dt.time:
    h, m = str(hhmm).split(":")
    return dt.time(int(h), int(m))


def holidays(year: int) -> set:
    out = set()
    try:
        from .health import cfg as hcfg
        out |= set((hcfg().get("holidays") or {}).get(str(year)) or [])
    except Exception:
        pass
    out |= set((cfg().get("extra_holidays") or {}).get(str(year)) or [])
    return out


def is_holiday(day: dt.date) -> bool:
    return day.isoformat() in holidays(day.year)


def session(day: dt.date) -> dict | None:
    """Today's session {kind (regular or special), "name", "start_scanner", "open", "close"} (datetimes, IST) or
    None when NSE F&O does not trade that day. A special session wins over a holiday / weekend."""
    c = cfg()
    for s in c.get("special_sessions") or []:
        if s.get("date") == day.isoformat():
            return _mk(day, "special", s.get("name") or "Special session", s)
    r = c.get("regular") or DEFAULT["regular"]
    if day.weekday() not in (r.get("weekdays") or [0, 1, 2, 3, 4]) or is_holiday(day):
        return None
    return _mk(day, "regular", "Regular session", r)


def prev_session(day: dt.date) -> dt.date:
    """3.66 (moved from live/doors.py; claude/fit_audit_1213.md item 10): the last NSE session before `day`."""
    d = day - dt.timedelta(days=1)
    for _ in range(15):
        if session(d) is not None:
            return d
        d -= dt.timedelta(days=1)
    return d


def bounds(day) -> tuple[float, float]:
    """3.66 (item 9): epoch seconds of `day`'s trading window (open, close) from the calendar: a special session keeps
    its own hours; a day the calendar calls shut (a test day, a recording of an odd day) gets the regular hours."""
    d = day if isinstance(day, dt.date) else dt.date.fromisoformat(str(day)[:10])
    s = session(d)
    if s is None:
        r = cfg().get("regular") or DEFAULT["regular"]
        s = {"open": dt.datetime.combine(d, _t(r.get("open") or "09:15"), IST),
             "close": dt.datetime.combine(d, _t(r.get("close") or "15:30"), IST)}
    return s["open"].timestamp(), s["close"].timestamp()


def phase(now: dt.datetime | None = None) -> dict:
    """3.74 (Mandeep, 15 Dec 2026: "there should not be confusion about the dates of things showing"): where we are in
    the market day, so a page can say which day its "today" is. {"day", "phase": before_open / open / after_close /
    no_session, "words", "last_session", "next_session"} (days as YYYY-MM-DD, IST)."""
    now = _ist(now or dt.datetime.now(IST))
    d = now.date()
    s = session(d)
    nxt = d + dt.timedelta(days=1)
    for _ in range(15):
        if session(nxt) is not None:
            break
        nxt += dt.timedelta(days=1)
    last = d if s is not None and now >= s["open"] else prev_session(d)
    if s is None:
        ph, words = "no_session", "no NSE session today"
    elif now < s["open"]:
        ph, words = "before_open", f"before the open ({s['open'].strftime('%H:%M')})"
    elif now <= s["close"]:
        ph, words = "open", "market open"
    else:
        ph, words = "after_close", f"after the close ({s['close'].strftime('%H:%M')})"
    return {"day": d.isoformat(), "phase": ph, "words": words, "last_session": last.isoformat(),
            "next_session": nxt.isoformat()}


def era(day: dt.date) -> dict:
    """3.48: the exchange's timings valid on `day` (rules/market_calendar.json "eras", each from its date until the next):
    fo_close, expiring_index_close, cash_close, cas_stocks_close, cas [from, to] or None, settlement, source."""
    best = dict(ERA0)
    for e in sorted(cfg().get("eras") or [], key=lambda x: str(x.get("from") or "")):
        if str(e.get("from") or "9999") <= day.isoformat():
            best = {**ERA0, **e}
    return best


def _mk(day, kind, name, s) -> dict:
    o = dt.datetime.combine(day, _t(s.get("open") or "09:15"), IST)
    close = dt.datetime.combine(day, _t(s.get("close") or "15:30"), IST)
    out = {"kind": kind, "name": name, "date": day.isoformat(),
           "start_scanner": dt.datetime.combine(day, _t(s.get("start_scanner") or s.get("open") or "09:00"), IST),
           "open": o, "close": close, "source": s.get("source")}
    # 3.48: the exchange's own timings that day (a special session keeps its own close for everything)
    e = era(day) if kind == "regular" else {**ERA0, "fo_close": s.get("close") or "15:30",
                                               "expiring_index_close": s.get("close") or "15:30"}
    at = lambda k: max(close, dt.datetime.combine(day, _t(e.get(k) or "15:30"), IST)) if k == "fo_close" \
        else dt.datetime.combine(day, _t(e.get(k) or "15:30"), IST)
    out.update(fo_close=at("fo_close"), expiring_index_close=at("expiring_index_close"), cash_close=at("cash_close"),
               cas_stocks_close=at("cas_stocks_close"), settlement=e.get("settlement") or "close",
               cas=[dt.datetime.combine(day, _t(x), IST) for x in e["cas"]] if e.get("cas") else None,
               era_from=e.get("from"), era_source=e.get("source"))
    out["record_until"] = out["fo_close"] if (kind == "regular" and cfg().get("after_close_recording")) else close
    return out


def _ist(now: dt.datetime) -> dt.datetime:
    return now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)


def is_open(now: dt.datetime) -> bool:
    """True while today's session is between its open and close."""
    now = _ist(now)
    s = session(now.date())
    return bool(s and s["open"] <= now <= s["close"])


def scanner_window(now: dt.datetime) -> bool:
    """True from the scanner start (a little before the open) until the close: when the live scanner should run."""
    now = _ist(now)
    s = session(now.date())
    return bool(s and s["start_scanner"] <= now < s["close"])


def paper_ok(now: dt.datetime) -> bool:
    """Paper / bench trades: an open session, and for special sessions only if the calendar allows it."""
    now = _ist(now)
    s = session(now.date())
    if not s or not (s["open"] <= now <= s["close"]):
        return False
    return s["kind"] == "regular" or bool(cfg().get("paper_in_special"))


def next_session(now: dt.datetime, days: int = 15) -> dict | None:
    now = _ist(now)
    for k in range(days):
        s = session(now.date() + dt.timedelta(days=k))
        if s and s["close"] > now:
            return s
    return None


def quote_fresh(ltt_ms, now: dt.datetime, max_age_s: float | None = None) -> bool:
    """Was this quote's last trade in today's open session (and, with max_age_s, recent enough)? ltt_ms: the
    exchange's last-trade time in milliseconds (0 / None = unknown: then only the session check applies)."""
    now = _ist(now)
    s = session(now.date())
    if not s:
        return False
    if not ltt_ms:
        return True
    t = dt.datetime.fromtimestamp(float(ltt_ms) / 1000, IST)
    if t < s["open"] - dt.timedelta(minutes=1):
        return False
    return max_age_s is None or (now - t).total_seconds() <= max_age_s


def view(now: dt.datetime | None = None) -> dict:
    now = _ist(now or dt.datetime.now(IST))
    s = session(now.date())
    nxt = next_session(now)
    f = lambda d: d.strftime("%a %d %b %H:%M") if d else None
    hm = lambda d: d.strftime("%H:%M") if d else None
    return {"today": None if not s else {"kind": s["kind"], "name": s["name"], "open": f(s["open"]), "close": f(s["close"]),
                                         "fo_close": hm(s["fo_close"]), "expiring_index_close": hm(s["expiring_index_close"]),
                                         "cas": [hm(x) for x in s["cas"]] if s.get("cas") else None,
                                         "settlement": s["settlement"], "record_until": hm(s["record_until"]),
                                         "rules_from": s.get("era_from")},
            "open_now": is_open(now), "holiday": is_holiday(now.date()),
            "next": None if not nxt else {"name": nxt["name"], "kind": nxt["kind"], "start_scanner": f(nxt["start_scanner"]),
                                          "open": f(nxt["open"]), "close": f(nxt["close"])},
            "error": _C.get("error")}
