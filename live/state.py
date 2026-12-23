"""In-memory market state, updated by the feed thread, read by the engine and the API."""
from __future__ import annotations

from . import tape

import collections
import threading
import time


class Inst:
    __slots__ = ("key", "ltp", "cp", "vol", "oi", "iv", "atp", "bid", "ask", "bidq", "askq", "tbq", "tsq",
                 "delta", "gamma", "theta", "vega", "day_o", "day_h", "day_l", "base_oi", "prev_oi", "ltq",
                 "t", "hist", "ticks", "cvd", "flow", "flow_approx", "ntrd", "_side", "_pv", "_pbid", "_pask", "_pltp",
                 "ltt",                                       # 2.48: the exchange's last-trade time (ms)
                 "_bid_ts", "_ask_ts", "_price_ts",
                 "_qt", "_lt")                                 # 3.76: when a bid / ask last came, when the price last moved

    def __init__(self, key):
        self.key = key
        for s in self.__slots__[1:]:
            setattr(self, s, None)
        self.hist = collections.deque(maxlen=46)   # one (minute, ltp, vol, oi, iv) per minute
        self.ticks = 0
        self.cvd = 0.0                              # cumulative buy minus sell volume (order flow)
        self.ntrd = 0                               # 3.77: cumulative classified trades so far (the recording's
        # per-minute trade count; a replay before this column exists falls back to 'the minutes that traded')
        self.flow = collections.deque(maxlen=30)    # [minute, buy_vol, sell_vol, trades] per minute
        self.flow_approx = False                    # 3.77: True when the flow came from a replay's recorded split,
        # not classified ticks: the buy / sell volume is the recording's, but the trade count is a stated
        # fallback (the number of recorded minutes that traded, not separate fills) - see live/replay.py
        self._side = 0

    def as_dict(self):
        return {s: getattr(self, s) for s in self.__slots__ if s not in ("hist", "flow", "flow_approx", "ntrd")
                and not s.startswith("_")}

    def flow_window(self, minutes: int, now_minute: int):
        b = s = 0.0
        n = 0
        for m, bv, sv, k in tuple(self.flow):         # 2.66.1: a copy (the feed thread appends meanwhile)
            if m > now_minute - minutes * 60:
                b += bv
                s += sv
                n += k
        return b, s, n

    def ago(self, minutes: int):
        """Snapshot from about `minutes` ago (or the oldest available)."""
        h = tuple(self.hist)                          # 2.66.1: one consistent copy
        if not h:
            return None
        return h[max(0, len(h) - 1 - minutes)]


HOLE_S = 360            # 3.96: two candles this far apart have a hole between them (the app was closed), not a quiet minute


def _hole(older: float, newer: float) -> bool:
    """The minutes between the pre-open price (about 09:08) and the 09:15 open are no hole: that jump is the open."""
    gap = newer - older
    return gap >= HOLE_S and not (gap < 1200 and (older + 19800) % 86400 < 9.25 * 3600)


class Bars:
    """1-minute OHLCV bars built from ticks of one underlying."""

    def __init__(self, maxlen=420):
        self.bars = collections.deque(maxlen=maxlen)   # [minute_epoch, o, h, l, c, vol_in_bar]
        self.last_cum_vol = None

    def update(self, minute: int, px: float, cum_vol):
        dv = 0
        if cum_vol is not None:
            if self.last_cum_vol is not None and cum_vol >= self.last_cum_vol:
                dv = cum_vol - self.last_cum_vol
            self.last_cum_vol = cum_vol
        if self.bars and self.bars[-1][0] == minute:
            b = self.bars[-1]
            b[2] = max(b[2], px)
            b[3] = min(b[3], px)
            b[4] = px
            b[5] += dv
        else:
            self.bars.append([minute, px, px, px, px, dv])

    def closes(self, n=None):
        """The last n closes, one a minute. 3.96: never across a hole (HOLE_S or more without a candle). After a restart in
        the session the candle "5 minutes ago" was hours old until the gap fill was done, and 114 stocks "moved" in 5
        minutes at 14:06 on 22 Dec. A hole now means: not enough minutes yet."""
        rows = tuple(self.bars)
        if n:
            rows = rows[-n:]
            for i in range(len(rows) - 1, 0, -1):
                if _hole(rows[i - 1][0], rows[i][0]):
                    rows = rows[i:]
                    break
        return [b[4] for b in rows]

    def fill(self, rows, before: int | None = None) -> int:
        """2.74: add earlier 1-minute candles [[minute, o, h, l, c, v], ...] (a restart or a late start). A minute
        already built from live ticks is never replaced; only minutes before `before` are added. Returns how many."""
        return len(self.fill_new(rows, before))

    def fill_new(self, rows, before: int | None = None) -> list:
        """fill(), returning the candles it added (3.96: the session recording keeps them for the replay)."""
        have = {int(b[0]) for b in self.bars}
        new = [[int(r[0]), *map(float, r[1:6])] for r in rows
               if int(r[0]) not in have and (before is None or int(r[0]) < before)]
        if not new:
            return []
        merged = sorted([list(b) for b in self.bars] + new, key=lambda b: b[0])
        self.bars = collections.deque(merged[-self.bars.maxlen:], maxlen=self.bars.maxlen)
        return new


