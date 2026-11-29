"""3.16 Day Router (gun): one play per index per day from the day-type and direction reads, on paper only.

Mandeep, 29 Nov 2026: "humein vo system chahiye jo day, index or stocks ke hisab se trade le ... day type kaisa bhi
ho put ya call buy ya sell ... 3% ke liye system strict nahi karna hai ki trade hi na le darr ki wajah se balki smart
banana hai or 3% is not the max cap". Paper only: never a real order, never Telegram (an alert below Focus).

At each checkpoint (rules/router.json: 10:15, 10:45, 11:15) the router reads, for each index:
  - the day-type read (lab/daytype.py NOW: trend / range / quiet probabilities at this checkpoint),
  - the direction read (lab/disha.py NOW: the chance the index closes above where it is now),
and decide() (the same function the Router Lab replays on every unseen Lab day, lab/router_lab.py) picks the play:
  expiry_sell  Nifty's expiry day and the read does not call a trend day: sell the ATM straddle (3.15's edge),
  quiet_sell   the read calls a quiet day: sell the ATM straddle with a stop on each leg,
  dir_buy      a confident direction read: buy the ATM call (up) or put (down), sized on the account's capital,
  weak_buy     at the last checkpoint with nothing better: a small buy on the direction read, so every day trades on
               paper and is graded (not skipped "out of fear"; small because a coin-flip read loses money).
Books.offer_router (live/books.py) opens it on the accounts with pick.router, each with its own variant of the rules
(champion vs challenger). Bullets (plays, thresholds, sizes, exits, target) live in rules/router.json.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import math
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / "rules" / "router.json"
DEFAULT = {"on": True, "syms": ["NIFTY", "BANKNIFTY"], "checkpoints": [60, 90, 120], "late_bars": 1, "target_pct": 3.0,
           "day_loss_cap_pct": 3.0, "buy_budget_pct": 30, "sell_margin_pct": 100, "severity": 1,
           "plays": {"expiry_sell": {"on": True, "syms": ["NIFTY"], "at": [60], "skip_trend_p": 45, "stop_pct": 50},
                     "quiet_sell": {"on": False, "p_quiet": 45, "stop_pct": 50},
                     "dir_buy": {"on": True, "min_conf": 12, "exit": "trail", "untrusted_lots": 1},
                     "weak": {"mode": "small", "lots": 1, "exit": "trail"}},
           "variants": {"router": {}}}
_C: dict = {"m": None, "v": None}
WORDS = {"expiry_sell": "expiry-day straddle sell", "quiet_sell": "quiet-day straddle sell",
         "dir_buy": "direction buy", "weak_buy": "small direction buy (weak read)"}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def cfg() -> dict:
    try:
        m = RULES.stat().st_mtime
        if _C["m"] != m:
            _C.update(m=m, v=_merge(DEFAULT, json.loads(RULES.read_text())))
        return _C["v"]
    except Exception:
        return copy.deepcopy(DEFAULT)


def variant(name: str | None, c: dict | None = None) -> dict:
    """The rules of one variant (an account's pick.variant): the base rules with its overrides."""
    c = c or cfg()
    return _merge(c, (c.get("variants") or {}).get(name or "router") or {})


def exit_list(name: str) -> list:
    """A Lab exit (lab/factory.py EXITS) as the paper book's [target %, stop %, max minutes, trail start %, keep]."""
    from lab.factory import EXITS
    tp, sp, mx, tr = EXITS.get(name) or EXITS["trail"]
    return [tp, sp, mx] + ([tr[0], tr[1]] if tr else [])


def _num(x):
    try:
        x = float(x)
        return x if math.isfinite(x) else None
    except Exception:
        return None


def decide(c: dict, sym: str, at: int, read: dict, expiry: bool, last: bool) -> dict | None:
    """The play at one checkpoint, or None (wait for the next one). read: p_trend, p_quiet (day type, %), p_up (%) and
    conf (0-100: |p_up - 50| x 2) of the direction read; any may be missing. Shared by live and the Router Lab."""
    P = c.get("plays") or {}
    pt, pq, pu, cf = (_num(read.get(k)) for k in ("p_trend", "p_quiet", "p_up", "conf"))
    es = P.get("expiry_sell") or {}
    if es.get("on") and expiry and sym in (es.get("syms") or []) and int(at) in [int(x) for x in es.get("at") or [60]]:
        if pt is None or pt < float(es.get("skip_trend_p", 45)):
            return {"play": "expiry_sell", "stop_pct": int(es.get("stop_pct", 50)),
                    "why": "expiry day" + (f", trend read {pt:.0f}%" if pt is not None else ", no day-type read")}
    qs = P.get("quiet_sell") or {}
    if qs.get("on") and not expiry and pq is not None and pq >= float(qs.get("p_quiet", 45)):
        return {"play": "quiet_sell", "stop_pct": int(qs.get("stop_pct", 50)), "why": f"quiet-day read {pq:.0f}%"}
    db = P.get("dir_buy") or {}
    if db.get("on") and pu is not None and cf is not None and cf >= float(db.get("min_conf", 12)):
        small = int(db.get("untrusted_lots") or 0) if not read.get("ds_trusted") else 0
        return {"play": "dir_buy", "side": "up" if pu >= 50 else "down", "exit": db.get("exit", "trail"),
                **({"lots": small} if small else {}),
                "why": f"direction read: {'up' if pu >= 50 else 'down'} {max(pu, 100 - pu):.0f}%"
                       + (f" (on trial: {small} lot)" if small else "")}
    wk = P.get("weak") or {}
    if last and wk.get("mode") == "small" and pu is not None:
        return {"play": "weak_buy", "side": "up" if pu >= 50 else "down", "exit": wk.get("exit", "trail"),
                "lots": int(wk.get("lots", 1)), "why": f"weak direction read: {'up' if pu >= 50 else 'down'} {max(pu, 100 - pu):.0f}%"}
    return None


def due(slot: int, at: int, c: dict | None = None) -> bool:
    """The scan slot (closed 5-minute bars so far) is the checkpoint's bar or at most late_bars after it."""
    c = c or cfg()
    s0 = int(at) // 5
    return s0 <= slot <= s0 + int(c.get("late_bars") or 0)


def reads(sym: str, day: str) -> dict:
    """Today's latest day-type and direction reads for this index (set by the 5-minute scan just before)."""
    out = {}
    try:
        from lab import daytype as DT
        r = DT.NOW.get(sym)
        if r and r.get("day") == day:
            pr = r.get("probs") or {}
            out.update(dt_at=r.get("at"), p_trend=r.get("p"), p_quiet=pr.get("quiet"), p_range=pr.get("range"))
    except Exception:
        pass
    try:
        from lab import disha as DS
        r = DS.now_read(sym, day)
        if r:
            p = _num(r.get("p_up"))
            out.update(ds_at=r.get("at"), p_up=p, conf=abs(p - 50) * 2 if p is not None else None,
                       ds_trusted=r.get("trusted"))
    except Exception:
        pass
    return out


def option(u, state, spot: float, today: dt.date, side: str) -> dict | None:
    """The nearest expiry's ATM call ("CE") or put ("PE") with its live price; None without a chain or price."""
    exp = u.near_expiry(today) if u else None
    ch = (u.chains.get(exp) or {}) if exp else {}
    if not ch or not spot:
        return None
    k = min(ch, key=lambda x: abs(x - spot))
    o = ch[k].get(side)
    i = state.get(o.key) if (o and state is not None) else None
    if not o or not i or not i.ltp:
        return None
    return {"key": o.key, "label": f"{u.symbol} {k:g} {side} {exp:%d %b}", "side": side, "lot": int(o.lot),
            "ltp": float(i.ltp), "ask": float(i.ask or i.ltp), "bid": float(i.bid or i.ltp), "strike": float(k),
            "expiry": exp.isoformat()}


def signal(u, state, spot: float, now: dt.datetime, slot: int, done: set) -> dict | None:
    """At a checkpoint, the reads and the base rules' play for this index (accounts apply their own variant). Raised at
    every checkpoint until a play is found; done: (sym, day, at) already looked at."""
    c = cfg()
    if not c.get("on") or u is None or u.symbol not in (c.get("syms") or []):
        return None
    sym, day = u.symbol, now.date().isoformat()
    cks = [int(x) for x in c.get("checkpoints") or [60]]
    at = next((ck for ck in cks if due(slot, ck, c) and (sym, day, ck) not in done), None)
    if at is None:
        return None
    done.add((sym, day, at))
    from .seller import is_expiry_day, legs
    rd = reads(sym, day)
    expiry = is_expiry_day(u, now.date())
    data = {"at": at, "hhmm": now.strftime("%H:%M"), "read": rd, "expiry": expiry, "last": at == cks[-1]}
    lg = legs(u, state, spot, now.date())
    if lg:
        data["legs"] = lg
    for side in ("CE", "PE"):
        o = option(u, state, spot, now.date(), side)
        if o:
            data["opt_" + side] = o
    d = decide(c, sym, at, rd, expiry, data["last"])
    data["base_play"] = d
    words = (f"{sym} at {data['hhmm']}: " + (f"{WORDS[d['play']]} ({d['why']})" if d else "no play yet (waiting for a clearer read)")
             + f". Day type: trend {rd.get('p_trend') or 0:.0f}% / quiet {rd.get('p_quiet') or 0:.0f}%; direction: "
             + (f"up {rd['p_up']:.0f}%" if rd.get("p_up") is not None else "no read") + ". Paper only (Day Router accounts).")
    direction = "neutral" if not d or d["play"].endswith("sell") else d["side"]
    return {"sym": sym, "kind": "router", "direction": direction, "severity": int(c.get("severity") or 1),
            "title": f"{sym} Day Router · {WORDS[d['play']] if d else 'no play yet'} · paper only (on trial)",
            "detail": words, "price": spot, "data": {"router": data}}


def meter(ds: dict | None, c: dict | None = None) -> dict | None:
    """Today's paper P&L of a router account against the target (3% of its capital is the line, not a cap)."""
    c = c or cfg()
    if not ds or not ds.get("start"):
        return None
    pct = 100 * float(ds["now"]) / float(ds["start"])
    tgt = float(c.get("target_pct") or 3)
    return {"now": ds["now"], "pct": round(pct, 2), "target_pct": tgt, "target_rs": round(float(ds["start"]) * tgt / 100),
            "reached": pct >= tgt, "gap_rs": round(float(ds["start"]) * tgt / 100 - float(ds["now"]))}
