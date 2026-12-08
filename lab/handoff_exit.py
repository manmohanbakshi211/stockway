"""3.45 Dual-chart hand-off exit for paper trades (Mandeep, 8 Dec 2026: "spot or option dono ke charts saath lekar
chalo taaki max profit booking ho sake peak ke baad or reversal aane par bhi loss naa jaaye"). Our own build on top of
Best buy's exit, which already reads both charts (the stock's 5-minute close past its level and the 5-minute reversal
close on the spot side; the -30% cap and "keep 55% of the best gain once +10%" on the option side). This adds, on the
option's own price, what the 3.44 Lab test found worth trying (the climax floor) and what the spec asked for:

  ladder     the bigger the best gain, the less of it is given back: slabs [[start %, keep], ...], e.g. keep 55% from
             +10%, 75% from +25%, 85% from +45% (the option takes over as the gain grows; the spot rules stay on)
  climax     a minute whose close jumps more than m x the average minute move of the last 14 minutes, at a new best,
             lifts a floor to the middle of that jump
  div        the stock / index makes a new best since entry while the option stays under its own best (writers or
             falling IV are taking the premium back): from then on keep at least k of the best gain
  persist    an option floor counts as broken only after persist_s seconds below it on an index option, or on a minute's
             last price for a stock option (one quote flicker is not an exit)
  nomove     after nomove_min minutes, if the stock / index has not gone nomove_r x the chart risk (entry to the level
             stop) our way and the option is red: out (a dead trade)
  stock_cap  a stock option's premium stop at -stock_cap% (stock spreads and air pockets are wider than an index's)

State is kept in memory per trade (after a restart the minute history starts again, like the reversal check).
Buys only (direction +1); calls follow the chart up, puts follow it down. Paper only: nothing here reaches a broker.
"""
from __future__ import annotations

import collections
import math

INDEX = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX"}
REASONS = {"ladder": "exit ladder (gain given back)", "climax": "climax floor broken", "nomove": "no move (dead trade)",
           "stock_cap": "stop loss (stock cap)"}


def words(h: dict) -> str:
    sl = h.get("slabs") or []
    bits = ["ladder " + ", ".join(f"keep {int(round(k * 100))}% from +{s:g}%" for s, k in sl) if sl else None]
    if h.get("climax"):
        bits.append(f"a 1-minute jump over {h['climax']:g}x the average minute move at a new best lifts a floor to its middle")
    if h.get("div"):
        bits.append(f"the chart's new best while the option stays under its own: keep {int(round(h['div'] * 100))}%")
    if h.get("persist_s"):
        bits.append(f"option floors count after {h['persist_s']:g} s below (index) or a minute's last price (stock)")
    if h.get("nomove_min"):
        bits.append(f"out after {h['nomove_min']:g} min if the chart has not gone {h.get('nomove_r', 0.3):g}x its risk our way "
                    "and the option is red")
    if h.get("stock_cap"):
        bits.append(f"stock options capped at -{h['stock_cap']:g}%")
    return "; ".join(b for b in bits if b)


