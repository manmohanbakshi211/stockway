"""3.16 ceiling study (29 Nov 2026): if the day type and the direction were known at 10:15, what would ₹5 lakh make a day?

    python3 tools/router_study.py <lab_dir> [at_tod] [capital]

Mandeep, 29 Nov 2026: "minimum 3% banake de ... 3% is not the max cap". Before building the Day Router: the most it could
make with today's plays if its reads were right. For every index-day of the Lab's bar table (the Lab's own simulation:
1-minute option prices, slippage, every charge): the app's day-type label (lab/daytype.py, from the whole day) and the
index's move from the read to the Lab's last bar. A "type-perfect" router sells the straddle (2 lots on the capital)
on quiet days and otherwise buys the call or the put with the trail exit (buy_budget of the capital in premium);
the direction is right with probability a. Read-only.

First run (the 1-year Lab, Oct 2024 - Nov 2026: 1,005 index days with every price; 10:15; 5 lakh; Nifty ~18 lots on
1.5 lakh of premium, 2 lots sold):
  Nifty, direction right   50%: -2,242 a day (-0.45%) | 60%: +643 (0.13%) | 70%: +3,529 (0.71%) | 80%: +6,415 (1.28%)
                           90%: +9,300 (1.86%) | 100%: +12,186 (2.44%)     (Bank Nifty: 100% -> +8,347, 1.67%)
  the morning's own move (09:15 -> 10:15) was the rest of the day's direction 49.4% (Nifty) / 50.9% (Bank Nifty)
  selling the straddle: quiet days +1,040 a lot, range days -327, trend days +142 (Nifty)
  stock options: right direction +553 a lot, wrong -1,695: about 75% right needed just to break even
  iron fly (wings 4 strikes away) on Nifty's expiry day: -230 a lot vs the plain straddle +783
So even perfect knowledge of the day type and the direction does not reach 3% a day with these exits; the levers are
the direction read (lab/disha.py) and exits that keep more of a right move (lab/router_lab.py exit board).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

IDX = ("NIFTY", "BANKNIFTY")


def expected(right: np.ndarray, wrong: np.ndarray, a: float) -> float:
    """Average of a policy right with probability a (right / wrong: the day's money either way)."""
    m = np.isfinite(right) & np.isfinite(wrong)
    return float(a * np.mean(right[m]) + (1 - a) * np.mean(wrong[m])) if m.any() else float("nan")


def ceiling(lab_dir, at: int = 60, capital: float = 500000.0, buy_budget: float = 150000.0) -> dict:
    import pyarrow.parquet as pq
    from lab import daytype as DT
    f = Path(lab_dir) / "lab" / "factory_bars.parquet"
    d = pq.read_table(f, columns=["sym", "date", "tod", "dir", "dte", "premium", "day_ret", "gap", "day_range", "pnl_trail", "pnl_ss50"],
                      filters=[("sym", "in", list(IDX))]).to_pandas()
    d["date"] = pd.to_datetime(d["date"]).dt.date.astype(str)
    last = d.sort_values("tod").groupby(["sym", "date"]).tail(1)[["sym", "date", "day_ret"]].rename(columns={"day_ret": "r_end"})
    e = d[d["tod"] == at]
    k = e.drop_duplicates(["sym", "date"])[["sym", "date", "day_ret", "gap"]].merge(last, on=["sym", "date"])
    k["rdir"] = np.sign(k["r_end"] - k["day_ret"])
    k["mdir"] = np.sign(k["day_ret"] - k["gap"])
    c = DT.cfg()
    have = set(pq.ParquetFile(f).schema.names)
    idx = pq.read_table(f, columns=[x for x in dict.fromkeys(DT.BASE_COLS + list(c["facts"])) if x in have],
                        filters=[("sym", "in", list(IDX))]).to_pandas()
    t, _ = DT.table(idx, {**c, "at_tod": at})
    t["date"] = pd.to_datetime(t["date"]).dt.date.astype(str)
    up = e[e["dir"] == 1][["sym", "date", "pnl_trail", "premium"]].rename(columns={"pnl_trail": "up", "premium": "prem"})
    dn = e[e["dir"] == -1][["sym", "date", "pnl_trail"]].rename(columns={"pnl_trail": "dn"})
    sl = e[e["dir"] == 0][["sym", "date", "pnl_ss50", "premium"]].rename(columns={"premium": "margin"})
    I = k.merge(t[["sym", "date", "label"]], on=["sym", "date"]).merge(up, on=["sym", "date"]).merge(dn, on=["sym", "date"]).merge(sl, on=["sym", "date"])
    out = {"at": at, "days": int(I["date"].nunique()), "first": str(I["date"].min()), "last": str(I["date"].max()), "syms": {}}
    for sym in IDX:
        J = I[I["sym"] == sym]
        if not len(J):
            continue
        lb = np.floor(buy_budget / J["prem"].clip(lower=1)).to_numpy()
        ls = np.floor(capital / J["margin"].clip(lower=1)).to_numpy()
        R = np.where(J["rdir"] > 0, J["up"], J["dn"]) * lb
        W = np.where(J["rdir"] > 0, J["dn"], J["up"]) * lb
        q = (J["label"] == "quiet").to_numpy()
        sell = J["pnl_ss50"].to_numpy() * ls
        out["syms"][sym] = {
            "days": int(len(J)), "morning_move_right_pct": round(100 * float((J["mdir"] == J["rdir"]).mean()), 1),
            "router_by_accuracy": {f"{a:.2f}": round(expected(np.where(q, sell, R), np.where(q, sell, W), a)) for a in (0.5, 0.6, 0.7, 0.8, 0.9, 1.0)},
            "sell_by_label": {lab: round(float(J[J["label"] == lab]["pnl_ss50"].mean())) for lab in ("trend", "range", "quiet")},
            "median_buy_lots": int(np.nanmedian(lb)), "median_sell_lots": int(np.nanmedian(ls))}
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    lab_dir = Path(argv[0])
    if not (lab_dir / "lab" / "factory_bars.parquet").exists():
        print(f"no Lab bar table in {lab_dir}")
        return 2
    at = int(argv[1]) if len(argv) > 1 else 60
    cap = float(argv[2]) if len(argv) > 2 else 500000.0
    print(json.dumps(ceiling(lab_dir, at, cap), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
