"""3.16 Router Lab: the Day Router's whole policy (rules/router.json) on Lab days its reads never learnt from.

Mandeep, 29 Nov 2026: "no matter what we have to reach that (3% a day) ... jo best nikal sakein hum vo banana hai".
This is the honest scoreboard for that goal. For every index-day of the Lab's bar table (Nifty, Bank Nifty):
  - the day-type read (lab/daytype.py) and the direction read (lab/disha.py) at each checkpoint, both walked forward
    by month (a month is read only by models trained on the months before it), so every read is out of sample;
  - the router's play from those reads (live/router.py decide(), the same function live): expiry-day straddle sell,
    quiet-day straddle sell, a call / put buy on a confident direction read, or the small "weak" buy;
  - the play's money from the Lab's own simulation (1-minute option prices, slippage, every charge), sized on the
    capital: buys spend up to buy_budget_pct of it on premium, sells need the margin (12% of the notional per lot).
Per variant (rules/router.json "variants": champion vs challengers): rupees and % of capital a day, the share of
days at or above the target (3%), green days, worst day, max drawdown, first half vs second half, and each play's
record. Also: the quiet-day threshold, the direction-confidence threshold and every buy exit on the confident days,
each by half. Read-only research (data/router_lab.json); nothing here trades or orders anything.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

OUT = "router_lab.json"
IDX = ["NIFTY", "BANKNIFTY"]


def _r(x, n=0):
    try:
        x = float(x)
        return round(x, n) if np.isfinite(x) else None
    except Exception:
        return None


def daytype_oos(df: pd.DataFrame, at: int) -> pd.DataFrame:
    """The day-type forecaster walked forward by month at bar `at`: (date, sym, p_trend, p_range, p_quiet) in %."""
    from . import daytype as DT
    c = DT.cfg()
    ck = {**c, "at_tod": at}
    t, cols = DT.table(df, ck)
    cols = [k for k in cols if t[k].notna().mean() >= float(c.get("min_fact_share", 0.5))]
    runs = []
    for name, spec in (c.get("models") or {"logit": {}}).items():
        try:
            runs.append(DT.walk(t, cols, name, spec, ck, preds=True))
        except Exception:
            pass
    runs = [w for w in runs if w.get("tested_days")]
    if not runs:
        return pd.DataFrame(columns=["date", "sym", "p_trend", "p_range", "p_quiet"])
    champ = max(runs, key=lambda w: w["logloss_skill"])
    month = t["date"].astype(str).str[:7].to_numpy()
    months = sorted(set(month))
    tested = []
    for mo in months[int(len(months) * float(ck.get("first_test_share", 0.5))):]:
        tr, te = month < mo, month == mo
        if tr.sum() >= 60 and te.any():
            tested += list(np.where(te)[0])
    o = t.iloc[tested][["date", "sym"]].copy()
    P = champ["_P"]
    o["p_trend"], o["p_range"], o["p_quiet"] = 100 * P[:, 0], 100 * P[:, 1], 100 * P[:, 2]
    o["date"] = o["date"].astype(str).str[:10]
    return o.reset_index(drop=True)


def disha_oos(df: pd.DataFrame, at: int, data_dir) -> tuple[pd.DataFrame, dict]:
    """The direction forecaster walked forward at bar `at` with its champion candidate (from data_dir/disha.json; the
    best skill now if there is none): (date, sym, p_up %, conf 0-100)."""
    from . import disha as DS
    c = DS.cfg()
    t, base_cols, _rep = DS.table(df, c, at, data_dir)
    sc = DS.source_cols(t)
    ok = lambda k: t[k].notna().mean() >= float(c.get("min_fact_share", 0.4))
    base_cols = [k for k in base_cols if ok(k)]
    champ = None
    try:
        info = json.loads((Path(data_dir) / DS.OUT).read_text())["checkpoints"][str(at)]["champion"]
        champ = (info["set"], info["model"])
    except Exception:
        pass
    cands = [champ] if champ else [(s, m) for s in (c.get("source_sets") or {"bars": []}) for m in (c.get("models") or {"logit": {}})]
    best = None
    for set_name, model in cands:
        srcs = (c.get("source_sets") or {}).get(set_name, [])
        cols = base_cols + [k for s in srcs for k in sc.get(s, []) if ok(k) and k not in base_cols]
        w = DS.walk(t, cols, model, (c.get("models") or {}).get(model) or {}, c, preds=True)
        if w.get("n") and (best is None or (w.get("skill") or -99) > (best.get("skill") or -99)):
            best = {**w, "set": set_name}
    if best is None:
        return pd.DataFrame(columns=["date", "sym", "p_up", "conf"]), {}
    o = t.iloc[best["_I"]][["date", "sym"]].copy()
    o["ds_trusted"] = bool(DS.trusted(best, c))
    o["p_up"] = 100 * best["_P"]
    o["conf"] = np.abs(best["_P"] - 0.5) * 200
    o["date"] = o["date"].astype(str).str[:10]
    return o.reset_index(drop=True), {k: v for k, v in best.items() if k not in ("_P", "_I")}


def outcomes(data_dir, cks: list, exits: list) -> pd.DataFrame:
    """Per (date, sym, tod): straddle sell P&L / margin per lot, call and put buy P&L per lot for each exit, premium."""
    from .factory import cache_path
    import pyarrow.parquet as pq
    f = cache_path(data_dir)
    have = set(pq.ParquetFile(f).schema.names)
    cols = [k for k in ["sym", "date", "tod", "dir", "dte", "premium", "pnl_ss50", "pnl_ss35", "pnl_ss25"]
            + ["pnl_" + e for e in exits] if k in have]
    b = pq.read_table(f, columns=cols, filters=[("sym", "in", IDX), ("tod", "in", [float(x) for x in cks])]).to_pandas()
    from . import histwin as _hw                          # 3.58: the recorded days only
    b = _hw.frame(b, "date")
    b["date"] = b["date"].astype(str).str[:10]
    s = b[b["dir"] == 0].drop(columns=["dir"]).rename(columns={"premium": "margin"})
    s = s[[k for k in ["sym", "date", "tod", "dte", "margin", "pnl_ss50", "pnl_ss35", "pnl_ss25"] if k in s.columns]]
    out = s
    for d, nm in ((1, "up"), (-1, "dn")):
        x = b[b["dir"] == d][["sym", "date", "tod", "premium"] + [c for c in b.columns if c.startswith("pnl_")
                                                               and not c.startswith("pnl_ss")]]
        x = x.rename(columns={c: f"{nm}_{c[4:]}" for c in x.columns if c.startswith("pnl_")} | {"premium": f"prem_{nm}"})
        out = out.merge(x, on=["sym", "date", "tod"], how="outer")
    return out


def _merge_cfg(base: dict, over: dict) -> dict:
    out = json.loads(json.dumps(base))
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge_cfg(out[k], v)
        else:
            out[k] = v
    return out


def simulate(R: pd.DataFrame, rc: dict, capital: float) -> dict:
    """The policy on every tested day (R: one row per date x sym x checkpoint with reads and outcomes)."""
    from live.router import decide
    cks = [int(x) for x in rc.get("checkpoints") or [60]]
    day_pnl, trades = {}, []
    for date, g in R.groupby("date", sort=True):
        free = capital
        tot = 0.0
        for sym in [s for s in IDX if s in set(g["sym"])]:
            gs = g[g["sym"] == sym].set_index("tod")
            for i, ck in enumerate(cks):
                if ck not in gs.index:
                    continue
                r = gs.loc[ck]
                read = {"p_trend": r.get("p_trend"), "p_quiet": r.get("p_quiet"), "p_up": r.get("p_up"), "conf": r.get("conf"),
                        "ds_trusted": bool(r.get("ds_trusted"))}
                d = decide(rc, sym, ck, read, expiry=bool(r.get("dte") is not None and r.get("dte") < 0.5),
                           last=(i == len(cks) - 1))
                if not d:
                    continue
                if d["play"] in ("expiry_sell", "quiet_sell"):
                    m, pnl = r.get("margin"), r.get(f"pnl_ss{int(d.get('stop_pct') or 50)}")
                    if not (m and np.isfinite(m) and pnl is not None and np.isfinite(pnl)):
                        break
                    lots = int(min(free, capital * float(rc.get("sell_margin_pct", 100)) / 100) // m)
                    need = lots * m
                else:
                    side = "up" if d["side"] == "up" else "dn"
                    prem, pnl = r.get(f"prem_{side}"), r.get(f"{side}_{d['exit']}")
                    if not (prem and np.isfinite(prem) and pnl is not None and np.isfinite(pnl)):
                        break
                    lots = int(d["lots"]) if d.get("lots") else int(capital * float(rc.get("buy_budget_pct", 30)) / 100 // prem)
                    lots = min(lots, int(free // prem))
                    need = lots * prem
                if lots < 1:
                    break
                free -= need
                tot += pnl * lots
                trades.append({"date": date, "sym": sym, "at": ck, "play": d["play"], "lots": lots, "pnl": pnl * lots,
                               "per_lot": pnl})
                break                                   # one play per index per day
        day_pnl[date] = tot
    return _report(pd.Series(day_pnl).sort_index(), pd.DataFrame(trades), capital, float(rc.get("target_pct", 3)))


def _report(v: pd.Series, T: pd.DataFrame, capital: float, target: float) -> dict:
    if not len(v):
        return {"days": 0}
    pct = v / capital * 100
    eq = v.cumsum()

    def part(x: pd.Series) -> dict:
        p = x / capital * 100
        return {"days": int(len(x)), "total": _r(x.sum()), "avg_day": _r(x.mean()), "avg_pct": _r(p.mean(), 3),
                "green_pct": _r(100 * (x > 0).mean(), 1), "target_days_pct": _r(100 * (p >= target).mean(), 1)}
    h = len(v) // 2
    out = {**part(v), "worst_day": _r(v.min()), "best_day": _r(v.max()), "max_dd": _r((eq - eq.cummax()).min()),
           "first": str(v.index[0]), "last": str(v.index[-1]), "halves": [part(v.iloc[:h]), part(v.iloc[h:])],
           "by_year": {y: _r(g.sum()) for y, g in v.groupby(v.index.str[:4])}}
    out["months_green_pct"] = _r(100 * (v.groupby(v.index.str[:7]).sum() > 0).mean(), 1)
    if len(T):
        out["plays"] = {p: {"n": int(len(g)), "avg_lot": _r(g["per_lot"].mean()), "total": _r(g["pnl"].sum()),
                            "win_pct": _r(100 * (g["pnl"] > 0).mean(), 1), "avg_lots": _r(g["lots"].mean(), 1)}
                        for p, g in T.groupby("play")}
    out["pct_day_needed_for_target"] = target
    return out


def studies(R: pd.DataFrame, rc: dict, exits: list) -> dict:
    """Thresholds and exits, each by half, on the out-of-sample reads."""
    out = {"quiet": {}, "conf": {}, "exits": {}}
    halves = lambda x: [x.iloc[: len(x) // 2], x.iloc[len(x) // 2:]]
    st = lambda x: {"n": int(x.notna().sum()), "avg": _r(x.mean()), "win": _r(100 * (x > 0).mean(), 1)} if x.notna().sum() >= 10 else {"n": int(x.notna().sum())}
    ne = R[(R["dte"].fillna(9) >= 0.5)].sort_values("date")
    for ck in rc.get("checkpoints") or [60]:
        g = ne[ne["tod"] == ck]
        out["quiet"][str(ck)] = {str(q): {"all": st(g[g["p_quiet"] >= q]["pnl_ss50"]),
                                          "halves": [st(h[h["p_quiet"] >= q]["pnl_ss50"]) for h in halves(g)]}
                                 for q in rc.get("quiet_grid") or [45]}
        a = R[R["tod"] == ck].sort_values("date").dropna(subset=["p_up"])
        ex = (rc.get("plays") or {}).get("dir_buy", {}).get("exit", "trail")
        pick = lambda x, e: pd.Series(np.where(x["p_up"] >= 50, x.get(f"up_{e}"), x.get(f"dn_{e}")), index=x.index, dtype=float)
        out["conf"][str(ck)] = {}
        for th in rc.get("conf_grid") or [12]:
            x = a[a["conf"] >= th]
            out["conf"][str(ck)][str(th)] = {"all": st(pick(x, ex)), "halves": [st(pick(h[h["conf"] >= th], ex)) for h in halves(a)]}
        th = float((rc.get("plays") or {}).get("dir_buy", {}).get("min_conf", 12))
        x = a[a["conf"] >= th]
        out["exits"][str(ck)] = {e: {"all": st(pick(x, e)), "halves": [st(pick(h[h["conf"] >= th], e)) for h in halves(a)]}
                                 for e in exits if f"up_{e}" in a.columns}
    return out


def run(data_dir, log=print, capital: float = 500000.0, should_stop=lambda: False) -> dict:
    t0 = time.time()
    from live.router import cfg as rcfg
    from . import daytype as DT, disha as DS
    from .factory import cache_path, EXITS
    from .exits import STYLES
    data_dir = Path(data_dir)
    if not cache_path(data_dir).exists():
        return _save(data_dir, {"note": "No Lab bar table here yet.", "made": time.time()})
    from . import histwin as _hw                          # 3.58: on fewer recorded days than the Lab needs it waits and
    import pyarrow.parquet as _pq58                       # saves nothing (the earlier test result stays)
    _n58 = _hw.days(_hw.frame(_pq58.read_table(cache_path(data_dir), columns=["date"]).to_pandas(), "date"))
    if _n58 < _hw.lab_min_days():
        log(f"Router Lab {_hw.wait_note(_n58)}")
        return {"note": f"Router Lab {_hw.wait_note(_n58)}", "kept": True}
    rc = rcfg()
    cks = [int(x) for x in rc.get("checkpoints") or [60]]
    import pyarrow.parquet as pq
    have = set(pq.ParquetFile(cache_path(data_dir)).schema.names)
    exits = [e for e in list(EXITS) + list(STYLES) if "pnl_" + e in have]
    exits += [c[4:] for c in have if c.startswith("pnl_x")]
    dtc = DT.cfg()
    df_dt = DT._read_table(data_dir, dtc)
    df_ds = DS.read_bars(data_dir)
    parts, dinfo = [], {}
    for ck in cks:
        if should_stop():
            break
        a = daytype_oos(df_dt, ck)
        b, info = disha_oos(df_ds, ck, data_dir)
        dinfo[str(ck)] = {k: info.get(k) for k in ("set", "model", "n", "acc", "acc_conf", "acc_base", "skill", "money_conf_avg")}
        dinfo[str(ck)]["trusted"] = bool(len(b) and b["ds_trusted"].iloc[0])
        m = a.merge(b, on=["date", "sym"], how="inner")
        m["tod"] = float(ck)
        parts.append(m)
        log(f"Router Lab {DS.hhmm(ck)}: {len(m)} unseen index-days with both reads")
    del df_dt, df_ds
    if not parts:
        return _save(data_dir, {"note": "no out-of-sample reads", "made": time.time()})
    reads = pd.concat(parts, ignore_index=True)
    O = outcomes(data_dir, cks, exits)
    R = reads.merge(O, on=["date", "sym", "tod"], how="left")
    days = sorted(set(R["date"]))
    R = R[R["date"].isin(days)]
    res = {"made": time.time(), "capital": capital, "target_pct": rc.get("target_pct"), "days": len(days),
           "first": days[0] if days else None, "last": days[-1] if days else None, "disha": dinfo, "variants": {}}
    for name, over in (rc.get("variants") or {"router": {}}).items():
        try:
            res["variants"][name] = simulate(R, _merge_cfg(rc, over), capital)
        except Exception as e:                           # one broken variant is skipped, the rest still run
            res["variants"][name] = {"error": str(e)[:160]}
    try:
        res["studies"] = studies(R, rc, exits)
    except Exception as e:
        res["studies"] = {"error": str(e)[:160]}
    v = res["variants"].get("router") or {}
    res["secs"] = round(time.time() - t0, 1)
    log(f"Router Lab: {len(days)} unseen days {res['first']} to {res['last']}: router {v.get('avg_day')} a day "
        f"({v.get('avg_pct')}% of {capital:,.0f}), green {v.get('green_pct')}%, days at {rc.get('target_pct')}%+: "
        f"{v.get('target_days_pct')}%, max drawdown {v.get('max_dd')}")
    return _save(data_dir, res)


def _save(data_dir, res: dict) -> dict:
    p = Path(data_dir) / OUT
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    tmp.replace(p)
    return res


def load(data_dir) -> dict | None:
    try:
        return json.loads((Path(data_dir) / OUT).read_text())
    except Exception:
        return None
