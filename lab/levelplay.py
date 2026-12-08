"""3.37 Level play (Mandeep, 5 Dec 2026: "Toh ye chart levels trailing entry exit pe kaam kar rha hai?").

The Fusion Lab's entries and exits on the CHART, next to the ones on the option premium:

  entries  "now" (at the signal), "late" n minutes, "trail" (a trailing buy-stop on the premium: buy when the premium
           is x% off its lowest ask since the signal), "confirm5" (the next 5-minute close beyond the signal bar),
           "retest" (the broken range edge touched again within tol x ATR and held).
  exits    [stop, target, trail, hold]: stop "sigbar" / "swing" / "vwap" / "atr1" checked on 5-minute closes; target
           "next" (yesterday's high / low, pivots R1 R2 S1 S2, the day's high / low, round figures; the first one
           0.3 ATR or more away) or "2R"; trail "structure" (under each new swing) or "chand:k" (k ATR under the best
           price); hold minutes or until 15:15. The option is sold at its bid in the minute the chart says so.

Gun: the underlying's minute path next to the option's (from the day's recorded 1-minute bars), the levels known at
the signal, the entry and exit rules. Bullets: rules/fusion.json "entries" and "level_exits". Paper only; nothing
here reaches a broker."""
from __future__ import annotations

import json
import math

import numpy as np

from . import multiverse as MV

FAR = 10 ** 6
# 3.38: the level kinds an entry or exit can name, and how many prices each holds per signal
LEVEL_KINDS = {"vwap": 1, "prev_day": 3, "pivot": 5, "round": 4, "swing": 2, "day": 2, "orb": 2}
LEVEL_WORDS = {"vwap": "VWAP", "prev_day": "yesterday's high / low / close", "pivot": "the pivots (P, R1, S1, R2, S2)",
               "round": "a round figure", "swing": "the last swing high / low", "day": "the day's high / low so far",
               "orb": "the opening range (9:15-9:30)"}


# ------------------------------------------------------------------ the ways (entry x exit) and their words
def ways(c: dict) -> list:
    ents = [list(e) for e in (c.get("entries") or [["now"] if int(d) == 0 else ["late", int(d)] for d in c["delays"]])]
    exs = ([("prem", list(x)) for x in c["exits"]] + [("level", list(x)) for x in c.get("level_exits") or []]
           + [("ladder", list(x)) for x in c.get("ladder_exits") or []])            # 3.44 the exit ladder
    out = []
    for en in ents:
        for kind, ex in exs:
            delay = 0 if en[0] == "now" else (int(en[1]) if en[0] == "late" else None)
            ai = en in (c.get("ai_entries") or []) or ex in (c.get("ai_exits") or [])
            out.append({"entry": en, "exit": ex, "exit_kind": kind, "delay": delay, "ai": ai,
                        "live": en[0] in ("now", "late") and kind == "prem",
                        "words": f"at-the-money, {entry_words(en)}, {exit_words(kind, ex)}"})
    return out


def max_wait(c: dict) -> int:
    w = [int(d) for d in c.get("delays") or [0]]
    for e in c.get("entries") or []:
        if e[0] == "late":
            w.append(int(e[1]))
        elif e[0] == "trail":
            w.append(int(e[2]))
        elif e[0] == "confirm5":
            w.append(6)
        elif e[0] == "retest":
            w.append(int(e[2]))
        elif e[0] == "level":
            w.append(int(e[4]))
    return max(w) + 1


def entry_words(en: list) -> str:
    k = en[0]
    if k == "now":
        return "at once"
    if k == "late":
        return f"{int(en[1])} min later"
    if k == "trail":
        return f"trailing entry (buy when the premium is +{en[1]:g}% off its low since the signal, within {int(en[2])} min)"
    if k == "confirm5":
        return "after a 5-min close beyond the signal bar"
    if k == "retest":
        return f"on a retest of the broken range (within {en[1]:g} ATR, {int(en[2])} min)"
    if k == "level":
        what = LEVEL_WORDS.get(en[1], en[1])
        if en[2] == "break":
            return f"on a 1-min close beyond {what} (within {int(en[4])} min)"
        return f"on a bounce off {what} (within {en[3]:g} ATR, {int(en[4])} min)"
    return str(en)