class Handoff:
    """One trade's hand-off state. check() is called on every price the paper watcher sees."""

    def __init__(self, h: dict, entry: float, t0: float, side: str, sym: str, s0: float | None, ustop: float | None):
        self.h = h or {}
        self.entry, self.t0 = float(entry), float(t0)
        self.sg = -1.0 if str(side).upper() == "PE" else 1.0          # the chart's good direction for this option
        self.index = str(sym).upper() in INDEX
        self.s0 = float(s0) if s0 else None
        self.risk = abs(float(s0) - float(ustop)) if (s0 and ustop is not None) else None
        self.peak = float(entry)              # best option price seen (last traded)
        self.u_best = None                    # best chart move our way since entry (points)
        self.div = False
        self.floor = None                     # climax floor (price)
        self.minute = None
        self.m_close = None                   # last option price (traded) in the minute being built
        self.m_px = None                      # last sell price (bid) in the minute being built
        self.closes = collections.deque(maxlen=16)
        self.below_since = None
        self.nomove_done = False
        self.state = "survival"

    # -------------------------------------------------------------- pieces
    def keep_now(self) -> float | None:
        hi = (self.peak / self.entry - 1) * 100
        k = None
        for s, kk in sorted(([float(a), float(b)] for a, b in self.h.get("slabs") or [])):
            if hi >= s:
                k = kk
        if k is not None and self.div and self.h.get("div"):
            k = max(k, float(self.h["div"]))
        return k

    def ladder_floor(self) -> float | None:
        k = self.keep_now()
        if k is None:
            return None
        return self.entry * (1 + k * (self.peak / self.entry - 1))

    def _minute_close(self, close: float):
        """A minute just closed at `close`: the climax check."""
        if self.closes:
            prev = self.closes[-1]
            d = close - prev
            moves = [abs(b - a) for a, b in zip(list(self.closes)[:-1], list(self.closes)[1:])][-14:]
            m = self.h.get("climax")
            if m and len(moves) >= 5:
                avg = sum(moves) / len(moves)
                if avg > 0 and d > float(m) * avg and close >= self.peak * 0.999 and close > self.entry:
                    f = prev + d / 2
                    self.floor = f if self.floor is None else max(self.floor, f)
        self.closes.append(close)

    # -------------------------------------------------------------- the check
    def check(self, opt_ltp: float, px: float, und_ltp: float | None, now_ts: float) -> str | None:
        """opt_ltp: the option's last price (its chart); px: what selling now would get (bid); und_ltp: the chart."""
        if not opt_ltp or not self.entry:
            return None
        h = self.h
        minute = int(now_ts // 60)
        closed_minute = None
        if self.minute is None:
            self.minute = minute
        elif minute != self.minute:
            closed_minute = self.m_px
            if self.m_close is not None:
                self._minute_close(self.m_close)
            self.minute = minute
        prev_peak = self.peak
        self.peak = max(self.peak, float(opt_ltp))
        if und_ltp and self.s0:
            u = self.sg * (float(und_ltp) - self.s0)
            if self.u_best is not None and u > self.u_best + 1e-9 and float(opt_ltp) < prev_peak - 1e-9 \
                    and self.keep_now() is not None:
                self.div = True                                   # the chart went on, the option did not
            self.u_best = u if self.u_best is None else max(self.u_best, u)
        g = (float(px) / self.entry - 1) * 100
        why = None
        if h.get("stock_cap") and not self.index and g <= -float(h["stock_cap"]):
            why = "stock_cap"
        nm = h.get("nomove_min")
        if not why and nm and not self.nomove_done and (now_ts - self.t0) / 60 >= float(nm):
            self.nomove_done = True
            if self.risk and self.u_best is not None and g < 0 and self.u_best < float(h.get("nomove_r", 0.3)) * self.risk:
                why = "nomove"
        floors = [f for f in (self.ladder_floor(), self.floor) if f is not None]
        self.state = "runner" if self.keep_now() is not None else "survival"
        if not why and floors:
            fl = max(floors)
            src = "climax" if self.floor is not None and self.floor >= (self.ladder_floor() or -math.inf) else "ladder"
            ps = float(h.get("persist_s") or 0)
            if self.index or not ps:
                if px <= fl:
                    self.below_since = self.below_since or now_ts
                    if now_ts - self.below_since >= ps:
                        why = src
                else:
                    self.below_since = None
            elif closed_minute is not None and closed_minute <= fl:
                why = src                                         # a stock option: the minute's last price
        self.m_close, self.m_px = float(opt_ltp), float(px)
        return why

    def view(self) -> dict:
        """What the chart page shows for an open trade."""
        lf = self.ladder_floor()
        return {"state": self.state, "keep": self.keep_now(), "ladder_floor": round(lf, 2) if lf else None,
                "climax_floor": round(self.floor, 2) if self.floor else None, "div": self.div}
