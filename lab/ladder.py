"""3.44 Exit ladder (Mandeep, 8 Dec 2026, after his Gemini discussion: "reversal pakadne ka sabse sateek tareeka",
"spot ke chart se nahi option ke chart se exit lo", "beech mein red candle bhi banti hai"). Our own build for the Lab's
grammar; nothing here is copied from that chat.

One exit in stages, sold at the bid in the minute it fires:
  1. survival: a stop on the premium (-s%), optionally the stock / index chart stop ("chart:sigbar|swing|vwap|atr1":
     a 5-minute close beyond it), which is live only until the gain first reaches the first slab (the hand-off to the
     option), and optionally "nomove:m" (after m minutes the chart has not gone 0.3 ATR our way and the option is red:
     out at minute m);
  2. the ladder: once the best gain since entry reaches a slab's start, the exit keeps that slab's share of the best
     gain (for example +15% keep 60%, +25% keep 75%, +45% keep 85%): the bigger the gain, the less is given back;
  3. extras read on the option's own minute path: "climax:m" (a one-minute jump of more than m times the average
     minute move of the last 14 minutes, at a new best, lifts the floor to the middle of that jump); "div:k" (the
     chart makes a new best while the option stays under its own best: from then on keep at least k); "persist:n"
     (a ladder / climax floor counts as broken only after n minutes in a row below it); "half:p" (half the lots sold
     the first minute the gain reaches p%, the rest rides; one more order's brokerage is charged).

The recordings keep one quote a minute, so a "1-minute candle" here is the move from one minute's bid to the next:
the nearest honest version of a candle rule on this data. Gun: this file. Bullets: "ladder_exits" in rules/fusion.json
(3.47: the 5-year Fusion and its bullets are cut with the 5-year code). Lab / paper only; nothing here reaches a broker.
"""
from __future__ import annotations

import numpy as np

CHART_STOPS = ("sigbar", "swing", "vwap", "atr1")
_OPT_RANGE = {"climax": (1.0, 6.0), "div": (0.5, 0.98), "persist": (2, 5), "half": (5, 200), "nomove": (5, 60)}


def _num(x, lo, hi, none_ok=False) -> bool:
    if x is None:
        return none_ok
    return isinstance(x, (int, float)) and not isinstance(x, bool) and lo <= float(x) <= hi


def parse_opts(opts) -> dict | None:
    """["climax:2.2", "div:0.9", "chart:swing", ...] -> {"climax": 2.2, "div": 0.9, "chart": "swing"}; None if any is bad."""
    out: dict = {}
    for o in opts or []:
        if not isinstance(o, str) or ":" not in o:
            return None
        k, v = o.split(":", 1)
        if k in out:
            return None
        if k == "chart":
            if v not in CHART_STOPS:
                return None
            out[k] = v
            continue
        if k not in _OPT_RANGE:
            return None
        try:
            x = float(v)
        except ValueError:
            return None
        lo, hi = _OPT_RANGE[k]
        if not lo <= x <= hi:
            return None
        out[k] = int(x) if k in ("persist", "nomove") else x
    return out


def valid(ex) -> bool:
    """["ladder", stop % or null, [[start %, keep], ...] (1-5 slabs, starts rising), hold min or null, [options]]."""
    if not (isinstance(ex, list) and len(ex) == 5 and ex[0] == "ladder"):
        return False
    _, stop, slabs, hold, opts = ex
    if not (_num(stop, 5, 60, True) and _num(hold, 5, 360, True)):
        return False
    if not (isinstance(slabs, list) and 1 <= len(slabs) <= 5):
        return False
    last = -1.0
    for s in slabs:
        if not (isinstance(s, list) and len(s) == 2 and _num(s[0], 3, 200) and _num(s[1], 0.2, 0.95)):
            return False
        if float(s[0]) <= last:
            return False
        last = float(s[0])
    return parse_opts(opts if isinstance(opts, list) else None) is not None and isinstance(opts, list)


def needs_chart(ex) -> bool:
    o = parse_opts(ex[4]) or {}
    return any(k in o for k in ("chart", "nomove", "div"))


def words(ex) -> str:
    _, stop, slabs, hold, opts = ex
    o = parse_opts(opts) or {}
    bits = [f"stop −{stop:g}%" if stop is not None else "no stop"]
    bits.append("ladder " + ", ".join(f"from +{s:g}% keep {int(round(k * 100))}%" for s, k in slabs) + " of the best gain")
    if "chart" in o:
        bits.append(f"chart stop (5-min close beyond {o['chart']}) until +{slabs[0][0]:g}%, then the option takes over")
    if "nomove" in o:
        bits.append(f"out at {o['nomove']} min if the chart has not gone 0.3 ATR our way and the option is red")
    if "climax" in o:
        bits.append(f"a 1-min jump over {o['climax']:g}x the average minute move lifts the floor to its middle")
    if "div" in o:
        bits.append(f"chart new best while the option stays under its best: keep {int(round(o['div'] * 100))}%")
    if "persist" in o:
        bits.append(f"floors count after {o['persist']} minutes below")
    if "half" in o:
        bits.append(f"half sold at +{o['half']:g}%")
    bits.append(f"max {int(hold)} min" if hold else "until 15:15")
    return "; ".join(bits)


def _first(mask: np.ndarray, big: int) -> np.ndarray:
    """First minute (1-based over the body) where mask is True; big where never."""
    any_ = mask.any(axis=1)
    return np.where(any_, mask.argmax(axis=1) + 1, big)


