"""3.87 Dhan option chains: greeks and IV for the options only Dhan streams (gun; rules/dhan_chain.json).

Since 3.85 Dhan's Live Market Feed carries every F&O stock's strikes +-3 and the indices' +-12 that Upstox's ~1,900
budget leaves out - prices, depth, volume, OI, but no greeks (a live feed has none; Upstox streams them only for its
own options). Those options had no delta or IV: the five accounts' chart-reward check fell back to delta 0.5.

Dhan's option chain (POST /v2/optionchain, Data API; one call every 3 seconds) gives every strike's delta, gamma,
theta, vega and IV in one call per underlying and expiry (an index on IDX_I with its index id, a stock on NSE_EQ with
its cash id). Here one thread asks for one underlying at a time, the most overdue first (indices, then the hot stocks -
alerted in the last hour or in play - then every other stock with Dhan-only options), and puts the greeks on the
Dhan-only options in the state (live/state.py set_greeks: never a price, never the last-update time). The options
Upstox streams keep Upstox's greeks. Every call goes through lab/dhan.py (the app-wide Dhan pace and daily count).
Market data only.

3.90 (18 Dec 2026, the first live day: 30 of ~350 chain calls came back HTTP 429 "805: Too many requests. Further
requests may result in the user being blocked" at a 3.1 s gap): the gap is 4.2 s (rules/dhan_chain.json gap_s; a whole
4 s between two calls by any clock rounding), a 429 is never retried at once (the old client retried after 3 s, a
second call inside Dhan's window), and after a 429 the chains rest cool_s seconds, doubled on every further 429 up to
cool_max_s, back to cool_s after a good answer.

3.91 (18 Dec 13:20-13:31, 3.90 live, measured): after each 60 s rest Dhan answered exactly ten chains and refused
the eleventh - at a 4.2 s gap and again at 6.6 s (ten calls over 69 s, the eleventh 76 s after the first refused).
Dhan counts option-chain calls per account over a window longer than 76 s (and under ~2 minutes) and refuses past
ten; its documented "one every 3 s" is not what it enforces. So: at most max_calls 9 chain calls in any window_s 120
(refused calls counted too), gap_s 14 to spread them (~4 a minute); the most overdue underlying relative to how often
it is wanted goes first (indices before the stocks when equally late); indices every 5 min, hot stocks every 15 min,
the others every 45 min (there is room for about 250 chains an hour).
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import threading
import time
from pathlib import Path

from . import errlog

SOURCE = "Dhan option chains"

CFG_FILE = Path(__file__).resolve().parents[1] / "rules" / "dhan_chain.json"
DEFAULTS = {"on": False, "gap_s": 14.0, "index_every_s": 300, "hot_every_s": 900, "all_every_s": 2700, "recent_min": 60,
            "cool_s": 120, "cool_max_s": 900, "max_calls": 9, "window_s": 120}
_C: dict = {}


def cfg() -> dict:
    try:
        m = CFG_FILE.stat().st_mtime
        if _C.get("m") != m:
            _C.update(m=m, v=json.loads(CFG_FILE.read_text()))
        return {**DEFAULTS, **_C["v"]}
    except Exception:
        return dict(DEFAULTS)


def parse_chain(oc: dict) -> dict:
    """Dhan's data.oc -> {(strike, "CE"|"PE"): {delta, gamma, theta, vega, iv, oi, sid}}."""
    out = {}
    for ks, sides in (oc or {}).items():
        try:
            k = round(float(ks), 2)
        except (TypeError, ValueError):
            continue
        for d, side in (("ce", "CE"), ("pe", "PE")):
            o = (sides or {}).get(d) or {}
            g = o.get("greeks") or {}
            if not o:
                continue
            iv = o.get("implied_volatility")
            out[(k, side)] = {"delta": g.get("delta"), "gamma": g.get("gamma"), "theta": g.get("theta"),
                              "vega": g.get("vega"), "iv": float(iv) if iv not in (None, 0, 0.0) else None,
                              "oi": o.get("oi"), "sid": o.get("security_id")}
    return out


