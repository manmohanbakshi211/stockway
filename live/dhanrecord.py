"""3.89 the rest of Dhan's Data APIs (gun; rules/dhan_extra.json): Technical Data, Company Info and Market Quote.

Mandeep, 18 Dec 2026: "dhan se jo bhi data mil sakta hai sab bana liya ya nahi agar nahi toh vo bhi banalo".

- **Technical Data (Pro plan), recorded:** Dhan's own indicator values (moving averages, RSI, MACD, ATR, ADX, pivots
  ...) as of the latest closed candle, for the indices and the hot stocks (in play / alerted in the last hour), every
  `every_min`, to data/dhan_technical/<day>.jsonl. Dhan keeps no history of these, so they could never be tested -
  recording them builds that history; the app's own indicators (identical live and in the Lab) stay what it uses.
- **Company Info, recorded:** each F&O stock's company overview, return ratios and shareholding once every
  `refresh_days` to data/company/<sym>.json (a stock card / research can read it).
- **Market Quote, a first price:** an option that only Dhan streams (3.85) has no price until its first trade or quote
  change on the feed; a quote call (up to 1,000 instruments, one a second) gives it Dhan's current price, depth and
  OI at once - only where the app has no price yet (never over a live one).

Every call goes through lab/dhan.py (the app-wide Dhan pace and daily count); record-only parts run as background
calls (they give way to screens, news and movers). Market data only: no account call.
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import threading
import time
from pathlib import Path

from . import errlog

CFG_FILE = Path(__file__).resolve().parents[1] / "rules" / "dhan_extra.json"
DEFAULTS = {"technical": {"on": False}, "company": {"on": False}, "quote_seed": {"on": False}, "cas": {"on": False}}
_C: dict = {}
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def cfg() -> dict:
    try:
        m = CFG_FILE.stat().st_mtime
        if _C.get("m") != m:
            _C.update(m=m, v=json.loads(CFG_FILE.read_text()))
        return {**DEFAULTS, **_C["v"]}
    except Exception:
        return dict(DEFAULTS)


def quote_ticks(res: dict, rev: dict) -> list:
    """Dhan /marketfeed/quote answer -> the app's ticks (no trade time: a snapshot is not a trade)."""
    out = []
    for seg, rows in ((res or {}).get("data") or {}).items():
        if not isinstance(rows, dict):
            continue
        for sid, q in rows.items():
            key = rev.get((seg, str(sid)))
            if key is None or not isinstance(q, dict):
                continue
            t = {"key": key}
            lp = q.get("last_price")
            if lp:
                t["ltp"] = round(float(lp), 2)
            d = q.get("depth") or {}
            b = (d.get("buy") or [{}])[0] or {}
            a = (d.get("sell") or [{}])[0] or {}
            if b.get("price"):
                t["bid"], t["bidq"] = round(float(b["price"]), 2), int(b.get("quantity") or 0)
            if a.get("price"):
                t["ask"], t["askq"] = round(float(a["price"]), 2), int(a.get("quantity") or 0)
            for src, dst in (("volume", "vol"), ("oi", "oi")):
                if q.get(src) is not None:
                    t[dst] = int(q[src])
            if len(t) > 1:
                out.append(t)
    return out


