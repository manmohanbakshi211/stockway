"""THE BIG TEST (3 Dec evening): Best buy's exit + the 2x rule on ALL directional alerts with an option, one day per
call (python3 bestsim3.py <day>). Output ~/ana/b3_<day>.pkl, one row per qualifying alert.
Exit = Best buy 3.30.4: -30% premium cap; 5-min close of the underlying past levels.stop; once +10%: 55% floor and a
5-min reversal close. Entry at the ask of the first minute at/after the alert, exits at the bid, 0.5% costs."""
import sys, os, json, gzip, sqlite3, numpy as np, pandas as pd, datetime as dt

os.chdir(os.path.expanduser("~/mnt/banknifty_radar"))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
BAD = {"unusual_options", "trend_rider", "volume_surge", "setup_ema_pullback", "order_flow"}
IDX = {"NIFTY": "NSE_INDEX|Nifty 50", "BANKNIFTY": "NSE_INDEX|Nifty Bank", "FINNIFTY": "NSE_INDEX|Nifty Fin Service",
       "MIDCPNIFTY": "NSE_INDEX|NIFTY MID SELECT"}
EQ = "/tmp/eqmap.pkl"
if not os.path.exists(EQ):
    f = sorted(x for x in os.listdir("data/instruments") if x.startswith("NSE_"))[-1]
    df = pd.DataFrame(json.load(gzip.open(f"data/instruments/{f}")))
    df[df.segment.eq("NSE_EQ")][["trading_symbol", "instrument_key"]].drop_duplicates("trading_symbol").to_pickle(EQ)
eq = dict(pd.read_pickle(EQ).values)

day = sys.argv[1]
DB = sys.argv[2] if len(sys.argv) > 2 else "data/archive/dbcopy/live.db"   # a COPY of live.db (+ -wal), see CLAUDE.md
if not os.path.exists(DB):
    sys.exit(f"copy data/live.db and data/live.db-wal to {os.path.dirname(DB)}/ first (never open the live file)")
c = sqlite3.connect(DB)
a = pd.read_sql(f"select id, ts, sym, kind, direction, option, data from alerts where day='{day}' and option is not null", c)
o = pd.read_sql(f"select alert_id, o0, p0 from outcomes where day='{day}' and o0>0", c)
a = a.merge(o, left_on="id", right_on="alert_id")
J = a.data.map(lambda s: json.loads(s or "{}") or {})
O = a.option.map(lambda s: json.loads(s or "{}") or {})
a["mp"] = pd.to_numeric(J.map(lambda d: d.get("model_p")), errors="coerce")
a["lstop"] = pd.to_numeric(J.map(lambda d: (d.get("levels") or {}).get("stop")), errors="coerce")
a["rr"] = pd.to_numeric(J.map(lambda d: (d.get("levels") or {}).get("rr")), errors="coerce").fillna(0)
a["okey"] = O.map(lambda d: d.get("key"))
a["exp_today"] = O.map(lambda d: str(d.get("expiry") or "")[:10] == day)
a["hm"] = (pd.to_datetime(a.ts, unit="s") + pd.Timedelta(hours=5, minutes=30)).dt.strftime("%H:%M")
a["up"] = a.direction == "up"
a = a[a.direction.isin(["up", "down"]) & ~a.kind.isin(BAD) & a.okey.notna() & (a.hm < "14:45") & a.lstop.notna()]
a = a[(a.up & (a.lstop < a.p0)) | (~a.up & (a.lstop > a.p0))]
est0 = 0.5 * (a.p0 - a.lstop).abs() / a.o0 * 100
a = a[~((est0 >= 15) & (a.rr < 2))]                         # loose pre-filter; the exact rule below on the real ask
a["und"] = a.sym.map(lambda s: IDX.get(s) or eq.get(s))
a = a[a.und.notna()]
f = f"data/recordings/upstox_{day}_minutes.parquet"
sq = f"data/recordings/upstox_{day}.sqlite"
if not os.path.exists(f) and os.path.exists(sq) and len(a):
    f = sq
if not os.path.exists(f) or not len(a):
    pd.DataFrame().to_pickle(os.path.expanduser(f"~/ana/b3_{day}.pkl"))
    print(day, "no data / no alerts")
    sys.exit()
keys = list(set(a.okey) | set(a.und))
if f.endswith(".sqlite"):
    cq = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
    m = pd.read_sql("select ts, key, ltp, bid, ask from minutes where key in (%s)" % ",".join("?" * len(keys)), cq, params=keys).sort_values("ts")
    m[["ltp", "bid", "ask"]] = m[["ltp", "bid", "ask"]].fillna(0)
else:
    m = pd.read_parquet(f, columns=["ts", "key", "ltp", "bid", "ask"], filters=[("key", "in", keys)]).sort_values("ts")
m = m[m.ltp > 0]
grp = {k: (v.ts.values, v.ltp.values, np.where(v.bid.values > 0, v.bid.values, v.ltp.values * 0.99),
           np.where(v.ask.values > 0, v.ask.values, v.ltp.values * 1.01)) for k, v in m.groupby("key")}
t0 = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(9, 15), IST).timestamp()
tend = t0 + 360 * 60
cand = {}
for k in set(a.und):
    if k not in grp:
        continue
    ts, lt = grp[k][0], grp[k][1]
    sel = (ts >= t0) & (ts <= tend)
    u = pd.DataFrame({"b": ((ts[sel] - t0) // 300).astype(int), "p": lt[sel]})
    cd = u.groupby("b").p.agg(["max", "min", "last"])
    cd["end"] = t0 + (cd.index + 1) * 300
    cand[k] = cd
out = []
for r in a.itertuples():
    if r.okey not in grp or r.und not in cand:
        continue
    ts, lt, bd, ak = grp[r.okey]
    i0 = np.searchsorted(ts, r.ts)
    j = np.searchsorted(ts, tend, side="right")
    if j - i0 < 3:
        continue
    T, L, Bd = ts[i0:j], lt[i0:j], bd[i0:j]
    e = ak[i0]
    est = 0.5 * abs(float(r.p0) - float(r.lstop)) / e * 100
    if est >= 20 and r.rr < 2:
        continue
    pr = (L / e - 1) * 100
    best = np.maximum.accumulate(pr)
    cd = cand[r.und]
    cl = cd[(cd.end > T[0])]
    stop_hit = cl.end[(cl["last"] < r.lstop) if r.up else (cl["last"] > r.lstop)].values
    rev = cl.end[(cl["last"] < cl["min"].shift(1)) if r.up else (cl["last"] > cl["max"].shift(1))].values
    xi = len(T) - 1
    armt = None
    for i in range(1, len(T)):
        if pr[i] <= -30:
            xi = i; break
        if len(stop_hit) and stop_hit[0] <= T[i]:
            xi = i; break
        if best[i] >= 10:
            if armt is None:
                armt = T[i]
            if pr[i] <= 0.55 * best[i]:
                xi = i; break
            h = rev[(rev > armt) & (rev <= T[i])]
            if len(h):
                xi = i; break
    ret = (Bd[xi] / e - 1) * 100 - 0.5
    out.append(dict(day=day, ts=r.ts, hm=r.hm, sym=r.sym, kind=r.kind, mp=r.mp, rr=float(r.rr), est=est,
                    is_index=r.sym in IDX, exp_today=bool(r.exp_today), ret=ret, peak=float(best.max())))
pd.DataFrame(out).to_pickle(os.path.expanduser(f"~/ana/b3_{day}.pkl"))
print(day, "alerts tested", len(out))