def _held(cond: np.ndarray, n: int) -> np.ndarray:
    """True where cond has been True for n minutes in a row (this minute included)."""
    out = cond.copy()
    for k in range(1, int(n)):
        sh = np.zeros_like(cond)
        sh[:, k:] = cond[:, :-k]
        out &= sh
    return out


def exit_index(ex, R: np.ndarray, j_rel: np.ndarray, chart: dict | None = None):
    """R: (N, L) the option's bid as % change from the price paid (minute 0 = entry). j_rel: last minute (15:15).
    chart (needed by chart / nomove / div): {"AH": (N, L) the chart's best price each minute in our direction,
    "AC": (N, L) its close, "atr": (N,), "chart_te": (N,) minute of the first chart-stop hit (or the last minute)}.
    Returns (te, th): the exit minute (1..L-1) and the minute half was sold (L+10 where never, or not before te)."""
    _, stop, slabs, hold, opts = ex
    o = parse_opts(opts) or {}
    N, L = R.shape
    big = L + 10
    body = R[:, 1:].astype(float)
    hi = np.maximum.accumulate(body, axis=1)
    hi_prev = np.concatenate([np.zeros((N, 1)), hi[:, :-1]], axis=1)      # best gain up to the minute before
    s1 = float(slabs[0][0])
    keep = np.full(body.shape, np.nan)
    for s, k in sorted(([float(a), float(b)] for a, b in slabs)):
        keep = np.where(hi >= s, k, keep)
    if "div" in o and chart is not None:
        AH = np.where(np.isfinite(chart["AH"]), chart["AH"], -np.inf)
        u_prev = np.maximum.accumulate(AH, axis=1)[:, :-1]                  # chart's best up to the minute before
        cond = (AH[:, 1:] > u_prev + 1e-12) & (body < hi_prev - 1e-9) & (hi_prev >= s1)
        flag = np.logical_or.accumulate(cond, axis=1)
        keep = np.where(flag & np.isfinite(keep), np.fmax(keep, float(o["div"])), keep)
    lad = np.isfinite(keep) & (body <= hi * np.where(np.isfinite(keep), keep, 0))
    if "persist" in o:
        lad = _held(lad, o["persist"])
    te = np.minimum(np.asarray(j_rel, int), _first(lad, big))
    if stop is not None:
        te = np.minimum(te, _first(body <= -float(stop), big))
    if "climax" in o:
        d = np.diff(R.astype(float), axis=1)                                 # (N, L-1): move into each body minute
        C = np.concatenate([np.zeros((N, 1)), np.cumsum(np.abs(d), axis=1)], axis=1)
        cols = np.arange(L - 1)
        lo = np.maximum(0, cols - 14)
        cnt = cols - lo
        atr = np.where(cnt >= 5, (C[:, cols] - C[:, lo]) / np.maximum(cnt, 1), np.nan)
        cl = np.isfinite(atr) & (atr > 0) & (d > float(o["climax"]) * np.nan_to_num(atr, nan=np.inf)) \
            & (body >= hi - 1e-9) & (body > 0)
        floor = np.where(cl, body - 0.5 * d, -np.inf)
        acc = np.maximum.accumulate(floor, axis=1)
        prev_floor = np.concatenate([np.full((N, 1), -np.inf), acc[:, :-1]], axis=1)
        clim = body < prev_floor
        if "persist" in o:
            clim = _held(clim, o["persist"])
        te = np.minimum(te, _first(clim, big))
    if "nomove" in o and chart is not None:
        m = int(o["nomove"])
        if m < L:
            AHn = chart["AH"][:, 1:m + 1].astype(float)
            seen = np.isfinite(AHn).any(axis=1)
            best = np.where(seen, np.nanmax(np.where(np.isfinite(AHn), AHn, -np.inf), axis=1), np.nan)
            p0 = chart["AC"][:, 0].astype(float)
            at = np.asarray(chart["atr"], float)
            ok = seen & np.isfinite(p0) & np.isfinite(at) & (at > 0)
            still = ok & (best - p0 < 0.3 * np.where(ok, at, 1)) & (R[:, m] < 0)
            te = np.minimum(te, np.where(still, m, big))
    if "chart" in o and chart is not None:
        ct = np.asarray(chart["chart_te"], int)
        idx = np.clip(ct - 2, 0, L - 2)
        before = np.where(ct >= 2, hi[np.arange(N), idx], 0.0)              # best gain before the chart stop's minute
        te = np.minimum(te, np.where(before < s1, ct, big))
    if hold is not None:
        te = np.minimum(te, int(hold))
    te = np.clip(te, 1, L - 1)
    th = np.full(N, big)
    if "half" in o:
        th = _first(body >= float(o["half"]), big)
        th = np.where(th < te, th, big)
    return te, th


def gross(R: np.ndarray, te: np.ndarray, th: np.ndarray) -> tuple:
    """Gross % at exit (half at th, half at te when half was sold first) and whether a third order was used."""
    rows = np.arange(R.shape[0])
    half = th < R.shape[1]
    g = R[rows, te].astype(float)
    g = np.where(half, 0.5 * R[rows, np.clip(th, 0, R.shape[1] - 1)] + 0.5 * g, g)
    return g, half


def extra_order_pct(buy_value: np.ndarray, rates: dict) -> np.ndarray:
    """One more sell order's brokerage (with GST) as % of the money paid; the rest of the charges scale with value."""
    bv = np.maximum(np.asarray(buy_value, float), 1.0)
    return float(rates["brokerage_per_order"]) * (1 + float(rates["gst"])) / bv * 100.0
