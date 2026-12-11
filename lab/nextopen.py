"""Next-day opening map (3.32): before 09:15, where each F&O stock and sector should open, and which ones may open far.

Mandeep, 5 Dec 2026: "next day opening kaisi rahegi har stock or index or sector ki. Global, past days news aur bhi jis
se pata chalta ho sab". Nifty's own gap already comes from GIFT Nifty / the pre-open (live/opengap.py). A stock opens
mostly with Nifty (its beta), plus what its own world did overnight (IT with the Nasdaq and the rupee, oil marketers
with crude, metals with Hong Kong ...) plus its own news after the close (results: a gap 2.9x its normal one, lab/newsreact.py).

Gun: a daily table per stock from the option-history moments (open, close), each stock's beta to Nifty's gap and to each
world market's previous session over the 120 days before (shrunk towards zero), the evening's news kinds. Judged on days
the betas never saw. Live: Nifty's estimated gap x beta + the world's moves x their betas, the news on top. Information
only: nothing here trades.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

OUT = "nextopen.json"
FACTORS = ("ndx", "spx", "hsi", "nikkei", "brent", "dxy", "usdinr", "us10y")
WIN, MIN, SHRINK = 120, 60, 30.0


def daily(mom: pd.DataFrame) -> pd.DataFrame:
    """One row per symbol-day: open, close, previous close, gap and the typical day (median range of 20 days before)."""
    g = mom.groupby(["sym", "day"], sort=True)
    d = g.agg(o=("open", "first"), c=("spot", "last"), hi=("spot", "max"), lo=("spot", "min")).reset_index()
    d["prev_c"] = d.groupby("sym")["c"].shift(1)
    d["gap"] = d["o"] / d["prev_c"] - 1
    d["dr"] = (d["hi"] - d["lo"]) / d["o"]
    d["med_dr"] = d.groupby("sym")["dr"].transform(lambda x: x.rolling(20, min_periods=10).median().shift(1))
    return d.dropna(subset=["gap"])


def world(glob: pd.DataFrame | None, days: list) -> pd.DataFrame:
    from .expmove import _prev_global
    ds = sorted(set(days))
    w = _prev_global(glob, [dt.date.fromisoformat(str(x)[:10]) for x in ds])
    w["day"] = [str(x) for x in ds]
    w = w.rename(columns={"usvix": "usvix_chg"})
    return w


def _roll_beta(y: pd.Series, x: pd.Series) -> pd.Series:
    """Beta of y on x over the WIN days before each day (not that day), shrunk: n / (n + SHRINK)."""
    xy = (x * y).rolling(WIN, min_periods=MIN).mean().shift(1)
    xm = x.rolling(WIN, min_periods=MIN).mean().shift(1)
    ym = y.rolling(WIN, min_periods=MIN).mean().shift(1)
    xx = (x * x).rolling(WIN, min_periods=MIN).mean().shift(1)
    n = x.rolling(WIN, min_periods=MIN).count().shift(1)
    var = xx - xm * xm
    b = (xy - xm * ym) / var.where(var > 0)
    return b * n / (n + SHRINK)


def table(d: pd.DataFrame, w: pd.DataFrame) -> pd.DataFrame:
    """Per stock-day: Nifty's gap, the stock's betas from the days before, and the predicted gap."""
    n = d[d["sym"] == "NIFTY"][["day", "gap"]].rename(columns={"gap": "ngap"})
    t = d[d["sym"] != "NIFTY"].merge(n, on="day", how="inner").merge(w, on="day", how="left")
    t = t.sort_values(["sym", "day"]).reset_index(drop=True)
    out = []
    for s, g in t.groupby("sym", sort=False):
        g = g.copy()
        g["beta"] = _roll_beta(g["gap"], g["ngap"])
        g["resid"] = g["gap"] - g["beta"].fillna(1.0) * g["ngap"]
        for f in FACTORS:
            if f in g:
                fx = g[f].fillna(0) / 100
                g[f"b_{f}"] = _roll_beta(g["resid"], fx)
        out.append(g)
    t = pd.concat(out, ignore_index=True)
    t["world_part"] = 0.0
    for f in FACTORS:
        if f"b_{f}" in t:
            t["world_part"] += (t[f"b_{f}"].fillna(0) * t[f].fillna(0) / 100)
    t["pred_mkt"] = t["beta"].fillna(1.0) * t["ngap"]
    t["pred"] = t["pred_mkt"] + t["world_part"]
    return t


def evaluate(t: pd.DataFrame, since: str) -> dict:
    te = t[(t["day"] >= since) & t["beta"].notna()]
    if not len(te):
        return {}
    def r2(y, p):
        return round(float(1 - ((y - p) ** 2).sum() / ((y - y.mean()) ** 2).sum()), 3)
    big = te["world_part"].abs() >= te["world_part"].abs().quantile(0.9)
    res = te["gap"] - te["pred_mkt"]
    return {"days": int(te["day"].nunique()), "rows": int(len(te)),
            "r2_nifty_only": r2(te["gap"], te["pred_mkt"]), "r2_with_world": r2(te["gap"], te["pred"]),
            "resid_r2_world": r2(res, te["world_part"]),
            "dir_right_world_top10": round(float((np.sign(te.loc[big, "world_part"]) == np.sign(res[big])).mean()), 3),
            "dir_right_nifty_x_beta": round(float((np.sign(te["pred_mkt"]) == np.sign(te["gap"]))[te["ngap"].abs() > 0.002].mean()), 3)}


def betas_now(t: pd.DataFrame) -> dict:
    """Each stock's latest betas (from the newest WIN days), for the live map."""
    out = {}
    for s, g in t.groupby("sym", sort=False):
        g = g.sort_values("day")
        # one more step: include the last day itself (the live day comes after it)
        last = {}
        for col, y, x in [("beta", g["gap"], g["ngap"])] + [(f"b_{f}", g["resid"], g[f].fillna(0) / 100) for f in FACTORS if f in g]:
            yy, xx = y.tail(WIN), x.tail(WIN)
            if len(yy) < MIN or float(xx.var()) <= 0:
                continue
            b = float(np.cov(yy, xx)[0, 1] / xx.var()) * len(yy) / (len(yy) + SHRINK)
            last[col] = round(b, 4)
        md = g["med_dr"].dropna()
        last["med_dr"] = round(float(md.iloc[-1]), 5) if len(md) else None
        last["normal_gap"] = round(float(g["gap"].abs().tail(60).median()), 5)
        out[s] = last
    return out


