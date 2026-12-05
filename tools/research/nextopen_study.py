import sys, glob, json, numpy as np, pandas as pd
sys.path.insert(0,'/home/claude/stockway')
from lab import nextopen as NO
parts=[]
for f in sorted(glob.glob('/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/bm2_part*.parquet')):
    x=pd.read_parquet(f,columns=['sym','day','m','spot','open'])
    for c in ('sym','day'): x[c]=x[c].astype(str)
    parts.append(x)
mom=pd.concat(parts,ignore_index=True)
mom=mom[mom.sym!='INDIAVIX']
glob_=pd.read_parquet('/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/em/global_daily.parquet')
import os; os.makedirs('/tmp/notest',exist_ok=True)
res=NO.run('/tmp/notest', mom=mom, glob=glob_)
print(json.dumps(res['test'],indent=1), res['test_from'])
b=res['betas']
for s in ('INFY','TCS','HDFCBANK','RELIANCE','BPCL','IOC','TATASTEEL','HINDALCO','SBIN'):
    print(s, {k:v for k,v in (b.get(s) or {}).items()})
# news after close: gap size by kind (from newsreact) already known; compare: stocks with evening results -> |gap|/normal