def quote_max_age_for(day: str, rules_path=None) -> float | None:
    """3.76: the bid / ask age limit for a session day (rules/quotes.json), or None before valid_from / when broken."""
    import json
    from pathlib import Path
    try:
        f = Path(rules_path) if rules_path else Path(__file__).resolve().parents[1] / "rules" / "quotes.json"
        q = json.loads(f.read_text())
        if str(day) >= str(q.get("valid_from") or "9999-12-31") and q.get("max_age_s"):
            return float(q["max_age_s"])
    except Exception:
        pass
    return None


def fill_gap_for(day: str, rules_path=None) -> float | None:
    """3.78: the maximum % gap between an option's quote mid and its last price for the session day
    (rules/quotes.json "fill_gap"): beyond it, the quote has run off from the price and no fill is read from it
    (a new open is skipped; an open trade's trail / target / profit checks skip the minute). None before valid_from /
    when broken. 17 Dec 2026: APLAPOLLO's trail armed on the lagging quote's best price and exited at a bid 15 % under
    the last price, −Rs 924 in three accounts. The rules file is read at most once per (day, mtime) — this runs on
    every tick of every book (3.78 fix-up)."""
    import json
    from pathlib import Path
    f = Path(rules_path) if rules_path else Path(__file__).resolve().parents[1] / "rules" / "quotes.json"
    key = None
    try:
        key = (f, str(day), f.stat().st_mtime)
        cache = globals().setdefault("_fg_cache", {})
        if key in cache:                                    # 3.79: a sentinel, so a cached None is returned too - the file is
            return cache[key]                               # read at most once per (day, mtime), not re-read while it reads None
    except OSError:
        pass
    r = None
    try:
        q = json.loads(f.read_text())
        fg = q.get("fill_gap") or {}
        if str(day) >= str(fg.get("valid_from") or "9999-12-31") and fg.get("pct"):
            r = float(fg["pct"])
    except Exception:
        pass
    if key is not None:                                     # the file was readable (stat succeeded): cache the answer, None included
        globals().setdefault("_fg_cache", {})[key] = r
    return r


def quote_lagged(inst, pct) -> bool:
    """3.78: True when the option's quote mid and its last price are more than pct % apart — the quote has run off
    from the price (rules/quotes.json "fill_gap"). No fill is read from such a quote: a new open skips it, and an open
    trade's trail / target / profit checks skip the minute (the stop loss and the chart stops keep working)."""
    if pct is None or inst is None:
        return False
    ltp = getattr(inst, "ltp", None)
    bid, ask = getattr(inst, "bid", None), getattr(inst, "ask", None)
    if not ltp or not bid or not ask:
        return False
    mid = (float(bid) + float(ask)) / 2
    if mid <= 0:
        return False
    return abs(float(ltp) - mid) / mid * 100 > pct