class DhanRecord:
    def __init__(self, engine, client, data_dir, log=print, bg_client=None):
        self.e, self.d, self.log = engine, client, log
        self.bg = bg_client or client
        self.data_dir = Path(data_dir)
        self.stop_ev = threading.Event()
        self.n = collections.Counter()
        self.errors: dict = {}
        self.err_at: dict = {}            # 3.95: when each was last seen (the page shows the newest, with its time)
        self.seed_q: collections.deque = collections.deque()
        self.seeded: set = set()
        self.tech_at = 0.0
        self.company_day = None
        self.threads: list = []

    def start(self):
        for name, fn in (("dhan-quote-seed", self._seed_loop), ("dhan-record", self._record_loop)):
            t = threading.Thread(target=fn, daemon=True, name=name)
            t.start()
            self.threads.append(t)

    def stop(self):
        self.stop_ev.set()

    # ------------------------------------------------------------------ market quote: a first price
    def want_seed(self, keys):
        for k in keys:
            if k not in self.seeded:
                self.seeded.add(k)
                self.seed_q.append(k)

    def _seed_loop(self):
        while not self.stop_ev.is_set():
            c = cfg().get("quote_seed") or {}
            if not c.get("on") or not self.seed_q:
                self.stop_ev.wait(2)
                continue
            try:
                self.seed_once(int(c.get("batch") or 1000))
            except PermissionError as e:
                self.err_at["quote"] = time.time()
                self.errors["quote"] = str(e)[:160]
                errlog.note("Dhan first quotes", self.errors["quote"], self.log)   # 3.92: kept for the day
                self.stop_ev.wait(600)
            except Exception as e:
                self.err_at["quote"] = time.time()
                self.errors["quote"] = str(e)[:160]
                errlog.note("Dhan first quotes", self.errors["quote"], self.log)
            from lab.market_limits import dhan
            self.stop_ev.wait(max(1.0, float(c.get("gap_s") or 1.1), dhan.active().get("quotes", 0)))

    def seed_once(self, batch: int = 1000) -> int:
        st = self.e.state
        keys = []
        from lab.market_limits import DHAN
        batch = min(batch, DHAN["quote_batch"])
        while self.seed_q and len(keys) < batch:
            k = self.seed_q.popleft()
            i = st.get(k)
            if i is None or not i.ltp:                  # only where the app has no price yet
                keys.append(k)
        if not keys:
            return 0
        rev, body = {}, {}
        for k in keys:
            if not k.startswith("NSE_FO|"):
                continue
            sid = k.split("|", 1)[1]
            rev[("NSE_FNO", sid)] = k
            body.setdefault("NSE_FNO", []).append(int(sid))
        if not body:
            return 0
        try:
            res = self.d.post("/marketfeed/quote", body, tries=2)
        except Exception as exc:
            # Retry only missing prices after the shared pause. Ticks may have arrived meanwhile.
            if getattr(exc, 'status', None) == 429:
                self.seed_q.extendleft(reversed(keys))
            raise
        ticks = [t for t in quote_ticks(res, rev) if not (st.get(t["key"]) and st.get(t["key"]).ltp)]
        if ticks:
            self.e._on_ticks(ticks)
        self.n["seeded"] += len(ticks)
        self.n["quote_calls"] += 1
        self.errors.pop("quote", None)
        return len(ticks)

    # ------------------------------------------------------------------ technical data + company info (record only)
    def _record_loop(self):
        while not self.stop_ev.is_set():
            c = cfg()
            now = dt.datetime.now(IST)
            try:
                t = c.get("technical") or {}
                if t.get("on") and getattr(self.e, "running", False) and dt.time(9, 20) <= now.time() <= dt.time(15, 30) \
                        and time.time() - self.tech_at >= float(t.get("every_min") or 15) * 60:
                    self.tech_at = time.time()
                    self.record_technical(now, t)
                co = c.get("company") or {}
                if co.get("on") and self.company_day != now.date() and (now.time() >= dt.time(15, 45) or now.time() < dt.time(8, 45)):
                    self.company_day = now.date()
                    self.record_company(now, co)
            except PermissionError as e:
                self.err_at["record"] = time.time()
                self.errors["record"] = str(e)[:160]
                errlog.note("Dhan records", self.errors["record"], self.log)
                self.stop_ev.wait(1800)
            except Exception as e:
                self.err_at["record"] = time.time()
                self.errors["record"] = str(e)[:160]
                errlog.note("Dhan records", self.errors["record"], self.log)
            self.stop_ev.wait(30)

    def hot(self, limit: int) -> list:
        e = self.e
        out = []
        for s in sorted((getattr(e, "inplay", None) or {}).items(), key=lambda kv: kv[1]):
            if s[0] not in out:
                out.append(s[0])
        cut = time.time() - 3600
        for a in reversed(list(getattr(e, "alerts_mem", None) or [])):
            if a.get("ts", 0) >= cut and a.get("direction") in ("up", "down") and a.get("sym") not in out:
                out.append(a.get("sym"))
        return out[:limit]

    def _ids(self, sym):
        from .feeds import dhan_cfg
        u = self.e.uni.underlyings.get(sym) if getattr(self.e, "uni", None) else None
        if u is None:
            return None
        if u.is_index:
            i = (dhan_cfg().get("index_map") or {}).get(u.key)
            return (str(i), "IDX_I", "INDEX") if i else None
        t = (getattr(self.e.uni, "ex_tok", None) or {}).get(u.key)
        return (str(t), "NSE_EQ", "EQUITY") if t else None

    def record_technical(self, now: dt.datetime, t: dict) -> int:
        syms = [s for s in ("NIFTY", "BANKNIFTY") if self.e.uni and s in self.e.uni.underlyings]
        syms += [s for s in self.hot(int(t.get("max_syms") or 20)) if s not in syms]
        d = self.data_dir / "dhan_technical"
        d.mkdir(parents=True, exist_ok=True)
        from lab.market_limits import dhan as ledger
        n = waits = 0
        asks = collections.deque((sym, ids, tf) for sym in syms for ids in [self._ids(sym)] if ids
                                 for tf in t.get("timeframes") or ["5"])
        total = len(asks)
        with open(d / f"{now.date().isoformat()}.jsonl", "a", encoding="utf-8") as fh:
            while asks and not self.stop_ev.is_set():
                sym, ids, tf = asks[0]
                try:
                    res = self.bg.post("/data/technical", {"securityId": ids[0], "exchangeSegment": ids[1],
                                                           "instrument": ids[2], "timeframe": str(tf),
                                                           "indicators": list(t.get("indicators") or [])}, tries=2)
                except PermissionError:
                    raise
                except Exception as ex:
                    busy = getattr(ex, "status", None) == 429
                    if not busy or getattr(ex, "sent", True):         # a call the app held back itself is not an error
                        self.err_at["technical"] = time.time()
                        self.errors["technical"] = str(ex)[:120]
                        errlog.note("Dhan technical", self.errors["technical"], self.log, detail=sym)
                    if not busy:
                        asks.popleft()
                        continue
                    # 3.95: Dhan is busy: wait the rest out once for the whole list, then go on with the same stock.
                    # Until 3.94 every remaining stock was tried against the pause and counted as an error (160 on 23 Dec).
                    waits += 1
                    if waits > 3:
                        self.err_at["technical"] = time.time()
                        self.errors["technical"] = f"stopped this round, Dhan busy: {len(asks)} of {total} not read"
                        errlog.note("Dhan technical", self.errors["technical"], self.log)
                        break
                    self.stop_ev.wait(ledger.active().get("data", 0) + 0.5)
                    continue
                asks.popleft()
                self.errors.pop("technical", None)
                fh.write(json.dumps({"ts": round(time.time(), 1), "sym": sym, "tf": str(tf),
                                     "data": (res or {}).get("data", res)}) + "\n")
                n += 1
        self.n["technical"] += n
        return n

    def record_company(self, now: dt.datetime, co: dict) -> int:
        d = self.data_dir / "company"
        d.mkdir(parents=True, exist_ok=True)
        days = float(co.get("refresh_days") or 7)
        n = 0
        for sym, u in sorted((self.e.uni.underlyings if getattr(self.e, "uni", None) else {}).items()):
            if u.is_index:
                continue
            f = d / f"{sym}.json"
            if f.exists() and time.time() - f.stat().st_mtime < days * 86400:
                continue
            ids = self._ids(sym)
            if not ids:
                continue
            try:
                res = self.bg.post("/data/companyinfo", {"securityId": ids[0], "exchangeSegment": "NSE_EQ",
                                                         "instrument": "EQUITY",
                                                         "metrics": list(co.get("metrics") or ["CO", "RATIOS", "SHP"])},
                                   tries=2)
            except PermissionError:
                raise
            except Exception as ex:
                self.err_at[f"company:{sym}"] = time.time()
                self.errors[f"company:{sym}"] = str(ex)[:120]
                errlog.note("Dhan company info", self.errors[f"company:{sym}"], self.log, detail=sym)
                continue
            tmp = d / f".{sym}.tmp"
            tmp.write_text(json.dumps({"sym": sym, "at": now.isoformat(), "data": (res or {}).get("data", res)}))
            tmp.replace(f)
            n += 1
            if self.stop_ev.is_set():
                break
        self.n["company"] += n
        return n

    def view(self) -> dict:
        last = max(self.errors, key=lambda k: self.err_at.get(k, 0), default=None)
        return {"seeded": self.n["seeded"], "quote_calls": self.n["quote_calls"], "waiting": len(self.seed_q),
                "technical": self.n["technical"], "company": self.n["company"],
                "error": self.errors.get(last),                       # 3.95: the newest, with its time, gone once it works again
                "error_at": (dt.datetime.fromtimestamp(self.err_at[last], IST).strftime("%H:%M")
                             if last in self.err_at else None)}
