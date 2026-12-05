import sys, json, pandas as pd, numpy as np
sys.path.insert(0,'/home/claude/stockway')
from lab import expmove as E
U='/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/em/'
daily={s:E.daily_from_minutes(U+f'{s}_minutes.parquet') for s in E.SYMS}
vix=pd.read_parquet(U+'INDIAVIX_daily.parquet'); glob=pd.read_parquet(U+'global_daily.parquet')
import os; os.makedirs('/tmp/emtest',exist_ok=True)
for s,d in daily.items(): print(s, len(d), d.day.min(), d.day.max())
res=E.learn('/tmp/emtest', parts=(daily,vix,glob))
print(json.dumps(res,indent=1,default=str))
t=E.table(daily,vix,glob)
ev,p=E.walk(t)
p['x']=np.exp(p.y); p['xp']=np.exp(p.pred)
print(p.groupby(pd.qcut(p.pred,5,labels=False)).agg(pred_x=('xp','median'),actual_x=('x','median'),n=('x','size')).round(2))
for k in ('ev_rbi','expiry','after_break','ev_budget','ev_vote'):
    print(k, p.groupby(k).agg(actual=('x','median'),pred=('xp','median'),n=('x','size')).round(2).to_dict())
print(p.groupby(pd.cut(p.gap_abs_n,[0,0.25,0.5,1,2,10])).agg(actual=('x','median'),pred=('xp','median'),n=('x','size')).round(2))
m=E.load('/tmp/emtest')['model']
from sklearn.inspection import permutation_importance
tt=t.dropna(subset=['y'])
pi=permutation_importance(m, tt[E.FEATS], tt['y'], n_repeats=3, random_state=1)
print(sorted(zip(E.FEATS, pi.importances_mean.round(4)), key=lambda x:-x[1])[:12])
