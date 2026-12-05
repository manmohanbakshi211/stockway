"""Phase 3 research, step 1 (runs on the Mac): per symbol, every 5 minutes 09:30-14:30, raw facts known at that
minute and what the at-the-money call and put did in the next 60 minutes. Reads data/lab5y/history/<SYM>/raw_*.parquet
(1-minute near-money option candles with the underlying's price). Writes ~/ana/bm/out/<SYM>.parquet.
Read-only on the app's files. Usage: python3 bm_extract.py <data_dir> <out_dir> <budget_s> SYM [SYM ...]"""
import sys, os, glob, time
import numpy as np, pandas as pd

H = 60          # minutes ahead
WIN, LOSS = 1.20, 0.80
PTS = np.arange(15, 316, 5)     # 09:30 .. 14:30 (minute index from 09:15)


def day_rows(g, prev_close):
    m = g["m"].to_numpy()
    side = g["side"].to_numpy()
    off = g["off"].to_numpy()
    ce0 = (off == 0) & (side == "CE")
    spot = np.full(375, np.nan)
    spot[m[ce0]] = g["spot"].to_numpy()[ce0]
    spot = pd.Series(spot).ffill().bfill().to_numpy()
    if np.isnan(spot).all():
        return None
    a0 = off == 0
    iv = np.full(375, np.nan)
    ivs = pd.DataFrame({"m": m[a0], "iv": g["iv"].to_numpy()[a0]}).groupby("m")["iv"].mean()
    iv[ivs.index.to_numpy()] = ivs.to_numpy()
    iv = pd.Series(iv).ffill().to_numpy()
    near = np.abs(off) <= 1
    vol = np.bincount(m[near], weights=g["volume"].to_numpy()[near], minlength=375)[:375]
    oi_all = np.bincount(m, weights=g["oi"].to_numpy(), minlength=375)[:375]
    pe = side == "PE"
    oi_pe = np.bincount(m[pe], weights=g["oi"].to_numpy()[pe], minlength=375)[:375]
    # option price arrays per (side, strike)
    key = pd.Series(side).str.cat(pd.Series(g["strike"].to_numpy()).astype(str), sep="|").to_numpy()
    codes, uniq = pd.factorize(key)
    n = len(uniq)
    Hh = np.full((n, 375), np.nan); Ll = np.full((n, 375), np.nan); Cc = np.full((n, 375), np.nan)
    Oo = np.full((n, 375), np.nan); Vv = np.zeros((n, 375))
    Hh[codes, m] = g["high"].to_numpy(); Ll[codes, m] = g["low"].to_numpy(); Cc[codes, m] = g["close"].to_numpy()
    Oo[codes, m] = g["open"].to_numpy(); Vv[codes, m] = g["volume"].to_numpy()
    # at-the-money key per minute per side
    atm = {}
    for s in ("CE", "PE"):
        k = np.full(375, -1)
        sel = (off == 0) & (side == s)
        k[m[sel]] = codes[sel]
        atm[s] = k
    rows = []
    o = spot[0]
    cum = np.cumsum(vol)
    for t in PTS:
        if t + 1 >= 375:
            continue
        w0, w1 = max(0, t - 29), t + 1
        r = {"m": int(t), "spot": spot[t], "open": o,
             "r5": spot[t] / spot[max(0, t - 5)] - 1, "r10": spot[t] / spot[max(0, t - 10)] - 1,
             "r30": spot[t] / spot[max(0, t - 30)] - 1,
             "rng10": (spot[max(0, t - 9):w1].max() - spot[max(0, t - 9):w1].min()) / spot[t],
             "rng30": (spot[w0:w1].max() - spot[w0:w1].min()) / spot[t],
             "dayhi": spot[:w1].max() / spot[t] - 1, "daylo": spot[:w1].min() / spot[t] - 1,
             "daymove": spot[t] / o - 1,
             "gap": (o / prev_close - 1) if prev_close else np.nan,
             "iv": iv[t], "iv_chg30": iv[t] - iv[max(0, t - 30)], "iv_chg_day": iv[t] - iv[min(5, t)],
             "vol30": vol[w0:w1].sum(), "vol5": vol[max(0, t - 4):w1].sum(), "cumvol": cum[t],
             "oi": oi_all[t], "oi_chg_day": (oi_all[t] / oi_all[5] - 1) if oi_all[5] > 0 else np.nan,
             "oi_chg30": (oi_all[t] / oi_all[max(0, t - 30)] - 1) if oi_all[max(0, t - 30)] > 0 else np.nan,
             "pcr": (oi_pe[t] / max(oi_all[t] - oi_pe[t], 1)) if oi_all[t] > 0 else np.nan}
        e1 = min(374, t + H)
        fs = spot[t + 1:e1 + 1]
        r["fx_up"] = fs.max() / spot[t] - 1
        r["fx_dn"] = fs.min() / spot[t] - 1
        for s in ("CE", "PE"):
            k = atm[s][t]
            if k < 0 or np.isnan(Cc[k, t]) or Cc[k, t] <= 0:
                r[f"e_{s}"] = np.nan
                continue
            e = Cc[k, t]
            e2 = Oo[k, t + 1]          # the next minute's open: a price that was really there after the decision
            r[f"e2_{s}"] = e2
            r[f"v0_{s}"] = Vv[k, t]
            r[f"v1_{s}"] = Vv[k, t + 1]
            if np.isfinite(e2) and e2 > 0:
                cc2 = Cc[k, t + 1:e1 + 1]
                ok = np.isfinite(cc2)
                r[f"h30_{s}"] = (cc2[:30][ok[:30]][-1] / e2 - 1) if ok[:30].any() else np.nan
                r[f"h60_{s}"] = (cc2[ok][-1] / e2 - 1) if ok.any() else np.nan
                # Best-buy-like exit on minute closes: stop -25%, arm at +10%, then keep 55% of the best gain; 60 min
                peak, out, arm = 0.0, np.nan, False
                for x in cc2[ok]:
                    gnow = x / e2 - 1
                    if gnow <= -0.25:
                        out = gnow; break
                    peak = max(peak, gnow)
                    if peak >= 0.10:
                        arm = True
                    if arm and gnow < 0.55 * peak:
                        out = gnow; break
                if not np.isfinite(out) and ok.any():
                    out = cc2[ok][-1] / e2 - 1
                r[f"trail_{s}"] = out
                r[f"peakc_{s}"] = (np.nanmax(cc2) / e2 - 1) if ok.any() else np.nan
            hh = Hh[k, t + 1:e1 + 1]; ll = Ll[k, t + 1:e1 + 1]; cc = Cc[k, t + 1:e1 + 1]
            wi = np.where(hh >= WIN * e)[0]; li = np.where(ll <= LOSS * e)[0]
            tw = int(wi[0]) + 1 if len(wi) else 99
            tl = int(li[0]) + 1 if len(li) else 99
            last = cc[~np.isnan(cc)]
            r[f"e_{s}"] = e
            r[f"tw_{s}"] = tw
            r[f"tl_{s}"] = tl
            r[f"mfe_{s}"] = (np.nanmax(hh) / e - 1) if np.isfinite(hh).any() else np.nan
            r[f"ret60_{s}"] = (last[-1] / e - 1) if len(last) else np.nan
            r[f"cov_{s}"] = int(np.isfinite(cc).sum())
        rows.append(r)
    return rows, spot[-1], spot.max(), spot.min()