_STOP = {"sigbar": "the signal bar", "swing": "the last swing", "vwap": "VWAP", "atr1": "1 ATR"}


def exit_words(kind: str, ex: list) -> str:
    if kind == "prem":
        return MV.exit_words(tuple(ex))
    if kind == "ladder":
        from . import ladder as LD
        return LD.words(ex)
    stop, tgt, trail, hold = (list(ex) + [None] * 4)[:4]
    sw = LEVEL_WORDS.get(str(stop)[4:], stop) if str(stop).startswith("lvl:") else _STOP.get(stop, stop)
    bits = [f"stop on a 5-min close beyond {sw}" if stop else "no chart stop"]
    if str(tgt).startswith("lvl:"):
        bits.append(f"target {LEVEL_WORDS.get(str(tgt)[4:], tgt)}")
    elif tgt == "next":
        bits.append("target the next level")
    elif tgt == "2R":
        bits.append("target 2x the risk")
    if trail == "structure":
        bits.append("trail under each new swing")
    elif trail and str(trail).startswith("chand:"):
        bits.append(f"trail {float(str(trail)[6:]):g} ATR under the best price")
    bits.append(f"max {int(hold)} min" if hold else "until 15:15")
    return ", ".join(bits)


# ------------------------------------------------------------------ the underlying next to the option
def _five(rows: np.ndarray) -> dict:
    """1-minute rows [t, o, h, l, c, v] -> 5-minute bars and what each bar knows (ATR, VWAP, day high / low, range,
    confirmed swings)."""
    slot = (rows[:, 0] // 300).astype(np.int64)
    cut = np.r_[0, np.flatnonzero(np.diff(slot)) + 1]
    ends = np.r_[cut[1:], len(rows)]
    h = np.maximum.reduceat(rows[:, 2], cut)
    l = np.minimum.reduceat(rows[:, 3], cut)
    c = rows[ends - 1, 4]
    v = np.add.reduceat(rows[:, 5], cut)
    close_t = (slot[cut] + 1) * 300.0
    from .exits import atr14
    a = atr14(h, l, c)
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    early = np.cumsum(tr) / np.arange(1, len(tr) + 1)
    atr = np.where(np.isfinite(a), a, early)
    tp = (h + l + c) / 3
    w = np.where(v > 0, v, 0)
    cw = np.cumsum(w)
    vwap = np.where(cw > 0, np.cumsum(tp * w) / np.where(cw > 0, cw, 1), np.cumsum(tp) / np.arange(1, len(tp) + 1))
    n = len(h)
    rng_hi = np.array([h[max(0, b - 6):b].max() if b > 0 else np.nan for b in range(n)])
    rng_lo = np.array([l[max(0, b - 6):b].min() if b > 0 else np.nan for b in range(n)])
    sl_t, sl_v, sh_t, sh_v = [], [], [], []
    for j in range(2, n - 2):                     # a swing is known when the 2nd bar after it has closed
        if l[j] < l[j - 1] and l[j] < l[j - 2] and l[j] <= l[j + 1] and l[j] <= l[j + 2]:
            sl_t.append(close_t[j + 2]); sl_v.append(l[j])
        if h[j] > h[j - 1] and h[j] > h[j - 2] and h[j] >= h[j + 1] and h[j] >= h[j + 2]:
            sh_t.append(close_t[j + 2]); sh_v.append(h[j])
    import datetime as _dt
    first = float(rows[0, 0])
    d0 = _dt.datetime.fromtimestamp(first, _dt.timezone(_dt.timedelta(hours=5, minutes=30)))
    open_t = d0.replace(hour=9, minute=15, second=0, microsecond=0).timestamp()
    orb = None
    if first <= open_t + 60:
        m15 = rows[rows[:, 0] < open_t + 900]
        if len(m15) >= 10:
            orb = (float(m15[:, 2].max()), float(m15[:, 3].min()))
    return {"orb": orb, "orb_t": open_t + 900, "t": close_t, "h": h, "l": l, "c": c, "atr": atr, "vwap": vwap, "dhi": np.maximum.accumulate(h),
            "dlo": np.minimum.accumulate(l), "rhi": rng_hi, "rlo": rng_lo,
            "sl": (np.array(sl_t), np.array(sl_v)), "sh": (np.array(sh_t), np.array(sh_v))}


def _last_at(times: np.ndarray, vals: np.ndarray, at: np.ndarray) -> np.ndarray:
    if not len(times):
        return np.full(len(at), np.nan)
    j = np.searchsorted(times, at, side="right") - 1
    return np.where(j >= 0, vals[np.clip(j, 0, None)], np.nan)


def prepare(D: dict, bars: dict, prev: dict, W: int) -> dict:
    """Per signal, aligned with its direction (prices x +1 for calls, x -1 for puts, so 'beyond' is always up):
    the minute path AH / AL / AC (last closed 1-minute bar), the 5-minute closes AC5 (NaN where no 5-minute bar
    closed in that minute), the last confirmed swing on the stop side LSW, and the levels at the signal."""
    n = D["n"]
    t0 = np.asarray(D["t0"], float)
    sgn = np.array([1.0 if (f.get("dir", 1) or 1) > 0 else -1.0 for f in D["facts"]])
    AH = np.full((n, W), np.nan, np.float32); AL = AH.copy(); AC = AH.copy(); AC5 = AH.copy(); LSW = AH.copy()
    lv = {k: np.full(n, np.nan) for k in ("p0", "atr", "sig_far", "sig_near", "swing", "vwap", "edge")}
    cand = np.full((n, 12), np.nan)
    lk = {k: np.full((n, m), np.nan) for k, m in LEVEL_KINDS.items()}
    grid = np.arange(W) * 60.0
    five = {}
    for i in range(n):
        sym = str(D["sym"][i])
        rows = bars.get(sym)
        if rows is None or len(rows) < 10:
            continue
        if sym not in five:
            five[sym] = _five(rows)
        F = five[sym]
        s = sgn[i]
        tau = t0[i] + grid
        j = np.searchsorted(rows[:, 0] + 60.0, tau, side="right") - 1
        ok = j >= 0
        jj = np.clip(j, 0, None)
        hh, ll, cc = rows[jj, 2], rows[jj, 3], rows[jj, 4]
        AH[i] = np.where(ok, hh if s > 0 else -ll, np.nan)
        AL[i] = np.where(ok, ll if s > 0 else -hh, np.nan)
        AC[i] = np.where(ok, s * cc, np.nan)
        b = np.searchsorted(F["t"], tau, side="right") - 1
        newbar = np.r_[False, b[1:] > b[:-1]] & (b >= 0)
        AC5[i] = np.where(newbar, s * F["c"][np.clip(b, 0, None)], np.nan)
        st, sv = F["sl"] if s > 0 else F["sh"]
        LSW[i] = s * _last_at(st, sv, tau)
        b0 = int(b[0])
        if b0 < 1 or not ok[0]:
            continue
        at = float(F["atr"][b0])
        if not (math.isfinite(at) and at > 0):
            continue
        p0 = float(s * cc[0])
        lv["p0"][i], lv["atr"][i] = p0, at
        lv["sig_far"][i] = s * (F["h"][b0] if s > 0 else F["l"][b0])
        lv["sig_near"][i] = s * (F["l"][b0] if s > 0 else F["h"][b0])
        lv["swing"][i] = float(LSW[i, 0]) if np.isfinite(LSW[i, 0]) else np.nan
        lv["vwap"][i] = s * F["vwap"][b0]
        lv["edge"][i] = s * (F["rhi"][b0] if s > 0 else F["rlo"][b0])
        xs = [F["dhi"][b0] if s > 0 else F["dlo"][b0]]
        pv = prev.get(sym) or {}
        from live.provotes import _round_levels
        rl = _round_levels(float(cc[0]))
        put = lambda k, vals: lk[k].__setitem__((i, slice(0, len(vals))), s * np.array(vals, float))
        if all(pv.get(k) for k in ("h", "l", "c")):
            H, L, C = float(pv["h"]), float(pv["l"]), float(pv["c"])
            P = (H + L + C) / 3
            xs += [H, L, 2 * P - L, 2 * P - H, P + (H - L), P - (H - L)]
            put("prev_day", [H, L, C])
            put("pivot", [P, 2 * P - L, 2 * P - H, P + (H - L), P - (H - L)])
        xs += rl
        cand[i, :len(xs)] = s * np.array(xs, float)
        put("vwap", [F["vwap"][b0]])
        put("round", rl)
        sw = [x for x in (_last_at(*F["sh"], np.array([t0[i]]))[0], _last_at(*F["sl"], np.array([t0[i]]))[0]) if np.isfinite(x)]
        if sw:
            put("swing", sw)
        put("day", [F["dhi"][b0], F["dlo"][b0]])
        if F.get("orb") is not None and t0[i] >= F["orb_t"]:
            put("orb", list(F["orb"]))
    return {"AH": AH, "AL": AL, "AC": AC, "AC5": AC5, "LSW": LSW, "lv": lv, "cand": cand, "lk": lk}


# ------------------------------------------------------------------ entries
def entry_index(en: list, U: dict | None, ask: np.ndarray, first_px: np.ndarray, j_end: np.ndarray):
    """(e, px): the grid minute bought and the price paid (the ask; the bench's own price at the signal for "now");
    e = -1 where the entry never came."""
    n, W = ask.shape
    e = np.full(n, -1)
    px = np.full(n, np.nan)
    k = en[0]
    if k == "now":
        e[:] = 0
        px = first_px.astype(float).copy()
    elif k == "late":
        d = int(en[1])
        e[:] = d
        px = ask[:, d].astype(float)
    elif k == "trail":
        x, w = float(en[1]) / 100.0, min(int(en[2]), W - 2)
        A = ask[:, : w + 1].astype(float)
        pm = np.fmin.accumulate(np.where(np.isfinite(A), A, np.inf), axis=1)
        hit = np.zeros_like(A, bool)
        hit[:, 1:] = np.isfinite(A[:, 1:]) & (A[:, 1:] >= pm[:, :-1] * (1 + x)) & np.isfinite(pm[:, :-1])
        k1 = MV._first(hit, -1)
        e = np.where(hit.any(axis=1), k1, -1)
        px = np.where(e >= 0, A[np.arange(n), np.clip(e, 0, None)], np.nan)
    elif k == "level" and U is not None:
        kind, mode, tol, w = en[1], en[2], float(en[3]), min(int(en[4]), W - 2)
        lv = U["lv"]
        p0, at = lv["p0"], lv["atr"]
        C = U["lk"].get(kind)
        if C is not None:
            near = np.abs(C - p0[:, None]) <= 1.5 * at[:, None]
            ALw, ACw = U["AL"][:, 1:w + 1].astype(float), U["AC"][:, 1:w + 1].astype(float)
            if mode == "break":                       # the nearest level ahead, a 1-minute close beyond it
                lvl = np.where(near & (C > p0[:, None]), C, np.inf).min(axis=1)
                hit = ACw > lvl[:, None]
                kh = MV._first(hit, FAR)
                okl = np.isfinite(lvl) & (kh < FAR)
            else:                                     # the nearest level behind: price comes back to it and holds
                lvl = np.where(near & (C < p0[:, None]), C, -np.inf).max(axis=1)
                touch = (ALw <= (lvl + tol * at)[:, None]) & (ACw > lvl[:, None])
                fail = ACw < (lvl - 0.3 * at)[:, None]
                kh, kf = MV._first(touch, FAR), MV._first(fail, FAR)
                okl = np.isfinite(lvl) & (kh < FAR) & (kh < kf)
            e = np.where(okl & np.isfinite(at), kh + 1, -1)
            px = np.where(e >= 0, ask[np.arange(n), np.clip(e, 0, None)].astype(float), np.nan)
    elif k in ("confirm5", "retest") and U is not None:
        lv = U["lv"]
        if k == "confirm5":
            C5 = U["AC5"][:, 1:7].astype(float)
            first5 = MV._first(np.isfinite(C5), -1)
            rows = np.arange(n)
            c5 = np.where(first5 >= 0, C5[rows, np.clip(first5, 0, None)], np.nan)
            okc = np.isfinite(c5) & (c5 > lv["sig_far"])
            e = np.where(okc, first5 + 1, -1)
        else:
            tol, w = float(en[1]), min(int(en[2]), W - 2)
            edge, at, p0 = lv["edge"], lv["atr"], lv["p0"]
            broke = np.isfinite(edge) & np.isfinite(at) & (p0 > edge)
            ALw, ACw = U["AL"][:, 1:w + 1].astype(float), U["AC"][:, 1:w + 1].astype(float)
            touch = (ALw <= (edge + tol * at)[:, None]) & (ACw > edge[:, None])
            fail = ACw < (edge - 0.3 * at)[:, None]
            kt, kf = MV._first(touch, FAR), MV._first(fail, FAR)
            okr = broke & (kt < FAR) & (kt < kf)
            e = np.where(okr, kt + 1, -1)
        px = np.where(e >= 0, ask[np.arange(n), np.clip(e, 0, None)].astype(float), np.nan)
    good = (e >= 0) & np.isfinite(px) & (px > 0) & (e < j_end)
    return np.where(good, e, -1), np.where(good, px, np.nan)


# ------------------------------------------------------------------ exits
def _shift(Mx: np.ndarray, e: np.ndarray, L: int) -> np.ndarray:
    idx = np.clip(np.clip(e, 0, None)[:, None] + np.arange(L)[None, :], 0, Mx.shape[1] - 1)
    return np.take_along_axis(Mx, idx, axis=1)


def shifted(U: dict, e: np.ndarray, L: int) -> dict:
    """The chart paths from each signal's entry minute on (made once per entry, used by every chart exit)."""
    return {k: _shift(U[k], e, L).astype(float) for k in ("AH", "AC5", "AC", "LSW")}


def level_exit_index(ex: list, U: dict, e: np.ndarray, j_rel: np.ndarray, L: int, S: dict | None = None) -> np.ndarray:
    """The minute after entry (1..L-1) at which a chart exit fires, for every signal (j_rel = last minute, 15:15)."""
    stop_k, tgt_k, trail, hold = (list(ex) + [None] * 4)[:4]
    n = len(e)
    lv, cand = U["lv"], U["cand"]
    S = S or shifted(U, e, L)
    AH, AC5, AC, LSW = S["AH"], S["AC5"], S["AC"], S["LSW"]
    pe = AC[:, 0]
    at = lv["atr"]
    if stop_k and str(stop_k).startswith("lvl:"):           # the nearest level of that kind behind the entry
        C = U["lk"].get(str(stop_k)[4:])
        stop = (np.where(C <= (pe - 0.1 * at)[:, None], C, -np.inf).max(axis=1) if C is not None else np.full(n, np.nan))
        stop = np.where(np.isfinite(stop), stop, np.nan)
    else:
        stop = {"sigbar": lv["sig_near"], "swing": lv["swing"], "vwap": lv["vwap"], "atr1": pe - at}.get(stop_k, np.full(n, -np.inf))
    stop = np.where(np.isfinite(stop) & (stop < pe), stop, pe - at) if stop_k else np.full(n, -np.inf)
    if tgt_k and str(tgt_k).startswith("lvl:"):             # the first level of that kind 0.3 ATR or more ahead
        C = U["lk"].get(str(tgt_k)[4:])
        tgt = np.where(C >= (pe + 0.3 * at)[:, None], C, np.inf).min(axis=1) if C is not None else np.full(n, np.inf)
    elif tgt_k == "next":
        cc = np.where(cand >= (pe + 0.3 * at)[:, None], cand, np.inf)
        tgt = cc.min(axis=1)
    elif tgt_k == "2R" and stop_k:
        tgt = pe + 2 * (pe - stop)
    else:
        tgt = np.full(n, np.inf)
    st = np.repeat(stop[:, None], L, axis=1)
    if trail == "structure":
        st = np.fmax(st, np.fmax.accumulate(np.where(np.isfinite(LSW), LSW, -np.inf), axis=1))
    elif trail and str(trail).startswith("chand:"):
        m = float(str(trail)[6:])
        best = np.fmax.accumulate(np.where(np.isfinite(AH), AH, -np.inf), axis=1)
        st = np.fmax(st, best - m * at[:, None])
    body = slice(1, L)
    s_hit = MV._first(np.isfinite(AC5[:, body]) & (AC5[:, body] < st[:, body]), FAR) + 1
    t_hit = MV._first(np.isfinite(AH[:, body]) & (AH[:, body] >= tgt[:, None]), FAR) + 1
    te = np.minimum(np.minimum(s_hit, t_hit), j_rel)
    if hold:
        te = np.minimum(te, int(hold))
    return np.clip(te, 1, L - 1)


# ------------------------------------------------------------------ every way on one day
def ways_matrix(D: dict, W_list: list, U: dict | None, rates: dict, strike: str = "atm"):
    """(X, V): net % after costs (n, ways) and whether that way traded (n, ways)."""
    st = D["strikes"][strike]
    B = MV._ffill(st["bid"])
    ask = st.get("ask")
    if ask is None:
        ask = np.full_like(B, np.nan)
    first_px = st["entry"][:, 0].astype(float)
    n, W = B.shape
    L = MV.M
    j_end = np.asarray(D["j_end"], int)
    X = np.zeros((n, len(W_list)), np.float32)
    V = np.zeros((n, len(W_list)), bool)
    by_entry: dict = {}
    for wi, w in enumerate(W_list):
        by_entry.setdefault(json.dumps(w["entry"]), []).append(wi)
    for key, wis in by_entry.items():
        en = json.loads(key)
        e, px = entry_index(en, U, ask, first_px, j_end)
        ok = e >= 0
        if not ok.any():
            continue
        Bs = _shift(B, e, L).astype(float)
        R = np.nan_to_num((Bs / np.where(ok, px, 1.0)[:, None] - 1.0) * 100.0, nan=0.0).astype(np.float32)
        j_rel = np.clip(j_end - np.clip(e, 0, None), 1, L - 1)
        valid = ok & np.isfinite(Bs[:, :2]).all(axis=1) & (j_rel >= 1)
        lvv = np.where(np.isfinite(px) & (first_px > 0), st["lot_value"] * px / np.where(first_px > 0, first_px, 1), 0)
        prem = [wi for wi in wis if W_list[wi]["exit_kind"] == "prem"]
        if prem:
            G = MV.outcomes(R, j_rel, [tuple(W_list[wi]["exit"]) for wi in prem])
            Xp = MV.net_pct(G, lvv, rates)
            for c_, wi in enumerate(prem):
                X[:, wi] = np.where(valid, Xp[:, c_], 0)
                V[:, wi] = valid
        lev = [wi for wi in wis if W_list[wi]["exit_kind"] == "level"]
        if lev and U is not None:
            lok = valid & np.isfinite(U["lv"]["atr"]) & np.isfinite(_shift(U["AC"], e, 1)[:, 0])
            rows = np.arange(n)
            S = shifted(U, e, L)
            for wi in lev:
                te = level_exit_index(W_list[wi]["exit"], U, e, j_rel, L, S)
                g = R[rows, te][:, None]
                X[:, wi] = np.where(lok, MV.net_pct(g, lvv, rates)[:, 0], 0)
                V[:, wi] = lok
        lad = [wi for wi in wis if W_list[wi]["exit_kind"] == "ladder"]
        if lad:                                          # 3.44 the exit ladder (lab/ladder.py)
            from . import ladder as LD
            rows = np.arange(n)
            S2 = shifted(U, e, L) if U is not None else None
            for wi in lad:
                ex = W_list[wi]["exit"]
                need = LD.needs_chart(ex)
                if need and U is None:
                    continue                             # no chart that day: the way did not trade
                chart = None
                if U is not None:
                    o = LD.parse_opts(ex[4]) or {}
                    ct = (level_exit_index([o["chart"], None, None, None], U, e, j_rel, L, S2) if "chart" in o
                          else np.asarray(j_rel, int))
                    chart = {"AH": S2["AH"], "AC": S2["AC"], "atr": U["lv"]["atr"], "chart_te": ct}
                te, th = LD.exit_index(ex, R, j_rel, chart)
                g, half = LD.gross(R, te, th)
                net = MV.net_pct(g[:, None], lvv, rates)[:, 0] - np.where(half, LD.extra_order_pct(lvv, rates), 0)
                ok = valid & (np.isfinite(U["lv"]["atr"]) if need else True)
                X[:, wi] = np.where(ok, net, 0)
                V[:, wi] = ok
    return X, V



def drag(D: dict, rates: dict, hold: int = 60, strike: str = "atm") -> dict | None:
    """Where an average signal's money goes over `hold` minutes (bought now): the option's own move mid to mid, then
    the spread (ask in, bid out), then the fees. Sums for one day; the Fusion Lab averages them over the days."""
    st = D["strikes"][strike]
    if st.get("ask") is None:
        return None
    B, A = MV._ffill(st["bid"]), MV._ffill(st["ask"])
    k = np.clip(np.minimum(hold, np.asarray(D["j_end"], int)), 1, B.shape[1] - 1)
    rows = np.arange(D["n"])
    a0, b0 = A[:, 0].astype(float), B[:, 0].astype(float)
    bk, ak = B[rows, k].astype(float), A[rows, k].astype(float)
    ok = np.isfinite(a0) & np.isfinite(b0) & np.isfinite(bk) & np.isfinite(ak) & (a0 > 0) & (b0 > 0) & (ak >= bk)
    if not ok.any():
        return None
    g = (bk / a0 - 1) * 100
    mid = ((bk + ak) / (a0 + b0) - 1) * 100
    fp = st["entry"][:, 0].astype(float)
    lvv = st["lot_value"] * a0 / np.where(fp > 0, fp, 1)
    net = MV.net_pct(g[:, None], lvv, rates)[:, 0]
    return {"n": int(ok.sum()), "mid": float(mid[ok].mean()), "bidask": float(g[ok].mean()), "net": float(net[ok].mean()),
            "lot_value": float(np.median(lvv[ok]))}


# ------------------------------------------------------------------ the grammar (AI scenarios are checked against it)
def _num(x, lo, hi, none_ok=False):
    if x is None:
        return none_ok
    return isinstance(x, (int, float)) and not isinstance(x, bool) and lo <= float(x) <= hi


def valid_entry(en) -> bool:
    if not isinstance(en, list) or not en:
        return False
    k = en[0]
    if k == "now":
        return len(en) == 1
    if k == "late":
        return len(en) == 2 and _num(en[1], 1, 10)
    if k == "trail":
        return len(en) == 3 and _num(en[1], 1, 20) and _num(en[2], 3, 30)
    if k == "confirm5":
        return len(en) == 1
    if k == "retest":
        return len(en) == 3 and _num(en[1], 0, 0.5) and _num(en[2], 5, 30)
    if k == "level":
        return (len(en) == 5 and en[1] in LEVEL_KINDS and en[2] in ("bounce", "break") and _num(en[3], 0, 0.5)
                and _num(en[4], 5, 45))
    return False


def valid_exit(ex) -> str | None:
    """'prem' / 'level' / 'ladder' when the exit fits the grammar, None when it does not."""
    if not isinstance(ex, list):
        return None
    if len(ex) == 5 and ex[0] == "ladder":
        from . import ladder as LD
        return "ladder" if LD.valid(ex) else None
    if len(ex) == 5 and ex[0] == "tsh":
        ok = _num(ex[1], 5, 200, True) and ex[2] is None and _num(ex[3], 5, 60, True) and _num(ex[4], 5, 360, True)
        return "prem" if ok else None
    if len(ex) == 5 and ex[0] == "trail":
        ok = _num(ex[1], 5, 100) and _num(ex[2], 0.2, 0.9) and _num(ex[3], 5, 60, True) and _num(ex[4], 5, 360, True)
        return "prem" if ok else None
    if len(ex) == 4:
        stop, tgt, trail, hold = ex
        lvl = lambda x: isinstance(x, str) and x.startswith("lvl:") and x[4:] in LEVEL_KINDS
        ok_s = stop is None or stop in _STOP or lvl(stop)
        ok_t = tgt is None or tgt in ("next", "2R") or lvl(tgt)
        ok_tr = trail is None or trail == "structure" or (isinstance(trail, str) and trail.startswith("chand:")
                                                            and _num(_f(trail[6:]), 1, 5))
        return "level" if ok_s and ok_t and ok_tr and _num(hold, 5, 360, True) and (stop or tgt or trail) else None
    return None


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None
