import sys, glob, numpy as np, pandas as pd
sys.path.insert(0,'/home/claude/stockway')
from lab import nextopen as NO
parts=[]
for f in sorted(glob.glob('/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/bm2_part*.parquet')):
    x=pd.read_parquet(f,columns=['sym','day','m','spot','open'])
    for c in ('sym','day'): x[c]=x[c].astype(str)
    parts.append(x)
mom=pd.concat(parts,ignore_index=True); mom=mom[mom.sym!='INDIAVIX']
glob_=pd.read_parquet('/mnt/user-data/uploads/banknifty_radar/data/archive/bm_5dec/em/global_daily.parquet')
d=NO.daily(mom); t=NO.table(d, NO.world(glob_, list(d.day)))
out=[]
for s,g in t.groupby('sym'):
    g=g.copy()
    best=pd.Series(0.0,index=g.index); bc=pd.Series(0.0,index=g.index)
    for f in NO.FACTORS:
        fx=g[f].fillna(0)/100
        c=g['resid'].rolling(120,min_periods=60).corr(fx).shift(1)
        part=(g[f'b_{f}'].fillna(0)*fx)
        take=c.abs()>bc
        best=best.where(~take,part); bc=bc.where(~take,c.abs())
    for th in (0.15,0.2,0.25,0.3):
        g[f'w{th}']=best.where(bc>=th,0.0)
    out.append(g)
t=pd.concat(out)
te=t[(t.day>='2026-06-08')&t.beta.notna()]
res=te.gap-te.pred_mkt
def r2(y,p): return 1-((y-p)**2).sum()/((y-y.mean())**2).sum()
for th in (0.15,0.2,0.25,0.3):
    w=te[f'w{th}']; nz=w!=0
    print(th,'resid R2 %.4f' % r2(res,w), 'share used %.2f' % nz.mean(), 'dir right where used %.3f' % (np.sign(w[nz])==np.sign(res[nz])).mean(), 'n', nz.sum())
# ngap-size check: how much of |gap| explained by |beta*ngap|
print('corr |gap| vs |pred_mkt| %.3f' % np.corrcoef(te.gap.abs(), te.pred_mkt.abs())[0,1])
