import sys, glob, json, numpy as np, pandas as pd
sys.path.insert(0,'/home/claude/stockway')
from lab import peers as P
parts=[]
for f in sorted(glob.glob('/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/bm2_part*.parquet')):
    x=pd.read_parquet(f,columns=['sym','day','m','spot','open'])
    for c in ('sym','day'): x[c]=x[c].astype(str)
    parts.append(x)
mom=pd.concat(parts,ignore_index=True)
ann=pd.read_parquet('/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/nse_announcements.parquet')
import os; os.makedirs('/tmp/peertest',exist_ok=True)
res=P.run('/tmp/peertest', mom=mom, ann=ann)
print({k:v for k,v in res.items() if k not in ('net',)})
for s in ('HDFCBANK','ICICIBANK','RELIANCE','TCS','INFY','TATASTEEL','SBIN','MARUTI'):
    print(s, res['net'].get(s))