def one(sym, data, out):
    fs = sorted(glob.glob(os.path.join(data, sym, "raw_*.parquet")))
    if not fs:
        return sym, 0
    cols = ["ts", "off", "side", "open", "high", "low", "close", "iv", "volume", "oi", "strike", "spot"]
    allrows = []
    prev_close = None
    seen = set()
    for f in fs:
        try:
            d = pd.read_parquet(f, columns=cols)
        except Exception:
            continue
        exp = os.path.basename(f)[4:-8]
        d["dt"] = pd.to_datetime(d["ts"], unit="s") + pd.Timedelta(hours=5, minutes=30)
        d["day"] = d["dt"].dt.date
        for day, g in d.groupby("day", sort=True):
            if day in seen:
                continue
            g = g.drop_duplicates(["ts", "off", "side"])
            t0 = pd.Timestamp(day) + pd.Timedelta(hours=9, minutes=15)
            g = g.assign(m=((g["dt"] - t0).dt.total_seconds() // 60).astype(int))
            g = g[(g["m"] >= 0) & (g["m"] < 375)]
            if len(g) < 2000:
                continue
            res = day_rows(g, prev_close)
            if res is None:
                continue
            rows, close, hi, lo = res
            for r in rows:
                r["day"] = str(day); r["exp"] = exp; r["day_hi"] = hi; r["day_lo"] = lo; r["day_close"] = close
            allrows += rows
            prev_close = close
            seen.add(day)
    if not allrows:
        return sym, 0
    df = pd.DataFrame(allrows)
    df.insert(0, "sym", sym)
    for c in df.columns:
        if df[c].dtype == np.float64:
            df[c] = df[c].astype(np.float32)
    df.to_parquet(os.path.join(out, f"{sym}.parquet"), index=False)
    return sym, len(df)


if __name__ == "__main__":
    data, out, budget = sys.argv[1], sys.argv[2], float(sys.argv[3])
    syms = sys.argv[4:]
    os.makedirs(out, exist_ok=True)
    t0 = time.time()
    from multiprocessing import Pool
    todo = [s for s in syms if not os.path.exists(os.path.join(out, f"{s}.parquet"))]
    with Pool(3) as p:
        res = [p.apply_async(one, (s, data, out)) for s in todo]
        for s, r in zip(todo, res):
            left = budget - (time.time() - t0)
            if left <= 0:
                print("budget", s); break
            try:
                print(r.get(timeout=left), round(time.time() - t0), flush=True)
            except Exception as ex:
                print("fail", s, type(ex).__name__, str(ex)[:120], flush=True)
        p.terminate()
