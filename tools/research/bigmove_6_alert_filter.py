import sys, glob, json, numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/stockway')
from lab import bigmove as B
parts=[]
keep=['sym','day','m','exp','spot','open']+B.RAW+['e_CE','e_PE','tw_CE','tl_CE','tw_PE','tl_PE','cov_CE','cov_PE']
for f in sorted(glob.glob('/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/bm2_part*.parquet')):
    x=pd.read_parquet(f)[keep]
    for c in ('sym','day','exp'): x[c]=x[c].astype(str)
    parts.append(x)
d=pd.concat(parts,ignore_index=True); del parts
d=d[d.sym!='INDIAVIX']
d=B.labels(B.table(d)); d=d[d.med_dr.notna()&d.ok_CE&d.ok_PE]
tr=d[d.day<'2026-10-01']
ms={y:B._model(B.cfg()).fit(tr[B.FEATS].astype(np.float32),tr[y]) for y in ('y_any','win_CE','win_PE')}
te=d[d.day>='2026-10-01'].copy()
P=B.predict({'models':ms},te); te['p_any']=P.p_any.values; te['p_ce']=P.p_ce.values; te['p_pe']=P.p_pe.values
print('Oct-Dec unseen AUC', B.evaluate(te, ms)['y_any'])
o=pd.read_csv('/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/alert_outcomes.csv')
o['dt']=pd.to_datetime(o.ts,unit='s')+pd.Timedelta(hours=5.5)
o['m5']=((o.dt-pd.to_datetime(o.day+' 09:15')).dt.total_seconds()//60).astype(int)//5*5
x=o.merge(te[['sym','day','m','p_any','p_ce','p_pe']],left_on=['sym','day','m5'],right_on=['sym','day','m'])
x['pdir']=np.where(x.direction=='up',x.p_ce,x.p_pe)
print('matched',len(x),'days',x.day.nunique())
q=pd.qcut(x.p_any,5,labels=False)
print(x.groupby(q).agg(p=('p_any','mean'),n=('result','size'),hit=('result',lambda s:(s=='hit').mean()),miss=('result',lambda s:(s=='miss').mean()),flat=('result',lambda s:(s=='flat').mean())).round(3).to_string())
hi=x[x.model_p>=50].copy()
print('model50+', len(hi), 'days', hi.day.nunique())
cuts=hi.p_any.quantile([1/3,2/3]).values; print('tercile cuts', cuts.round(3))
hi['t']=np.digitize(hi.p_any,cuts)
t=hi.groupby('t').agg(n=('result','size'),days=('day','nunique'),hit=('result',lambda s:(s=='hit').mean()),miss=('result',lambda s:(s=='miss').mean()),flat=('result',lambda s:(s=='flat').mean()))
print(t.round(3).to_string())
# day-level check: within each day, hit-miss of upper two thirds vs bottom third
hi['hm']=np.where(hi.result=='hit',1,np.where(hi.result=='miss',-1,0))
g=hi.groupby(['day',hi.t>0]).hm.mean().unstack()
g=g.dropna(); diff=(g[True]-g[False]).values
rng=np.random.default_rng(7); sims=(rng.choice([-1,1],size=(5000,len(diff)))*diff).mean(1)
print('days with both', len(diff), 'mean diff %.3f p %.4f' % (diff.mean(), (sims>=diff.mean()).mean()))
x[['alert_id','p_any','p_ce','p_pe']].to_csv('/home/claude/rp/bm_alert_lite.csv',index=False)
json.dump({'cuts50':list(map(float,cuts))},open('/home/claude/rp/bm_alert_cuts.json','w'))