class DhanChains:
    def __init__(self, engine, client, log=print, index_map: dict | None = None):
        self.e, self.d, self.log = engine, client, log
        self.index_map = dict(index_map or {})
        self.last: dict = {}                       # sym -> when its chain was last read
        self.errors: dict = {}
        self.err_at: dict = {}                     # 3.90: when each error came (the page shows only recent ones)
        self.n = collections.Counter()
        self.stop_ev = threading.Event()
        self.at = 0.0
        self.thread = None
        self.cool = 0.0                            # 3.90: the current rest after a 429 (0 = none)
        self.cool_until = 0.0
        self.sent: collections.deque = collections.deque(maxlen=200)   # 3.91: when each chain call went (refused too)

    def start(self):
        self.thread = threading.Thread(target=self._loop, daemon=True, name="dhan-chains")
        self.thread.start()

    def stop(self):
        self.stop_ev.set()

    def _loop(self):
        while not self.stop_ev.is_set():
            c = cfg()
            if not c.get("on") or not getattr(self.e, "running", False):
                self.stop_ev.wait(30)
                continue
            if time.time() < self.cool_until:      # 3.90: resting after Dhan's "too many requests"
                self.stop_ev.wait(min(5.0, self.cool_until - time.time()))
                continue
            room = self.room_in(time.time(), c)  # 3.91: at most max_calls chain calls in any window_s
            if room > 0:
                self.stop_ev.wait(min(5.0, room))
                continue
            sym = self.next_sym(time.time())
            if not sym:
                self.stop_ev.wait(5)
                continue
            try:
                self.fetch(sym)
                self.errors.pop("_token", None)
                self.cool = 0.0
            except PermissionError as e:
                self.errors["_token"] = str(e)[:160]
                errlog.note(SOURCE, self.errors["_token"], self.log)     # 3.92: kept for the day, never hidden
                # Wait locally for the existing keeper. A replacement can arrive while the
                # scanner is running. Do not probe the broker to check for a new token.
                from lab import dhan_token
                while not self.stop_ev.wait(15):
                    token = dhan_token.latest()
                    if token and dhan_token.usable(token):
                        break
            except Exception as e:
                self.errors[sym] = str(e)[:160]
                self.err_at[sym] = time.time()
                errlog.note(SOURCE, self.errors[sym], self.log, detail=sym)
                self.last[sym] = time.time()       # a failing one waits its turn, the others go on
                self.n["errors"] += 1
                if getattr(e, "status", None) == 429:
                    self.rested(c)
            self.stop_ev.wait(max(0.0, float(c.get("gap_s") or 14.0) - 0.05))

    def room_in(self, now: float, c: dict) -> float:
        """3.91: seconds to wait so that the next chain call keeps max_calls in any window_s (0 = go now)."""
        cap = int(c.get("max_calls") or 9)
        win = float(c.get("window_s") or 120)
        recent = [t for t in self.sent if now - t < win]
        if len(recent) < cap:
            return 0.0
        return max(0.0, recent[-cap] + win - now) + 0.05

    def rested(self, c: dict) -> float:
        """3.90: after a 429 the chains rest cool_s, doubled on every further 429 (up to cool_max_s)."""
        base = max(0.0, float(c.get("cool_s") or 60))
        self.cool = min(max(base, self.cool * 2), max(base, float(c.get("cool_max_s") or 900)))
        self.cool_until = time.time() + self.cool
        self.n["rate_limited"] += 1
        return self.cool

    # ------------------------------------------------------------------ which underlying next
    def wanted(self) -> dict:
        """sym -> how often (s) its chain is wanted: every underlying that has Dhan-only options."""
        c = cfg()
        uni = getattr(self.e, "uni", None)
        if uni is None:
            return {}
        by_key = uni.by_key
        syms = {by_key[k][1] for k in (getattr(self.e, "opt_dhan", None) or ()) if k in by_key}
        hot = set((getattr(self.e, "inplay", None) or {}))
        cut = time.time() - float(c["recent_min"]) * 60
        hot |= {a.get("sym") for a in list(getattr(self.e, "alerts_mem", None) or [])
                if a.get("ts", 0) >= cut and a.get("direction") in ("up", "down")}
        out = {}
        for s in syms:
            u = uni.underlyings.get(s)
            if u is None:
                continue
            out[s] = float(c["index_every_s"] if u.is_index else c["hot_every_s"] if s in hot else c["all_every_s"])
        return out

    def next_sym(self, now: float) -> str | None:
        """3.91: the most overdue relative to how often it is wanted (waited / every): with Dhan's ~10 chains in
        two minutes there is not room for every wish, and a 5-minute index waiting 10 minutes is later than a
        45-minute stock waiting 60. Never asked yet: indices, then hot stocks, then the others."""
        best, late = None, -1.0
        for s, every in self.wanted().items():
            waited = now - self.last.get(s, 0.0)
            if waited < every:
                continue
            ratio = waited / max(1.0, every)
            if ratio > late:
                best, late = s, ratio
        return best

    # ------------------------------------------------------------------ one chain
    def fetch(self, sym: str) -> int:
        e = self.e
        u = e.uni.underlyings[sym]
        today = e.clock.now().date() if getattr(e, "clock", None) else dt.date.today()
        exp = u.near_expiry(today)
        if not exp:
            self.last[sym] = time.time()
            return 0
        if u.is_index:
            sid = self.index_map.get(u.key)
            seg = "IDX_I"
        else:
            sid = (getattr(e.uni, "ex_tok", None) or {}).get(u.key)
            seg = "NSE_EQ"
        if not sid:
            self.last[sym] = time.time()
            return 0
        self.sent.append(time.time())               # 3.91: counted whether Dhan answers or refuses
        res = self.d.post("/optionchain", {"UnderlyingScrip": int(sid), "UnderlyingSeg": seg, "Expiry": exp.isoformat()},
                          tries=1)                  # 3.90: a 429 is not retried at once (a second call inside the window)
        rows = parse_chain(((res or {}).get("data") or {}).get("oc") or {})
        chain = {round(float(k), 2): v for k, v in u.chains.get(exp, {}).items()}
        only = getattr(e, "opt_dhan", None) or set()
        upd = {}
        for (k, side), g in rows.items():
            o = (chain.get(k) or {}).get(side)
            if o is None or o.key not in only:
                continue                            # Upstox's own options keep Upstox's greeks
            upd[o.key] = g
        n = e.state.set_greeks(upd) if upd else 0
        self.last[sym] = self.at = time.time()
        self.errors.pop(sym, None)
        self.err_at.pop(sym, None)
        self.n["chains"] += 1
        self.n["greeks"] += n
        return n

    def view(self) -> dict:
        w = self.wanted()
        now = time.time()
        return {"wanted": len(w), "chains": self.n["chains"], "greeks": self.n["greeks"], "errors": self.n["errors"],
                "rate_limited": self.n["rate_limited"],
                "last_2min": sum(1 for x in self.sent if now - x < 120),
                "resting_s": round(self.cool_until - now) if self.cool_until > now else 0,
                "last_age_s": round(now - self.at, 1) if self.at else None,
                "overdue": sum(1 for s, ev in w.items() if now - self.last.get(s, 0.0) > ev * 2),
                **self.last_error(now)}

    def last_error(self, now: float) -> dict:
        """3.92 (Mandeep: "ensure the app should show that not hide it"): the newest error of the day, always, with
        its time and how many errors today (3.90 showed one for 10 minutes only). A token problem first."""
        rows = errlog.today(SOURCE, now=now)
        n = sum(r["n"] for r in rows)
        if "_token" in self.errors:
            return {"error": self.errors["_token"], "error_at": None, "error_age_s": 0, "errors_today": n}
        if not rows:
            return {"error": None, "error_at": None, "error_age_s": None, "errors_today": 0}
        r = rows[0]
        return {"error": r["text"], "error_at": r["last"][:5], "error_age_s": r["age_s"], "errors_today": n}
