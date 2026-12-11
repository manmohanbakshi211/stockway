"""Strategy factory: test thousands of intraday option-buying rules at once, honestly.

How it works
1. Data (built once, then extended): every 5-minute bar of every day in the 1-minute option history (Nifty, Bank Nifty)
   gets ~20 facts known when the bar closes (`bar_features`, the same function the live app uses) and the result of
   buying the at-the-money call (long) or put (short) one minute later, under five exit rules, per lot, after charges
   and slippage (`outcomes`).
2. A strategy is a small rule in plain words: direction, 1-3 conditions on those facts, a time window, an exit rule,
   at most 1-2 trades a day. Rules come from a random search, from mutating the best, from ebooks and from Claude.
3. Every rule is scored on three separate periods, in time order: TRAIN (first 60% of days) to find it, VALIDATION
   (next 20%) to confirm it, HOLDOUT (last 20%, never used to choose anything) to prove it. Only rules that pass all
   three are promoted to live paper trading. The report also says how many would pass by pure luck given how many
   were tried, so a big search can't fool you.
4. Day results are computed the small-account way: 1 lot, the day stops after a losing trade, so "green days %" and
   "worst day" are what a ₹40K account would have lived through.
Market data only; nothing here can place an order.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import random
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

from .data import UNDERLYINGS, day_table, heavyweights, iter_days, register_stocks, spot_map, vix_table
from .engine import charges, slip
from .exits import PACK_STYLES, STYLES, atr14, first_exit, momentum_k, risk_pts, signal_k, spec_of
from live.smc import last_swings  # noqa: E402  (2.44: same code live and in the Lab)

M_EXIT = 360                 # 15:15
LAST_ENTRY_TOD = 330         # no entries after 14:45 (minutes since 09:15)
FIRST_ENTRY_TOD = 15         # bars closing at 09:30 or later
EARLY_ENTRY_TOD = 10         # 2.43: strategy-file rules may ask for the 09:25 bar (the "9:20 setup"); search rules never do

# exit rules on the option price: target %, stop %, max minutes held, trailing (start %, keep fraction)
EXITS = {"quick": (15, 10, 30, None), "std": (20, 15, 60, None), "swing": (30, 20, 90, None),
         "runner": (50, 25, 120, None), "trail": (None, 20, 150, (20, 0.5))}
EXIT_WORDS = {"quick": "+15% / −10% on the option, max 30 min", "std": "+20% / −15%, max 60 min",
              "swing": "+30% / −20%, max 90 min", "runner": "+50% / −25%, max 2 h",
              "trail": "trail: after +20% keep half the gain, stop −20%, max 2.5 h"}

# facts known at a bar's close: name -> (plain words, unit)
FEATURES = {
    "tod": ("time since 09:15", "min"), "ret_b1": ("last 5-min move", "%"), "ret_b3": ("15-min move", "%"),
    "ret_b6": ("30-min move", "%"), "day_ret": ("move vs yesterday's close", "%"), "gap": ("opening gap", "%"),
    "vs_twap": ("price vs the day's average price", "%"), "ema_gap": ("EMA 9 minus EMA 21 (5-min)", "%"),
    "rsi": ("RSI 14 (5-min)", ""), "or_pos": ("position vs opening range (±0.5 = at its edge)", ""),
    "pdh_dist": ("distance from yesterday's high", "%"), "pdl_dist": ("distance from yesterday's low", "%"),
    "range_x": ("this bar's range vs recent bars", "×"), "day_range": ("day's range so far", "%"),
    "pos_in_range": ("position in today's range (0 low, 1 high)", ""), "streak": ("bars in a row up (+) / down (−)", ""),
    "vix": ("India VIX (yesterday)", ""), "iv": ("ATM implied volatility", ""), "iv_chg3": ("IV change over 15 min", "pts"),
    "prem_pct": ("ATM straddle as % of price (priced move)", "%"), "dte": ("trading days to expiry", "d"), "dow": ("weekday (0 Mon)", ""),
}
# indicators with the settings traders use (several settings each, so the Lab can tell which works best)
FEATURES.update({
    "fc_pos": ("position vs the first 5-min candle (9:15-9:20; ±0.5 = at its high/low)", ""),
    "or30_pos": ("position vs the 30-min opening range (±0.5 = at its edge)", ""),
    "pm_pos": ("position vs the 14:15-14:20 candle (±0.5 = at its high/low)", ""),
    "st_10_3": ("Supertrend 10,3 direction (+1 up / -1 down)", ""), "st_7_3": ("Supertrend 7,3 direction", ""),
    "st_10_2": ("Supertrend 10,2 direction", ""), "st_flip": ("bars since Supertrend 10,3 flipped", ""),
    "bb_pctb": ("Bollinger 20,2 %B (0 lower band, 1 upper band)", ""), "bb_width": ("Bollinger 20,2 width", "%"),
    "bb15_pctb": ("Bollinger 20,1.5 %B", ""), "vwap_z": ("distance from the day's average price in std-devs (VWAP bands)", ""),
    "macd_h": ("MACD 12,26,9 histogram", "%"), "adx": ("ADX 14 (trend strength)", ""), "di_diff": ("+DI minus -DI (14)", ""),
    "rsi2": ("RSI 2 (Connors)", ""), "rsi7": ("RSI 7", ""), "ema5_13": ("EMA 5 minus EMA 13", "%"),
    "vs_sma20": ("price vs SMA 20 (5-min)", "%"), "cpr_width": ("CPR width (today's pivot band)", "%"),
    "cpr_pos": ("price vs the CPR (+ above top, - below bottom, 0 inside)", ""),
})
# candlestick / price-action facts (bullets in live/candles.py: the same code live and in the backtest) and
# confluence with key levels, from the basics books (Candlestick Trading Bible, Fidelity chart patterns)
from live.candles import PATTERNS as _CANDLES  # noqa: E402

FEATURES.update({fact: (words, "") for _, (_fn, fact, words) in _CANDLES.items()})
FEATURES.update({
    "vs_ema21": ("price vs EMA 21 (5-min)", "%"),
    "lvl_atr": ("distance to the nearest key level (yesterday's high / low / close, opening range, day's average), in ATRs", "ATR"),
    "lvl_below": ("+1 the nearest key level is below (support), -1 above (resistance)", ""),
    "d_trend": ("daily trend before today: +1 above the 20- and 50-day averages (rising), -1 below (falling), 0 mixed", ""),
    "d_vs_ema20": ("yesterday's close vs its 20-day average", "%"),
    "d_pos20": ("yesterday's close in its 20-day range (0 = at the low, 1 = at the high)", ""),
    "lvl_touch": ("+1 the bar came down to a key level and closed above it (support), -1 went up to one and closed below (resistance)", ""),
})
ML_FEATURES = list(FEATURES)  # the model strategies (lab/mlstrat.py) keep the 2.42 inputs: their results don't move
# 2.43 (gun pieces for the 9:20 setup and strategy files): first-candle facts, daily structure, index heavyweights
FEATURES.update({
    "d_struct2": ("daily structure, last 2 days: +1 higher low, -1 lower high, 0 neither", ""),
    "d_struct3": ("daily structure, last 3 days: +1 higher lows, -1 lower highs, 0 neither", ""),
    "fc_color": ("first 5-min candle's colour: +1 green, -1 red, 0 flat", ""),
    "fc_range": ("first 5-min candle's size (high - low)", "%"),
    "fc_pd": ("first 5-min candle went above yesterday's high (+1) / below yesterday's low (-1), 0 neither", ""),
    "fc_run": ("5-min closes in a row beyond the first candle (+ above its high, - below its low, 0 inside)", ""),
    "hw_open": ("index heavyweights since today's open, weighted (+1 all up, -1 all down; rules/heavyweights.json)", ""),
    "hw_day": ("index heavyweights vs yesterday's close, weighted (+1 all up, -1 all down)", ""),
})
# 2.44 (gun pieces for the Laksh Fxt EMA 8/20 and SMC guides, the daily-candle 50% guide; live/smc.py)
FEATURES.update({
    "ema8_20": ("EMA 8 minus EMA 20 (5-min)", "%"),
    "ema8_20_x": ("EMA 8 crossed EMA 20 on this bar: +1 up, -1 down, 0 no cross", ""),
    "ema8_20_age": ("bars since the last EMA 8/20 cross (+ when 8 is above 20, - below)", ""),
    "ema8_20s_x": ("smoothed EMA 8/20 cross on this bar (TradingView smoothing line: EMA of each EMA), +1 / -1 / 0", ""),
    "pd_pos": ("where price is in yesterday's range (0 = yesterday's low, 0.5 = its 50% level, 1 = its high)", ""),
    "brk_up_age": ("bars since the last 1-hour range (consolidation) breakout up today (none = unknown)", ""),
    "brk_dn_age": ("bars since the last 1-hour range (consolidation) breakdown today (none = unknown)", ""),
    "smc_trend": ("smart-money swing structure: +1 up (after an up-break), -1 down", ""),
    "smc_brk": ("break of structure on this bar: +1 above the last swing high, -1 below the last swing low", ""),
    "smc_choch": ("change of character on this bar: the first break against the trend (+1 up / -1 down)", ""),
    "smc_pd": ("premium / discount: where price is in the current swing range (0 discount low, 0.5 equilibrium, 1 premium high)", ""),
    "smc_ob": ("bar dipped into a bullish order block and held (+1) / rose into a bearish one and was rejected (-1)", ""),
    "smc_ob_recent": ("an order block was touched in the last hour: +1 bullish, -1 bearish", ""),
    "smc_fvg": ("bar dipped into a bullish fair value gap and held (+1) / bearish (-1)", ""),
    "smc_sweep": ("liquidity sweep: took out the last swing low / yesterday's low and closed back above (+1), mirror (-1)", ""),
})
# 2.47 (gun pieces for the 51-strategy book): bigger-timeframe and multi-day facts (lab/tfacts.py, rules/tf_facts.json)
# and the at-the-money options' own momentum since a fixed time (the book's option momentum buying / selling)
from . import tfacts as TF  # noqa: E402

TF_FACTS = TF.fact_names()
FEATURES.update(TF_FACTS)
OPT_REFS = {"0930": 15, "1000": 45}          # reference bars (minutes since 09:15 at the bar's close)
OPT_FACTS = {}
for _k in OPT_REFS:
    OPT_FACTS[f"ce_m{_k}"] = (f"the call that was at the money at {_k[:2]}:{_k[2:]}: premium change since then", "%")
    OPT_FACTS[f"pe_m{_k}"] = (f"the put that was at the money at {_k[:2]}:{_k[2:]}: premium change since then", "%")
OPT_FACTS["strd_avg"] = ("ATM straddle premium vs its average so far today (below 0 = under its day average)", "%")
FEATURES.update(OPT_FACTS)
# 2.68 (gun pieces for the Ghanshyam option-buying course): fall / rise from the open, a confirmed hammer / shooting
# star, the morning move, where the 2:20 candle sits, how much of today's fall / rise is taken back (lab/pafacts.py)
from . import pafacts as PA  # noqa: E402
from . import histwin as _hw  # noqa: E402  (3.58: the Lab reads the recorded days only)

FEATURES.update(PA.FACTS)
INDEX_SYMS =("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX")
STOCKS = "STOCKS"             # in a rule's syms: any F&O stock (tested on every stock with downloaded history)
EACH = "EACH"                 # 2.50: every index and every F&O stock, each on its own (its own trades and day limit)


def sym_ok(syms, sym) -> bool:
    return sym in syms or (STOCKS in syms and sym not in INDEX_SYMS) or EACH in syms


def lab_syms(data_dir) -> list:
    register_stocks(data_dir)
    return ["NIFTY", "BANKNIFTY"] + sorted(k for k, v in UNDERLYINGS.items() if v.get("stock"))


WINDOWS = [(15, 120), (15, 330), (60, 240), (120, 330), (15, 75), (180, 330), (45, 180), (305, 330)]

# selling the at-the-money straddle (both legs short), each leg with its own stop, out at 15:15
SELL_EXITS = {"ss25": 25, "ss35": 35, "ss50": 50, "fly30": 30, "fly60": 60}
FLY_WINGS = 4                 # iron fly: long wings 4 strikes away (Nifty ±200, Bank Nifty ±400): fits a ~₹40-60K margin
EXIT_WORDS.update({"ss25": "sell ATM call + put, 25% stop on each leg, out by 15:15",
                   "ss35": "sell ATM call + put, 35% stop on each leg, out by 15:15",
                   "ss50": "sell ATM call + put, 50% stop on each leg, out by 15:15",
                   "fly30": "iron fly: sell ATM call + put, buy wings 4 strikes away; out if the loss reaches 30% of the credit, or 15:15",
                   "fly60": "iron fly (wings 4 strikes away); out at a loss of 60% of the credit, or 15:15"})


def _wilder(x, n):
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    out[n - 1] = np.nanmean(x[:n])
    for i in range(n, len(x)):
        out[i] = (out[i - 1] * (n - 1) + x[i]) / n
    return out


def _tr(h, l, c):
    pc = np.concatenate([[c[0]], c[:-1]])
    return np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))


def supertrend(h, l, c, n=10, m=3.0):
    """Supertrend direction per bar (+1 / -1; 0 until there is enough data). Standard final-band rules."""
    atr = _wilder(_tr(h, l, c), n)
    mid = (h + l) / 2
    bu, bl = mid + m * atr, mid - m * atr
    d = np.zeros(len(c))
    fu = fl = np.nan
    trend = 1
    for i in range(len(c)):
        if np.isnan(atr[i]):
            continue
        if np.isnan(fu):
            fu, fl = bu[i], bl[i]
        else:
            fu = bu[i] if (bu[i] < fu or c[i - 1] > fu) else fu
            fl = bl[i] if (bl[i] > fl or c[i - 1] < fl) else fl
        if trend < 0 and c[i] > fu:
            trend = 1
        elif trend > 0 and c[i] < fl:
            trend = -1
        d[i] = trend
    return d


def adx(h, l, c, n=14):
    upm = np.concatenate([[0], np.diff(h)])
    dnm = np.concatenate([[0], -np.diff(l)])
    pdm = np.where((upm > dnm) & (upm > 0), upm, 0.0)
    ndm = np.where((dnm > upm) & (dnm > 0), dnm, 0.0)
    atr = _wilder(_tr(h, l, c), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi = 100 * _wilder(pdm, n) / atr
        ndi = 100 * _wilder(ndm, n) / atr
        dx = 100 * abs(pdi - ndi) / (pdi + ndi)
    ok = ~np.isnan(dx)
    a = np.full(len(c), np.nan)
    if ok.sum() >= n:
        first = np.argmax(ok)
        a[first:] = _wilder(np.nan_to_num(dx[first:]), n)
    return a, pdi - ndi


def _box_pos(c, hi, lo):
    rng = hi - lo
    return (c - (hi + lo) / 2) / rng if rng and rng > 0 else np.full(len(c), np.nan)


# ------------------------------------------------------------------ features (shared with the live app)
def _ema(x, n):
    a = 2 / (n + 1)
    out = np.empty_like(x)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def _rsi(c, n=14):
    d = np.diff(c, prepend=c[0])
    up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    au, ad = up[1:n + 1].mean(), dn[1:n + 1].mean()
    for i in range(n, len(c)):
        if i > n:
            au = (au * (n - 1) + up[i]) / n
            ad = (ad * (n - 1) + dn[i]) / n
        out[i] = 100 - 100 / (1 + au / ad) if ad > 0 else 100.0
    return out


def bar_features(o, h, l, c, ctx: dict, iv=None, prem=None) -> dict:
    """Arrays (one value per 5-minute bar of today) of every fact in FEATURES. o/h/l/c: today's 5-min bars so far.
    ctx: prev_close, prev_high, prev_low, gap, vix, dte, dow. iv / prem: per-bar ATM IV and straddle % (or None)."""
    c = np.asarray(c, float)
    n = len(c)
    o, h, l = (np.asarray(x, float) for x in (o, h, l))
    pc = ctx.get("prev_close") or c[0]
    f = {"tod": (np.arange(n) + 1) * 5.0}
    def ret(k):
        r = np.full(n, np.nan)
        r[k:] = (c[k:] / c[:-k] - 1) * 100 if n > k else r[k:]
        return r
    f["ret_b1"], f["ret_b3"], f["ret_b6"] = ret(1), ret(3), ret(6)
    f["day_ret"] = (c / pc - 1) * 100
    f["gap"] = np.full(n, ctx.get("gap") if ctx.get("gap") is not None else np.nan)
    f["vs_twap"] = (c / (np.cumsum(c) / (np.arange(n) + 1)) - 1) * 100
    f["ema_gap"] = (_ema(c, 9) - _ema(c, 21)) / c * 100
    f["rsi"] = _rsi(c)
    orh, orl = (h[:3].max(), l[:3].min()) if n >= 3 else (np.nan, np.nan)
    rng = (orh - orl) or np.nan
    f["or_pos"] = (c - (orh + orl) / 2) / rng
    f["or_pos"][:3] = np.nan
    f["pdh_dist"] = (c / ctx["prev_high"] - 1) * 100 if ctx.get("prev_high") else np.full(n, np.nan)
    f["pdl_dist"] = (c / ctx["prev_low"] - 1) * 100 if ctx.get("prev_low") else np.full(n, np.nan)
    br = h - l
    avg = pd.Series(br).shift(1).rolling(12, min_periods=3).mean().to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        f["range_x"] = np.where(avg > 0, br / avg, np.nan)
    hh, ll = np.maximum.accumulate(h), np.minimum.accumulate(l)
    f["day_range"] = (hh - ll) / c[0] * 100
    with np.errstate(divide="ignore", invalid="ignore"):
        f["pos_in_range"] = np.where(hh > ll, (c - ll) / (hh - ll), 0.5)
    st = np.zeros(n)
    for i in range(1, n):
        d = np.sign(c[i] - c[i - 1])
        st[i] = (st[i - 1] + d) if d != 0 and np.sign(st[i - 1]) in (0, d) else d
    f["streak"] = st
    f["vix"] = np.full(n, ctx.get("vix") if ctx.get("vix") is not None else np.nan)
    ivv = np.asarray(iv, float) if iv is not None else np.full(n, np.nan)
    f["iv"] = ivv
    f["iv_chg3"] = np.concatenate([np.full(min(3, n), np.nan), ivv[3:] - ivv[:-3]]) if n > 3 else np.full(n, np.nan)
    f["prem_pct"] = np.asarray(prem, float) if prem is not None else np.full(n, np.nan)
    f["dte"] = np.full(n, ctx.get("dte") if ctx.get("dte") is not None else np.nan)
    f["dow"] = np.full(n, ctx.get("dow", np.nan))
    for k in ("d_trend", "d_vs_ema20", "d_pos20"):             # the bigger picture (daily), known before the open
        v = ctx.get(k)
        f[k] = np.full(n, float(v) if v is not None and v == v else np.nan)
    # opening candles
    f["fc_pos"] = _box_pos(c, h[0], l[0]) if n else np.full(n, np.nan)
    f["fc_pos"][:1] = np.nan
    f["or30_pos"] = np.full(n, np.nan)
    if n > 6:
        f["or30_pos"][6:] = _box_pos(c[6:], h[:6].max(), l[:6].min())
    f["pm_pos"] = np.full(n, np.nan)
    if n > 61:                                           # bar 60 closes at 14:20
        f["pm_pos"][61:] = _box_pos(c[61:], h[60], l[60])
    # Supertrend (three settings) and how fresh the 10,3 trend is
    f["st_10_3"], f["st_7_3"], f["st_10_2"] = supertrend(h, l, c, 10, 3), supertrend(h, l, c, 7, 3), supertrend(h, l, c, 10, 2)
    fl = np.zeros(n)
    for i in range(1, n):
        fl[i] = 0 if f["st_10_3"][i] != f["st_10_3"][i - 1] else fl[i - 1] + 1
    f["st_flip"] = np.where(f["st_10_3"] == 0, np.nan, fl)
    # Bollinger bands
    s = pd.Series(c)
    for key, k in (("bb_pctb", 2.0), ("bb15_pctb", 1.5)):
        ma, sd = s.rolling(20).mean(), s.rolling(20).std(ddof=0)
        with np.errstate(divide="ignore", invalid="ignore"):
            f[key] = ((s - (ma - k * sd)) / (2 * k * sd)).to_numpy()
        if key == "bb_pctb":
            f["bb_width"] = (4 * sd / ma * 100).to_numpy()
    # VWAP bands (indices have no volume: the day's average price and its spread)
    tw = np.cumsum(c) / (np.arange(n) + 1)
    dev = pd.Series(c - tw).expanding(min_periods=6).std(ddof=0).to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        f["vwap_z"] = np.where(dev > 0, (c - tw) / dev, np.nan)
    macd = _ema(c, 12) - _ema(c, 26)
    f["macd_h"] = (macd - _ema(macd, 9)) / c * 100
    f["macd_h"][:26] = np.nan
    f["adx"], f["di_diff"] = adx(h, l, c, 14)
    f["rsi2"], f["rsi7"] = _rsi(c, 2), _rsi(c, 7)
    f["ema5_13"] = (_ema(c, 5) - _ema(c, 13)) / c * 100
    f["vs_sma20"] = (c / s.rolling(20).mean().to_numpy() - 1) * 100
    ph, pl, pcl = ctx.get("prev_high"), ctx.get("prev_low"), ctx.get("prev_close")
    if ph and pl and pcl:
        piv = (ph + pl + pcl) / 3
        bc = (ph + pl) / 2
        tc = 2 * piv - bc
        top, bot = max(tc, bc), min(tc, bc)
        f["cpr_width"] = np.full(n, (top - bot) / piv * 100)
        f["cpr_pos"] = np.where(c > top, (c - top) / piv * 100, np.where(c < bot, (c - bot) / piv * 100, 0.0))
    else:
        f["cpr_width"], f["cpr_pos"] = np.full(n, np.nan), np.full(n, np.nan)
    # candlestick / price-action patterns and how close price is to a key level (each isolated: one failing fact
    # never stops the others)
    from live import candles as _C
    try:
        f.update(_C.all_patterns(o, h, l, c))
    except Exception:
        for _, (_fn, fact, _w) in _C.PATTERNS.items():
            f.setdefault(fact, np.zeros(n))
    f["vs_ema21"] = (c / _ema(c, 21) - 1) * 100
    try:
        orh_a = np.where(np.arange(n) >= 3, orh, np.nan)
        orl_a = np.where(np.arange(n) >= 3, orl, np.nan)
        lv = [x for x in (ph, pl, pcl) if x] + [orh_a, orl_a, tw]
        f["lvl_atr"], f["lvl_below"] = _C.levels_dist(c, h, l, lv)
        f["lvl_touch"] = _C.level_touch(c, h, l, lv)
    except Exception:
        f["lvl_atr"], f["lvl_below"], f["lvl_touch"] = np.full(n, np.nan), np.full(n, np.nan), np.zeros(n)
    # 2.43: first-candle facts, daily structure, index heavyweights (each isolated: a failure leaves only that fact NaN)
    for k in ("d_struct2", "d_struct3"):
        v = ctx.get(k)
        f[k] = np.full(n, float(v) if v is not None and v == v else np.nan)
    try:
        f.update(first_candle_facts(o, h, l, c, ph, pl))
    except Exception:
        for k in ("fc_color", "fc_range", "fc_pd", "fc_run"):
            f[k] = np.full(n, np.nan)
    try:
        f["hw_open"], f["hw_day"] = hw_series(ctx.get("hw"), n)
    except Exception:
        f["hw_open"], f["hw_day"] = np.full(n, np.nan), np.full(n, np.nan)
    # 2.44: EMA 8/20, yesterday's 50% level, consolidation breakouts, smart-money structure (each isolated)
    try:
        f.update(ema_cross_facts(c))
    except Exception:
        for k in ("ema8_20", "ema8_20_x", "ema8_20_age", "ema8_20s_x"):
            f[k] = np.full(n, np.nan)
    f["pd_pos"] = (c - pl) / (ph - pl) if ph and pl and ph > pl else np.full(n, np.nan)
    try:
        f["brk_up_age"], f["brk_dn_age"] = break_ages(f.get("rect_break"), n)
    except Exception:
        f["brk_up_age"], f["brk_dn_age"] = np.full(n, np.nan), np.full(n, np.nan)
    try:
        from live import smc as _S
        f.update(_S.structure(o, h, l, c, ph, pl))
    except Exception:
        from live.smc import FACTS as _SF
        for k in _SF:
            f[k] = np.full(n, np.nan)
    try:                                                  # 2.68: price-action facts (lab/pafacts.py), isolated
        f.update(PA.facts(o, h, l, c))
    except Exception:
        for k in PA.FACTS:
            f[k] = np.full(n, np.nan)
    return f


def ema_cross_facts(c) -> dict:
    """EMA 8 vs EMA 20 on 5-min closes (Laksh Fxt): the gap, a cross on this bar, bars since the last cross; and the
    same cross for the TradingView 'smoothing line' setting (an EMA of each EMA with the same length)."""
    c = np.asarray(c, float)
    n = len(c)
    e8, e20 = _ema(c, 8), _ema(c, 20)
    out = {"ema8_20": (e8 - e20) / c * 100}

    def cross(a, b):
        side = np.sign(a - b)
        x, age = np.zeros(n), np.full(n, np.nan)
        prev, cur, cnt = 0.0, 0.0, 0
        for i in range(n):
            sd = float(side[i]) if np.isfinite(side[i]) else 0.0
            if prev and sd and sd != prev:                      # crossed on this bar (the cross bar is age 1)
                x[i], cur, cnt = sd, sd, 1
            elif cur:
                cnt += 1
            if cur:
                age[i] = cur * cnt
            if sd:
                prev = sd
        return x, age
    out["ema8_20_x"], out["ema8_20_age"] = cross(e8, e20)
    out["ema8_20s_x"], _ = cross(_ema(e8, 8), _ema(e20, 20))
    return out


def break_ages(rb, n: int):
    """Bars since today's last consolidation breakout up / down (from the rect_break fact), NaN before the first."""
    up, dn = np.full(n, np.nan), np.full(n, np.nan)
    if rb is None:
        return up, dn
    rb = np.asarray(rb, float)
    lu = ld = None
    for i in range(n):
        if rb[i] > 0.5:
            lu = i
        elif rb[i] < -0.5:
            ld = i
        if lu is not None:
            up[i] = i - lu
        if ld is not None:
            dn[i] = i - ld
    return up, dn


