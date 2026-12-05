import numpy as np, pandas as pd
d = pd.read_parquet('/home/claude/rp/bm_scored.parquet')
COST = np.where(d.is_index==1, 0.01, 0.02)
raw_c = d.h60c_CE + COST; raw_p = d.h60c_PE + COST        # clipped raw 60-min returns (from next-minute open)
d['e2c'] = d.e_CE; d['e2p'] = d.e_PE                       # entry levels (close at t ~ next open for traded options)
for cap in (2.0, 1.0, 0.5):
    d[f'st{cap}'] = (d.e2c*(1+raw_c.clip(upper=cap)) + d.e2p*(1+raw_p.clip(upper=cap)))/(d.e2c+d.e2p) - 1 - COST
d['live2'] = d.live_CE & d.live_PE
va, te = d[d.part=='valid'], d[d.part=='test']
def flip(x, n=4000):
    x=np.asarray(x); s=(np.random.default_rng(7).choice([-1,1],size=(n,len(x)))*x).mean(1); return (s>=x.mean()).mean()
print('all live moments test: straddle mean %.4f' % te[te.live2]['st2.0'].mean())
rows=[]
for score in ('p_y_any','p_win_max'):
    if score=='p_win_max':
        d['p_win_max']=np.maximum(d.p_win_CE,d.p_win_PE); va, te = d[d.part=='valid'], d[d.part=='test']
    for qq in (0.98,0.99,0.995,0.998):
        thr=float(np.quantile(va[score],qq))
        for nm,part in (('valid',va),('test',te)):
            p=part[(part[score]>=thr)&part.live2].sort_values(['sym','day','m']).drop_duplicates(['sym','day'])
            bd=p.groupby('day')['st2.0'].sum()
            rows.append(dict(score=score,q=qq,part=nm,n=len(p),per_day=round(len(p)/part.day.nunique(),1),
              st=round(p['st2.0'].mean(),4),st_cap100=round(p['st1.0'].mean(),4),st_cap50=round(p['st0.5'].mean(),4),
              med=round(p['st2.0'].median(),4),pos=round((p['st2.0']>0).mean(),3),p_gt0=round(flip(bd),4)))
r=pd.DataFrame(rows); print(r.to_string())
# chosen: p_y_any q .99 ; details on test
thr=float(np.quantile(va.p_y_any,0.99))
p=te[(te.p_y_any>=thr)&te.live2].sort_values(['sym','day','m']).drop_duplicates(['sym','day'])
p['mon']=p.day.str[:7]
print(p.groupby('mon').agg(n=('st2.0','size'),st=('st2.0','mean'),cap100=('st1.0','mean'),med=('st2.0','median')).round(3).to_string())
print(p.groupby(pd.cut(p.m,[0,45,105,165,225,320])).agg(n=('st2.0','size'),st=('st2.0','mean'),cap100=('st1.0','mean')).round(4).to_string())
print(p.groupby('is_index').agg(n=('st2.0','size'),st=('st2.0','mean')).round(4).to_string())
# random moment same sym-day
pool=te[te.live2].merge(p[['sym','day']],on=['sym','day'])
rnd=pool.groupby(['sym','day']).sample(1,random_state=3)
print('random moment same sym-day straddle %.4f cap100 %.4f' % (rnd['st2.0'].mean(), rnd['st1.0'].mean()))
# what made the score high: mean features in chosen vs all
f=['m','rng30n','r30n','dayrng_n','vol30_rel','iv','iv_chg30','prem_ce','gap_n','act','med_dr']
print(pd.DataFrame({'chosen':p[f].median(),'all':te[f].median()}).round(3).to_string())
p.to_parquet('/home/claude/rp/bm_strad_test.parquet',index=False)
print(p.groupby('sym').size().sort_values(ascending=False).head(15).to_dict())
