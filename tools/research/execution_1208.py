"""8 Dec 2026 execution checks (Mandeep: "agar protrader ho toh kya improvements karoge, option buying ke liye").
Run: python3 tools/research/execution_1208.py limit|confirm <data_dir with bench.db + recordings>
  limit    buy with a limit at the mid instead of paying the ask (filled only once the ASK comes down to it within 3
           minutes), sell with a limit at the mid; hold 60 minutes; against paying the spread. One quote a minute.
  confirm  index options: buy at minute 3 only if the option did not come back to the signal-time mid in minutes 1-3.
Research only; nothing here trades."""
import sys
MODE, DD_ARG = sys.argv[1], sys.argv[2]


def limit():

    import sys, json, numpy as np, pandas as pd
    sys.path.insert(0, __import__("pathlib").Path(__file__).resolve().parents[2].as_posix())
    from lab import multiverse as MV
    from lab.rules import costs
    DD = DD_ARG
    days = (json.load(open(f"{DD}/fusion.json"))["days"] if __import__("os").path.exists(f"{DD}/fusion.json")
            else MV.days_available(DD))    # the Fusion Lab's days (broken-quote days left out)
    c = dict(MV.cfg()); c["strikes"] = {"atm": c["strikes"]["atm"]}; c["delays"] = [0]; c["keep_ask"] = True
    rows = []
    H, WAIT = 60, 3
    for day in days:
        D = MV.load_day(DD, day, c, "upstox")
        if not D:
            continue
        st = D["strikes"]["atm"]
        B, A = MV._ffill(st["bid"]).astype(float), MV._ffill(st["ask"]).astype(float)
        n, W = B.shape
        je = np.asarray(D["j_end"], int)
        rates = costs(day)
        e0 = st["entry"][:, 0].astype(float)
        lv = st["lot_value"].astype(float)
        idx = np.array([s in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY") for s in D["sym"]])
        for i in range(n):
            a0, b0 = A[i, 0], B[i, 0]
            if not (np.isfinite(a0) and np.isfinite(b0) and a0 > 0 and b0 > 0 and a0 >= b0) or je[i] < H + WAIT + 2:
                continue
            mid0 = round((a0 + b0) / 2 / 0.05) * 0.05
            # baseline: pay the ask now, sell at the bid after 60 min
            xb = B[i, H]
            if not np.isfinite(xb):
                continue
            g_base = (xb / a0 - 1) * 100
            # limit buy at the mid: filled the first minute the ask comes down to it (within WAIT minutes)
            k = next((k for k in range(1, WAIT + 1) if np.isfinite(A[i, k]) and A[i, k] <= mid0), None)
            g_lim = g_lim2 = None
            if k is not None and k + H + WAIT < min(W, je[i] + 1):
                xb2 = B[i, k + H]
                if np.isfinite(xb2):
                    g_lim = (xb2 / mid0 - 1) * 100                      # sell at the bid
                    mx = round((A[i, k + H] + B[i, k + H]) / 2 / 0.05) * 0.05 if np.isfinite(A[i, k + H]) else None
                    f = next((j for j in range(1, WAIT + 1) if mx and np.isfinite(B[i, k + H + j]) and B[i, k + H + j] >= mx), None)
                    px = mx if f is not None else B[i, k + H + WAIT]
                    g_lim2 = (px / mid0 - 1) * 100 if np.isfinite(px) else g_lim
            bv = lv[i] * a0 / e0[i] if e0[i] > 0 else lv[i]
            nb = MV.net_pct(np.array([[g_base]]), np.array([bv]), rates)[0, 0]
            nl = MV.net_pct(np.array([[g_lim]]), np.array([bv]), rates)[0, 0] if g_lim is not None else np.nan
            nl2 = MV.net_pct(np.array([[g_lim2]]), np.array([bv]), rates)[0, 0] if g_lim2 is not None else np.nan
            rows.append((day, D["sym"][i], bool(idx[i]), (a0 - b0) / ((a0 + b0) / 2) * 100, nb, nl, nl2))
        print(day, len(rows), flush=True)
    r = pd.DataFrame(rows, columns=["day", "sym", "index", "spread_pct", "net_market", "net_limit_in", "net_limit_both"])
    for nm, g in (("all", r), ("index", r[r["index"]]), ("stocks", r[~r["index"]])):
        filled = g.net_limit_in.notna()
        print(f"\n== {nm}: {len(g)} signals, median spread {g.spread_pct.median():.2f}%")
        print(f"  pay the ask / hit the bid       : avg {g.net_market.mean():6.2f}%  (every signal)")
        print(f"  limit at mid filled within {WAIT} min: {filled.mean()*100:4.1f}% of signals")
        print(f"     filled ones, sell at bid      : avg {g[filled].net_limit_in.mean():6.2f}%   same signals at market {g[filled].net_market.mean():6.2f}%")
        print(f"     filled ones, sell limit at mid: avg {g[filled].net_limit_both.mean():6.2f}%")
        print(f"     missed ones (ran away) at market would have made {g[~filled].net_market.mean():6.2f}%")
        print(f"  per signal (missed = no trade): limit both {g.net_limit_both.fillna(0).mean():6.2f}%  vs market {g.net_market.mean():6.2f}%")


def confirm():

    import sys, json, numpy as np, pandas as pd
    sys.path.insert(0, __import__("pathlib").Path(__file__).resolve().parents[2].as_posix())
    from lab import multiverse as MV
    from lab.rules import costs
    DD = DD_ARG
    days = (json.load(open(f"{DD}/fusion.json"))["days"] if __import__("os").path.exists(f"{DD}/fusion.json")
            else MV.days_available(DD))    # the Fusion Lab's days (broken-quote days left out)
    c = dict(MV.cfg()); c["strikes"] = {"atm": c["strikes"]["atm"]}; c["delays"] = [0]; c["keep_ask"] = True
    rows = []
    for day in days:
        D = MV.load_day(DD, day, c, "upstox")
        if not D:
            continue
        st = D["strikes"]["atm"]
        B, A = MV._ffill(st["bid"]).astype(float), MV._ffill(st["ask"]).astype(float)
        je = np.asarray(D["j_end"], int); rates = costs(day)
        e0, lv = st["entry"][:, 0].astype(float), st["lot_value"].astype(float)
        for i, s in enumerate(D["sym"]):
            if s not in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY") or je[i] < 66:
                continue
            a0, b0 = A[i, 0], B[i, 0]
            if not (np.isfinite(a0) and np.isfinite(b0) and a0 >= b0 > 0):
                continue
            mid0 = (a0 + b0) / 2
            held = all(np.isfinite(A[i, k]) and A[i, k] > mid0 for k in (1, 2, 3))
            a3, x = A[i, 3], B[i, 63]
            if not (np.isfinite(a3) and np.isfinite(x) and a3 > 0):
                continue
            bv = lv[i] * a3 / e0[i] if e0[i] > 0 else lv[i]
            net = MV.net_pct(np.array([[(x / a3 - 1) * 100]]), np.array([bv]), rates)[0, 0]
            net0 = MV.net_pct(np.array([[(B[i, 60] / a0 - 1) * 100]]), np.array([lv[i]]), rates)[0, 0]
            rows.append((day, s, held, net, net0, D["facts"][i].get("dir", 1)))
    r = pd.DataFrame(rows, columns=["day", "sym", "held", "net3", "net0", "dir"])
    tr, te = r[r.day.isin(days[:10])], r[r.day.isin(days[10:])]
    for nm, g in (("training days", tr), ("unseen days", te)):
        h = g[g.held]
        dm = h.groupby("day").net3.mean()
        print(f"{nm}: every index signal at minute 0 {g.net0.mean():6.2f}% | at minute 3 {g.net3.mean():6.2f}% (n {len(g)}) | "
              f"held its gain 3 min {h.net3.mean():6.2f}% (n {len(h)}, median {h.net3.median():.2f}%, green days {(dm>0).sum()}/{len(dm)})")


if __name__ == "__main__":
    {"limit": limit, "confirm": confirm}[MODE]()
