"""3.45 Option bars for open paper trades (Mandeep, 8 Dec 2026: "when trade is open then the live chart of that option
can place above fortune chart in chart page").

The paper watcher sees every open trade's option price several times a second; this keeps 1-minute candles of those
prices in memory (traded price and the bid you would sell at), so the chart page can draw the option next to its
stock / index. Minutes from before the app started watching (or before a restart) come from today's recording (one
quote a minute, so those candles run from one minute's price to the next). Display only; nothing here trades.
"""
from __future__ import annotations

import collections
import threading

MAX_BARS = 420                       # a full session of 1-minute candles


class OptBars:
    def __init__(self):
        self.lock = threading.Lock()
        self.bars: dict = {}         # (source, key) -> deque of [minute_epoch, o, h, l, c, bid]

    def update(self, source: str, key: str, ts: float, ltp: float | None, bid: float | None = None):
        if not key or not ltp:
            return
        m = int(ts // 60) * 60
        px = float(ltp)
        with self.lock:
            dq = self.bars.setdefault((source, key), collections.deque(maxlen=MAX_BARS))
            if dq and dq[-1][0] == m:
                b = dq[-1]
                b[2], b[3], b[4] = max(b[2], px), min(b[3], px), px
                if bid:
                    b[5] = float(bid)
            elif not dq or m > dq[-1][0]:
                dq.append([m, px, px, px, px, float(bid) if bid else None])

    def get(self, source: str, key: str) -> list:
        with self.lock:
            return [list(b) for b in self.bars.get((source, key), ())]

    def forget_day(self, keep_from: float):
        """Drop candles from before keep_from (a new day starts clean)."""
        with self.lock:
            for k in list(self.bars):
                dq = self.bars[k]
                while dq and dq[0][0] < keep_from:
                    dq.popleft()
                if not dq:
                    del self.bars[k]


OB = OptBars()


def from_minutes(rows: list) -> list:
    """Recorded minute quotes [(ts, ltp, bid), ...] -> candles that run from one minute's price to the next."""
    out, prev = [], None
    for ts, ltp, bid in rows:
        if not ltp:
            continue
        o = prev if prev is not None else float(ltp)
        c = float(ltp)
        out.append([int(ts // 60) * 60, o, max(o, c), min(o, c), c, float(bid) if bid else None])
        prev = c
    return out


def merged(recorded: list, live: list) -> list:
    """Recorded candles up to the first minute the app watched live, then the live ones (real highs and lows)."""
    if not live:
        return recorded
    first = live[0][0]
    return [b for b in recorded if b[0] < first] + live