def first_candle_facts(o, h, l, c, prev_high=None, prev_low=None) -> dict:
    """The 9:15-9:20 candle: colour, size (% of its open), whether it took out yesterday's high / low, and how many 5-min
    closes in a row (up to this bar) sit beyond it. Known from the close of bar 0 (fc_run from bar 1)."""
    n = len(c)
    out = {k: np.full(n, np.nan) for k in ("fc_color", "fc_range", "fc_pd", "fc_run")}
    if not n:
        return out
    o0, h0, l0, c0 = float(o[0]), float(h[0]), float(l[0]), float(c[0])
    out["fc_color"][:] = 1.0 if c0 > o0 else -1.0 if c0 < o0 else 0.0
    out["fc_range"][:] = (h0 - l0) / o0 * 100 if o0 else np.nan
    up = bool(prev_high) and h0 > prev_high
    dn = bool(prev_low) and l0 < prev_low
    out["fc_pd"][:] = np.nan if not (prev_high and prev_low) else (1.0 if up and not dn else -1.0 if dn and not up else 0.0)
    run = 0.0
    out["fc_run"][0] = np.nan
    for i in range(1, n):
        side = 1 if c[i] > h0 else -1 if c[i] < l0 else 0
        run = 0.0 if side == 0 else (run + side if np.sign(run) == side else float(side))
        out["fc_run"][i] = run
    return out


