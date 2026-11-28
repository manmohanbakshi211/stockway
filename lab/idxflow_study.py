"""3.11: does the index's volume from its stocks (lab/idxflow.py) help? Three tests on the 5-year Lab, shadow only.

1. Day type: the day-type forecaster (lab/daytype.py) at 09:45 and at every 3.10 checkpoint, walk-forward by month,
   with its own facts vs its own facts + the stocks' facts (volume so far vs usual, breadth, up / down volume). Same
   days, same models, days never seen. Better = higher log-loss skill and more trend days caught at the same accuracy.
2. Opening-range breakouts on the index (first 15 minutes, first break of the day up to 13:00): what happened after
   breakouts with busy vs thin stock volume, and with vs against the stocks' breadth and flow.
3. Aseem Singhal 2.4 (RSI + Volume Oscillator 5,10), which needed index volume: RSI dips with and without the
   volume oscillator's dry-up, on the index's own 5-minute bars.

Index moves are in % of the index, without option prices or costs: they show whether the stocks' facts separate good
from bad moments, not what a trade would have earned. Nothing here changes a rule, an alert or a paper trade.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import idxflow

OUT = "idxflow_study.json"


def out_path(data_dir) -> Path:
    d = Path(data_dir) / "lab"
    d.mkdir(parents=True, exist_ok=True)
    return d / OUT


def load(data_dir) -> dict | None:
    try:
        return json.loads(out_path(data_dir).read_text())
    except Exception:
        return None


def _r(x, n=2):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, n) if math.isfinite(x) else None


def _ix_by_day(df: pd.DataFrame) -> dict:
    """{date str: {fact: (SLOTS,) array}} of one index's Lab table."""
    out = {}
    if df is None or not len(df):
        return out
    d = df.assign(_d=df["date"].astype(str).str[:10]).sort_values(["_d", "tod"])
    for day, g in d.groupby("_d", sort=False):
        k = (g["tod"].to_numpy(float) / 5 - 1).astype(int)
        rec = {}
        for c in idxflow.KEYS:
            a = np.full(idxflow.SLOTS, np.nan)
            a[k] = g[c].to_numpy(float)
            rec[c] = a
        out[day] = rec
    return out


def _bars5(sp) -> tuple:
    """1-minute spot (375) -> 5-minute close, high, low (75)."""
    sp = np.asarray(sp, float)[: idxflow.SLOTS * 5]
    m = sp.reshape(-1, 5)
    return m[:, -1], m.max(1), m.min(1)


