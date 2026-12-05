import sys, glob, json, numpy as np, pandas as pd
sys.path.insert(0,'/home/claude/stockway')
from lab import newsreact as N
keep=['sym','day','m','exp','spot','open','e_CE','e_PE','tw_CE','tl_CE','tw_PE','tl_PE','cov_CE','cov_PE']
parts=[]
for f in sorted(glob.glob('/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/bm2_part*.parquet')):
    x=pd.read_parquet(f)[keep]
    for c in ('sym','day','exp'): x[c]=x[c].astype(str)
    parts.append(x)
mom=pd.concat(parts,ignore_index=True); del parts
ann=pd.read_parquet('/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/nse_announcements.parquet')
a=N.prepare(ann); print('kinds', a.kind.value_counts().to_dict()); print(a.when.value_counts().to_dict())
res=N.study(ann, mom)
json.dump(res, open('/home/claude/rp/newsreact.json','w'), default=str)
print('base', res['base_market'], res['base_closed'], 'items', res['items'], 'matched', res['matched'])
for r in res['rows']:
    print(r['when'], r['kind'], r['n'], r.get('moves_x', r.get('range_vs_normal')), r.get('up_share'), r.get('p_dir'), 'flat', r.get('flat'), 'CE', r.get('win_CE'), 'PE', r.get('win_PE'), 'gap_x', r.get('gap_x'), '|', r['word'])
