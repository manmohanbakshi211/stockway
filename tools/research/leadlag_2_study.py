"""Lead-lag study, step 2 (phase 1 of Mandeep's 5 Dec idea: "HDFC Bank gira to ICICI bhi gir rha hoga ... kuch second ya
minutes mein hum uska co related ka move pakad lein").
Train days: peers (same-minute correlation of 1-minute returns), betas, lag-1 cross-correlations (who leads whom).
Test days (never seen): when a leader makes a big 2-minute move and a close peer has not followed yet, what does the
peer do in the next 1-15 minutes (in the leader's direction)? Against: peers that had already moved, and the peer at
random times. Day-clustered t-stats. Option view: ATM premium change ~ 20 x the stock's % move (delta 0.5, premium
~2.5% of the price), minus ~2.5% round-trip costs and spread."""
import glob, os, sys
import numpy as np
import pandas as pd

D = os.path.expanduser("~/ana/ll")
IDX = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX"}
frames = {}
for f in sorted(glob.glob(f"{D}/px_*.parquet")):
    day = f.split("px_")[1][:10]
    px = pd.read_parquet(f)
    t0 = pd.Timestamp(day + " 09:16", tz="Asia/Kolkata").timestamp()
    px = px[(px.index >= t0) & (px.index < t0 + 374 * 60)]
    if len(px) < 300:
        continue
    px = px.reindex(np.arange(t0, t0 + 374 * 60, 60.0)).ffill(limit=2)
    frames[day] = np.log(px).diff()
days = sorted(frames)
cut = int(len(days) * 0.55)
train, test = days[:cut], days[cut:]
print("days", len(days), "train", train[0], "..", train[-1], "test", test[0], "..", test[-1])
R_tr = pd.concat([frames[d] for d in train])
cols = [c for c in R_tr.columns if R_tr[c].notna().mean() > 0.8 and R_tr[c].abs().sum() > 0]
R_tr = R_tr[cols]
sig = R_tr.std()
C = R_tr.corr(min_periods=500)
stocks = [c for c in cols if c not in IDX]
# lag-1: corr(A_t, B_{t+1}) on train, per day to avoid the overnight join
def lagcorr(A, B, k=1):
    xs, ys = [], []
    for d in train:
        r = frames[d]
        if A in r and B in r:
            xs.append(r[A].values[:-k]); ys.append(r[B].values[k:])
    x, y = np.concatenate(xs), np.concatenate(ys)
    ok = np.isfinite(x) & np.isfinite(y)
    return np.corrcoef(x[ok], y[ok])[0, 1] if ok.sum() > 300 else np.nan
peers = {}
for s in stocks:
    c = C[s].drop(labels=[s] + [x for x in IDX if x in C.columns], errors="ignore").dropna().sort_values(ascending=False)
    peers[s] = list(c.index[:3])
print("index lead-lag (lag-1 corr, train):", {f"{a}->{b}": round(lagcorr(a, b), 3) for a, b in
      (("NIFTY", "BANKNIFTY"), ("BANKNIFTY", "NIFTY"), ("NIFTY", "SENSEX"), ("SENSEX", "NIFTY"), ("HDFCBANK", "BANKNIFTY"),
       ("BANKNIFTY", "HDFCBANK"), ("HDFCBANK", "ICICIBANK"), ("ICICIBANK", "HDFCBANK")) if a in cols and b in cols})
# who leads: pairs with asymmetric lag-1 correlation
lead = []
for s in stocks:
    for p in peers[s]:
        ab, ba = lagcorr(s, p), lagcorr(p, s)
        lead.append((s, p, C.loc[s, p], ab, ba))
L = pd.DataFrame(lead, columns=["A", "B", "corr0", "A_leads", "B_leads"]).dropna()
print("peer pairs", len(L), "| same-minute corr median", round(L.corr0.median(), 3), "| lag-1 A->B median", round(L.A_leads.median(), 4),
      "| share of pairs with lag-1 > 0.05:", round((L.A_leads > 0.05).mean() * 100, 1), "%")
# event study on test days
H = (1, 3, 5, 10, 15)
ev = []
for d in test:
    r = frames[d][[c for c in cols if c in frames[d].columns]]
    lp = r.cumsum()
    n = len(r)
    last = {}
    for s in stocks:
        if s not in r:
            continue
        r2 = r[s].rolling(2).sum().values
        th = 2.5 * sig[s] * np.sqrt(2)
        for t in np.where(np.abs(r2) >= th)[0]:
            if t < 3 or t + 15 >= n or t - last.get(s, -99) < 10:
                continue
            last[s] = t
            dirn = np.sign(r2[t])
            for p in peers[s]:
                if p not in r:
                    continue
                beta = C.loc[s, p] * sig[p] / sig[s]
                fr = r[p].values[t - 1:t + 1].sum() * dirn
                lagged = fr < 0.4 * beta * abs(r2[t])
                fw = [(lp[p].values[t + k] - lp[p].values[t]) * dirn for k in H]
                ev.append([d, t, s, p, lagged, beta, abs(r2[t]), fr] + fw)
E = pd.DataFrame(ev, columns=["day", "t", "leader", "peer", "lagged", "beta", "lead_move", "peer_move"] + [f"f{k}" for k in H]).dropna()
def show(name, x):
    if not len(x):
        print(name, "none"); return
    pd_ = x.groupby("day")[[f"f{k}" for k in H]].mean()
    t = pd_.mean() / (pd_.std(ddof=1) / np.sqrt(len(pd_)))
    row = " | ".join(f"{k}m {x[f'f{k}'].mean()*1e4:+5.1f}bp ({(x[f'f{k}']>0).mean()*100:.0f}% up, t {t[f'f{k}']:+.1f})" for k in H)
    print(f"{name:34s} n {len(x):5d} ({len(x)/len(test):.0f}/day) | {row}")
print("\nTEST days: peer's move in the leader's direction after the leader's big 2-minute move")
show("peer had NOT followed yet", E[E.lagged])
show("peer had already followed", E[~E.lagged])
show("not followed, leader move >= 0.6%", E[E.lagged & (E.lead_move >= 0.006)])
show("not followed, before 11:00", E[E.lagged & (E.t < 105)])
# baseline: random minutes for the same peers (sign random)
rng = np.random.default_rng(1)
base = []
for d in test:
    r = frames[d]; lp = r.cumsum(); n = len(r)
    for _ in range(3000):
        p = stocks[rng.integers(len(stocks))]
        if p not in r: continue
        t = rng.integers(3, n - 16); s_ = rng.choice([-1, 1])
        base.append([d] + [(lp[p].values[t + k] - lp[p].values[t]) * s_ for k in H])
B = pd.DataFrame(base, columns=["day"] + [f"f{k}" for k in H]).dropna()
print("random minutes (baseline)         ", " | ".join(f"{k}m {B[f'f{k}'].mean()*1e4:+5.1f}bp ({(B[f'f{k}']>0).mean()*100:.0f}% up)" for k in H))
x = E[E.lagged]
for k in (5, 10, 15):
    prem = 20 * x[f"f{k}"] * 100 - 2.5
    print(f"option view, peer not followed, hold {k}m: avg premium {prem.mean():+.1f}% after costs, {(prem>0).mean()*100:.0f}% of trades plus")
E.to_pickle(os.path.expanduser("~/ana/ll/events.pkl"))
