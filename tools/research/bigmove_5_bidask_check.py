"""Honest bid/ask check of big-move straddles on recorded days (runs on the Mac, reads recordings parquet only)."""
import sys, os, numpy as np, pandas as pd
REC = os.path.expanduser('~/mnt/banknifty_radar/data/recordings')
ent = pd.read_csv(sys.argv[1])
out = []
for day, g in ent.groupby('day'):
    fm, fc = f'{REC}/upstox_{day}_minutes.parquet', f'{REC}/upstox_{day}_chains.parquet'
    if not (os.path.exists(fm) and os.path.exists(fc)):
        print('no recording', day, len(g)); continue
    ch = pd.read_parquet(fc, columns=['ts', 'sym', 'expiry', 'spot', 'strike', 'side', 'key'])
    mi = pd.read_parquet(fm, columns=['ts', 'key', 'bid', 'ask', 'ltp'])
    t0 = int(pd.Timestamp(day + ' 09:15').tz_localize('Asia/Kolkata').timestamp())
    for r in g.itertuples():
        te, tx = t0 + (r.m + 1) * 60, t0 + (r.m + 61) * 60
        c = ch[(ch.sym == r.sym) & (ch.ts <= te)]
        if c.empty:
            out.append(dict(sym=r.sym, day=day, m=r.m, why='no chain')); continue
        c = c[c.ts == c.ts.max()]
        exp = sorted(c.expiry.unique())[0]
        c = c[c.expiry == exp]
        spot = c.spot.iloc[0]
        k = c.strike.iloc[(c.strike - spot).abs().argsort().iloc[0]]
        keys = {s: c[(c.strike == k) & (c.side == s)].key.iloc[0] for s in ('CE', 'PE') if not c[(c.strike == k) & (c.side == s)].empty}
        if len(keys) < 2:
            out.append(dict(sym=r.sym, day=day, m=r.m, why='no keys')); continue
        res = dict(sym=r.sym, day=day, m=r.m, p=r.p_y_any, exp=exp, strike=k, spot=spot)
        okk = True
        for s, key in keys.items():
            q = mi[mi.key == key].sort_values('ts')
            a = q[(q.ts >= te) & (q.ts < te + 120) & (q.ask > 0)]
            b = q[(q.ts <= tx) & (q.ts > tx - 180) & (q.bid > 0)]
            if a.empty or b.empty:
                okk = False; break
            res[f'ask_{s}'] = float(a.ask.iloc[0]); res[f'bid_{s}'] = float(b.bid.iloc[-1])
            res[f'mid0_{s}'] = float((a.ask.iloc[0] + a.bid.iloc[0]) / 2)
            w = q[(q.ts >= te) & (q.ts <= tx) & (q.bid > 0)]
            res[f'maxbid_{s}'] = float(w.bid.max())
        if not okk:
            out.append(dict(sym=r.sym, day=day, m=r.m, why='no quotes')); continue
        out.append(res)
o = pd.DataFrame(out)
o.to_csv(os.path.expanduser('~/ana/bm/live_check.csv'), index=False)
ok = o.dropna(subset=['ask_CE'])
ok = ok.assign(st=(ok.bid_CE + ok.bid_PE) / (ok.ask_CE + ok.ask_PE) - 1 - 0.005,
               spread=(ok.ask_CE + ok.ask_PE) / (ok.mid0_CE + ok.mid0_PE) - 1)
print('checked', len(ok), 'of', len(o), o.get('why', pd.Series()).value_counts().to_dict())
print('straddle bid/ask net: mean %.4f med %.4f pos %.3f | half-spread at entry %.4f' % (ok.st.mean(), ok.st.median(), (ok.st > 0).mean(), ok.spread.mean()))
print(ok.groupby('day').st.agg(['size', 'mean', 'median']).round(4).to_string())
