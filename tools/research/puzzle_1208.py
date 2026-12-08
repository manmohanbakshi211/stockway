"""8 Dec 2026 puzzle check (Mandeep: "konsi puzzle piece kaha better place hoke edge de sakta hai"). Three placements
of pieces that work on their own, each on data the piece never saw. Research only; nothing here trades.

  side   python3 tools/research/puzzle_1208.py side <bm_scored.parquet>
         The big-move model (size, AUC 0.81) picks the moments; does anything we have pick the SIDE there? For the
         unseen test months, moments in the top 20 / 5 / 1% of size scores where exactly one side went +20% first:
         share where the call won, and how often the sign of each fact (momentum 5/10/30 min, the day's move, Nifty's
         move, gap, place in the range, IV / OI change) or the two side models named the winning side.
  strad  python3 tools/research/puzzle_1208.py strad <bm_scored.parquet>
         The same moments with no side needed: a 60-minute at-the-money straddle, both legs priced with the spread
         MEASURED on the recorded days (rules/fusion5y.json spread_model, median and 75th percentile), fees 0.6%,
         split by days to the monthly expiry; legs capped at +100% as a check; day-level sign-flip test.
  depth  python3 tools/research/puzzle_1208.py depth <data/depth folder>
         The 200-level order book (Nifty / Bank Nifty futures, one row a minute since 2 Nov): does the book's imbalance
         say where the price goes in 5 / 15 / 30 minutes? Threshold (top 20% |imbalance|) from the first half of the
         days, judged on the second half too.
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def side(path):
    import pyarrow.parquet as pq
    cols = ["win_CE", "win_PE", "live_CE", "live_PE", "r30n", "r10n", "r5n", "daymove_n", "nf_r30n", "nf_daymove_n",
            "gap_n", "pos", "iv_chg30", "oi_chg30", "p_y_any", "p_win_CE", "p_win_PE", "part"]
    d = pq.read_table(path, columns=cols).to_pandas()
    va, te = d[d.part == "valid"], d[d.part == "test"]
    for q in (0.8, 0.95, 0.99):
        t = te[(te.p_y_any >= np.quantile(va.p_y_any, q)) & te.live_CE & te.live_PE]
        one = t[t.win_CE.astype(bool) ^ t.win_PE.astype(bool)]
        up = one.win_CE.astype(bool)
        acc = {}
        for f in cols[4:14]:
            s = np.sign(one[f].fillna(0))
            ok = s != 0
            acc[f] = round(float(((s[ok] > 0) == up[ok]).mean()), 3)
        acc["side_models"] = round(float(((one.p_win_CE > one.p_win_PE) == up).mean()), 3)
        print(f"top {round((1 - q) * 100)}%: {len(t)} moments, one side won {len(one)}, call won {up.mean():.3f}; "
              f"right side (0.5 = coin flip): {acc}")


def strad(path):
    import pyarrow.parquet as pq
    from lab import fusion5y as F5
    model = json.loads((ROOT / "rules" / "fusion5y.json").read_text())["spread_model"]
    cells = model["cells"]
    edges = [e for e in model["edges"] if e is not None]

    def hs(is_index, prem, expiry, key):
        pb = max(0, min(int(np.searchsorted(edges, prem, side="right") - 1), len(edges) - 1))
        for k in (f"{int(is_index)}|{pb}|{int(expiry)}", f"{int(is_index)}|{pb}|*"):
            c = cells.get(k)
            if c and c["n"] >= 30:
                return max(c[key] / 100, 0.025 / prem)
        return 0.01
    cols = ["sym", "day", "m", "is_index", "spot", "e_CE", "e_PE", "h60c_CE", "h60c_PE", "live_CE", "live_PE", "exp",
            "p_y_any", "part"]
    d = pq.read_table(path, columns=cols).to_pandas()
    va, te = d[d.part == "valid"], d[d.part == "test"]
    t = te[(te.p_y_any >= np.quantile(va.p_y_any, 0.99)) & te.live_CE & te.live_PE]
    t = t.sort_values(["sym", "day", "m"]).drop_duplicates(["sym", "day"]).copy()
    expd = {e: F5.expiry_of("raw_" + e) for e in t.exp.unique()}
    t["dte"] = [(expd[e] - dt.date.fromisoformat(x)).days if expd[e] else np.nan for e, x in zip(t.exp, t.day)]
    C = np.where(t.is_index == 1, 0.01, 0.02)                       # the stored 60-minute returns are net of C
    rc, rp, w = t.h60c_CE + C, t.h60c_PE + C, t.e_CE + t.e_PE
    t["gross"] = (t.e_CE * rc.clip(upper=2) + t.e_PE * rp.clip(upper=2)) / w
    t["gross_cap"] = (t.e_CE * rc.clip(upper=1) + t.e_PE * rp.clip(upper=1)) / w
    for nm, key in (("med", "half_spread_pct"), ("p75", "p75")):
        t["hs_" + nm] = [(hs(i, ce, x == 0, key) * ce + hs(i, pe, x == 0, key) * pe) / (ce + pe)
                         for i, ce, pe, x in zip(t.is_index, t.e_CE, t.e_PE, t.dte)]
    t["net"], t["net_p75"] = t.gross - 2 * t.hs_med - 0.006, t.gross - 2 * t.hs_p75 - 0.006
    t["net_cap"] = t.gross_cap - 2 * t.hs_p75 - 0.006
    print(t.groupby(pd.cut(t.dte, [-1, 0, 3, 7, 14, 40])).agg(n=("net", "size"), gross=("gross", "mean"), net=("net", "mean"),
                                                             net_p75=("net_p75", "mean"), med=("net_p75", "median")).round(4))
    s = t[(t.is_index == 0) & (t.dte > 3)]
    x = s.groupby("day").net_p75.mean().values
    flips = (np.random.default_rng(1).choice([-1, 1], size=(20000, len(x))) * x).mean(1)
    print(f"stocks, more than 3 days to expiry: {len(s)} straddles; net {s.net.mean():.4f} (median spread), "
          f"{s.net_p75.mean():.4f} (p75), {s.net_cap.mean():.4f} (p75, legs capped +100%); median {s.net_p75.median():.4f}; "
          f"day sign-flip p {(flips >= x.mean()).mean():.3f}")


def depth(folder):
    files = sorted(glob.glob(str(Path(folder) / "*.parquet")))
    d = pd.concat([pd.read_parquet(f).assign(day=Path(f).stem) for f in files])
    d["ts"] = d.ts.astype(int) // 60 * 60
    days = sorted(d.day.unique())
    first, second = days[:len(days) // 2], days[len(days) // 2:]
    for sym in ("NIFTY", "BANKNIFTY"):
        g = d[d.sym == sym].sort_values("ts").drop_duplicates(["day", "ts"])
        for k in (5, 15, 30):
            parts = []
            for day, h in g.groupby("day"):
                h = h.set_index("ts")
                r = (h.mid.reindex(h.index.values + 60 * k).values / h.mid.values - 1) * 1e4
                parts.append(pd.DataFrame({"day": day, "imb": h.imb.values, "r": r}))
            p = pd.concat(parts).dropna()
            thr = np.quantile(np.abs(p[p.day.isin(first)].imb), 0.8)
            s = p[np.abs(p.imb) >= thr].assign(c=lambda z: -np.sign(z.imb) * z.r)
            for nm, part in (("first half", first), ("second half", second)):
                q = s[s.day.isin(part)]
                dm = q.groupby("day").c.mean()
                print(f"{sym} {k:2d} min {nm}: n {len(q)}, against the book {q.c.mean():.2f} bps, hit {(q.c > 0).mean():.3f}, "
                      f"green days {(dm > 0).sum()}/{len(dm)}")


if __name__ == "__main__":
    {"side": side, "strad": strad, "depth": depth}[sys.argv[1]](sys.argv[2])
