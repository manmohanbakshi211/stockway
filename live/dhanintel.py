"""Dhan Pro market intelligence (Data API, read-only): live news headlines, market movers and technical values.

- News headlines (POST /v2/data/newsheadline): latest 50, merged into the app's news feed (same symbol matching
  and tone), so news alerts and the "news with / against" fact get them within a minute.
- Market movers (POST /v2/data/marketmovers): stock options / futures by OI gainers and volume, F&O stocks by price,
  every minute. A stock in these lists is "in play"; its rank is a fact for the conviction model and the scanner.
- Technical data (POST /v2/data/technical) is deliberately not used for signals: it has no history, so rules built on it
  can't be backtested; the Lab computes the same indicators itself, identically live and in the backtest.

Nothing here orders anything or reads the trading account. The universe is never "PORTFOLIO".
"""
from __future__ import annotations

import csv
import json
import datetime as dt
import threading
import time
from pathlib import Path

from . import errlog

MOVER_LISTS = [  # (key, exchangeSegment, instruments, category, needs expiry, universe)
    ("opt_oi_gainers", "NSE_FNO", ["OPTSTK"], "OI_GAINERS", True, None),
    ("opt_volume", "NSE_FNO", ["OPTSTK"], "TOP_VOLUME", True, None),
    ("fut_oi_gainers", "NSE_FNO", ["FUTSTK"], "OI_GAINERS", True, None),
    ("price_gainers", "NSE_EQ", ["EQUITY"], "PRICE_GAINERS", False, "FNO_STOCKS"),
    ("price_losers", "NSE_EQ", ["EQUITY"], "PRICE_LOSERS", False, "FNO_STOCKS"),
]


def _rows(res) -> list:
    """The list of records in a Dhan response, whatever it is wrapped in."""
    if isinstance(res, list):
        return [x for x in res if isinstance(x, dict)]
    if isinstance(res, dict):
        for k in ("data", "news", "items", "result", "movers", "list"):
            v = res.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
            if isinstance(v, dict):
                r = _rows(v)
                if r:
                    return r
    return []


def _pick(d: dict, *keys):
    low = {k.lower(): v for k, v in d.items()}
    for k in keys:
        v = low.get(k.lower())
        if v not in (None, ""):
            return v
    return None


def id_map(cache_dir) -> dict:
    """Dhan security id -> underlying symbol, for equities and F&O contracts (from the cached scrip master)."""
    fs = sorted(Path(cache_dir).glob("dhan_scrips_*.csv"))
    if not fs:
        from lab.dhan_ids import stock_ids
        stock_ids(cache_dir, [])
        fs = sorted(Path(cache_dir).glob("dhan_scrips_*.csv"))
    out = {}
    with open(fs[-1], newline="", encoding="utf-8", errors="ignore") as fh:
        for row in csv.DictReader(fh):
            if row.get("SEM_EXM_EXCH_ID") != "NSE":
                continue
            inst = row.get("SEM_INSTRUMENT_NAME")
            sym = row.get("SEM_TRADING_SYMBOL") or ""
            if inst == "EQUITY" or inst in ("OPTSTK", "FUTSTK", "OPTIDX", "FUTIDX"):
                try:
                    out[str(int(float(row["SEM_SMST_SECURITY_ID"])))] = sym.split("-")[0]
                except (ValueError, KeyError):
                    pass
    return out


LIVE_TRIES = 2                        # 2.56.2: a live call tries twice (was 5 tries, up to 45 s, which stalled the news loop)
LIST_FIRST, LIST_MAX = 600, 3600      # 3.95: a mover list Dhan answers with "no data" is asked again after 10 min, then up to 1 h
COOL_FIRST, COOL_MAX = 120, 900       # after Dhan says busy (429 / 5xx): rest 2 min, doubling up to 15 min, then try again


