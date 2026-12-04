"""Lead-lag study, step 3: correlation as confirmation. For each alert on the test days, how its closest peers (train-day
correlations) and its index moved in the 10 minutes before, in the alert's direction; then the alert's own option result
(+20% before -20% in 60 min) by that agreement. Reads the Parquet price files and a COPY of live.db."""
import glob, os, sqlite3, json
import numpy as np, pandas as pd
D = os.path.expanduser("~/ana/ll")
IDX = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX"}
fr = {}
for f in sorted(glob.glob(f"{D}/px_*.parquet")):
    day = f.split("px_")[1][:10]
    px = pd.read_parquet(f)
    t0 = pd.Timestamp(day + " 09:16", tz="Asia/Kolkata").timestamp()
    px = px[(px.index >= t0) & (px.index < t0 + 374 * 60)]
    if len(px) >= 300:
        fr[day] = np.log(px.reindex(np.arange(t0, t0 + 374 * 60, 60.0)).ffill(limit=2))
days = sorted(fr); cut = int(len(days) * 0.55); train, test = days[:cut], days[cut:]
R = pd.concat([fr[d].diff() for d in train])
cols = [c for c in R.columns if R[c].notna().mean() > 0.8]
C = R[cols].corr(min_periods=500)
peers = {s: list(C[s].drop(labels=[s] + [x for x in IDX if x in C.columns], errors="ignore").dropna().sort_values(ascending=False).index[:5]) for s in cols if s not in IDX}
c = sqlite3.connect(os.path.expanduser("~/mnt/banknifty_radar/data/archive/dbcheck_5dec/live.db"))
q = ",".join(f"'{d}'" for d in test)
a = pd.read_sql(f"select a.id, a.day, a.ts, a.sym, a.kind, a.direction, a.data, o.result from alerts a join outcomes o on o.alert_id=a.id where a.day in ({q}) and a.direction in ('up','down') and o.o0>0", c)
a["mp"] = pd.to_numeric(a.data.map(lambda s: (json.loads(s or "{}") or {}).get("model_p")), errors="coerce")
rows = []
for r in a.itertuples():
    lp = fr.get(r.day)
    if lp is None or r.sym not in peers:
        continue
    t = np.searchsorted(lp.index.values, r.ts, side="right") - 1
    if t < 10:
        continue
    sgn = 1 if r.direction == "up" else -1
    pm = [(lp[p].values[t] - lp[p].values[t - 10]) * sgn for p in peers[r.sym] if p in lp]
    pm = [x for x in pm if np.isfinite(x)]
    own = (lp[r.sym].values[t] - lp[r.sym].values[t - 10]) * sgn if r.sym in lp else np.nan
    ix = (lp["NIFTY"].values[t] - lp["NIFTY"].values[t - 10]) * sgn if "NIFTY" in lp else np.nan
    if pm:
        rows.append((r.day, r.kind, r.mp, r.result, np.mean(pm), np.mean([x > 0 for x in pm]), own, ix))
X = pd.DataFrame(rows, columns=["day", "kind", "mp", "result", "peer10", "peer_agree", "own10", "nifty10"])
X["hit"] = X.result.eq("hit"); X["miss"] = X.result.eq("miss")
print("test days", test[0], "..", test[-1], "| alerts", len(X))
def tab(name, g):
    t = X.groupby(g, observed=True).agg(n=("hit", "size"), hit=("hit", "mean"), miss=("miss", "mean"))
    t["hit"] = (t.hit * 100).round(1); t["miss"] = (t.miss * 100).round(1); t["hit-miss"] = (t.hit - t.miss).round(1)
    print("\n" + name); print(t.to_string())
tab("peers' last 10 min, in the alert's direction (share of 5 peers going its way)", pd.cut(X.peer_agree, [-0.01, 0.2, 0.4, 0.6, 0.8, 1.0]))
tab("Nifty's last 10 min, in the alert's direction", pd.cut(X.nifty10, [-1, -0.001, -0.0002, 0.0002, 0.001, 1]))
X50 = X[X.mp >= 50]
if len(X50):
    t = X50.groupby(X50.peer_agree >= 0.6).agg(n=("hit", "size"), hit=("hit", "mean"), miss=("miss", "mean"))
    print("\nmodel 50+ alerts, peers agree (>=3 of 5) vs not:"); print((t * [1, 100, 100]).round(1).to_string())
