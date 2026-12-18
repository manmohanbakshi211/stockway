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
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import threading
import time
from pathlib import Path

CFG_FILE = Path(__file__).resolve().parents[1] / "rules" / "dhan_chain.json"
DEFAULTS = {"on": False, "gap_s": 4.2, "index_every_s": 120, "hot_every_s": 180, "all_every_s": 900, "recent_min": 60,
            "cool_s": 60, "cool_max_s": 900}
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
            sym = self.next_sym(time.time())
            if not sym:
                self.stop_ev.wait(5)
                continue
            try:
                self.fetch(sym)
                self.cool = 0.0
            except PermissionError as e:
                self.errors["_token"] = str(e)[:160]
                self.stop_ev.wait(1800)
            except Exception as e:
                self.errors[sym] = str(e)[:160]
                self.err_at[sym] = time.time()
                self.last[sym] = time.time()       # a failing one waits its turn, the others go on
                self.n["errors"] += 1
                if getattr(e, "status", None) == 429:
                    self.rested(c)
            self.stop_ev.wait(max(0.0, float(c.get("gap_s") or 4.2) - 0.05))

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
        best, late = None, -1.0
        for s, every in self.wanted().items():
            over = now - self.last.get(s, 0.0) - every
            if over >= 0 and over > late:
                best, late = s, over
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
                "resting_s": round(self.cool_until - now) if self.cool_until > now else 0,
                "last_age_s": round(now - self.at, 1) if self.at else None,
                "overdue": sum(1 for s, ev in w.items() if now - self.last.get(s, 0.0) > ev * 2),
                "error": self.recent_error(now)}

    def recent_error(self, now: float, within_s: float = 600) -> str | None:
        """3.90: the newest error of the last 10 minutes (a token problem always). Before, one failed stock's
        message stayed on the page until that stock's next good answer, up to 15 minutes later."""
        if "_token" in self.errors:
            return self.errors["_token"]
        fresh = [(self.err_at.get(s, 0.0), m) for s, m in self.errors.items() if now - self.err_at.get(s, 0.0) <= within_s]
        return max(fresh)[1] if fresh else None