def run(data_dir, log=print, should_stop=lambda: False, mom: pd.DataFrame | None = None, glob: pd.DataFrame | None = None,
        sectors: dict | None = None) -> dict:
    from . import bigmove as B
    t0 = time.time()
    if mom is None:
        mom = B.extract(data_dir, log=log, should_stop=should_stop)
    if mom is None or not len(mom):
        return save(data_dir, {"ok": False, "why": "no option history yet", "as_of": time.time()})
    if glob is None:
        p = Path(data_dir) / "history" / "global_daily.parquet"
        from . import histwin as _hw                 # 3.57: recorded days only
        glob = _hw.frame(pd.read_parquet(p), "date") if p.exists() else None
    d = daily(mom)
    t = table(d, world(glob, list(d["day"])))
    days = sorted(t["day"].unique())
    since = days[-min(120, len(days) // 3)] if days else None
    ev = evaluate(t, since) if since else {}
    res = {"ok": True, "as_of": time.time(), "secs": round(time.time() - t0), "test_from": since, "test": ev,
           "betas": betas_now(t), "factors": list(FACTORS),
           "note": "A stock opens mostly with Nifty (its beta); its own world moves and its evening news add to that. "
                   "Size is more reliable than direction."}
    log(f"next-day opening map: {len(res['betas'])} stocks; unseen days R2 {ev.get('r2_nifty_only')} (Nifty x beta) -> "
        f"{ev.get('r2_with_world')} (with the world)")
    return save(data_dir, res)


def save(data_dir, res: dict) -> dict:
    p = Path(data_dir) / OUT
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=str))
    tmp.replace(p)
    return res


_C: dict = {}


def view(data_dir) -> dict:
    p = Path(data_dir) / OUT
    try:
        mt = p.stat().st_mtime
    except OSError:
        return {"ok": False, "why": "not built yet"}
    hit = _C.get(str(p))
    if hit and hit[0] == mt:
        return hit[1]
    try:
        v = json.loads(p.read_text())
    except Exception:
        v = {"ok": False, "why": "unreadable"}
    _C[str(p)] = (mt, v)
    return v


def map_now(v: dict, nifty_gap_pct: float | None, world_chg: dict, news: dict | None = None, sector_of=None,
            top: int = 15) -> dict:
    """Live, before the open: each stock's expected gap (%) = Nifty's gap x beta + world moves x betas; stocks with
    evening news flagged (their gap is usually much bigger, direction rarely known). world_chg: factor -> % change of
    its previous session. sector_of(sym) -> sector name."""
    rows = []
    ng = (nifty_gap_pct or 0) / 100
    for s, b in (v.get("betas") or {}).items():
        mk = (b.get("beta") if b.get("beta") is not None else 1.0) * ng
        wp = sum((b.get(f"b_{f}") or 0) * (world_chg.get(f) or 0) / 100 for f in FACTORS)
        nw = (news or {}).get(s)
        rows.append({"sym": s, "gap_pct": round(100 * (mk + wp), 2), "from_nifty": round(100 * mk, 2),
                     "from_world": round(100 * wp, 2), "normal_pct": round(100 * (b.get("normal_gap") or 0), 2),
                     "news": nw, "sector": sector_of(s) if sector_of else None})
    for r in rows:
        r["size_x"] = round(abs(r["gap_pct"]) / r["normal_pct"], 1) if r["normal_pct"] else None
    up = sorted([r for r in rows if r["gap_pct"] > 0], key=lambda r: -r["gap_pct"])[:top]
    dn = sorted([r for r in rows if r["gap_pct"] < 0], key=lambda r: r["gap_pct"])[:top]
    news_rows = [r for r in rows if r.get("news")][:top]
    sec = {}
    for r in rows:
        if r.get("sector"):
            sec.setdefault(r["sector"], []).append(r["gap_pct"])
    sectors = sorted([{"sector": k, "gap_pct": round(float(np.mean(x)), 2), "n": len(x)} for k, x in sec.items() if len(x) >= 2],
                     key=lambda x: -x["gap_pct"])
    world_lead = sorted(rows, key=lambda r: -abs(r["from_world"]))[:top]
    return {"nifty_gap_pct": nifty_gap_pct, "up": up, "down": dn, "news": news_rows, "sectors": sectors,
            "world_led": [r for r in world_lead if r["from_world"]], "n": len(rows)}
