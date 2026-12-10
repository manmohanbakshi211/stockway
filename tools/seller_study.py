"""3.15 study (29 Nov 2026): where does this system make money? The research behind the seller engine. Read-only.

    python3 tools/seller_study.py <lab_dir> [structure risk daytype momentum]

<lab_dir> is a Lab folder with lab/factory_bars.parquet (3.47: the 5-year Lab it first ran on is cut). For "daytype" the app's own
day-type forecaster (lab/daytype.py) is walked forward month by month on the same table, so every read is from a
month it never saw. "momentum" needs <lab_dir>/../history/<index>/minutes.parquet (or <lab_dir>/history). P&L is the
Lab's own simulation: 1-minute option closes, slippage, every charge, rupees per lot.

First run (the Mac's 5-year Lab, 2021-01 to 2026-11; train to 2024-07-08, validation to 2025-09-08, holdout after):
  structure  Selling the ATM straddle with a stop on each leg, no other condition: on Nifty's expiry day positive in
             every period at every entry 10:00-11:15 with 25 / 35 / 50% stops (53 of 54 cells); 10:15 with 50%:
             train +647 a trade (181 days, t 3.9), validation +924 (55), holdout +617 (56). Every other day lost in every
             period (-100 to -500 a trade). Bank Nifty's expiry days were mixed (one expiry a month since Nov 2024).
  risk       Nifty expiry day, 10:15, 50% stop, 1 lot: 292 days, +2,02,463, 76% won, profit factor 2.08, worst day
             -7,244, max drawdown -18,311, longest losing run 3, every year positive (2021 +50.7K ... 2026 +12.6K to
             3 Nov); with 1% / 2% extra slippage in and out still +1,65,898 / +1,29,334. 2022-02-24 lost -6,388.
  daytype    Unseen days Dec 2023 - Nov 2026: buying the morning's way with the trailing (Chandelier) exit lost at 10:15,
             10:45, 11:15 and 12:15, even when the read called a trend day (p >= 0.45: -149 to +37 a trade); selling on
             predicted range days still lost on non-expiry days. On Nifty's expiry days, skipping the days the 10:15
             read called likely trend (p >= 0.45) made +1,07,535 vs +93,685 with max drawdown -9,666 vs -15,004, better
             in both halves.
  momentum   The first half-hour predicting the last half-hour (Gao, Han, Li & Zhou, 2018) does not hold on Nifty /
             Bank Nifty 2022-2026: correlation about 0, right 47-53%, not the same sign in both halves.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PERIODS = [("train", "2021-01-01", "2024-07-08"), ("valid", "2024-07-09", "2025-09-08"), ("hold", "2025-09-09", "2099-12-31")]
STUDIES = ("structure", "risk", "daytype", "momentum")
IDX = ["NIFTY", "BANKNIFTY"]


def stats(v: pd.Series) -> dict:
    """n, average, win %, profit factor, t (mean / standard error), worst; rupees per trade."""
    v = pd.Series(v).dropna()
    if len(v) < 5:
        return {"n": int(len(v))}
    w, l = v[v > 0].sum(), -v[v < 0].sum()
    return {"n": int(len(v)), "avg": round(float(v.mean())), "win": round(100 * float((v > 0).mean())),
            "pf": round(float(w / l), 2) if l else None, "t": round(float(v.mean() / (v.std() / np.sqrt(len(v)))), 2),
            "worst": round(float(v.min()))}


def curve(day_pnl: pd.Series) -> dict:
    """Total, max drawdown and the longest run of losing days of a day-by-day P&L."""
    v = pd.Series(day_pnl).dropna().sort_index()
    eq = v.cumsum()
    run = best = 0
    for x in v.values:
        run = run + 1 if x < 0 else 0
        best = max(best, run)
    return {"days": int(len(v)), "total": round(float(v.sum())), "max_dd": round(float((eq - eq.cummax()).min())) if len(v) else 0,
            "losing_run": best}


def sell_rows(lab_dir) -> pd.DataFrame:
    import pyarrow.parquet as pq
    f = Path(lab_dir) / "lab" / "factory_bars.parquet"
    t = pq.read_table(f, columns=["sym", "date", "tod", "dte", "prem_pct", "premium", "pnl_ss25", "pnl_ss35", "pnl_ss50", "dir"],
                      filters=[("dir", "=", 0), ("sym", "in", IDX)]).to_pandas()
    t["date"] = pd.to_datetime(t["date"]).dt.date.astype(str)
    t["straddle_rs"] = t.prem_pct / 100 * t.premium / 0.12          # the Lab's premium column is 12% of the notional
    return t


def study_structure(lab_dir, log=print) -> dict:
    t = sell_rows(lab_dir)
    t["dteb"] = np.where(t.dte < 0.5, "expiry", np.where(t.dte < 2.5, "1-2", "3+"))
    out = {}
    for sym in IDX:
        for tod in (45, 60, 75, 90, 105, 120):
            for db in ("expiry", "1-2", "3+"):
                g = t[(t.sym == sym) & (t.tod == tod) & (t.dteb == db)]
                for s in ("pnl_ss25", "pnl_ss35", "pnl_ss50"):
                    out[f"{sym} {tod} {db} {s[4:]}"] = {n: stats(g[(g.date >= a) & (g.date <= b)][s]) for n, a, b in PERIODS}
    x = out["NIFTY 60 expiry ss50"]
    log("structure: Nifty expiry 10:15 ss50 " + " | ".join(f"{k} {v.get('avg')} (n {v.get('n')})" for k, v in x.items()))
    return out


def study_risk(lab_dir, log=print) -> dict:
    t = sell_rows(lab_dir)
    x = t[(t.sym == "NIFTY") & (t.dte < 0.5)]
    one = x[x.tod == 60].set_index("date")
    out = {}
    for s in ("pnl_ss50", "pnl_ss35"):
        v = one[s].dropna()
        lad = x[x.tod.isin([45, 60, 75, 90, 105])].groupby("date")[s].mean().dropna()
        r = {"one_10_15": {**stats(v), **curve(v)}, "ladder_10_00_11_00": {**stats(lad), **curve(lad)}}
        for k in (1, 2):
            r[f"extra_slip_{k}pct"] = curve(v - (one["straddle_rs"] * k / 100 * 2).reindex(v.index))
        r["by_year"] = {y: round(float(g.sum())) for y, g in v.groupby(v.index.str[:4])}
        r["worst_days"] = [(d, round(float(p))) for d, p in v.sort_values().head(8).items()]
        out[s[4:]] = r
    log(f"risk: Nifty expiry 10:15 ss50: {out['ss50']['one_10_15']}")
    return out


def daytype_reads(lab_dir, at: int) -> pd.DataFrame:
    """The app's day-type forecaster walked forward by month on the Lab table: one read per unseen index-day."""
    import pyarrow.parquet as pq
    from lab import daytype as DT
    c = DT.cfg()
    ck = {**c, "at_tod": at}
    f = Path(lab_dir) / "lab" / "factory_bars.parquet"
    have = set(pq.ParquetFile(f).schema.names)
    want = [k for k in dict.fromkeys(DT.BASE_COLS + list(c["facts"])) if k in have]
    df = pq.read_table(f, columns=want, filters=[("sym", "in", IDX)]).to_pandas()
    t, cols = DT.table(df, ck)
    cols = [k for k in cols if t[k].notna().mean() >= float(c.get("min_fact_share", 0.5))]
    runs = [DT.walk(t, cols, name, spec, ck, preds=True) for name, spec in (c.get("models") or {"logit": {}}).items()]
    champ = max([w for w in runs if w.get("tested_days")], key=lambda w: w["logloss_skill"])
    month = t["date"].astype(str).str[:7].to_numpy()
    months = sorted(set(month))
    tested = []
    for mo in months[int(len(months) * float(ck.get("first_test_share", 0.5))):]:
        tr, te = month < mo, month == mo
        if tr.sum() >= 60 and te.any():
            tested += list(np.where(te)[0])
    o = t.iloc[tested][["date", "sym", "label", "day_ret", "gap"]].copy()
    P = champ["_P"]
    o["p_trend"], o["p_range"], o["p_quiet"] = P[:, 0], P[:, 1], P[:, 2]
    o["date"] = pd.to_datetime(o["date"]).dt.date.astype(str)
    return o