def hw_series(hw, n: int):
    """Weighted direction of an index's heavyweights at each 5-min bar close: since today's open and vs yesterday's
    close (+1 all up, -1 all down). hw = {"weights": {stock: w}, "stocks": {stock: (open, prev_close, closes)}}."""
    a, b = np.full(n, np.nan), np.full(n, np.nan)
    if not hw or not hw.get("weights") or not hw.get("stocks"):
        return a, b
    w = hw["weights"]
    for i in range(n):
        so = sd = wt = 0.0
        for s, (op, pc, cl) in hw["stocks"].items():
            if s not in w or i >= len(cl) or cl[i] is None or not np.isfinite(cl[i]) or not op or not pc:
                continue
            so += w[s] * np.sign(cl[i] - op)
            sd += w[s] * np.sign(cl[i] - pc)
            wt += w[s]
        if wt > 0 and wt >= 0.5 * sum(w.values()):        # at least half the weight has a price: else unknown
            a[i], b[i] = so / wt, sd / wt
    return a, b


# ------------------------------------------------------------------ outcomes
def _sim(c, sp, m0, entry, sym, lot, rule):
    tgt, stp, hold, trail = EXITS[rule]
    end = min(M_EXIT, m0 + hold)
    seg = c[m0 + 1:end + 1]
    if not len(seg):
        return math.nan
    g = (seg / entry - 1) * 100
    hit = g <= -stp
    if tgt is not None:
        hit |= g >= tgt
    if trail:
        peak = np.maximum.accumulate(np.nan_to_num(g, nan=-1e9))
        hit |= (peak >= trail[0]) & (g <= peak * trail[1])
    hit &= ~np.isnan(g)
    k = int(np.argmax(hit)) if hit.any() else len(seg) - 1
    x = seg[k]
    if math.isnan(x):
        ok = np.where(~np.isnan(seg[:k + 1]))[0]
        if not len(ok):
            return math.nan
        x = seg[ok[-1]]
    ex = max(0.05, x - slip(sym, x))
    return (ex - entry) * lot - charges([(1, entry), (-1, ex)], lot)


SELL_FIRST_TOD = 5            # the straddle can be sold from 09:20 (the famous 9:20 straddle)
ALL_EXITS = list(EXITS) + list(SELL_EXITS) + list(STYLES)
BUY_EXITS = list(EXITS) + list(STYLES)                  # premium-% exits (current) + chart-level exits (challengers)


# 2.57 strike choice for buy rules (rules/strikes.json): a rule may name a strike; without one it buys ATM as before
STRIKES_FILE = Path(__file__).resolve().parents[1] / "rules" / "strikes.json"


def strikes_cfg() -> dict:
    """{choices, exits, syms, share}; a missing or broken file = no strike choice (ATM only, as before 2.57)."""
    try:
        c = json.loads(STRIKES_FILE.read_text())
        ch = {k: v for k, v in (c.get("choices") or {}).items()
              if isinstance(v, dict) and (isinstance(v.get("steps"), int) and v["steps"] != 0 or
                                          isinstance(v.get("premium_pct"), (int, float)) and v["premium_pct"] > 0)}
        return {"choices": ch, "exits": [e for e in (c.get("exits") or []) if e in EXITS or e in STYLES],
                "syms": list(c.get("syms") or []), "share": float(c.get("share") or 0)}
    except Exception:
        return {"choices": {}, "exits": [], "syms": [], "share": 0.0}


def pnl_key(s: dict) -> str:
    """The bar-table column a rule reads: its exit, or exit@strike for a non-ATM strike (2.57)."""
    return s["exit"] + ("@" + s["strike"] if s.get("strike") else "")


def pick_strike(day, k: float, side: str, m0: int, spot: float, choice: dict):
    """The strike a choice means at minute m0 (k = ATM strike): n steps away (+ = out of the money) or the
    out-of-the-money strike priced nearest premium_pct of the index. None if that strike has no prices."""
    step = day.step
    sgn = 1 if side == "CE" else -1
    if choice.get("steps"):
        kk = float(k + sgn * int(choice["steps"]) * step)
        return kk if (kk, side) in day.px else None
    want = spot * float(choice["premium_pct"]) / 100
    best, err = None, None
    for (kk, sd), px in day.px.items():
        if sd != side or (kk - k) * sgn <= 0:
            continue
        x = px["c"][m0]
        if math.isnan(x) or x <= 0.5:
            continue
        e = abs(x - want)
        if err is None or e < err:
            best, err = kk, e
    return best
EXIT_WORDS.update({k: v["words"] for k, v in STYLES.items()})


def all_exits() -> list:
    """Every exit with a column in the bar table: the built-in ones plus strategy-file exits (lab/packs.py)."""
    return ALL_EXITS + [k for k in PACK_STYLES if k not in ALL_EXITS]


def exit_words(ex: str) -> str:
    return EXIT_WORDS.get(ex) or (PACK_STYLES[ex]["words"] if ex in PACK_STYLES else ex)


def hold_of(ex: str) -> int:
    return EXITS[ex][2] if ex in EXITS else STYLES[ex]["max"] if ex in STYLES else \
        PACK_STYLES[ex]["max"] if ex in PACK_STYLES else 360


def _sim_lv(c, sp, m0, entry, sym, lot, d, style, atr, bar_lo, bar_hi, fc=None, bars=None, i=None, lv=None, opp=None,
            fx=None):
    """Option bought at m0, out when a chart level (lab/exits.py) is touched; the option's price at that minute.
    2.43 (strategy-file exits only): fc = (first candle low, high) for a first-candle stop; bars = the day's 5-min
    (o, h, l, c) and i = the signal bar, for a momentum exit. 2.44: lv = level pairs for or15 / or30 / swing stops;
    opp = the opposite at-the-money option's prices, for exits that SELL it (the same view: a bullish rule sells the put).
    2.47: fx = the day's facts, for exits that leave when a fact turns (exit_if)."""
    st = spec_of(style)
    end = min(M_EXIT, m0 + st["max"])
    sell = bool(st.get("sell"))
    if sell:
        if opp is None or math.isnan(opp[m0]) or opp[m0] <= 0.5:
            return math.nan
        c = opp
        entry = max(0.05, opp[m0] - slip(sym, opp[m0]))          # sold at the bid
    seg, sseg = c[m0 + 1:end + 1], sp[m0 + 1:end + 1]
    if not len(seg):
        return math.nan
    R = risk_pts(style, sp[m0], d, atr, bar_lo, bar_hi, *(fc or (None, None)), lv=lv)
    if not math.isfinite(R):
        return math.nan
    mk = momentum_k(*bars, i, d, st.get("momentum"), m0, end) if st.get("momentum") and bars is not None else None
    sk = signal_k(fx, st.get("exit_if"), i, m0, end) if st.get("exit_if") and fx is not None and i is not None else None
    k, _ = first_exit(style, sseg, seg, sp[m0], entry, d, R, mom_k=mk, sig_k=sk)
    k = len(seg) - 1 if k is None else k
    x = seg[k]
    if math.isnan(x):
        ok = np.where(~np.isnan(seg[:k + 1]))[0]
        if not len(ok):
            return math.nan
        x = seg[ok[-1]]
    if sell:
        back = x + slip(sym, x)                                   # bought back at the ask
        return (entry - back) * lot - charges([(-1, entry), (1, back)], lot)
    ex = max(0.05, x - slip(sym, x))
    return (ex - entry) * lot - charges([(1, entry), (-1, ex)], lot)


def _sim_short(legs, m0, sym, lot, sl_pct):
    """Sell the ATM call and put at m0; each leg is bought back at its own stop (+sl %) or at 15:15."""
    pnl, fills = 0.0, []
    for px in legs:
        c = px["c"]
        e = c[m0]
        if math.isnan(e) or e <= 0.5:
            return math.nan
        entry = max(0.05, e - slip(sym, e))
        seg = c[m0 + 1:M_EXIT + 1]
        hit = np.nan_to_num(seg, nan=-1) >= entry * (1 + sl_pct / 100)
        if hit.any():
            x = seg[int(np.argmax(hit))]
        else:
            ok = np.where(~np.isnan(seg))[0]
            if not len(ok):
                return math.nan
            x = seg[ok[-1]]
        ex = x + slip(sym, x)
        pnl += (entry - ex) * lot
        fills += [(-1, entry), (1, ex)]
    return pnl - charges(fills, lot)


def _sim_fly(legs, wings, m0, sym, lot, loss_pct):
    """Iron fly at m0: short ATM call + put, long the wings. Out when the position has lost loss_pct of the credit, or 15:15."""
    sc, spp = legs[0]["c"], legs[1]["c"]
    wc, wp = wings[0]["c"], wings[1]["c"]
    e = [sc[m0], spp[m0], wc[m0], wp[m0]]
    if any(math.isnan(x) or x <= 0 for x in e[:2]) or any(math.isnan(x) for x in e[2:]):
        return math.nan
    sells = [max(0.05, x - slip(sym, x)) for x in e[:2]]
    buys = [x + slip(sym, x) for x in e[2:]]
    credit = sum(sells) - sum(buys)
    if credit <= 0:
        return math.nan
    seg = np.vstack([sc[m0 + 1:M_EXIT + 1], spp[m0 + 1:M_EXIT + 1], wc[m0 + 1:M_EXIT + 1], wp[m0 + 1:M_EXIT + 1]])
    value = seg[0] + seg[1] - seg[2] - seg[3]                  # cost to close now (mid)
    hit = np.nan_to_num(value, nan=-1e9) >= credit * (1 + loss_pct / 100)
    j = int(np.argmax(hit)) if hit.any() else None
    if j is None:
        ok = np.where(~np.isnan(value))[0]
        if not len(ok):
            return math.nan
        j = ok[-1]
    x = seg[:, j]
    if np.isnan(x).any():
        return math.nan
    close_sells = [v + slip(sym, v) for v in x[:2]]
    close_buys = [max(0.05, v - slip(sym, v)) for v in x[2:]]
    exit_cost = sum(close_sells) - sum(close_buys)
    fills = [(-1, sells[0]), (-1, sells[1]), (1, buys[0]), (1, buys[1]),
             (1, close_sells[0]), (1, close_sells[1]), (-1, close_buys[0]), (-1, close_buys[1])]
    return (credit - exit_cost) * lot - charges(fills, lot)


def build(data_dir, syms=None, log=print, should_stop=lambda: False, cache: bool = True) -> pd.DataFrame:
    """One row per (symbol, day, bar, direction): the bar's facts and the option-buy P&L per lot under each exit.
    Stocks get option-buying rows only (selling a stock straddle needs lakhs of margin).
    cache (2.80): keep each symbol's rows (lab/bars_cache) and price only the days that are new or whose data or context
    changed; the table is the same as a full build (tests/test_bars_cache.py). cache=False: the full build as before."""
    syms = syms or lab_syms(data_dir)
    register_stocks(data_dir)
    compact = False                                       # memory mode (stock entries every 15 min, 32-bit numbers): it served
                                                          # the 5-year Lab, cut in 3.47; kept as a switch of the gun
    vix = vix_table(data_dir)
    vmap = dict(zip(pd.to_datetime(vix["date"]).dt.date, vix["vix_prev"])) if len(vix) else {}
    rows, chunks = [], []
    pack_styles = _file_exits(data_dir)                          # 2.43: exits defined in this Lab's strategy files
    stk = strikes_cfg()                                        # 2.57: other strikes for buy rows
    stk_on = bool(stk["choices"] and stk["exits"])
    for sym in syms:
        lot = UNDERLYINGS[sym]["lot"]
        stock = bool(UNDERLYINGS[sym].get("stock"))
        hw_maps = {}                                      # 2.43: the index's heavyweights, 1-minute spot by day
        if not stock:
            try:
                for hs in heavyweights(sym, dt.date.today()):
                    m_ = spot_map(data_dir, hs)
                    if m_:
                        hw_maps[hs] = (m_, sorted(m_))
            except Exception as e:
                log(f"  heavyweights for {sym} not loaded ({e})")
        tfd = _tf_days(data_dir, sym, keep=bool(hw_maps) or sym in _HW_SYMS(), log=log)    # 2.47
        if cache:                                         # 2.80: only the new / changed days are priced
            try:
                got = _build_sym_cached(data_dir, sym, lot, stock, compact, vmap, tfd, hw_maps, pack_styles, stk, stk_on,
                                        log, should_stop)
            except _Stopped as e:
                return pd.concat(chunks + e.parts, ignore_index=True) if chunks or e.parts else pd.DataFrame()
            except Exception as e:
                log(f"  {sym}: cached build failed ({e}); building it in full")
                got = None
            if got is not None:
                chunks += got
                continue
        if compact:                                       # two streaming passes instead of holding 5 years of minutes
            dtab = day_table(data_dir, sym)
            if dtab.empty:
                continue
            dtab = dtab.set_index("date")
            days = iter_days(data_dir, sym)
            n_days = len(dtab)
        else:
            days = list(iter_days(data_dir, sym))
            if not days:
                continue
            dtab = day_table(data_dir, sym, days).set_index("date")
            n_days = len(days)
        t0 = time.time()
        for di, day in enumerate(days):
            if should_stop():
                return pd.concat(chunks + [pd.DataFrame(rows)], ignore_index=True)
            r = dtab.loc[day.date] if day.date in dtab.index else None
            rows += _day_rows(day, r, sym, lot, stock, compact, vmap, tfd, hw_maps, pack_styles, stk, stk_on)
            if (di + 1) % 100 == 0:
                log(f"  {sym}: {di + 1} of {n_days} days ({time.time() - t0:.0f}s)")
            if len(rows) >= BUILD_CHUNK:                  # 2.47: rows as Python dicts are big; make a table every ~40K
                chunks.append(_part(rows, compact))
                rows = []
        log(f"{sym}: {n_days} days ready")
        if rows:                                          # one table per symbol keeps memory low with many stocks
            chunks.append(_part(rows, compact))
            rows = []
    df = pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()
    if not df.empty:
        df = df.sort_values(["date", "sym", "bar", "dir"]).reset_index(drop=True)
        for c_ in ["pnl_" + r for r in all_exits()] + (list(FEATURES) if compact else []):
            if c_ not in df:
                df[c_] = np.nan
            df[c_] = df[c_].astype("float32")
        for c_ in [c for c in df.columns if c.startswith("pnl_") and "@" in c]:     # 2.57: strike columns, small
            df[c_] = df[c_].astype("float32")
    return df


