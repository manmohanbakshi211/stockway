import sys, glob, json, numpy as np, pandas as pd
sys.path.insert(0,'/home/claude/stockway')
from lab import bigmove as B
cols=['sym','day','m','spot','open','r30','rng30','fx_up','fx_dn','day_hi','day_lo','day_close','dayhi','daylo','daymove','exp']
parts=[]
for f in sorted(glob.glob('/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/bm2_part*.parquet')):
    x=pd.read_parquet(f,columns=cols)
    for c in ('sym','day','exp'): x[c]=x[c].astype(str)
    parts.append(x)
d=pd.concat(parts,ignore_index=True); del parts
d=d[d.sym!='INDIAVIX']
ds=B.day_stats(d); d=d.merge(ds,on=['sym','day'],how='left'); d=d[d.med_dr.notna()]
d['rng30d']=d.rng30/d.med_dr; d['up_day']=np.sign(d.spot/d.open-1)
st=d[~d.sym.isin(B.INDEX)]
mk=st.groupby(['day','m']).agg(br30=('r30',lambda x: np.sign(x).mean()), brday=('up_day','mean'), act=('rng30d','median')).reset_index()
n=d[d.sym=='NIFTY'][['day','m','spot','fx_up','fx_dn','med_dr','r30','daymove']].copy()
n['fwd60']=n.groupby('day').spot.shift(-12)/n.spot-1
n=n.merge(mk,on=['day','m'])
n['fwd_rng']=(n.fx_up-n.fx_dn)/n.med_dr
n['fwd60n']=n.fwd60/n.med_dr
n=n.dropna(subset=['fwd60'])
print('NIFTY moments',len(n),'days',n.day.nunique())
from scipy.stats import spearmanr
for k in ('br30','brday','r30','daymove'):
    print('direction',k, 'spearman with next-60m Nifty move %.3f' % spearmanr(n[k],n.fwd60).correlation,
          ' hit(sign agree) %.3f' % (np.sign(n[k])==np.sign(n.fwd60)).mean())
print('heat act vs next-hour Nifty range spearman %.3f' % spearmanr(n.act,n.fwd_rng).correlation)
q=pd.qcut(n.act,5,labels=False); print(n.groupby(q).agg(act=('act','median'),fwd_rng=('fwd_rng','median')).round(3).to_string())
q=pd.qcut(n.br30,5,labels=False,duplicates='drop'); print(n.groupby(q).agg(br=('br30','median'),fwd=('fwd60n','mean'),up=('fwd60',lambda s:(s>0).mean())).round(3).to_string())
# --- reach & day-high-in tables (stocks + indices), train<2026-06 / test>=2026-06
d['upn']=d.fx_up/d.med_dr; d['dnn']=-d.fx_dn/d.med_dr
d['hi_in']=(d.spot*(1+d.dayhi) >= d.day_hi*0.9999).astype(int)   # today's high so far already the day's high
d['lo_in']=(d.spot*(1+d.daylo) <= d.day_lo*1.0001).astype(int)
d['tb']=pd.cut(d.m,[0,45,105,165,225,320],labels=['09:30-10:00','10:00-11:00','11:00-12:00','12:00-13:00','13:00-14:30'])
d['mvb']=pd.cut(d.daymove/d.med_dr,[-99,-0.6,-0.3,0.3,0.6,99],labels=['down big','down','flat','up','up big'])
tr,te=d[d.day<'2026-06-01'],d[d.day>='2026-06-01']
for x in (0.1,0.2,0.3,0.5):
    a=tr.groupby('tb').upn.apply(lambda s:(s>=x).mean()); b=te.groupby('tb').upn.apply(lambda s:(s>=x).mean())
    print('P(up %.1f typical days within 60m)' % x, dict(zip(a.index.astype(str), zip(a.round(3), b.round(3)))))
t1=tr.groupby(['tb','mvb']).hi_in.mean().unstack(); t2=te.groupby(['tb','mvb']).hi_in.mean().unstack()
print('P(day high already in) train\n', t1.round(2).to_string(), '\n test\n', t2.round(2).to_string())
print('base hi_in', tr.hi_in.mean().round(3), te.hi_in.mean().round(3))