def study_daytype(lab_dir, log=print) -> dict:
    import pyarrow.parquet as pq
    f = Path(lab_dir) / "lab" / "factory_bars.parquet"
    B = pq.read_table(f, columns=["sym", "date", "tod", "dir", "dte", "pnl_chand", "pnl_ss50"], filters=[("sym", "in", IDX)]).to_pandas()
    B["date"] = pd.to_datetime(B["date"]).dt.date.astype(str)
    out = {}
    for at in (60, 90, 120, 180):
        p = daytype_reads(lab_dir, at)
        p["d"] = np.sign(p.day_ret - p.gap).astype(int)
        b = B[B.tod == at]
        buy = p.merge(b[b.dir != 0][["sym", "date", "dir", "pnl_chand"]], left_on=["sym", "date", "d"], right_on=["sym", "date", "dir"])
        sell = p.merge(b[b.dir == 0][["sym", "date", "dte", "pnl_ss50"]], on=["sym", "date"])
        r = {"buy_all": stats(buy.pnl_chand), "buy_p_trend_045": stats(buy[buy.p_trend >= 0.45].pnl_chand),
             "sell_not_expiry": stats(sell[sell.dte >= 0.5].pnl_ss50),
             "sell_not_expiry_range": stats(sell[(sell.dte >= 0.5) & (sell.p_range + sell.p_quiet >= 0.75)].pnl_ss50)}
        if at == 60:
            n = sell[(sell.sym == "NIFTY") & (sell.dte < 0.5)].set_index("date")
            r["nifty_expiry_all"] = curve(n.pnl_ss50)
            r["nifty_expiry_skip_trend"] = curve(n[n.p_trend < 0.45].pnl_ss50)
        out[str(at)] = r
    log("daytype: Nifty expiry all " + str(out["60"]["nifty_expiry_all"]) + " | skip trend " + str(out["60"]["nifty_expiry_skip_trend"]))
    return out