def _stats(x: pd.DataFrame, cols=("fwd30", "fwd60", "eod")) -> dict:
    if x is None or not len(x):
        return {"n": 0}
    out = {"n": int(len(x))}
    for c in cols:
        if c in x:
            v = x[c].dropna()
            out[c] = _r(v.mean(), 3) if len(v) else None
    main = cols[-1]
    v = x[main].dropna() if main in x else pd.Series(dtype=float)
    if len(v) >= 2:
        out["win"] = _r(100 * (v > 0).mean(), 1)
        sd = float(v.std())
        out["t"] = _r(float(v.mean()) / (sd / math.sqrt(len(v))), 2) if sd > 0 else None
    if "date" in x and len(x) >= 20:
        cut = sorted(x["date"].astype(str))[len(x) // 2]
        a, b = x[x["date"].astype(str) < cut][main].dropna(), x[x["date"].astype(str) >= cut][main].dropna()
        out["halves"] = [_r(a.mean(), 3) if len(a) else None, _r(b.mean(), 3) if len(b) else None]
    return out


# ------------------------------------------------------------------ 1. day type
def _brief(w: dict) -> dict:
    keep = ("tested_days", "months", "logloss_skill", "accuracy", "trend_all", "trend_top20", "quiet_top20")
    return {**{k: w.get(k) for k in keep}, "call": w.get("call")}


def daytype_test(data_dir, ix: dict, c: dict, log=print) -> dict:
    from . import daytype as DT
    cd = DT.cfg()
    df = DT._read_table(data_dir, cd)
    if df is None or not len(df):
        return {"note": "No 5-year Lab bar table yet (the nightly Lab builds it)."}
    allix = pd.concat([v.assign(_d=v["date"].astype(str).str[:10]) for v in ix.values()], ignore_index=True)
    new = list(c.get("daytype_facts") or ["ix_rvol_cum", "ix_breadth_abs", "ix_breadth_dir", "ix_flow_dir"])
    out = {}
    for at in [int(cd.get("at_tod", 30))] + [int(x) for x in cd.get("checkpoints") or []]:
        try:
            ck = {**cd, "at_tod": at}
            t, cols = DT.table(df, ck)
            cols = [k for k in cols if t[k].notna().mean() >= float(cd.get("min_fact_share", 0.5))]
            t = t.assign(_d=t["date"].astype(str).str[:10])
            x = allix[allix["tod"] == at][["sym", "_d", "ix_rvol_cum", "ix_breadth_open", "ix_updown_cum", "ix_cover"]]
            t = t.merge(x, on=["sym", "_d"], how="inner")
            t = t[t["ix_cover"] >= idxflow.MIN_COVER].sort_values(["date", "sym"]).reset_index(drop=True)
            if len(t) < int(cd.get("min_days", 120)):
                out[str(at)] = {"hhmm": DT._hhmm(at), "days": int(len(t)), "note": "too few days with the stocks' facts yet"}
                continue
            mv = np.sign(t["day_ret"].fillna(0) - t["gap"].fillna(0))
            t["ix_breadth_abs"] = t["ix_breadth_open"].abs()
            t["ix_breadth_dir"] = t["ix_breadth_open"] * mv
            t["ix_flow_dir"] = t["ix_updown_cum"] * mv
            add = [k for k in new if k in t.columns]
            models = {}
            for name, spec in (cd.get("models") or {"logit": {}}).items():
                runs = []
                for cc in (cols, cols + add):
                    w = DT.walk(t, cc, name, spec, ck, preds=True)
                    if "_P" in w:
                        w["call"] = DT.trend_threshold(w.pop("_P"), w.pop("_Y"), cd)
                    runs.append(_brief(w))
                models[name] = {"base": runs[0], "with": runs[1]}
            best = lambda side: max(models.values(), key=lambda m: m[side].get("logloss_skill") or -1e9)[side]
            b, w = best("base"), best("with")
            out[str(at)] = {"hhmm": DT._hhmm(at), "days": int(len(t)), "facts_added": add, "models": models,
                            "base": b, "with": w,
                            "skill_gain": _r((w.get("logloss_skill") or 0) - (b.get("logloss_skill") or 0), 1),
                            "caught_gain": _r(((w.get("call") or {}).get("caught") or 0) - ((b.get("call") or {}).get("caught") or 0), 1)}
            log(f"Index volume study, day type at {DT._hhmm(at)}: skill {b.get('logloss_skill')} -> {w.get('logloss_skill')} "
                f"on {b.get('tested_days')} unseen days")
        except Exception as e:                            # one checkpoint failing never stops the rest
            out[str(at)] = {"error": str(e)[:160]}
    return out


# ------------------------------------------------------------------ 2. opening-range breakouts
def breakout_test(data_dir, ix: dict, c: dict) -> dict:
    from .data import spot_map
    nb = int(c.get("or_bars", 3))
    last_tod = float(c.get("last_tod", 225))
    hi_rv, lo_rv = float(c.get("rvol_high", 1.3)), float(c.get("rvol_low", 0.8))
    rows = []
    for I, df in ix.items():
        days = _ix_by_day(df)
        for d, sp in spot_map(data_dir, I).items():
            f = days.get(str(d))
            if f is None:
                continue
            c5, h5, l5 = _bars5(sp)
            if len(c5) < idxflow.SLOTS:
                continue
            orh, orl = float(np.nanmax(h5[:nb])), float(np.nanmin(l5[:nb]))
            for k in range(nb, idxflow.SLOTS):
                if (k + 1) * 5 > last_tod:
                    break
                d_ = 1 if c5[k] > orh else -1 if c5[k] < orl else 0
                if not d_:
                    continue
                e = float(c5[k])
                fw = lambda m: (c5[k + m // 5] / e - 1) * 100 * d_ if k + m // 5 < idxflow.SLOTS else np.nan
                rows.append({"sym": I, "date": str(d), "tod": (k + 1) * 5, "dir": d_, "fwd30": fw(30), "fwd60": fw(60),
                             "eod": (c5[71] / e - 1) * 100 * d_ if k < 71 else np.nan,
                             "rvol": f["ix_rvol"][k], "rvol_cum": f["ix_rvol_cum"][k],
                             "breadth": f["ix_breadth_open"][k] * d_, "flow": f["ix_updown_cum"][k] * d_})
                break
    if not rows:
        return {"note": "No index days with both prices and the stocks' facts yet."}
    t = pd.DataFrame(rows)
    groups = {
        "all": t,
        "busy": t[t["rvol"] >= hi_rv], "thin": t[t["rvol"] <= lo_rv],
        "busy_day": t[t["rvol_cum"] >= hi_rv], "thin_day": t[t["rvol_cum"] <= lo_rv],
        "breadth_with": t[t["breadth"] >= 0.3], "breadth_against": t[t["breadth"] <= 0],
        "flow_with": t[t["flow"] >= 0.1], "flow_against": t[t["flow"] <= -0.1],
        "busy_and_with": t[(t["rvol"] >= hi_rv) & (t["breadth"] >= 0.3)],
    }
    hm = 9 * 60 + 15 + int(last_tod)
    out = {"rule": f"First 5-minute close beyond the first {nb * 5} minutes' range, by {hm // 60:02d}:{hm % 60:02d}; "
                   f"index move after it (%, in the break's direction)",
           "groups": {k: _stats(v) for k, v in groups.items()},
           "by_index": {I: {k: _stats(v[v["sym"] == I]) for k, v in (("all", t), ("busy", groups["busy"]), ("thin", groups["thin"]))}
                        for I in sorted(t["sym"].unique())}}
    return out


# ------------------------------------------------------------------ 3. Aseem 2.4: RSI + Volume Oscillator
def _rsi(c: np.ndarray, n: int) -> np.ndarray:
    d = np.diff(c, prepend=c[0])
    up, dn = np.maximum(d, 0), np.maximum(-d, 0)
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    au, ad = up[1:n + 1].mean(), dn[1:n + 1].mean()
    for i in range(n + 1, len(c)):
        au = (au * (n - 1) + up[i]) / n
        ad = (ad * (n - 1) + dn[i]) / n
        out[i] = 100 - 100 / (1 + au / ad) if ad > 0 else 100.0
    return out


def _ema(x: np.ndarray, n: int) -> np.ndarray:
    a = 2 / (n + 1)
    out = np.empty(len(x))
    m = x[0] if len(x) else 0.0
    for i, v in enumerate(x):
        m = a * v + (1 - a) * m
        out[i] = m
    return out


def aseem_test(data_dir, ix: dict, c: dict) -> dict:
    from .data import spot_map
    n = int(c.get("rsi_n", 14))
    lo, hi = float(c.get("rsi_low", 32)), float(c.get("rsi_high", 68))
    vmax = float(c.get("vo_max", -25))
    gap = int(c.get("gap_bars", 6))
    fwd = [int(x) for x in c.get("fwd_min") or [30, 60]]
    rows = []
    for I, df in ix.items():
        days = _ix_by_day(df)
        C, V, K, D = [], [], [], []
        for d, sp in sorted(spot_map(data_dir, I).items()):
            f = days.get(str(d))
            if f is None:
                continue
            c5 = _bars5(sp)[0]
            v = np.nan_to_num(f["ix_val"])
            if len(c5) < idxflow.SLOTS or not (v > 0).any():
                continue
            C.append(c5)
            V.append(v)
            K.append(np.arange(idxflow.SLOTS))
            D += [str(d)] * idxflow.SLOTS
        if not C:
            continue
        C, V, K = np.concatenate(C), np.concatenate(V), np.concatenate(K)
        r = _rsi(C, n)
        e5, e10 = _ema(V, int(c.get("vo_fast", 5))), _ema(V, int(c.get("vo_slow", 10)))
        vo = np.where(e10 > 0, (e5 - e10) / np.where(e10 > 0, e10, 1) * 100, np.nan)
        last = {}
        for i in range(len(C)):
            k = K[i]
            if k < 3 or not np.isfinite(r[i]) or k + max(fwd) // 5 >= idxflow.SLOTS:
                continue
            for kind, d_, cond in (("rsi_dip", 1, r[i] <= lo), ("rsi_dip_vo", 1, r[i] <= lo and vo[i] <= vmax),
                                   ("rsi_peak", -1, r[i] >= hi), ("rsi_peak_vo", -1, r[i] >= hi and vo[i] <= vmax)):
                if not cond or i - last.get(kind, -10 ** 9) < gap:
                    continue
                last[kind] = i
                rec = {"sym": I, "date": D[i], "kind": kind}
                for m in fwd:
                    rec[f"fwd{m}"] = (C[i + m // 5] / C[i] - 1) * 100 * d_
                rows.append(rec)
    if not rows:
        return {"note": "No index days with both prices and the stocks' volume yet."}
    t = pd.DataFrame(rows)
    cols = tuple(f"fwd{m}" for m in fwd)
    return {"rule": f"5-minute RSI {n} <= {lo:g} (buy the dip) / >= {hi:g} (sell the rise); with the book's Volume "
                    f"Oscillator {c.get('vo_fast', 5)},{c.get('vo_slow', 10)} <= {vmax:g}% (volume drying up), on the index's "
                    f"volume from its stocks; one signal per {gap * 5} minutes",
            "kinds": {k: _stats(t[t["kind"] == k], cols) for k in ("rsi_dip", "rsi_dip_vo", "rsi_peak", "rsi_peak_vo")}}


# ------------------------------------------------------------------ the run
def verdict(res: dict) -> list:
    out = []
    dtt = res.get("daytype") or {}
    gains = [(v.get("hhmm"), v.get("skill_gain"), v.get("caught_gain")) for v in dtt.values() if isinstance(v, dict) and v.get("skill_gain") is not None]
    if gains:
        better = [g for g in gains if (g[1] or 0) > 0.5]
        out.append(f"Day type: the stocks' facts {'helped' if len(better) * 2 > len(gains) else 'did not clearly help'} "
                   f"({', '.join(f'{h} skill {s:+.1f}, trend days caught {c_:+.1f} pts' for h, s, c_ in gains)}) on unseen days")
    g = ((res.get("breakout") or {}).get("groups") or {})
    if g.get("busy", {}).get("n") and g.get("thin", {}).get("n"):
        out.append(f"Breakouts: busy stock volume {g['busy'].get('eod')}% to the close (n {g['busy']['n']}) vs thin "
                   f"{g['thin'].get('eod')}% (n {g['thin']['n']}); all breakouts {g['all'].get('eod')}% (n {g['all']['n']})")
    if g.get("breadth_with", {}).get("n") and g.get("breadth_against", {}).get("n"):
        out.append(f"Breakouts with the stocks' breadth {g['breadth_with'].get('eod')}% (n {g['breadth_with']['n']}) vs against "
                   f"{g['breadth_against'].get('eod')}% (n {g['breadth_against']['n']})")
    k = ((res.get("aseem_24") or {}).get("kinds") or {})
    if k.get("rsi_dip", {}).get("n"):
        a, b = k["rsi_dip"], k.get("rsi_dip_vo") or {}
        out.append(f"Aseem 2.4 dip-buy: RSI alone {a.get('fwd60')}% after 60 min (n {a['n']}); with the volume dry-up "
                   f"{b.get('fwd60')}% (n {b.get('n', 0)})")
    return out


def run(data_dir, log=print, should_stop=lambda: False) -> dict:
    """The three tests on one Lab folder (the 5-year Lab: data/lab5y). Saved to <folder>/lab/idxflow_study.json."""
    t0 = time.time()
    data_dir = Path(data_dir)
    c = idxflow.cfg().get("study") or {}
    ix = {}
    for I in idxflow.indexes():
        df = idxflow.lab_table(data_dir, I, log=log)
        if len(df):
            ix[I] = df
    res = {"made": time.time(), "members": idxflow.status(data_dir), "survivorship": idxflow.cfg().get("survivorship"),
           "days": {I: int(df["date"].astype(str).nunique()) for I, df in ix.items()}}
    if not ix:
        res["note"] = "No member-stock history yet: the 5-year download fetches it (Strategy Lab → Data on your Mac)."
    else:
        for name, fn in (("daytype", lambda: daytype_test(data_dir, ix, c, log)), ("breakout", lambda: breakout_test(data_dir, ix, c.get("breakout") or {})),
                         ("aseem_24", lambda: aseem_test(data_dir, ix, c.get("aseem_24") or {}))):
            if should_stop():
                res["stopped"] = True
                break
            try:
                res[name] = fn()
            except Exception as e:                        # one test failing never stops the others
                res[name] = {"error": str(e)[:200]}
        res["verdict"] = verdict(res)
    res["secs"] = round(time.time() - t0, 1)
    f = out_path(data_dir)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, indent=1, default=str))
    tmp.replace(f)
    for line in res.get("verdict") or [res.get("note", "")]:
        log("Index volume study: " + line)
    return {k: res.get(k) for k in ("days", "verdict", "note", "secs")}
