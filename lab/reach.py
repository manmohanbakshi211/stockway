"""How far can it go (3.32): odds that a stock or index travels a given distance within the next hour, and odds that
the day's high (or low) is already in, from our own 1-minute history.

Mandeep, 5 Dec 2026: "target tak jaana kitna aasaan or kitna mushkil ... day ka high ya low jo already hai vo lag gya
hai ya nahi ... reversals". Distances are in units of the symbol's typical day (median high - low of the 20 days
before), so one table serves every stock and index; the odds depend on the time of day and on how active the symbol
has been in the last 30 minutes. Checked before building (157 F&O stocks + Nifty + Bank Nifty, Sep 2024 - Dec 2026,
older days vs the 6 newest months): the tables held, e.g. 0.3 typical days up within an hour at 09:30-10:00 38% vs 40%,
at 12:00-13:00 22% vs 22%; the day's high already in at 11:00-12:00 when the stock is down 0.6+ typical days 88% vs 91%.

Gun: the big-move moments (lab/bigmove.py: the furthest move up / down in the next 60 minutes, the day's full high /
low) -> tables -> lookups used by the option buyer's map (live/optmap.py) and kept on alerts. Information only.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

OUT = "reach.json"
TB = [0, 45, 105, 165, 225, 375]
TB_NAMES = ["09:30-10:00", "10:00-11:00", "11:00-12:00", "12:00-13:00", "13:00-15:30"]
MV = [-99, -0.6, -0.3, 0.3, 0.6, 99]
MV_NAMES = ["down big", "down", "flat", "up", "up big"]
DIST = [0.1, 0.2, 0.3, 0.4, 0.5, 0.75, 1.0]


def prepare(mom: pd.DataFrame) -> pd.DataFrame:
    from . import bigmove as B
    d = mom.merge(B.day_stats(mom), on=["sym", "day"], how="left") if "med_dr" not in mom else mom
    d = d[d["med_dr"].notna() & (d["med_dr"] > 0) & d["fx_up"].notna()].copy()
    d["act"] = d["rng30"] / d["med_dr"]
    d["upn"] = d["fx_up"] / d["med_dr"]
    d["dnn"] = -d["fx_dn"] / d["med_dr"]
    d["mvn"] = d["daymove"] / d["med_dr"]
    d["hi_in"] = (d["spot"] * (1 + d["dayhi"]) >= d["day_hi"] * (1 - 1e-4)).astype(int)
    d["lo_in"] = (d["spot"] * (1 + d["daylo"]) <= d["day_lo"] * (1 + 1e-4)).astype(int)
    d["tb"] = pd.cut(d["m"], TB, labels=False, right=False)
    return d


def tables(d: pd.DataFrame, act_cuts: list) -> dict:
    d = d.assign(ab=np.digitize(d["act"], act_cuts), mb=pd.cut(d["mvn"], MV, labels=False))
    up, dn = {}, {}
    for (tb, ab), g in d.groupby(["tb", "ab"]):
        k = f"{int(tb)}|{int(ab)}"
        up[k] = [round(float((g["upn"] >= x).mean()), 3) for x in DIST]
        dn[k] = [round(float((g["dnn"] >= x).mean()), 3) for x in DIST]
    hi, lo, n = {}, {}, {}
    for (tb, mb), g in d.groupby(["tb", "mb"]):
        k = f"{int(tb)}|{int(mb)}"
        hi[k], lo[k], n[k] = round(float(g["hi_in"].mean()), 3), round(float(g["lo_in"].mean()), 3), int(len(g))
    return {"up": up, "down": dn, "high_in": hi, "low_in": lo, "n": n}


def learn(data_dir, log=print, should_stop=lambda: False, mom: pd.DataFrame | None = None, test_days: int = 120) -> dict:
    from . import bigmove as B
    t0 = time.time()
    if mom is None:
        mom = B.extract(data_dir, log=log, should_stop=should_stop)
    if mom is None or not len(mom) or "fx_up" not in mom:
        return save(data_dir, {"ok": False, "why": "no option history moments yet", "as_of": time.time()})
    d = prepare(mom)
    days = sorted(d["day"].unique())
    cut = days[-min(test_days, len(days) // 3)]
    tr, te = d[d["day"] < cut], d[d["day"] >= cut]
    act_cuts = [round(float(x), 3) for x in np.quantile(tr["act"], [0.2, 0.4, 0.6, 0.8])]
    a, b = tables(tr, act_cuts), tables(te, act_cuts)
    diffs = [abs(x - y) for k in a["up"] if k in b["up"] for x, y in zip(a["up"][k], b["up"][k])]
    hd = [abs(a["high_in"][k] - b["high_in"][k]) for k in a["high_in"] if k in b["high_in"] and b["n"].get(k, 0) >= 500]
    res = {"ok": True, "as_of": time.time(), "secs": round(time.time() - t0), "rows": int(len(d)), "days": len(days),
           "act_cuts": act_cuts, "dist": DIST, "tb": TB_NAMES, "mv": MV_NAMES, "test_from": cut,
           "check": {"reach_mean_abs_diff": round(float(np.mean(diffs)), 3) if diffs else None,
                     "high_in_mean_abs_diff": round(float(np.mean(hd)), 3) if hd else None},
           **tables(d, act_cuts)}
    log(f"reach tables: {len(d):,} moments; older vs newest days differ by {res['check']['reach_mean_abs_diff']} (reach), "
        f"{res['check']['high_in_mean_abs_diff']} (day high in)")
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


def _tb(m: int) -> int:
    return int(np.clip(np.searchsorted(TB, m, side="right") - 1, 0, len(TB_NAMES) - 1))


def odds(v: dict, m: int, act: float | None, dist_n: float, side: str) -> float | None:
    """Chance (0-1) of travelling dist_n typical days `side` ("up" / "down") within the next hour."""
    if not v.get("ok") or dist_n is None or not np.isfinite(dist_n) or dist_n < 0:
        return None
    ab = int(np.digitize([act], v["act_cuts"])[0]) if act is not None and np.isfinite(act) else 2   # unknown: middle
    row = (v.get(side) or {}).get(f"{_tb(m)}|{ab}")
    if not row:
        return None
    xs = v["dist"]
    if dist_n <= xs[0]:
        return float(row[0]) + (1 - float(row[0])) * (1 - dist_n / xs[0])
    if dist_n >= xs[-1]:
        return float(row[-1]) * max(0.0, 1 - (dist_n - xs[-1]) / xs[-1])
    return float(np.interp(dist_n, xs, row))


def day_extreme_in(v: dict, m: int, move_n: float | None) -> dict | None:
    """Chance the day's high / low is already in, from the time of day and how far it has moved since the open."""
    if not v.get("ok") or move_n is None or not np.isfinite(move_n):
        return None
    mb = int(np.clip(np.searchsorted(MV, move_n, side="right") - 1, 0, len(MV_NAMES) - 1))
    k = f"{_tb(m)}|{mb}"
    if k not in (v.get("high_in") or {}):
        return None
    return {"high_in": v["high_in"][k], "low_in": v["low_in"][k], "n": (v.get("n") or {}).get(k)}