def study_momentum(lab_dir, log=print) -> dict:
    out = {}
    for sym in IDX:
        cands = [Path(lab_dir) / "history" / sym / "minutes.parquet", Path(lab_dir).parent / "history" / sym / "minutes.parquet"]
        f = next((c for c in cands if c.exists()), None)
        if f is None:
            continue
        m = pd.read_parquet(f, columns=["ts", "open", "close"])
        t = pd.to_datetime(m.ts, unit="s", utc=True).dt.tz_convert("Asia/Kolkata")
        m["day"], m["mn"] = t.dt.date.astype(str), t.dt.hour * 60 + t.dt.minute
        rows, prev = [], None
        for day, g in m.groupby("day"):
            g = g[(g.mn >= 555) & (g.mn <= 929)]
            if len(g) < 300 or g.mn.iloc[0] != 555:
                prev = None if g.empty else g.close.iloc[-1]
                continue
            c = dict(zip(g.mn, g.close))
            if prev and c.get(584) and c.get(899):
                rows.append((day, (c[584] / prev - 1) * 1e4, (g.close.iloc[-1] / c[899] - 1) * 1e4))
            prev = g.close.iloc[-1]
        x = pd.DataFrame(rows, columns=["day", "r1", "rl"])
        cut = x.day.iloc[int(len(x) * 0.6)]
        out[sym] = {}
        for part, g in (("first_60pct", x[x.day < cut]), ("last_40pct", x[x.day >= cut])):
            gain = np.sign(g.r1) * g.rl
            out[sym][part] = {"days": int(len(g)), "corr": round(float(g.r1.corr(g.rl)), 3),
                              "right_pct": round(100 * float((gain > 0).mean()), 1), "avg_bp": round(float(gain.mean()), 2)}
    log("momentum: " + str(out))
    return out


def main(argv=None) -> int:
    import json
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.split("\n\n")[1])
        return 0
    lab_dir, which = argv[0], argv[1:] or list(STUDIES)
    bad = [w for w in which if w not in STUDIES]
    if bad:
        print(f"unknown study: {', '.join(bad)} (choose from {', '.join(STUDIES)})")
        return 2
    res = {w: globals()[f"study_{w}"](lab_dir) for w in which}
    print(json.dumps(res, default=str)[:20000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
