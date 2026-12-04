"""Lead-lag study, step 1: each recorded day's 1-minute prices of every stock and index (no options) into one small file.
Reads only Parquet recordings (never a live SQLite file). Output: ~/ana/ll/px_<day>.parquet (index = minute ts,
columns = symbol). Usage: python3 ll_extract.py [max_seconds]"""
import gzip, json, os, sys, time, glob
import pandas as pd
import pyarrow.parquet as pq

os.chdir(os.path.expanduser("~/mnt/banknifty_radar"))
OUT = os.path.expanduser("~/ana/ll")
os.makedirs(OUT, exist_ok=True)
t_end = time.time() + float(sys.argv[1] if len(sys.argv) > 1 else 160)
f = sorted(x for x in os.listdir("data/instruments") if x.startswith("NSE_"))[-1]
ins = pd.DataFrame(json.load(gzip.open(f"data/instruments/{f}")))
eq = ins[ins.segment.eq("NSE_EQ")].drop_duplicates("instrument_key")
name = dict(zip(eq.instrument_key, eq.trading_symbol))
ix = ins[ins.segment.isin(["NSE_INDEX", "BSE_INDEX"])]
name.update(dict(zip(ix.instrument_key, ix.trading_symbol)))
name.update({"NSE_INDEX|Nifty 50": "NIFTY", "NSE_INDEX|Nifty Bank": "BANKNIFTY", "NSE_INDEX|Nifty Fin Service": "FINNIFTY",
             "NSE_INDEX|NIFTY MID SELECT": "MIDCPNIFTY", "BSE_INDEX|SENSEX": "SENSEX"})
days = sorted(p.split("_")[1] for p in glob.glob("data/recordings/upstox_*_minutes.parquet") if "sim" not in p)
for day in days:
    out = f"{OUT}/px_{day}.parquet"
    if os.path.exists(out):
        continue
    if time.time() > t_end:
        print("time up; run again"); break
    src = f"data/recordings/upstox_{day}_minutes.parquet"
    keys = pq.read_table(src, columns=["key"]).column("key").to_pandas().unique()
    want = [k for k in keys if k.startswith(("NSE_EQ|", "NSE_INDEX|", "BSE_INDEX|"))]
    m = pd.read_parquet(src, columns=["ts", "key", "ltp"], filters=[("key", "in", want)])
    m = m[m.ltp > 0]
    m["sym"] = m.key.map(lambda k: name.get(k, k))
    px = m.pivot_table(index="ts", columns="sym", values="ltp", aggfunc="last").sort_index()
    px.to_parquet(out)
    print(day, px.shape)
print("done", len(glob.glob(f"{OUT}/px_*.parquet")), "days")