def rank_in(movers: dict, at: float, sym: str) -> dict:
    """The symbol's best rank in the lists received at `at` ({} when they are older than 10 minutes)."""
    if time.time() - at > 600:
        return {}
    lists = {k: v.index(sym) + 1 for k, v in movers.items() if sym in v}
    return {"rank": min(lists.values()), "lists": sorted(lists)} if lists else {"rank": None, "lists": []}


class DhanIntel:
    def __init__(self, dhan, cache_dir, log=print):
        self.d, self.cache_dir, self.log = dhan, Path(cache_dir), log
        self.ids = {}
        self.movers: dict = {}            # list key -> [symbol, ...] in rank order
        self.movers_at = 0.0
        self.errors: dict = {}
        self.cool: dict = {}              # "news" / "movers" -> (resting till, current rest in seconds)
        self.news_at = 0.0
        self.list_rest: dict = {}         # 3.95: mover list -> (asked again at, current rest in seconds)
        self.stop_ev = threading.Event()  # 3.95: ends this object's movers worker when the scanner starts again

    def missing(self) -> str | None:
        """3.95: the mover lists Dhan does not answer now, for the System page."""
        rows = [f"{k} (next try {dt.datetime.fromtimestamp(t).strftime('%H:%M')})"
                for k, (t, _) in sorted(self.list_rest.items()) if t > time.time()]
        return ", ".join(rows) or None

    def _resting(self, what: str) -> bool:
        till = self.cool.get(what, (0, 0))[0]
        return time.time() < till

    def _busy(self, what: str, e) -> None:
        """Dhan answered busy / failing (HTTP 429 or 5xx after the retries): rest this endpoint a while, say so."""
        rest = min(COOL_MAX, max(COOL_FIRST, self.cool.get(what, (0, 0))[1] * 2))
        till = time.time() + rest
        self.cool[what] = (till, rest)
        st = getattr(e, "status", None)
        why = "Dhan says too many calls" if st == 429 else f"Dhan's server error {st}" if st else "no answer from Dhan"
        self.errors[what] = f"{why} (HTTP {st}); next try {dt.datetime.fromtimestamp(till).strftime('%H:%M')}" if st \
            else f"{why}: {str(e)[:120]}; next try {dt.datetime.fromtimestamp(till).strftime('%H:%M')}"
        errlog.note(f"Dhan {what}", self.errors[what], self.log)        # 3.92: kept for the day, never hidden

    def _ok(self, what: str) -> None:
        self.cool.pop(what, None)
        self.errors.pop(what, None)

    def _ids(self):
        if not self.ids:
            try:
                self.ids = id_map(self.cache_dir)
            except Exception as e:
                self.errors["scrips"] = str(e)[:120]
                errlog.note("Dhan scrip list", self.errors["scrips"], self.log)
        return self.ids

    # ---------------- news
    def _dead(self) -> bool:
        """The saved token was refused by Dhan: stay quiet until a new one is pasted (no call, no log every minute)."""
        from lab.dhan_token import is_dead, latest
        cur = getattr(self.d, "token", None)
        tok = latest() or cur
        if is_dead(tok):
            self.errors["token"] = "Dhan token expired"
            errlog.note("Dhan token", self.errors["token"], self.log)
            return True
        if tok and cur and tok != cur and hasattr(self.d, "s"):
            self.d.token = tok
            self.d.s.headers["access-token"] = tok
        self.errors.pop("token", None)
        return False

    def news(self) -> list:
        """[{title, link, source, ts, dhan_syms}] newest first (Dhan headlines)."""
        if self._dead() or self._resting("news"):
            return []
        try:
            res = self.d.post("/data/newsheadline", {"dhanClientId": self.d.client_id, "categories": ["ALL"], "limit": 50},
                              tries=LIVE_TRIES)
            self._ok("news")
            self.news_at = time.time()
        except PermissionError as e:
            self.log(f"Dhan news paused: {e}")
            return []
        except Exception as e:
            if not getattr(e, "sent", True):
                return []                      # 3.95: the shared pause held it back: asked again next minute, not an error
            if getattr(e, "status", None) or "too many retries" in str(e) or "Network error" in str(e):
                self._busy("news", e)
            else:
                self.errors["news"] = str(e)[:160]
                errlog.note("Dhan news", self.errors["news"], self.log)
            return []
        out = []
        ids = self._ids()
        for r in _rows(res):
            title = _pick(r, "headline", "title", "newsHeadline", "heading")
            if not title:
                continue
            ts = _pick(r, "timestamp", "publishedAt", "publishTime", "time", "date", "newsDate")
            try:
                ts = float(ts) / (1000 if float(ts) > 1e11 else 1)
            except (TypeError, ValueError):
                try:
                    ts = dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
                except Exception:
                    ts = time.time()
            sids = _pick(r, "securityIds", "stockList", "securityId", "stocks") or []
            sids = sids if isinstance(sids, list) else [sids]
            syms = sorted({ids.get(str(x.get("securityId") if isinstance(x, dict) else x)) for x in sids} - {None})
            out.append({"title": str(title).strip(), "link": _pick(r, "url", "link", "sourceUrl") or "", "source": "Dhan",
                        "ts": ts, "dhan_syms": syms})
        return out

    # ---------------- market movers
    def refresh_movers(self, expiry: dt.date | None):
        if self._dead() or self._resting("movers"):
            return
        ids = self._ids()
        out = {}
        for key, seg, inst, cat, needs_exp, uni in MOVER_LISTS:
            if time.time() < self.list_rest.get(key, (0, 0))[0]:
                continue
            body = {"exchangeSegment": seg, "instrument": inst, "category": cat, "limit": 50}
            if needs_exp:
                if not expiry:
                    continue
                body["expiry"] = expiry.isoformat()
            if uni:
                body["universe"] = uni
            try:
                res = self.d.post("/data/marketmovers", body, tries=LIVE_TRIES)
            except PermissionError as e:
                self.log(f"Dhan movers paused: {e}")
                return
            except Exception as e:
                if not getattr(e, "sent", True):
                    break                              # 3.95: the shared pause, see news()
                if getattr(e, "status", None) or "too many retries" in str(e) or "Network error" in str(e):
                    self._busy("movers", e)            # Dhan is busy: don't ask for the other lists now either
                    break
                rest = min(LIST_MAX, max(LIST_FIRST, self.list_rest.get(key, (0, 0))[1] * 2))
                self.list_rest[key] = (time.time() + rest, rest)
                self.errors["movers"] = f"{key}: {str(e)[:150]}"
                errlog.note("Dhan movers", self.errors["movers"], self.log)
                continue
            self.list_rest.pop(key, None)
            syms = []
            for r in _rows(res):
                s = _pick(r, "underlyingSymbol", "symbol", "tradingSymbol", "displayName")
                if s:
                    s = str(s).split("-")[0].split(" ")[0].upper()
                else:
                    s = ids.get(str(_pick(r, "securityId", "secId")))
                if s and s not in syms:
                    syms.append(s)
            out[key] = syms
        if out:
            self.movers, self.movers_at = out, time.time()
            if not self._resting("movers"):
                self._ok("movers")
            self._record_movers(out)

    def _record_movers(self, out: dict, keep: int = 20):
        """3.84: each refresh's lists (top `keep` of each) appended to data/dhan_movers/<day>.jsonl with the time they
        were received, so the mover-timing shadow can replay them after the close (live/mover_shadow.py). Record only;
        a failure only skips the line."""
        try:
            now = time.time()
            day = dt.datetime.fromtimestamp(now, dt.timezone(dt.timedelta(hours=5, minutes=30))).date().isoformat()
            d = Path(self.cache_dir) / "dhan_movers"
            d.mkdir(parents=True, exist_ok=True)
            with open(d / f"{day}.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": round(now, 1), "lists": {k: list(v)[:keep] for k, v in out.items()}}) + "\n")
        except Exception:
            pass

    def mover_rank(self, sym: str) -> dict:
        """Best (lowest) rank of a symbol across the mover lists, and which lists it is in."""
        return rank_in(self.movers, self.movers_at, sym)