def _day_ctx(date, nb: int, r, vmap: dict, hw_maps: dict, sym: str) -> dict:
    """The day's context for its bar facts (2.80: one place, so the cached build fingerprints exactly what is used)."""
    ctx = {"prev_close": None if r is None else r["prev_close"], "prev_high": None if r is None else r["prev_high"],
           "prev_low": None if r is None else r["prev_low"], "gap": None if r is None else r["gap_pct"],
           "vix": vmap.get(date), "dte": None if r is None or pd.isna(r["dte"]) else r["dte"], "dow": date.weekday(),
           **{k: (None if r is None or k not in r or pd.isna(r[k]) else float(r[k]))
              for k in ("d_trend", "d_vs_ema20", "d_pos20", "d_struct2", "d_struct3")}}
    for key in ("prev_close", "prev_high", "prev_low", "gap"):
        if ctx[key] is not None and (isinstance(ctx[key], float) and math.isnan(ctx[key])):
            ctx[key] = None
    if hw_maps:
        ctx["hw"] = _hw_ctx(sym, date, hw_maps, nb)
    return ctx


def _day_rows(day, r, sym: str, lot, stock: bool, compact: bool, vmap: dict, tfd: dict, hw_maps: dict,
              pack_styles: list, stk: dict, stk_on: bool) -> list:
    """2.80: the rows of one day (one per bar and direction), exactly as the build always made them; shared by the
    full build and the cached build."""
    out = []
    sp = day.spot
    nb = int(np.sum(~np.isnan(sp)) // 5)
    if nb < 10:
        return out
    seg = sp[:5 * nb].reshape(nb, 5)
    o, h, l, c = seg[:, 0], seg.max(1), seg.min(1), seg[:, -1]
    ivs, prem = [], []
    for i in range(nb):
        m = 5 * i + 4
        k = day.atm(m)
        v = [day.price(k, s, m, "iv") for s in ("CE", "PE")]
        v = [x for x in v if not math.isnan(x)]
        ivs.append(float(np.mean(v)) if v else math.nan)
        ce, pe = day.price(k, "CE", m), day.price(k, "PE", m)
        prem.append((ce + pe) / sp[m] * 100 if not (math.isnan(ce) or math.isnan(pe)) else math.nan)
    ctx = _day_ctx(day.date, nb, r, vmap, hw_maps, sym)
    f = bar_features(o, h, l, c, ctx, ivs, prem)
    tf_day = tfd.get(day.date) or {}                    # 2.47: bigger timeframes, many days (lab/tfacts.py)
    for k_ in TF_FACTS:
        v_ = tf_day.get(k_)
        f[k_] = v_[:nb] if v_ is not None and len(v_) >= nb else np.full(nb, np.nan)
    f.update(opt_facts(day, nb, prem))
    atr = atr14(h, l, c)
    sw_lo, sw_hi = last_swings(h, l)                  # 2.44: the swing stop of file exits
    try:                                              # 2.68: 2:20 candle, 0.38 retracement, hammer / star stops
        pa_lv = PA.levels(o, h, l, c) if pack_styles else {}
    except Exception:
        pa_lv = {}
    for i in range(nb):
        tod = (i + 1) * 5
        if tod < SELL_FIRST_TOD or tod > LAST_ENTRY_TOD:
            continue
        m0 = 5 * i + 5
        if m0 >= M_EXIT:
            continue
        k = day.atm(m0)
        base = {"sym": sym, "date": day.date, "bar": i, **{name: float(f[name][i]) for name in FEATURES}}
        legs = [day.px.get((float(k), sd)) for sd in ("CE", "PE")]
        if not stock and all(lg is not None for lg in legs):        # selling the ATM straddle / iron fly (non-directional)
            step = day.step
            wings = [day.px.get((float(k + FLY_WINGS * step), "CE")), day.px.get((float(k - FLY_WINGS * step), "PE"))]
            row = {**base, "dir": 0, "premium": round(sp[m0] * lot * 0.12, 0)}
            for rule, sl in SELL_EXITS.items():
                if rule.startswith("fly"):
                    row["pnl_" + rule] = _sim_fly(legs, wings, m0, sym, lot, sl) if all(w is not None for w in wings) else math.nan
                else:
                    row["pnl_" + rule] = _sim_short(legs, m0, sym, lot, sl)
            out.append(row)
        if tod < EARLY_ENTRY_TOD:                 # 2.43: from the 09:25 bar (only file rules may ask before 09:30)
            continue
        if compact and stock and i % 3 != 2:
            continue
        for d, side in ((1, "CE"), (-1, "PE")):
            px = day.px.get((float(k), side))
            if px is None:
                continue
            e = px["c"][m0]
            if math.isnan(e) or e <= 0.5:
                continue
            entry = e + slip(sym, e)
            row = {**base, "dir": d, "premium": round(entry * lot, 0)}
            for rule in EXITS:
                row["pnl_" + rule] = _sim(px["c"], sp, m0, entry, sym, lot, rule)
            for style in STYLES:
                row["pnl_" + style] = _sim_lv(px["c"], sp, m0, entry, sym, lot, d, style, atr[i], l[i], h[i])
            if stk_on and sym in stk["syms"]:     # 2.57: the same trade on other strikes (rules/strikes.json)
                for cname, ch in stk["choices"].items():
                    kk = pick_strike(day, k, side, m0, sp[m0], ch)
                    px2 = day.px.get((float(kk), side)) if kk is not None else None
                    e2 = px2["c"][m0] if px2 is not None else math.nan
                    ok2 = not (math.isnan(e2) or e2 <= 0.5)
                    en2 = e2 + slip(sym, e2) if ok2 else math.nan
                    for ex in stk["exits"]:
                        col = f"pnl_{ex}@{cname}"
                        if not ok2:
                            row[col] = math.nan
                        elif ex in EXITS:
                            row[col] = _sim(px2["c"], sp, m0, en2, sym, lot, ex)
                        else:
                            row[col] = _sim_lv(px2["c"], sp, m0, en2, sym, lot, d, ex, atr[i], l[i], h[i])
            if pack_styles:                       # 2.44: levels for file exits, the opposite option for sells
                lv = {"fc": (l[0], h[0]), "or15": (l[:3].min(), h[:3].max()) if i >= 2 else (None, None),
                      "or30": (l[:6].min(), h[:6].max()) if i >= 5 else (None, None),
                      "swing": (sw_lo[i], sw_hi[i]), "dayx": (float(l[:i + 1].min()), float(h[:i + 1].max())),
                      **{k_: (float(a_[i]), float(b_[i])) for k_, (a_, b_) in pa_lv.items()}}
                oppx = day.px.get((float(k), "PE" if side == "CE" else "CE"))
            for style in pack_styles:             # a bad file exit is NaN for its own column, nothing else
                try:
                    row["pnl_" + style] = _sim_lv(px["c"], sp, m0, entry, sym, lot, d, style, atr[i], l[i], h[i],
                                                  fc=(l[0], h[0]), bars=(o, h, l, c), i=i, lv=lv,
                                                  opp=oppx["c"] if oppx is not None else None, fx=f)
                except Exception:
                    row["pnl_" + style] = math.nan
            out.append(row)
    return out

class _Stopped(Exception):
    def __init__(self, parts):
        super().__init__("stopped")
        self.parts = parts


CACHE_DIR = "bars_cache"          # 2.80: lab/bars_cache/<sym>.parquet (its rows) + <sym>.json (what they were built from)
_SIG_MODULES = ("lab/factory.py", "lab/data.py", "lab/engine.py", "lab/exits.py", "lab/tfacts.py", "lab/pafacts.py",
                "lab/packs.py", "lab/rules.py", "live/smc.py", "live/candles.py", "live/htf.py")


def _sig(sym: str, compact: bool, pack_styles: list, stk: dict) -> str:
    """Everything besides a day's own data and context that shapes its rows: the code of every module the build uses,
    the strike / exit settings, today's cost rates, the symbol's lot and strike step, compact mode. If it changes, the
    symbol is priced again in full (as before 2.80)."""
    from .rules import costs
    root = Path(__file__).resolve().parents[1]
    h = hashlib.sha256()
    for m in _SIG_MODULES:
        try:
            h.update((root / m).read_bytes())
        except OSError:
            h.update(m.encode())
    h.update(json.dumps([sorted(pack_styles), stk, costs(None), UNDERLYINGS.get(sym), bool(compact)],
                        sort_keys=True, default=str).encode())
    return h.hexdigest()[:24]


def _day_hash(d) -> str:
    """A day's own data (spot and every option's minute arrays), as the rows see it."""
    h = hashlib.sha1(repr((d.date.isoformat(), d.sym, float(d.step))).encode())
    h.update(np.ascontiguousarray(d.spot, dtype=np.float64).tobytes())
    for key in sorted(d.px):
        h.update(repr(key).encode())
        a = d.px[key]
        for f in sorted(a):
            h.update(f.encode())
            h.update(np.ascontiguousarray(a[f], dtype=np.float64).tobytes())
    return h.hexdigest()


def _ctx_fp(day_hash: str, nb: int, ctx: dict, tf_day: dict) -> str:
    """The day's data + everything else _day_rows reads for it (context, bigger-timeframe facts)."""
    h = hashlib.sha1(f"{day_hash}|{nb}|".encode())
    h.update(json.dumps(ctx, sort_keys=True, default=lambda o: float(o) if isinstance(o, (np.floating, np.integer)) else str(o)).encode())
    for k in TF_FACTS:
        v = tf_day.get(k)
        h.update(k.encode())
        h.update(b"-" if v is None else np.ascontiguousarray(v, dtype=np.float64).tobytes())
    return h.hexdigest()


def _summary_json(s: dict) -> dict:
    return {k: (v.isoformat() if k == "date" else (None if v is None else float(v))) for k, v in s.items()}


def _summary_back(s: dict) -> dict:
    return {k: (dt.date.fromisoformat(v) if k == "date" else (math.nan if v is None else v)) for k, v in s.items()}


def _build_sym_cached(data_dir, sym, lot, stock, compact, vmap, tfd, hw_maps, pack_styles, stk, stk_on, log, should_stop):
    """2.80: one symbol's rows, reusing the saved rows of every day whose data and context are unchanged. Reads only the
    history files that changed (a day of an unchanged file whose context changed, e.g. the day before a new expiry, is
    read again). Returns the symbol's tables, or None when it has no history (as the full build skips it)."""
    from .data import build_days, day_summary, hist_dir
    cdir = Path(data_dir) / "lab" / CACHE_DIR
    cdir.mkdir(parents=True, exist_ok=True)
    fmeta, frows = cdir / f"{sym}.json", cdir / f"{sym}.parquet"
    sig = _sig(sym, compact, pack_styles, stk)
    meta = None
    try:
        meta = json.loads(fmeta.read_text()) if fmeta.exists() and frows.exists() else None
    except Exception:
        meta = None
    if meta and meta.get("sig") != sig:
        log(f"  {sym}: the build's code or settings changed: pricing every day again")
        meta = None
    old_files = (meta or {}).get("files") or {}
    old_fps = (meta or {}).get("fps") or {}
    old_cols, old_colsets = (meta or {}).get("cols") or {}, (meta or {}).get("colsets") or []
    t0 = time.time()
    files = sorted((hist_dir(data_dir) / sym).glob("raw_*.parquet"))
    loaded, new_files, recs, seen = {}, {}, [], set()

    def read_file(f):
        for d in build_days(pd.read_parquet(f), sym):
            loaded.setdefault((f.name, d.date), d)
    for f in files:                                       # the days, in iter_days order (the first file of a date wins)
        st = f.stat()
        fp = [st.st_size, st.st_mtime_ns]
        old = old_files.get(f.name)
        if old and old.get("fp") == fp:
            fdays = [tuple(x) for x in old["days"]]
        else:
            n0 = len(loaded)
            read_file(f)
            fdays = [(d.date.isoformat(), _day_hash(d), int(np.sum(~np.isnan(d.spot)) // 5), _summary_json(day_summary(d)))
                     for (fn, _), d in list(loaded.items())[n0:] if fn == f.name]
        new_files[f.name] = {"fp": fp, "days": [list(x) for x in fdays]}
        for iso, h, nb, summ in fdays:
            if iso in seen:
                continue
            seen.add(iso)
            recs.append((iso, f, h, nb, summ))
    if not recs:
        return None
    dtab = day_table(data_dir, sym, rows=[_summary_back(x[4]) for x in recs]).set_index("date")
    if dtab.empty:
        return None
    reuse, rows, parts, fps, n_new = set(), [], [], {}, 0
    cols, colsets, cs_idx = {}, [], {}                    # each day's row keys in order (the table's column order)

    def keep_cols(iso, keys):
        t = tuple(keys)
        if t not in cs_idx:
            cs_idx[t] = len(colsets)
            colsets.append(list(t))
        cols[iso] = cs_idx[t]
    for di, (iso, f, h, nb, _summ) in enumerate(recs):
        if should_stop():
            raise _Stopped(parts + ([_part(rows, compact)] if rows else []))
        date = dt.date.fromisoformat(iso)
        r = dtab.loc[date] if date in dtab.index else None
        if nb < 10:                                       # no rows (as _day_rows)
            continue
        fp = _ctx_fp(h, nb, _day_ctx(date, nb, r, vmap, hw_maps, sym), tfd.get(date) or {})
        fps[iso] = fp
        if old_fps.get(iso) == fp and iso in old_cols:
            reuse.add(date)
            keep_cols(iso, old_colsets[old_cols[iso]])
            continue
        if (f.name, date) not in loaded:                  # an unchanged file, a changed context: read it again
            read_file(f)
        dr = _day_rows(loaded[(f.name, date)], r, sym, lot, stock, compact, vmap, tfd, hw_maps, pack_styles, stk, stk_on)
        keep_cols(iso, dict.fromkeys(k for row in dr for k in row))
        rows += dr
        n_new += 1
        if (n_new % 100) == 0:
            log(f"  {sym}: {n_new} days priced ({time.time() - t0:.0f}s)")
        if len(rows) >= BUILD_CHUNK:
            parts.append(_part(rows, compact))
            rows = []
    if rows:
        parts.append(_part(rows, compact))
    if reuse:
        old = pd.read_parquet(frows)
        old = old[old["date"].isin(reuse)]
        parts = [old] + parts
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    order = list(dict.fromkeys(k for x in recs if x[0] in cols for k in colsets[cols[x[0]]]))
    if len(out) and set(order) != set(out.columns):
        raise RuntimeError("the saved rows do not match their columns")   # (the caller then builds the symbol in full)
    if len(out):
        out = out[order]                                  # the same column order as a full build
    tmp = frows.with_name(frows.name + ".tmp")
    out.to_parquet(tmp, index=False)
    os.replace(tmp, frows)
    tmpm = fmeta.with_name(fmeta.name + ".tmp")
    tmpm.write_text(json.dumps({"sig": sig, "sym": sym, "made": time.time(), "files": new_files, "fps": fps,
                                "cols": cols, "colsets": colsets}))
    os.replace(tmpm, fmeta)
    log(f"{sym}: {len(recs)} days ready ({n_new} priced, {len(reuse)} kept, {time.time() - t0:.0f}s)")
    return [out] if len(out) else []


BUILD_CHUNK = 40_000


def _part(rows: list, compact: bool) -> pd.DataFrame:
    part = pd.DataFrame(rows)
    if compact:
        for c_ in part.columns:
            if part[c_].dtype == np.float64:
                part[c_] = part[c_].astype("float32")
    return part


def _file_exits(data_dir) -> list:
    """2.43: the exits this Lab's strategy files define (lab/packs.py), registered; [] when there are none."""
    try:
        from . import packs
        packs.activate(data_dir)
        return [k for k in packs.load_index(data_dir)["exits"] if k in PACK_STYLES and k not in STYLES]
    except Exception:
        return []


def _HW_SYMS() -> set:
    """Stocks used as index heavyweights (their 1-minute spot stays cached for the index builds)."""
    try:
        return {s for ix in ("NIFTY", "BANKNIFTY") for s in heavyweights(ix, dt.date.today())}
    except Exception:
        return set()


def _tf_days(data_dir, sym: str, keep: bool = False, log=print) -> dict:
    """2.47: the bigger-timeframe / multi-day facts of every day of `sym` (lab/tfacts.py), computed once over its whole
    history. {} when they can't be built (the facts are then unknown: rules using them don't fire on that symbol)."""
    try:
        sm = spot_map(data_dir, sym)
        out = TF.by_day(sm)
    except Exception as e:
        log(f"  timeframe facts for {sym} not built ({e})")
        out = {}
    if not keep:                                           # memory: the spot map of a stock is not needed again
        try:
            from .data import _SPOT_CACHE
            _SPOT_CACHE.pop(sym, None)
        except Exception:
            pass
    return out


def opt_facts(day, nb: int, prem) -> dict:
    """2.47: the at-the-money call / put chosen at a reference bar (OPT_REFS), its premium change since then at each
    later bar's close (%), and the ATM straddle (as % of price) vs its average so far today (%)."""
    out = {}
    for key, tod in OPT_REFS.items():
        ce, pe = np.full(nb, np.nan), np.full(nb, np.nan)
        r = tod // 5 - 1
        try:
            if r < nb:
                m_ref = 5 * r + 4
                k = day.atm(m_ref)
                c0, p0 = day.price(k, "CE", m_ref), day.price(k, "PE", m_ref)
                for i in range(r, nb):
                    m = 5 * i + 4
                    if c0 and c0 > 0.5:
                        ce[i] = (day.price(k, "CE", m) / c0 - 1) * 100
                    if p0 and p0 > 0.5:
                        pe[i] = (day.price(k, "PE", m) / p0 - 1) * 100
        except Exception:
            pass
        out[f"ce_m{key}"], out[f"pe_m{key}"] = ce, pe
    p = np.asarray(prem, float)
    with np.errstate(divide="ignore", invalid="ignore"):
        avg = pd.Series(p).expanding(min_periods=1).mean().to_numpy()
        out["strd_avg"] = (p / avg - 1) * 100
    return out


def _hw_ctx(index: str, day, hw_maps: dict, nb: int) -> dict | None:
    """Heavyweights' open, yesterday's close and 5-min closes on `day` (the build's ctx["hw"])."""
    import bisect
    w = heavyweights(index, day)
    stocks = {}
    for s, (m_, dates) in hw_maps.items():
        if s not in w or day not in m_:
            continue
        j = bisect.bisect_left(dates, day)
        if j == 0:
            continue
        sp, prev = m_[day], m_[dates[j - 1]]
        closes = [float(sp[5 * i + 4]) for i in range(nb)]
        stocks[s] = (float(sp[0]), float(prev[-1]), closes)
    return {"weights": w, "stocks": stocks} if stocks else None


def cache_path(data_dir) -> Path:
    return Path(data_dir) / "lab" / "factory_bars.parquet"


def load_or_build(data_dir, log=print, should_stop=lambda: False, rebuild=False) -> pd.DataFrame:
    f = cache_path(data_dir)
    hist = Path(data_dir) / "history"
    newest = max((p.stat().st_mtime for p in hist.glob("*/raw_*.parquet")), default=0)
    cached = None
    if f.exists() and not rebuild and f.stat().st_mtime >= newest:
        df = cached = pd.read_parquet(f)
        missing = [k for k in FEATURES if k not in df.columns]
        stk = strikes_cfg()                               # 2.57: strike choices priced in the table
        no_stk = [c for c in (f"pnl_{e}@{n}" for n in stk["choices"] for e in stk["exits"]) if c not in df.columns]
        if all("pnl_" + s in df.columns for s in list(STYLES) + _file_exits(data_dir)) and not missing and not no_stk:
            return _hw.lab_cut(df)                       # 3.58: research reads the recorded days only
        log(f"New facts to test ({', '.join(missing[:6])}{'…' if len(missing) > 6 else ''}): rebuilding the bar table once…"
            if missing else "New strike choices to test: rebuilding the bar table once…" if no_stk
            else "New exit styles to test: rebuilding the bar table once…")
    log("Building the bar table from the option history (once; later runs reuse it)…")
    df = build(data_dir, log=log, should_stop=should_stop)
    if df.empty and cached is not None:                  # 2.57: nothing to rebuild from: keep the saved table (new columns
        log("No option history to rebuild from: using the saved bar table (new strike / exit columns not priced)")
        return _hw.lab_cut(cached)                                   # are simply missing; rules needing them can't be scored)
    if not df.empty:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f.name + ".tmp")
        df.to_parquet(tmp, index=False)
        os.replace(tmp, f)
    return _hw.lab_cut(df)                               # 3.58: saved whole (the gun's table), read from the window


# ------------------------------------------------------------------ strategies
def sid(s: dict) -> str:
    core = {k: s[k] for k in ("dir", "conds", "win", "exit", "max_day", "syms")}
    if s.get("then"):                                    # 2.47: two-step entries only (older ids unchanged)
        core["then"] = s["then"]
    if s.get("strike"):                                  # 2.57: non-ATM strikes only (older ids unchanged)
        core["strike"] = s["strike"]
    key = json.dumps(core, sort_keys=True)
    return "S" + hashlib.sha1(key.encode()).hexdigest()[:8]


THEN_MAX = 12                # 2.47: a trigger may come up to 12 bars (1 hour) after its setup bar


def _cond_txt(conds) -> str:
    ops = {">": "above", "<": "below"}
    cs = []
    for feat, op, v in conds:
        name, unit = FEATURES.get(feat, (feat, ""))
        cs.append(f"{name} {ops.get(op, op)} {v:g}{unit if unit in ('%', '×', 'min', 'd', 'pts') else ''}")
    return " and ".join(cs)


def words(s: dict) -> str:
    """The rule in plain words."""
    ops = {">": "above", "<": "below"}
    cs = []
    for feat, op, v in s["conds"]:
        name, unit = FEATURES.get(feat, (feat, ""))
        cs.append(f"{name} {ops.get(op, op)} {v:g}{unit if unit in ('%', '×', 'min', 'd', 'pts') else ''}")
    hm = lambda t: (dt.datetime(2000, 1, 1, 9, 15) + dt.timedelta(minutes=t)).strftime("%H:%M")
    stw = ((strikes_cfg()["choices"].get(s.get("strike")) or {}).get("words") or s.get("strike")) if s.get("strike") else None
    side = ((f"Buy the call {stw}" if s["dir"] > 0 else f"Buy the put {stw}") if stw and s["dir"] else
            "Buy the ATM call" if s["dir"] > 0 else "Buy the ATM put" if s["dir"] < 0 else
            "Sell an iron fly (margin ~₹40-60K)" if s["exit"].startswith("fly") else "Sell the ATM straddle (needs ~₹1-2 lakh margin)")
    if s["dir"] and (PACK_STYLES.get(s["exit"]) or {}).get("sell"):                 # 2.44: directional option selling
        side = "Sell the ATM put (bullish view; margin ~₹1 lakh+)" if s["dir"] > 0 else "Sell the ATM call (bearish view; margin ~₹1 lakh+)"
    names = {"BANKNIFTY": "Bank Nifty", "NIFTY": "Nifty", STOCKS: "any F&O stock",
             EACH: "each index and each F&O stock (each on its own)"}
    then = (f"; then, within {s['then']['within']} bar{'s' if s['then']['within'] > 1 else ''} of that bar, enter when "
            + _cond_txt(s["then"]["conds"])) if s.get("then") else ""        # 2.47: two-step entries
    return (f"{side} on {' / '.join(names.get(x, x) for x in s['syms'])} "
            f"between {hm(s['win'][0])} and {hm(s['win'][1])} when " + " and ".join(cs) + then +
            f". Exit {exit_words(s['exit'])}. Max {s['max_day']} trade{'s' if s['max_day'] > 1 else ''} a day, none after a loss.")


def validate(s: dict, extra_exits=()) -> dict | None:
    """Clean a strategy coming from outside (ebook / Claude / strategy file); None if it can't be tested.
    extra_exits: exit keys a strategy file being checked defines (lab/packs.py), not registered yet."""
    try:
        conds = [[str(f), str(o), float(v)] for f, o, v in s.get("conds", [])]
        if not conds or len(conds) > 4 or any(f not in FEATURES or o not in (">", "<") for f, o, _ in conds):
            return None
        d0 = int(s.get("dir", 1))
        d = 1 if d0 > 0 else -1 if d0 < 0 else 0
        w = [int(s.get("win", [15, 330])[0]), int(s.get("win", [15, 330])[1])]
        early = bool(s.get("early")) and str(s.get("source") or "").startswith("pack:")    # 2.43: file rules only
        w = [max(EARLY_ENTRY_TOD if early else FIRST_ENTRY_TOD, min(w)), min(LAST_ENTRY_TOD, max(w))]
        ex = s.get("exit")
        if d == 0:
            ex = ex if ex in SELL_EXITS else "ss25"
            w = [max(SELL_FIRST_TOD, min(int(x) for x in s.get("win", [5, 330]))), w[1]]
        elif (ex in PACK_STYLES or ex in extra_exits) and not str(s.get("source") or "").startswith("pack:"):
            ex = "std"                                   # file exits belong to file rules (the search never picks them)
        else:
            ex = ex if ex in EXITS or ex in STYLES or ex in PACK_STYLES or ex in extra_exits else "std"
        syms = [x for x in (s.get("syms") or ["NIFTY", "BANKNIFTY"]) if x in UNDERLYINGS or x in (STOCKS, EACH)] or ["NIFTY", "BANKNIFTY"]
        if EACH in syms:
            syms = [EACH]                                  # 2.50: EACH already covers every symbol
        if d == 0:
            syms = [x for x in syms if x in ("NIFTY", "BANKNIFTY")] or ["NIFTY", "BANKNIFTY"]
        out = {"dir": d, "conds": conds, "win": w, "exit": ex, "max_day": 2 if int(s.get("max_day", 1)) > 1 else 1,
               "syms": sorted(syms), "source": str(s.get("source") or "manual")[:80], "note": str(s.get("note") or "")[:300]}
        if early and d != 0 and w[0] < FIRST_ENTRY_TOD:
            out["early"] = True
        for k in ("pack", "pack_v", "name"):              # 2.43: which strategy file and strategy it came from
            if s.get(k) is not None and str(s.get("source") or "").startswith("pack:"):
                out[k] = s[k] if k == "pack_v" and isinstance(s[k], int) else str(s[k])[:80]
        th = s.get("then")
        if th and d != 0:                                  # 2.47: setup bar (conds), then a trigger bar (then.conds)
            tc = [[str(f), str(o), float(v)] for f, o, v in th.get("conds", [])]
            if not tc or len(tc) > 3 or any(f not in FEATURES or o not in (">", "<") or not math.isfinite(v) for f, o, v in tc):
                return None
            out["then"] = {"conds": tc, "within": int(min(THEN_MAX, max(1, int(th.get("within") or 1))))}
        stc = s.get("strike")                              # 2.57: a non-ATM strike (rules/strikes.json); unknown = ATM
        if stc and stc != "atm" and d != 0 and stc in strikes_cfg()["choices"]:
            out["strike"] = str(stc)
        out["id"] = sid(out)
        return out
    except Exception:
        return None


class Book:
    """The bar table split into train / validation / holdout by date, with fast rule evaluation."""

    def __init__(self, df: pd.DataFrame, cuts=(0.6, 0.8), feats: list | None = None):
        self.df = df.reset_index(drop=True)
        dates = np.array(sorted(df["date"].unique()))
        self.dates = dates
        a, b = int(len(dates) * cuts[0]), int(len(dates) * cuts[1])
        self.split_dates = {"train": (dates[0], dates[a - 1]), "valid": (dates[a], dates[b - 1]), "hold": (dates[b], dates[-1])}
        di = {d: i for i, d in enumerate(dates)}
        self.dix = df["date"].map(di).to_numpy()
        self.part = np.where(self.dix < a, 0, np.where(self.dix < b, 1, 2))
        # a bar table from before a fact existed: that fact is unknown (NaN), so rules using it simply can't fire there
        # 2.73: feats = only these facts (a lean table for one job, e.g. the situation picker); default every fact
        self.cols = {c: (df[c].to_numpy() if c in df else np.full(len(df), np.nan))
                     for c in (list(feats) if feats is not None else list(FEATURES)) + ["dir", "sym"]}
        self.pnl = {r: df["pnl_" + r].to_numpy(dtype=float) for r in all_exits() if "pnl_" + r in df}
        self.pnl.update({c[4:]: df[c].to_numpy(dtype=float) for c in df.columns if c.startswith("pnl_") and "@" in c})
        self.strike_choices = sorted({c.split("@", 1)[1] for c in self.pnl if "@" in c})     # 2.57
        self.symcode = df["sym"].to_numpy()
        self.prem = df["premium"].to_numpy(dtype=float) if "premium" in df else np.zeros(len(df))
        names = sorted(set(self.symcode))
        self.n_sym = max(1, len(names))
        code = {n: i for i, n in enumerate(names)}
        self.symi = np.array([code[x] for x in self.symcode], dtype=np.int64)
        self.stock_syms = [n for n in names if n not in INDEX_SYMS]
        self.is_stock = np.isin(self.symcode, self.stock_syms)
        self.sym_choices = [["NIFTY"], ["BANKNIFTY"], ["BANKNIFTY", "NIFTY"]] + ([[STOCKS], [STOCKS], [STOCKS]] if self.stock_syms else [])
        self.n_days = {0: a, 1: b - a, 2: len(dates) - b}

    def quantiles(self, feat, part=0):
        early = (self.cols["dir"] != 0) & (self.cols["tod"] < FIRST_ENTRY_TOD)     # 2.43: the 09:25 buy rows (file rules only)
        x = self.cols[feat][(self.part == part) & ~early]
        x = x[~np.isnan(x)]
        return np.unique(np.round(np.quantile(x, [0.1, 0.25, 0.5, 0.75, 0.9]), 3)) if len(x) else np.array([])

    def _then_ok(self, s: dict, sm) -> np.ndarray:
        """2.47: rows whose trigger conditions hold and whose setup conditions held on one of the `within` bars before,
        same day, symbol and direction. The setup bar may be before the time window; the entry bar is inside it."""
        dmask = self.cols["dir"] == s["dir"]
        ms = dmask & sm
        for feat, op, v in s["conds"]:
            x = self.cols[feat]
            ms &= (x > v) if op == ">" else (x < v)
        mt = dmask & sm
        for feat, op, v in s["then"]["conds"]:
            x = self.cols[feat]
            mt &= (x > v) if op == ">" else (x < v)
        bar = np.round(self.cols["tod"] / 5).astype(np.int64)
        code = (self.dix.astype(np.int64) * (self.n_sym + 1) + self.symi) * 512 + bar
        setups = np.unique(code[ms])
        ok = np.zeros(len(mt), bool)
        ti = np.nonzero(mt)[0]
        for k in range(1, int(s["then"]["within"]) + 1):
            ok[ti] |= np.isin(code[ti] - k, setups, assume_unique=False)
        return ok

    def trades(self, s: dict, part: int | None = None, max_premium: float | None = None) -> pd.DataFrame:
        m = (self.cols["dir"] == s["dir"]) & (self.cols["tod"] >= s["win"][0]) & (self.cols["tod"] <= s["win"][1])
        sm = np.isin(self.symcode, s["syms"])
        if STOCKS in s["syms"]:
            sm |= self.is_stock
        if EACH in s["syms"]:                               # 2.50: every symbol the Lab has, each its own slot
            sm = np.ones(len(self.symcode), bool)
        m &= sm
        if part is not None:
            m &= self.part == part
        if max_premium:                                     # only options whose lot the account can pay for
            m &= self.prem <= max_premium
        if s.get("then"):                                  # 2.47: enter on a trigger bar after a setup bar
            m &= self._then_ok(s, sm)
        else:
            for feat, op, v in s["conds"]:
                x = self.cols[feat]
                m &= (x > v) if op == ">" else (x < v)
        idx = np.nonzero(m)[0]
        key = pnl_key(s)                                    # 2.57: exit@strike for a non-ATM strike
        if key not in self.pnl:
            return pd.DataFrame(columns=["day", "sym", "tod", "pnl", "part"])
        pnl = self.pnl[key][idx]
        ok = ~np.isnan(pnl)
        idx, pnl = idx[ok], pnl[ok]
        if not len(idx):
            return pd.DataFrame(columns=["day", "sym", "tod", "pnl", "part"])
        grp = self.symi[idx]
        if STOCKS in s["syms"]:                             # all stocks share one slot: a ₹40K account holds one trade at a time
            grp = np.where(self.is_stock[idx], self.n_sym, grp)
        key = self.dix[idx] * (self.n_sym + 1) + grp
        tod = self.cols["tod"][idx]

        def firsts(ix):                                     # earliest signal of each key (ties: first row)
            o = ix[np.lexsort((tod[ix], key[ix]))]
            _, f = np.unique(key[o], return_index=True)
            return o[f]
        first = firsts(np.arange(len(idx)))
        take = list(first)
        if s["max_day"] > 1:                                # a second trade only after a winning first, once it is over
            gap = max(30, hold_of(s["exit"]))
            won = {key[j]: tod[j] + gap for j in first if pnl[j] > 0}
            if won:
                k_after = np.array([won.get(k, np.inf) for k in key])
                cand = np.nonzero(tod >= k_after)[0]
                if len(cand):
                    take += list(firsts(cand))
        take = np.array(sorted(take), int)
        j = idx[take]
        return pd.DataFrame({"day": self.dix[j], "sym": self.symcode[j], "tod": self.cols["tod"][j], "pnl": pnl[take], "part": self.part[j]})


def by_sym(t: pd.DataFrame) -> dict:
    """2.49 (Lab page): per symbol, [[trades, total ₹] train, [..] validation, [..] holdout]. Same trades as the
    rule's own results (nothing re-run), only split by symbol."""
    if t is None or not len(t):
        return {}
    g = t.groupby([t["sym"].astype(str), t["part"].astype(int)])["pnl"].agg(["count", "sum"])
    out: dict = {}
    for (sym, part), r in g.iterrows():
        row = out.setdefault(sym, [[0, 0.0], [0, 0.0], [0, 0.0]])
        if 0 <= part <= 2:
            row[part] = [int(r["count"]), round(float(r["sum"]), 0)]
    return out


def stats(t: pd.DataFrame, n_days: int) -> dict:
    if t is None or not len(t):
        return {"n": 0}
    x = t["pnl"].to_numpy()
    n = len(x)
    win, loss = x[x > 0].sum(), -x[x < 0].sum()
    sd = x.std(ddof=1) if n > 2 else 0
    daily = t.groupby("day")["pnl"].sum()
    eq = daily.cumsum()
    dd = float((eq - eq.cummax()).min()) if len(eq) else 0.0
    return {"n": int(n), "avg": round(float(x.mean()), 1), "total": round(float(x.sum()), 0), "win_pct": round(float((x > 0).mean() * 100), 1),
            "pf": round(float(win / loss), 2) if loss else 99.0, "t": round(float(x.mean() / (sd / math.sqrt(n))), 2) if sd > 0 else 0.0,
            "days": int(len(daily)), "green_pct": round(float((daily > 0).mean() * 100), 1), "worst_day": round(float(daily.min()), 0),
            "best_day": round(float(daily.max()), 0), "max_dd": round(dd, 0), "per_day": round(float(x.sum() / max(1, n_days)), 1)}


PASS = {"train": dict(n=30, pf=1.15, t=2.0), "valid": dict(n=10, pf=1.05, t=1.0), "hold": dict(n=10, pf=1.0, t=0.0)}
P_LUCK = 0.023 * 0.16 * 0.5          # chance a rule with no edge passes all three (normal approximation, before costs)


def passes(st: dict, rule: dict) -> bool:
    return st.get("n", 0) >= rule["n"] and st.get("avg", 0) > 0 and st.get("pf", 0) >= rule["pf"] and st.get("t", 0) >= rule["t"]


def score(book: Book, s: dict) -> dict:
    tr = book.trades(s)
    out = {"id": s["id"], "rule": words(s), **{k: s[k] for k in ("dir", "conds", "win", "exit", "max_day", "syms")},
           "source": s.get("source", "generated"), "note": s.get("note", "")}
    out.update({k: s[k] for k in ("early", "pack", "pack_v", "name", "then", "strike") if k in s})   # 2.43 / 2.47 / 2.57 strike
    for p, name in ((0, "train"), (1, "valid"), (2, "hold")):
        out[name] = stats(tr[tr["part"] == p], book.n_days[p])
    if not passes(out["train"], PASS["train"]):
        out["stage"] = "failed train"
    elif not passes(out["valid"], PASS["valid"]):
        out["stage"] = "failed validation"
    elif not passes(out["hold"], PASS["hold"]):
        out["stage"] = "failed holdout"
    else:
        out["stage"] = "promoted"
    t = out["hold"].get("t") or 0
    out["evidence"] = "strong" if t >= 2 else "moderate" if t >= 1 else "weak"
    if out["stage"] != "failed train" or s.get("pack") or out["source"] != "generated":
        out["by_sym"] = by_sym(tr)      # 2.49: every stock / index the rule traded (saved apart: factory_sym.json)
    return out


# ------------------------------------------------------------------ ₹40K: what a small account can actually trade
SMALL_CAPITAL = 40000
SMALL_LOT_MAX = 10000          # the same "fits ₹40K" line the live alerts use (option lot ≤ ₹10K)


def equity40(t: pd.DataFrame, capital=SMALL_CAPITAL) -> dict:
    """Day-by-day account from ₹40K: end, worst day, deepest fall, months to double, and whether it ever lost half."""
    if t is None or not len(t):
        return {"n": 0}
    daily = t.groupby("day")["pnl"].sum()
    eq = capital + daily.cumsum()
    dd = float((eq - eq.cummax()).min())
    avg = float(daily.mean())
    return {"n": int(len(t)), "days": int(len(daily)), "end": round(float(eq.iloc[-1])), "ret_pct": round(float(eq.iloc[-1] / capital - 1) * 100, 1),
            "avg_day": round(avg), "per_month": round(avg * 21), "worst_day": round(float(daily.min())),
            "max_dd": round(dd), "max_dd_pct": round(dd / capital * 100, 1), "green_pct": round(float((daily > 0).mean() * 100), 1),
            "lost_half": bool(eq.min() <= capital / 2)}


def plan40(book: Book, rules: list, top=8) -> dict:
    """Ways to start with ₹40K: option-buying rules re-tested only on trades whose lot costs ≤ ₹10K, chosen on the
    VALIDATION period and judged on the HOLDOUT (choosing on holdout would flatter them)."""
    out = []
    for r in rules:
        if r.get("dir") == 0 or r.get("stage") in ("failed train", "duplicate"):
            continue
        tr = book.trades(r, max_premium=SMALL_LOT_MAX)
        if not len(tr):
            continue
        v, h = tr[tr["part"] == 1], tr[tr["part"] == 2]
        sv = stats(v, book.n_days[1])
        if sv.get("n", 0) < 10 or (sv.get("avg") or 0) <= 0:
            continue
        out.append({"id": r["id"], "rule": r["rule"], "exit": r["exit"], "syms": r["syms"], "stocks": STOCKS in r["syms"],
                    "valid": sv, "hold": stats(h, book.n_days[2]), "acct": equity40(h)})
    out.sort(key=lambda x: (-(x["valid"].get("t") or 0), len(x["rule"])))
    seen, uniq = set(), []
    for x in out:                                         # the same trades under different wording count once
        sig = (x["valid"].get("n"), x["valid"].get("total"), x["hold"].get("n"), x["hold"].get("total"))
        if sig not in seen:
            seen.add(sig)
            uniq.append(x)
    out = uniq
    ok = [x for x in out if x["hold"].get("n", 0) >= 10 and (x["hold"].get("avg") or 0) > 0]
    return {"capital": SMALL_CAPITAL, "lot_max": SMALL_LOT_MAX, "candidates": len(out), "held_up": len(ok),
            "best": out[:top], "verdict": (f"{len(ok)} of the {len(out)} rules that made money on validation also made money on "
                                           f"the holdout with lots ≤ ₹{SMALL_LOT_MAX:,}." if out else
                                           "No option-buying rule that fits ₹40K made money on validation yet.")}


def exit_board(book: Book, rules: list, top=40) -> dict:
    """Which way of exiting works best: (1) every possible entry (random entries) per exit, (2) the best rules re-run with
    each exit, the exit picked on VALIDATION and checked on HOLDOUT. Chart-level styles are challengers to the % exits."""
    ex = [e for e in BUY_EXITS if e in book.pnl]
    buy = book.cols["dir"] != 0
    base = {}
    for e in ex:
        x = book.pnl[e][buy & (book.part == 2)]
        x = x[~np.isnan(x)]
        base[e] = {"avg": round(float(x.mean()), 1) if len(x) else None, "win_pct": round(float((x > 0).mean() * 100), 1) if len(x) else None}
    cand = sorted((r for r in rules if r.get("dir") != 0 and r.get("stage") != "duplicate"),
                  key=lambda r: -(r.get("valid", {}).get("t") or -9))[:top]
    tally = {e: {"valid_sum": 0.0, "hold_sum": 0.0, "n": 0, "best_on_valid": 0} for e in ex}
    for r in cand:
        res = {}
        for e in ex:
            tr = book.trades({**r, "exit": e})
            v, h = tr[tr["part"] == 1]["pnl"], tr[tr["part"] == 2]["pnl"]
            res[e] = (float(v.mean()) if len(v) else np.nan, float(h.mean()) if len(h) else np.nan)
        good = {e: x for e, x in res.items() if np.isfinite(x[0])}
        if not good:
            continue
        best = max(good, key=lambda e: good[e][0])
        tally[best]["best_on_valid"] += 1
        for e, (va, ho) in good.items():
            if np.isfinite(ho):
                tally[e]["valid_sum"] += va
                tally[e]["hold_sum"] += ho
                tally[e]["n"] += 1
    board = [{"exit": e, "words": EXIT_WORDS.get(e, e), "kind": "chart level" if e in STYLES else "premium %",
              "who": STYLES[e]["who"] if e in STYLES else "current", "random_hold": base[e],
              "rules_valid_avg": round(t["valid_sum"] / t["n"], 1) if t["n"] else None,
              "rules_hold_avg": round(t["hold_sum"] / t["n"], 1) if t["n"] else None, "best_on_valid": t["best_on_valid"]}
             for e, t in tally.items()]
    board.sort(key=lambda b: -(b["rules_valid_avg"] if b["rules_valid_avg"] is not None else -1e9))
    styles = [b for b in board if b["exit"] in STYLES and b["rules_valid_avg"] is not None]
    champ = [b for b in board if b["exit"] in EXITS and b["rules_valid_avg"] is not None]
    # the style shown on alerts: best worst-case over the two periods it wasn't fitted on (robust, not the luckiest)
    best_style = max(styles, key=lambda b: min(b["rules_valid_avg"], b["rules_hold_avg"] if b["rules_hold_avg"] is not None else -1e9))["exit"] \
        if styles else "atr2r"
    beats = bool(styles and champ and styles[0]["rules_valid_avg"] > champ[0]["rules_valid_avg"]
                 and (styles[0]["rules_hold_avg"] or -1e9) > (champ[0]["rules_hold_avg"] or -1e9))
    return {"board": board, "rules_compared": len(cand), "best_style": best_style, "style_beats_current": beats}


# ------------------------------------------------------------------ search
def random_rule(book: Book, rng: random.Random) -> dict:
    feats = [f for f in FEATURES if f not in ("tod",)]
    conds = []
    for feat in rng.sample(feats, rng.choice([1, 2, 2, 3])):
        q = book.quantiles(feat)
        if not len(q):
            continue
        conds.append([feat, rng.choice([">", "<"]), float(rng.choice(list(q)))])
    if not conds:
        conds = [["ret_b3", ">", 0.1]]
    d = rng.choice([1, -1, 1, -1, 0]) if "ss25" in book.pnl else rng.choice([1, -1])
    win = list(rng.choice(WINDOWS + ([(5, 20), (5, 75), (75, 120)] if d == 0 else [])))
    s = {"dir": d, "conds": conds, "win": win, "exit": rng.choice(list(SELL_EXITS) if d == 0 else [e for e in BUY_EXITS if e in book.pnl]),
         "max_day": rng.choice([1, 1, 2]), "syms": rng.choice(book.sym_choices), "source": "generated"}
    if d == 0:
        s["syms"] = rng.choice(book.sym_choices[:3])
    _maybe_strike(book, s, rng)
    s["id"] = sid(s)
    return s


def _maybe_strike(book: Book, s: dict, rng: random.Random, force: bool = False):
    """2.57: sometimes try a non-ATM strike on a buy rule (only where the bar table priced it: indices, some exits)."""
    ch = getattr(book, "strike_choices", None) or []
    if s["dir"] == 0 or not ch:
        return
    if not force and rng.random() >= strikes_cfg()["share"]:
        return
    st = rng.choice(ch)
    exits = [e for e in BUY_EXITS if f"{e}@{st}" in book.pnl]
    if not exits:
        return
    s["strike"] = st
    if s["exit"] not in exits:
        s["exit"] = rng.choice(exits)
    if STOCKS in s["syms"] or EACH in s["syms"]:
        s["syms"] = rng.choice(book.sym_choices[:3])


def mutate(book: Book, s: dict, rng: random.Random) -> dict:
    m = json.loads(json.dumps({k: s[k] for k in ("dir", "conds", "win", "exit", "max_day", "syms")}))
    if s.get("strike"):
        m["strike"] = s["strike"]
    what = rng.choice(["thr", "thr", "exit", "win", "add", "drop", "syms", "strike"])
    if what == "thr" and m["conds"]:
        c = rng.choice(m["conds"])
        q = list(book.quantiles(c[0]))
        if q:
            c[2] = float(rng.choice(q))
    elif what == "exit":
        m["exit"] = rng.choice(list(SELL_EXITS) if m["dir"] == 0 else [e for e in BUY_EXITS if e in book.pnl])
    elif what == "win":
        m["win"] = list(rng.choice(WINDOWS))
    elif what == "add" and len(m["conds"]) < 3:
        feat = rng.choice([f for f in FEATURES if f not in [c[0] for c in m["conds"]] and f != "tod"])
        q = list(book.quantiles(feat))
        if q:
            m["conds"].append([feat, rng.choice([">", "<"]), float(rng.choice(q))])
    elif what == "drop" and len(m["conds"]) > 1:
        m["conds"].pop(rng.randrange(len(m["conds"])))
    elif what == "syms":
        m["syms"] = rng.choice(book.sym_choices[:3] if m["dir"] == 0 else book.sym_choices)
    elif what == "strike":                             # 2.57: the same idea on another strike (or back to ATM)
        if m.get("strike") and rng.random() < 0.5:
            m.pop("strike")
        else:
            _maybe_strike(book, m, rng, force=True)
    if m.get("strike") and f"{m['exit']}@{m['strike']}" not in book.pnl:
        m.pop("strike")                                  # that exit is not priced on other strikes: back to ATM
    if m.get("strike") and (STOCKS in m["syms"] or EACH in m["syms"]):
        m["syms"] = rng.choice(book.sym_choices[:3])
    m["source"] = s.get("source", "generated") if s.get("source", "").startswith(("ebook", "claude")) else "mutation"
    m["note"] = s.get("note", "")
    m["id"] = sid(m)
    return m


def quick_train(book: Book, s: dict) -> dict:
    return stats(book.trades(s, part=0), book.n_days[0])


def search(book: Book, n_random=2000, n_mutate=1000, seeds: list | None = None, log=print, should_stop=lambda: False,
           seed=None, tried: set | None = None) -> tuple[list, int]:
    """Random rules + mutations of the best on TRAIN only; returns (rules passing train, number tried)."""
    rng = random.Random(seed)
    tried = tried if tried is not None else set()
    scored = []
    def test(s):
        if s["id"] in tried:
            return
        tried.add(s["id"])
        st = quick_train(book, s)
        scored.append((s, st))
    for s in seeds or []:
        test(s)
    t0 = time.time()
    for i in range(n_random):
        if should_stop():
            break
        test(random_rule(book, rng))
        if (i + 1) % 500 == 0:
            log(f"  random rules: {i + 1}/{n_random} ({time.time() - t0:.0f}s)")
    good = sorted([x for x in scored if x[1].get("n", 0) >= 20], key=lambda x: -(x[1].get("t") or 0))[:60]
    for i in range(n_mutate):
        if should_stop() or not good:
            break
        parent = rng.choice(good)[0]
        test(mutate(book, parent, rng))
        if (i + 1) % 250 == 0:
            good = sorted([x for x in scored if x[1].get("n", 0) >= 20], key=lambda x: -(x[1].get("t") or 0))[:60]
    passed = [s for s, st in scored if passes(st, PASS["train"])]
    return passed, len(scored)


# ------------------------------------------------------------------ the run
def lab_file(data_dir) -> Path:
    return Path(data_dir) / "lab" / "factory.json"


def load(data_dir) -> dict:
    f = lab_file(data_dir)
    if f.exists():
        try:
            return json.loads(f.read_text())
        except Exception:
            pass
    return {"tried_total": 0, "runs": [], "rules": {}, "ideas": []}


def sym_file(data_dir) -> Path:
    return Path(data_dir) / "lab" / "factory_sym.json"


def load_by_sym(data_dir) -> dict:
    """2.49: rule id -> per-symbol results (see by_sym), kept apart so factory.json stays small."""
    f = sym_file(data_dir)
    try:
        return json.loads(f.read_text()) if f.exists() else {}
    except Exception:
        return {}


def save(data_dir, st: dict):
    """Atomic: a crash or power cut mid-write leaves the previous results intact. 2.49: each rule's per-symbol results
    go to factory_sym.json (kept for rules not re-scored this time)."""
    f = lab_file(data_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    syms = {k: r["by_sym"] for k, r in (st.get("rules") or {}).items() if isinstance(r, dict) and "by_sym" in r}
    if syms:
        try:
            have = load_by_sym(data_dir)
            have = {k: v for k, v in have.items() if k in (st.get("rules") or {})}
            have.update(syms)
            sf = sym_file(data_dir)
            t2 = sf.with_name(sf.name + ".tmp")
            t2.write_text(json.dumps(have, separators=(",", ":")))
            os.replace(t2, sf)
        except Exception:
            pass
    out = {**st, "rules": {k: ({kk: vv for kk, vv in r.items() if kk != "by_sym"} if isinstance(r, dict) else r)
                           for k, r in (st.get("rules") or {}).items()}} if syms else st
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(out, default=str))
    os.replace(tmp, f)


_RUN_LOCKS: dict = {}
_RUN_LOCKS_GUARD = threading.Lock()


def run(data_dir, n_random=2000, n_mutate=1000, log=print, should_stop=lambda: False, extra: list | None = None) -> dict:
    """One research round. Only one round per Lab folder at a time (a manual run and the nightly run can't overwrite
    each other's results): a second request waits for the first to finish, then runs on its results."""
    key = str(Path(data_dir).resolve())
    with _RUN_LOCKS_GUARD:
        lk = _RUN_LOCKS.setdefault(key, threading.Lock())
    if not lk.acquire(blocking=False):
        log("Another Strategy Lab run is in progress on this data: waiting for it to finish…")
        while not lk.acquire(timeout=5):
            if should_stop():
                raise RuntimeError("Stopped while waiting for the other Strategy Lab run.")
    try:
        return _run(data_dir, n_random, n_mutate, log, should_stop, extra)
    finally:
        lk.release()


def _run(data_dir, n_random=2000, n_mutate=1000, log=print, should_stop=lambda: False, extra: list | None = None) -> dict:
    """One research round: (re)score known rules on all periods, search new ones, keep the honest tally."""
    t0 = time.time()
    try:                                                  # 2.43: strategy files: their exits first, then untested rules
        from . import packs
        q = packs.queue(data_dir)
        if q.get("queued"):
            log(f"{q['queued']} untested strategy-file rules queued")
    except Exception as e:
        log(f"Strategy files not queued ({e})")
    fused = 0
    try:                                                  # 2.46: fusions of the best named strategies (train days only)
        from . import fusions
        q = fusions.queue(data_dir)
        fused = int(q.get("queued") or 0)
        if fused:
            log(f"{fused} new fusions queued (pairs of the best library / book / file strategies on train days)")
    except Exception as e:
        log(f"Fusions not queued ({e})")
    df = load_or_build(data_dir, log=log, should_stop=should_stop)
    if df.empty:
        raise RuntimeError("No 1-minute option history yet: download it on the Strategy desk first.")
    book = Book(df)
    st = load(data_dir)                                   # (fusions, like every queued idea, count as tried in search())
    known = st.get("rules", {})
    seeds = [validate(x) for x in (extra or [])] + [validate({**r, "source": r.get("source")}) for r in st.get("ideas", [])]
    seeds = [s for s in seeds if s]
    tried = set(known)
    log(f"Testing on {len(book.dates)} days: train {book.split_dates['train'][0]} → {book.split_dates['train'][1]}, "
        f"validation → {book.split_dates['valid'][1]}, holdout → {book.split_dates['hold'][1]}")
    passed, n = search(book, n_random, n_mutate, seeds=seeds, log=log, should_stop=should_stop, tried=tried)
    st["tried_total"] = int(st.get("tried_total", 0)) + n
    log(f"Tried {n:,} new rules ({st['tried_total']:,} in total); {len(passed)} pass the TRAIN bar; checking them on later periods…")
    for s in passed:
        known[s["id"]] = score(book, s)
    # outside ideas are always kept with their result, even when they fail (so you see what the book claimed)
    for s in seeds:
        if s["id"] not in known:
            known[s["id"]] = score(book, s)
    for k in list(known):                                 # rescore everything on the current data
        r = known[k]
        if r.get("exit") not in EXITS and r.get("exit") not in STYLES and r.get("exit") not in SELL_EXITS \
                and r.get("exit") not in PACK_STYLES:
            continue                                      # an exit this code doesn't know: keep its last result as it was
        s = validate({**r, "source": r.get("source")}) or r
        known[k] = {**score(book, {**s, "id": k}), "live": r.get("live"), "found": r.get("found") or dt.date.today().isoformat()}
    # the same trades under different wording count once: keep the simplest rule of each identical result
    sig = {}
    for k, v in sorted(known.items(), key=lambda kv: len(kv[1]["conds"])):
        if v["stage"] != "promoted":
            continue
        key = json.dumps([v[p].get(x) for p in ("train", "valid", "hold") for x in ("n", "total")])
        if key in sig:
            v["stage"], v["dup_of"] = "duplicate", sig[key]
        else:
            sig[key] = k
    # keep the file small: everything promoted / from outside, plus the 300 best others by validation result
    keep = {k: v for k, v in known.items() if v["stage"] == "promoted" or not v["source"] in ("generated", "mutation")}
    rest = sorted((v for k, v in known.items() if k not in keep), key=lambda v: -(v["valid"].get("t") or -9))[:300]
    keep.update({v["id"]: v for v in rest})
    st["rules"] = keep
    st["ideas"] = []
    prom = [v for v in keep.values() if v["stage"] == "promoted"]
    run_rec = {"at": dt.datetime.now().isoformat(timespec="seconds"), "tried": n, "train_pass": len(passed),
               "promoted": len(prom), "luck_expected": round(st["tried_total"] * P_LUCK, 1), "secs": round(time.time() - t0)}
    st["runs"] = (st.get("runs", []) + [run_rec])[-50:]
    st["period"] = {k: [str(a), str(b)] for k, (a, b) in book.split_dates.items()}
    try:
        st["exit_board"] = exit_board(book, list(keep.values()))
        st["plan40"] = plan40(book, list(keep.values()))
        log(f"Exits: best chart-level style {st['exit_board']['best_style']} "
            f"({'beats' if st['exit_board']['style_beats_current'] else 'does not beat'} the current % exits on validation + holdout). "
            f"₹40K: {st['plan40']['verdict']}")
    except Exception as e:
        log(f"Exit board / ₹40K report failed: {e}")
    st["n_days"] = len(book.dates)
    st["updated"] = run_rec["at"]
    save(data_dir, st)
    log(f"Done: {len(prom)} rules promoted (passed train, validation and holdout). By pure luck about "
        f"{run_rec['luck_expected']} of {st['tried_total']:,} tried would pass. ({run_rec['secs']}s)")
    return st


def view(data_dir) -> dict:
    st = load(data_dir)
    rules = sorted(st.get("rules", {}).values(), key=lambda r: (r["stage"] != "promoted", -(r["hold"].get("t") or -9)))
    by = {}
    for r in rules:
        by[r["stage"]] = by.get(r["stage"], 0) + 1
    order = {"promoted": 0, "failed holdout": 1, "failed validation": 2, "failed train": 3, "duplicate": 4}
    lib = {}
    for r in st.get("rules", {}).values():
        src = str(r.get("source", ""))
        if not src.startswith(("library:", "book:")):
            continue
        name = src.split(":", 1)[1] + (" (book)" if src.startswith("book:") else "")
        cur = lib.get(name)
        key = (order.get(r["stage"], 9), -(r["hold"].get("avg") or -1e9) if r["stage"] == "promoted" else -(r["train"].get("t") or -9))
        if cur is None or key < cur["_k"]:
            lib[name] = {"_k": key, "best": r, "n_rules": 0}
        lib[name]["n_rules"] = lib[name].get("n_rules", 0) + 1
    library = sorted(({"name": k, "n_rules": v["n_rules"], "best": v["best"]} for k, v in lib.items()),
                     key=lambda x: (order.get(x["best"]["stage"], 9), -(x["best"]["hold"].get("avg") or -1e9)))
    for r in rules:
        r["is_live"] = is_live(r)
    return {"updated": st.get("updated"), "tried_total": st.get("tried_total", 0), "library": library, "luck_expected": round(st.get("tried_total", 0) * P_LUCK, 1),
            "period": st.get("period"), "n_days": st.get("n_days"), "runs": st.get("runs", [])[-10:], "by_stage": by,
            "rules": rules[:120], "features": {k: v[0] for k, v in FEATURES.items()}, "exits": EXIT_WORDS,
            "pending_ideas": len(st.get("ideas", [])), "exit_board": st.get("exit_board"), "plan40": st.get("plan40")}


IDEA_QUEUE = 2000          # ideas waiting for the next research run (the library + books are about 700)


def add_ideas(data_dir, ideas: list, source: str) -> dict:
    """Queue strategies from an ebook or Claude; they are tested on the next run (train/validation/holdout as usual)."""
    st = load(data_dir)
    ok, bad, same = [], 0, 0
    queued = {x.get("id") for x in st.get("ideas", [])}
    for x in ideas:
        v = validate({**x, "source": x.get("source") or source})
        if not v:
            bad += 1
        elif v["id"] in queued:
            same += 1                                    # already waiting for the next run
        else:
            queued.add(v["id"])
            ok.append(v)
    st["ideas"] = (st.get("ideas", []) + ok)[-IDEA_QUEUE:]
    save(data_dir, st)
    return {"queued": len(ok), "rejected": bad, "already_queued": same}


def queue_untested(data_dir, ideas: list, source: str) -> dict:
    """Queue only the ideas this Lab has never tested (same rule id = same rule), e.g. the library and book setups
    before every run, so new library entries are tested in the Lab without a button press."""
    known = set(load(data_dir).get("rules", {}))
    fresh = []
    for x in ideas:
        v = validate({**x, "source": x.get("source") or source})
        if v and v["id"] not in known:
            fresh.append(x)
    return {**add_ideas(data_dir, fresh, source), "already_tested": len(ideas) - len(fresh)}


def is_live(r: dict) -> bool:
    """Promoted rules trade on paper when their holdout evidence is moderate or strong, or when you switched them on.
    2.43: strategy-file rules never go live by themselves (test bench + Lab only until you say so)."""
    if r.get("stage") != "promoted" or r.get("live") == "off":
        return False
    if str(r.get("source", "")).startswith("pack:"):
        return False
    if str(r.get("source", "")).startswith("fusion:"):              # 2.46: only when you switch it on
        return r.get("live") == "on"
    return r.get("live") == "on" or r.get("evidence") in ("strong", "moderate")


def promoted(data_dir) -> list:
    return [r for r in load(data_dir).get("rules", {}).values() if is_live(r)]


def signal_now(rule: dict, feats: dict, sym: str, i: int | None = None) -> bool:
    """Does a promoted rule fire on the latest closed bar of `sym`? feats: output of bar_features for today."""
    if not sym_ok(rule["syms"], sym):
        return False
    i = len(feats["tod"]) - 1 if i is None else i
    tod = feats["tod"][i]
    if not (rule["win"][0] <= tod <= rule["win"][1]):
        return False
    def ok(conds, j):
        for feat, op, v in conds:
            arr = feats.get(feat)
            if arr is None:                                # a fact this screen doesn't compute: the rule can't fire here
                return False
            x = arr[j]
            if x is None or (isinstance(x, float) and math.isnan(x)):
                return False
            if not ((x > v) if op == ">" else (x < v)):
                return False
        return True
    if rule.get("then"):                                   # 2.47: trigger now, setup on one of the bars before
        th = rule["then"]
        return ok(th["conds"], i) and any(ok(rule["conds"], j) for j in range(max(0, i - int(th["within"])), i))
    return ok(rule["conds"], i)


# ------------------------------------------------------------------ Claude as a researcher
def ideas_prompt(data_dir) -> str:
    """What has been tried and how it went, so Claude proposes new rules worth testing (not repeats)."""
    v = view(data_dir)
    def brief(r):
        return {"rule": r["rule"], "stage": r["stage"], "train": {k: r["train"].get(k) for k in ("n", "avg", "t")},
                "valid": {k: r["valid"].get(k) for k in ("n", "avg", "t")}, "hold": {k: r["hold"].get(k) for k in ("n", "avg", "t")}}
    rules = v["rules"]
    best = [brief(r) for r in rules[:12]]
    feats = "; ".join(f"{k} = {x}" for k, x in v["features"].items())
    return ("You are a quantitative researcher for an Indian index-options desk (Nifty, Bank Nifty). The backtester buys the "
            "at-the-money call (long) or put (short) one minute after a 5-minute bar closes, per lot, after charges and "
            "slippage. Random entries lose about ₹220 per trade (premium decay + costs), so a rule must beat that. "
            f"Facts known at a bar's close: {feats}. Exits: {json.dumps(EXIT_WORDS)}. Time is minutes since 09:15.\n"
            f"So far {v['tried_total']} rules were tried; by luck about {v['luck_expected']} would pass all three periods. "
            f"Best and near-miss results: {json.dumps(best)}\n"
            "Propose 12 NEW rules with a market reason behind each (e.g. opening-drive continuation on gap days, "
            "mean reversion after an exhausted move when options are expensive, expiry-day behaviour, volatility "
            "expansion from a tight range). Keep each rule simple (1-3 conditions): simple rules hold up on new data. "
            'Reply with JSON only: {"strategies": [{"dir": 1 or -1, "conds": [["feature", ">" or "<", number]], '
            '"win": [from_min, to_min], "exit": "std", "max_day": 1, "syms": ["NIFTY", "BANKNIFTY"], "note": "the reason, one line"}]}')


def ask_ideas(data_dir, ai, auto=False) -> dict:
    import re as _re
    if not ai or not ai.enabled():
        raise PermissionError("Connect Claude (your Pro plan) in Live setup → AI first.")
    text = ai.ask(ideas_prompt(data_dir), 2000, auto=auto, task="lab_ideas")
    m = _re.search(r"\{.*\}", text or "", _re.S)
    try:
        out = json.loads(m.group(0)) if m else {}
    except Exception:
        out = {}
    return add_ideas(data_dir, out.get("strategies") or [], source="claude")


# ------------------------------------------------------------------ live record -> demotion
def apply_live_record(data_dir, trades: list, min_n=15) -> list:
    """Paper trades of promoted rules (alert kind 'factory'): a rule losing money live over min_n trades is switched off.
    trades: [{'rule': id, 'net': ₹}]"""
    st = load(data_dir)
    by = {}
    for t in trades:
        by.setdefault(t["rule"], []).append(t["net"] or 0)
    off = []
    for k, r in st.get("rules", {}).items():
        xs = by.get(k)
        if not xs:
            continue
        r["live_record"] = {"n": len(xs), "net": round(sum(xs), 0), "win_pct": round(sum(x > 0 for x in xs) / len(xs) * 100, 1)}
        if len(xs) >= min_n and sum(xs) < 0 and r.get("live") != "off":
            r["live"] = "off"
            off.append(k)
    save(data_dir, st)
    return off


def set_live(data_dir, rule_id: str, on: bool) -> dict:
    st = load(data_dir)
    r = st.get("rules", {}).get(rule_id)
    if not r:
        raise KeyError(rule_id)
    if on and str(r.get("source", "")).startswith("pack:"):
        raise PermissionError("Strategy-file rules stay on the test bench and in the Lab: live paper for them is a "
                              "separate step (their exits need the live version first).")
    r["live"] = "on" if on else "off"
    save(data_dir, st)
    return r
