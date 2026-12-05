"""Correlation network (3.31, idea 3 of the 5 Dec plan): which F&O stocks move together, how much each follows Nifty,
and on which days a stock breaks away from its group (and whether company news was behind it).

Mandeep, 5 Dec 2026: "index sector stock ka weight ke hisab se correlation ... HDFC Bank se ICICI ... Nifty se Sensex
... kaun se factors correlation tod dete hain". The 5 Dec phase 1 test (README) found the same-minute link strong
(peers 0.38) and the next-minute link near zero (0.01): no leader-follower money. What is kept is the map itself, as
facts: each alert records how many of its stock's closest peers and Nifty moved its way in the last 10 minutes
(shadow, graded with the alerts; 4-5 of 5 agreeing raised the 20%-option-move rate from 13% to 16.9% in the test, not
enough to trade on alone), and the page lists today's stocks that broke away from their group.

Gun: the 5-minute prices of the big-move moments (lab/bigmove.py cache), correlations of 5-minute returns over the last
`days` days, the 5 closest peers per stock, beta and correlation to Nifty, and a history of break-away days (a day's move
far from what its peers' move predicts) matched to NSE announcements (lab/newsreact.py). Information only.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

OUT = "peers.json"
CFG = {"days": 60, "top": 5, "min_corr": 0.3, "break_z": 2.5, "agree_min": 10}


def returns(mom: pd.DataFrame, days: int) -> pd.DataFrame:
    """5-minute returns, one column per symbol, rows (day, m) of the last `days` days."""
    keep = sorted(mom["day"].unique())[-days:]
    x = mom[mom["day"].isin(keep)].pivot_table(index=["day", "m"], columns="sym", values="spot", aggfunc="last")
    r = x.groupby(level=0).pct_change()
    return r.dropna(how="all")


def network(r: pd.DataFrame, top: int = 5, min_corr: float = 0.3) -> dict:
    c = r.corr(min_periods=200)
    out = {}
    nf = r.get("NIFTY")
    for s in c.columns:
        if s in ("NIFTY", "BANKNIFTY"):
            continue
        row = c[s].drop([s, "NIFTY", "BANKNIFTY"], errors="ignore").dropna().sort_values(ascending=False)
        peers = [[k, round(float(v), 3)] for k, v in row.head(top).items() if v >= min_corr]
        rec = {"peers": peers}
        if nf is not None:
            both = r[[s, "NIFTY"]].dropna()
            if len(both) > 200:
                v = float(both["NIFTY"].var())
                rec["nifty_corr"] = round(float(both[s].corr(both["NIFTY"])), 3)
                rec["beta"] = round(float(both[s].cov(both["NIFTY"]) / v), 2) if v > 0 else None
        out[s] = rec
    return out


def breaks(mom: pd.DataFrame, net: dict, z: float = 2.5) -> pd.DataFrame:
    """Per stock-day: the day's move (open -> last moment) minus its peers' average day move; a break-away day is one
    whose gap from the peers is z typical gaps away."""
    d = mom.groupby(["sym", "day"]).agg(o=("open", "first"), c=("spot", "last")).reset_index()
    d["mv"] = d["c"] / d["o"] - 1
    piv = d.pivot(index="day", columns="sym", values="mv")
    rows = []
    for s, rec in net.items():
        ps = [p for p, _ in rec.get("peers") or [] if p in piv.columns]
        if len(ps) < 3 or s not in piv.columns:
            continue
        resid = (piv[s] - piv[ps].mean(axis=1)).dropna()
        if len(resid) < 40:
            continue
        sd = float(resid.rolling(40, min_periods=20).std().shift(1).median())
        if not sd > 0:
            continue
        for day, v in resid.items():
            rows.append({"sym": s, "day": day, "resid": float(v), "z": float(v / sd)})
    b = pd.DataFrame(rows)
    if len(b):
        b["break"] = b["z"].abs() >= z
    return b


def news_link(b: pd.DataFrame, ann: pd.DataFrame | None) -> dict:
    """How often a break-away day had company news (that day, or the evening before) vs ordinary days."""
    if ann is None or not len(ann) or not len(b):
        return {}
    from . import newsreact as N
    a = N.prepare(ann)
    a["d"] = [t.date() for t in a["t"]]
    a["d_next"] = a["d"] + pd.Timedelta(days=1)
    days = set(zip(a["sym"], a["d"].astype(str))) | {(s, str(x)) for s, x, w in zip(a["sym"], a["d_next"], a["when"]) if w == "closed"}
    b = b.assign(news=[(s, str(d)) in days for s, d in zip(b["sym"], b["day"])])
    kinds = {}
    br = b[b["break"]]
    if len(br):
        a_by = a.assign(day=a["d"].astype(str)).groupby(["sym", "day"])["kind"].apply(lambda x: sorted(set(x)))
        for s, d in zip(br["sym"], br["day"]):
            for k in a_by.get((s, str(d)), []) or []:
                kinds[k] = kinds.get(k, 0) + 1
    return {"break_days": int(b["break"].sum()), "other_days": int((~b["break"]).sum()),
            "news_on_break": round(float(b.loc[b["break"], "news"].mean()), 3) if b["break"].any() else None,
            "news_on_other": round(float(b.loc[~b["break"], "news"].mean()), 3),
            "kinds_on_break": dict(sorted(kinds.items(), key=lambda kv: -kv[1])[:8])}


def run(data_dir, log=print, should_stop=lambda: False, mom: pd.DataFrame | None = None, ann: pd.DataFrame | None = None) -> dict:
    from . import bigmove as B, newsreact as N
    t0 = time.time()
    if mom is None:
        mom = B.extract(data_dir, log=log, should_stop=should_stop)
    if mom is None or not len(mom):
        return save(data_dir, {"ok": False, "why": "no option history yet", "as_of": time.time()})
    r = returns(mom, CFG["days"])
    net = network(r, CFG["top"], CFG["min_corr"])
    b = breaks(mom[mom["day"] >= sorted(mom["day"].unique())[-250]], net, CFG["break_z"])
    if ann is None:
        ann = N.load_ann(data_dir)
    link = news_link(b, ann)
    pairs = sorted(((s, p, c) for s, rec in net.items() for p, c in rec.get("peers") or [] if s < p), key=lambda x: -x[2])
    res = {"ok": True, "as_of": time.time(), "secs": round(time.time() - t0), "days": CFG["days"], "stocks": len(net),
           "net": net, "top_pairs": [list(x) for x in pairs[:30]], "breaks": link,
           "median_peer_corr": round(float(np.median([c for rec in net.values() for _, c in rec.get("peers") or []] or [0])), 3),
           "note": "Same-5-minute links. The next 5 minutes are not predictable from them (5 Dec test): facts, not a signal."}
    log(f"correlation map: {len(net)} stocks, median closest-peer correlation {res['median_peer_corr']}")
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


def agree(net: dict, sym: str, direction: str, r10: dict) -> dict | None:
    """How many of the stock's closest peers (and Nifty) moved the alert's way over the last 10 minutes.
    r10: symbol -> % move over the last 10 minutes."""
    rec = (net or {}).get(sym) or {}
    ps = [p for p, _ in rec.get("peers") or [] if r10.get(p) is not None]
    if not ps:
        return None
    sgn = 1 if direction == "up" else -1
    k = sum(1 for p in ps if r10[p] * sgn > 0)
    nf = r10.get("NIFTY")
    nfw = None if nf is None else ("with" if nf * sgn > 0.02 else "against" if nf * sgn < -0.02 else "flat")
    return {"agree": k, "of": len(ps), "nifty": nfw, "peers": ps}


def today_breaks(net: dict, day_moves: dict, z_sd: dict | None = None, top: int = 8) -> list:
    """Live: stocks furthest from their peers today (day move minus the peers' average day move, in %)."""
    out = []
    for s, rec in (net or {}).items():
        ps = [p for p, _ in rec.get("peers") or [] if day_moves.get(p) is not None]
        if len(ps) < 3 or day_moves.get(s) is None:
            continue
        gap = day_moves[s] - float(np.mean([day_moves[p] for p in ps]))
        out.append({"sym": s, "move": round(day_moves[s], 2), "peers_move": round(float(np.mean([day_moves[p] for p in ps])), 2),
                    "gap": round(gap, 2), "peers": ps[:3]})
    out.sort(key=lambda x: -abs(x["gap"]))
    return out[:top]