class MarketState:
    def __init__(self):
        self.lock = threading.RLock()
        self.insts: dict[str, Inst] = {}
        self.bars: dict[str, Bars] = {}       # underlying symbol -> bars
        self.und_keys: dict[str, str] = {}    # underlying instrument key -> symbol (for bar building)
        self.tick_count = 0
        self.last_tick = 0.0
        self.clock = None
        self.flow_keys: set = set()           # instruments whose trades we classify as buyer/seller initiated
        self.prints = collections.deque(maxlen=300)   # big single trades: (ts, key, qty, price, side)
        self.print_min_value = 5e7            # rupees for a "big print" (5 crore)
        self.fp = None                        # 3.12: footprint book (live/footprint.py): each classified trade by price
        self.fpx = {}                         # 3.17: member stock key -> [(index "current market" key, index key, weight)]
        # 3.76 (16 Dec 2026: AUBANK 960 CE kept the bid / ask of 09:01, 21.05 / 21.20, all day while it traded at 16.50;
        # two accounts bought it at 21.20 and showed a -22% loss the market never made): a bid / ask that has not come
        # again for quote_max_age seconds while the price kept moving is dropped, so every "ask, else the price" reads
        # the price and every spread check sees no live quote. None = off (engine.py sets it from rules/quotes.json).
        self.quote_max_age: float | None = None
        self.stale_quotes: dict = {}          # key -> [times dropped, first time] (System page / self-check)

    def inst(self, key) -> Inst:
        i = self.insts.get(key)
        if i is None:
            i = self.insts[key] = Inst(key)
        return i

    def set_greeks(self, rows: dict) -> int:
        """3.87: greeks / IV from another source (Dhan's option chain) for instruments already in the state: only those
        fields, never a price, never the last-update time (a greek is not a fresh price). Returns how many were set."""
        n = 0
        with self.lock:
            for k, g in rows.items():
                i = self.insts.get(k)
                if i is None:
                    continue
                for f in ("delta", "gamma", "theta", "vega", "iv"):
                    v = g.get(f)
                    if v is not None:
                        setattr(i, f, v)
                n += 1
            if n:
                tape.emit(self, "greeks", rows)
        return n

    def get(self, key) -> Inst | None:
        return self.insts.get(key)

    def apply(self, ticks: list, now_ts: float | None = None):
        now_ts = now_ts or time.time()
        minute = int(now_ts // 60) * 60
        with self.lock:
            for t in ticks:
                i = self.inst(t["key"])
                if t["key"] in self.flow_keys:
                    self._classify(i, t, minute, now_ts)
                ltp0 = i.ltp
                for k, v in t.items():
                    if k == "key" or v is None:
                        continue
                    if k in ("ltp", "cp", "atp", "bid", "ask") and v == 0:
                        continue
                    setattr(i, k, v) if k in Inst.__slots__ else None
                self._quote_age(i, t, ltp0, now_ts)
                if i.oi and i.base_oi is None:
                    i.base_oi = i.oi
                if i.ltp:
                    i.day_h = i.ltp if i.day_h is None else max(i.day_h, i.ltp)
                    i.day_l = i.ltp if i.day_l is None else min(i.day_l, i.ltp)
                    if i.day_o is None:
                        i.day_o = i.ltp
                i.t = now_ts
                i.ticks += 1
                sym = self.und_keys.get(t["key"])
                if sym and i.ltp:
                    b = self.bars.get(sym)
                    if b is None:
                        b = self.bars[sym] = Bars()
                    b.update(minute, i.ltp, i.vol)
            tape.emit(self, "applied", ticks, now_ts)
            self.tick_count += len(ticks)
            self.last_tick = now_ts

    def _quote_age(self, i: Inst, t: dict, ltp0, now_ts: float):
        """3.76: note when a real bid / ask arrives and when the price moves; drop a bid / ask left behind by the price
        (older than quote_max_age while the price moved since). Cheap: a few comparisons per tick."""
        # Time each side independently. OI, Greeks and opposite-side packets do not refresh it.
        if "bid" in t:
            i._bid_ts = now_ts if (t["bid"] or 0) > 0 else None
        if "ask" in t:
            i._ask_ts = now_ts if (t["ask"] or 0) > 0 else None
        if (t.get("ltp") or 0) > 0:
            i._price_ts = now_ts
        if (t.get("bid") or 0) > 0 or (t.get("ask") or 0) > 0:
            i._qt = now_ts
        if t.get("ltp") and t.get("ltp") != ltp0:
            i._lt = now_ts
        mx = self.quote_max_age
        if mx is None or not (i.bid or i.ask) or i._lt is None:
            return
        if i._qt is None or i._lt - i._qt > mx:
            i.bid = i.ask = i.bidq = i.askq = None
            n = self.stale_quotes.get(i.key)
            self.stale_quotes[i.key] = [n[0] + 1, n[1]] if n else [1, now_ts]

    def fresh_quote(self, key) -> bool:
        """True when the instrument has a bid / ask that is still live (3.76)."""
        i = self.insts.get(key)
        return bool(i is not None and i.bid and i.ask)

    def _classify(self, i: Inst, t: dict, minute: int, now_ts: float):
        """Lee-Ready style: trade at/above the previous ask = buyer-initiated, at/below bid = seller, else tick rule."""
        px, vol = t.get("ltp"), t.get("vol")
        if not px or vol is None:
            return
        pv = i._pv
        i._pv = vol
        if pv is None or vol <= pv:
            i._pbid, i._pask, i._pltp = t.get("bid") or i._pbid, t.get("ask") or i._pask, px
            return
        dv = vol - pv
        side = 0
        if i._pask and px >= i._pask:
            side = 1
        elif i._pbid and px <= i._pbid:
            side = -1
        elif i._pltp:
            side = 1 if px > i._pltp else -1 if px < i._pltp else i._side
        i._side = side or i._side
        side = side or i._side
        if side:
            i.cvd += side * dv
            i.ntrd += 1                               # 3.77: cumulative classified trades (the recording's trade count)
            if not i.flow or i.flow[-1][0] != minute:
                i.flow.append([minute, 0.0, 0.0, 0])
            i.flow[-1][1 if side > 0 else 2] += dv
            i.flow[-1][3] += 1
            if self.fp is not None:
                self.fp.add(t["key"], minute, px, dv, side)
                for ixk, ik, wf in self.fpx.get(t["key"], ()):   # 3.17: the index's "current market" footprint
                    ii = self.insts.get(ik)
                    if ii is not None and ii.ltp:
                        self.fp.add(ixk, minute, ii.ltp, dv * px * wf, side)
        ltq = t.get("ltq")
        if ltq and px * ltq >= self.print_min_value:
            self.prints.append((now_ts, t["key"], ltq, px, side))
        i._pbid, i._pask, i._pltp = t.get("bid") or i._pbid, t.get("ask") or i._pask, px

    def feed_recorded_flow(self, key: str, minute: int, buy: float, sell: float, trades: int, approx: bool = False):
        """3.77: put a recorded buy / sell split straight into the instrument's flow, without re-classifying a synthetic
        price path (a replay only sends a few price points a minute, so its tick split is not the day's real order flow).
        buy and sell are the day's own volume (the recording's per-minute cumulative volume and cvd); trades is the
        recorded count, or the stated fallback - the minutes that traded - when the recording predates trade counts,
        which then marks the flow "approximate" for the day. The instrument's cumulative cvd is already the recording's
        own (the minute snapshots carry it), so this touches only the per-minute flow. Replay only."""
        with self.lock:
            i = self.inst(key)
            if buy or sell:
                if not i.flow or i.flow[-1][0] != minute:
                    i.flow.append([minute, 0.0, 0.0, 0])
                i.flow[-1][1] += buy
                i.flow[-1][2] += sell
                i.flow[-1][3] += trades
                i.flow_approx = i.flow_approx or approx

    def fill_bars(self, sym: str, rows, before: int | None = None) -> int:
        """2.74: earlier candles for an underlying (see Bars.fill)."""
        with self.lock:
            b = self.bars.get(sym)
            if b is None:
                b = self.bars[sym] = Bars()
            new = b.fill_new(rows, before)
            if new:
                tape.emit(self, "filled", {"bars": {sym: new}})
            return len(new)

    def fill_hists(self, rows_by_key: dict, step: int = 200) -> int:
        """3.96: fill_hist for many instruments, a few hundred per lock, each lot one event in the session recording.
        Returns how many instruments got earlier minutes."""
        keys, got = list(rows_by_key), 0
        for a in range(0, len(keys), step):
            part = {k: rows_by_key[k] for k in keys[a:a + step]}
            with self.lock:
                got += sum(1 for k, rows in part.items() if self.fill_hist(k, rows))
                tape.emit(self, "filled", {"hist": {k: [list(r) for r in rows] for k, rows in part.items()}})
        return got

    def fill_hist(self, key: str, rows) -> int:
        """2.74: earlier minute snapshots (minute, ltp, vol, oi, iv) for an instrument; live minutes win."""
        with self.lock:
            i = self.inst(key)
            have = {h[0] for h in i.hist}
            new = [tuple(r) for r in rows if r[0] not in have]
            if not new:
                return 0
            merged = sorted(list(i.hist) + new, key=lambda h: h[0])
            i.hist = collections.deque(merged[-i.hist.maxlen:], maxlen=i.hist.maxlen)
            return len(new)

    def snapshot_minute(self, minute_ts: int):
        with self.lock:
            for i in self.insts.values():
                if i.ltp is None:
                    continue
                if i.hist and i.hist[-1][0] == minute_ts:
                    continue
                i.hist.append((minute_ts, i.ltp, i.vol, i.oi, i.iv))

    def set_baselines(self, base: dict):
        """base: key -> {"prev_oi":..., "cp":...} (from REST quotes at startup)."""
        with self.lock:
            tape.emit(self, "baseline", base)
            for k, v in base.items():
                i = self.inst(k)
                if v.get("prev_oi"):
                    i.prev_oi = v["prev_oi"]
                if v.get("cp") and not i.cp:
                    i.cp = v["cp"]
