"""3.13.1 study (29 Nov 2026): two inputs Mandeep shared, tested on our own data before anything was built. Read-only.

    python3 tools/claims_1129.py <data_dir> [study ...]      studies: straddle daily band cap vp flow evidence score condor

<data_dir> is the app's data folder. live.db is opened read-only (mode=ro); recordings/, history/eod/, members/ (3.47:
the recent index-member bars; the 5-year folder is cut) and instruments/ are only read. Nothing here talks to a broker or changes the app.

Input 1, an order-flow reel: "every trade goes through volume profile (VAH, VAL, POC; high-volume nodes = acceptance,
low-volume nodes = price moves fast), footprint (sellers left, buyers right) and four signals: stacked imbalance (3+ in
a row = strong buyers), absorption (heavy selling at the low, price will not fall), exhaustion (volume dries up at the
top), delta (buyers minus sellers)".
Input 2, a "Sharma ji" reel: "ATM call + ATM put 4 days before expiry, x 1.5 = this week's range; the index closed inside
253 of 316 expiries (Sep 2016 - Sep 2026); a target outside the range is reached 1 in 10".

Gun / bullet split: the gun pieces already exist (footprint 3.12, live/record.py evidence, the ATM straddle and IV in
live/analytics.py, the Expiry desk lab/eod_study.py). The bullets are the claims themselves, tested below.

Results of the first run (the Mac's data, 29 Nov 2026). Verdict: nothing beat the current system, nothing was built.

  straddle  NSE end-of-day options 2015 - Oct 2026. Straddle 4 trading days before expiry x 1.5: index closed inside
            78.4% of 342 Nifty expiries, 79.1% of 358 Bank Nifty (claim 80%: right). 1-3 days before: 78-81%. But it
            traded outside the range during the week in 36% (Nifty) / 42% (Bank Nifty) of weeks. The first strike
            outside the range expired worthless 89-94%; its buyers lost 5-58% of what they paid in total. Plain maths:
            1.5 x straddle is about 1.2 sigma, about 77% inside. The market prices it; no hidden edge.
  daily     Nifty 2016-2026, 2,653 days, from the day's open, VIX of the day before / sqrt(252): high or low went beyond
            1x on 26% of days, beyond 1.5x on 8%; closed inside 1x on 86%.
  band      Our graded live alerts (Upstox, 14 days, 33,991, own exit style). Target beyond open +/- 1.5x the day's
            priced move (the reel's static band): target hit 25.6% vs 27.8% near the open, average R +0.13 vs -0.02;
            on the index the far targets did better (38% hit). The static band as a filter would cut trend-day trades.
            Target vs the priced move in the time the trade has: hit 32.5% (<0.5x), 26.4%, 17.6%, 8.2% (>1.5x), but
            average R about the same (+0.02 .. +0.06): far targets end on the time limit with fewer stops.
  cap       The same alerts re-run on the recorded minutes, target capped at k x that time-range (10 days, 67,176
            trades per variant): every cap lost: 0.5x +0.071 R, 1x +0.100, 1.5x +0.106 vs +0.108 now; no day better.
  vp        59 member stocks, 5-min bars with volume, Dec 2021 - Nov 2026. 80% rule (open outside yesterday's value area,
            30 min back inside): reached the other side 55.5% of 11,567 (not 80%), +4.4 bp to the close (below costs).
            First touch of yesterday's VAH / VAL / POC held 51.8 / 50.5 / 50.3% over 30 min; a random level 50.9%;
            PDH / PDL 50.1 / 49.0%. Bars opening in low-volume nodes moved less (24.4 bp range) than high-volume nodes
            (26.0). Every year the same.
  flow      Our recorded live minutes (220 stocks, 13 days with delta from the app's Lee-Ready classification):
            absorption at the low 43.4% right way in 30 min vs 45.6% without; at the high +2.2 bp (below costs);
            exhaustion and delta divergence within 1-4 points of the baseline; after a strong 15-min delta the next
            30 min went its way 48.4% (coin flip).
            Stacked imbalance needs bid / ask volume per price: forward only (footprint 3.12 saves it from restart).
  evidence  37,598 graded alerts: "order flow agrees" (score +7) hit the target 25.1%, avg R +0.036; "against" (-9)
            31.4%, +0.031; none 27.4%, +0.046. order_flow / absorption alert types avg R -0.007 vs +0.041 others.
  score     The score without the order-flow term: top 30% avg R +0.097 vs +0.099 now (AUC for the target 0.485 vs
            0.480): no money difference, so no challenger.
  condor    Iron condor with short strikes at 1 / 1.25 / 1.5 / 2 x the straddle, same entries, costs and walk-forward as
            the Expiry desk: Bank Nifty +47,476 over 205 out-of-sample trades (t 0.63), Nifty -16,456 over 78; the
            existing %-of-spot condor was +83,915 / -8,657. The reel's literal trade (short 1.5x, entered the day after
            the previous expiry, about 4 days before) lost on both: Nifty -79K / -89K, Bank Nifty -25K / -99K over
            12 years, with an 80% win rate (the losers are bigger).

Caveats: 14 days of graded alerts (alerts on one day are related), delta is our estimate from the feed, not the
exchange's trade-by-trade footprint; 5-min bars make a coarse profile; horizons are 15-60 minutes, not seconds.
"""
from __future__ import annotations

import datetime as dt
import glob
import gzip
import itertools
import json
import math
import os
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
INDEX = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX"}
STUDIES = ("straddle", "daily", "band", "cap", "vp", "flow", "evidence", "score", "condor")


# ---------------------------------------------------------------- helpers (tested in tests/test_claims_1129.py)
def ro_db(data_dir) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(data_dir) / 'live.db'}?mode=ro", uri=True)


def priced_move(price: float, iv_pct: float, minutes: float) -> float:
    """One standard deviation of the move options price for this many market minutes (252 days of 375 minutes)."""
    return price * iv_pct / 100 * math.sqrt(max(minutes, 0.0) / (252 * 375))


def value_area(h, l, v, step: float, base: float, share: float = 0.7):
    """Volume profile of bars (each bar's volume spread evenly over its high-low range in bins of `step` from `base`):
    (profile, poc bin, value-area low bin, value-area high bin). The value area grows from the POC towards the side
    with more volume until it holds `share` of the volume."""
    lo_i = np.floor((np.asarray(l, float) - base) / step).astype(int)
    hi_i = np.floor((np.asarray(h, float) - base) / step).astype(int)
    prof = np.zeros(int(hi_i.max()) + 1)
    for x, y, vv in zip(lo_i, hi_i, v):
        prof[x:y + 1] += vv / (y - x + 1)
    nb = len(prof)
    poc = int(prof.argmax())
    tot, lo_, hi_, acc = prof.sum(), poc, poc, prof[poc]
    while acc < share * tot and (lo_ > 0 or hi_ < nb - 1):
        up = prof[hi_ + 1] if hi_ < nb - 1 else -1
        dn = prof[lo_ - 1] if lo_ > 0 else -1
        if up >= dn:
            hi_ += 1
            acc += up
        else:
            lo_ -= 1
            acc += dn
    return prof, poc, lo_, hi_


def auc(score: pd.Series, y: pd.Series) -> float:
    """Chance that a random hit has a higher score than a random miss (ties count half)."""
    y = y.astype(bool)
    r = score.rank()
    n1, n0 = int(y.sum()), int((~y).sum())
    return float((r[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)) if n1 and n0 else float("nan")


def bucket(x, edges=(0.5, 1.0, 1.5), labels=("<0.5x", "0.5-1x", "1-1.5x", ">1.5x")):
    return pd.cut(x, [-np.inf, *edges, np.inf], labels=labels)


def _ist_minutes_left(ts: float) -> float:
    t = dt.datetime.fromtimestamp(ts, IST)
    return max(1.0, (t.replace(hour=15, minute=30, second=0, microsecond=0) - t).total_seconds() / 60)


def _metrics_iv(data_dir):
    """{day: {sym: (ts array, atm_iv array), '_open': {sym: first spot}}} from the recorded minute metrics."""
    out = {}
    for f in sorted(glob.glob(str(Path(data_dir) / "recordings" / "upstox_*_metrics.parquet"))):
        day = os.path.basename(f).split("_")[1]
        m = pd.read_parquet(f)
        d, opens = {}, {}
        for sym, g in m.groupby("sym"):
            g = g.sort_values("ts")
            rows = [(t, json.loads(v) if isinstance(v, str) else v) for t, v in zip(g.ts, g.data)]
            sp = [x.get("spot") for _, x in rows if x.get("spot")]
            iv = [(t, x["atm_iv"]) for t, x in rows if x.get("atm_iv") and x["atm_iv"] > 0]
            if sp:
                opens[sym] = sp[0]
            if iv:
                d[sym] = (np.array([t for t, _ in iv]), np.array([v for _, v in iv]))
        d["_open"] = opens
        out[day] = d
    return out


def _iv_at(ivs, sym, ts):
    x = ivs.get(sym)
    if not x:
        return None
    j = np.searchsorted(x[0], ts) - 1
    return float(x[1][j]) if j >= 0 else None


def _own_outcomes(db):
    """{(alert_id, style): (reason, r_mult)} for the live (Upstox) shadow-graded exits."""
    return {(a, s): (r, m) for a, s, r, m in db.execute(
        "SELECT alert_id, style, reason, r_mult FROM plan_outcomes WHERE source='upstox'")}


# ---------------------------------------------------------------- studies
def study_straddle(data_dir, log=print) -> dict:
    """Input 2 as stated: ATM straddle N trading days before expiry x m; closed inside, touched outside, and the
    first strike outside the 1.5x range bought (NSE end-of-day data, lab/bhav.py)."""
    import pyarrow.parquet as pq
    ed = Path(data_dir) / "history" / "eod"
    step_of = {"NIFTY": 50, "BANKNIFTY": 100}
    out = {}
    for sym, st in step_of.items():
        parts = [pq.read_table(f, columns=["date", "expiry", "strike", "side", "close", "settle", "volume"],
                               filters=[("sym", "=", sym), ("kind", "=", "OPT")]).to_pandas()
                 for f in sorted(glob.glob(str(ed / "fo_*.parquet")))]
        o = pd.concat(parts, ignore_index=True)
        o["px"] = np.where((o.volume > 0) & (o.close > 0), o.close, o.settle)
        sp = pd.read_parquet(ed / f"spot_{sym}.parquet").sort_values("date").reset_index(drop=True)
        tdays = list(sp.date)
        close, hi, lo = dict(zip(sp.date, sp.close)), dict(zip(sp.date, sp.high)), dict(zip(sp.date, sp.low))
        idx = {d: i for i, d in enumerate(tdays)}
        book = {(d, e): dict(zip(zip(g.strike, g.side), g.px)) for (d, e), g in o.groupby(["date", "expiry"])}
        exps = sorted(o.expiry.unique())
        rows = []
        for e in exps:
            if e < tdays[0] or e > tdays[-1]:
                continue
            de = [d for d in tdays if d <= e][-1]
            ie = idx[de]
            for nb in (1, 2, 3, 4):
                if ie - nb < 0:
                    continue
                d0 = tdays[ie - nb]
                if [x for x in exps if d0 <= x < e]:          # only while this is the nearest expiry
                    continue
                bk = book.get((d0, e))
                if not bk:
                    continue
                S = close[d0]
                k = round(S / st) * st
                c, p = bk.get((float(k), "CE")), bk.get((float(k), "PE"))
                if not c or not p or c <= 0 or p <= 0:
                    continue
                strad, Se = c + p, close[de]
                hh = max(hi[tdays[j]] for j in range(ie - nb + 1, ie + 1))
                ll = min(lo[tdays[j]] for j in range(ie - nb + 1, ie + 1))
                r = {"nb": nb, "year": e.year, "strad_pct": strad / S * 100, "move_pct": (Se - S) / S * 100}
                for m in (1.0, 1.5, 2.0):
                    r[f"in{m}"] = abs(Se - S) <= m * strad
                    r[f"out{m}"] = (hh - S > m * strad) or (S - ll > m * strad)
                kc = int(np.ceil((S + 1.5 * strad) / st) * st)
                kp = int(np.floor((S - 1.5 * strad) / st) * st)
                pc, pp = bk.get((float(kc), "CE")), bk.get((float(kp), "PE"))
                if pc and pc > 0:
                    r["call_px"], r["call_end"] = pc, max(Se - kc, 0.0)
                if pp and pp > 0:
                    r["put_px"], r["put_end"] = pp, max(kp - Se, 0.0)
                rows.append(r)
        t = pd.DataFrame(rows)
        res = {}
        for nb, g in t.groupby("nb"):
            x = {"expiries": int(len(g)), "straddle_pct": round(g.strad_pct.mean(), 2)}
            for m in (1.0, 1.5, 2.0):
                x[f"closed_inside_{m}x"] = round(100 * g[f"in{m}"].mean(), 1)
                x[f"traded_outside_{m}x"] = round(100 * g[f"out{m}"].mean(), 1)
            for side in ("call", "put"):
                gg = g.dropna(subset=[f"{side}_px"])
                if len(gg):
                    x[f"otm_{side}"] = {"n": int(len(gg)), "worthless_pct": round(100 * (gg[f"{side}_end"] <= 0).mean(), 1),
                                        "buyer_return_pct": round(100 * (gg[f"{side}_end"].sum() / gg[f"{side}_px"].sum() - 1), 1)}
            res[int(nb)] = x
        out[sym] = res
        log(f"straddle {sym}: 4 days before, 1.5x: closed inside {res.get(4, {}).get('closed_inside_1.5x')}% of "
            f"{res.get(4, {}).get('expiries')}, traded outside {res.get(4, {}).get('traded_outside_1.5x')}%")
    return out


def study_daily(data_dir, log=print) -> dict:
    """Nifty: from the day's open, +/- k x the day's priced move (VIX of the day before / sqrt(252))."""
    ed = Path(data_dir) / "history" / "eod"
    v = pd.read_parquet(ed / "vix_yahoo.parquet")
    v.columns = [c.lower() for c in v.columns]
    v = v[["date", "close"]].rename(columns={"close": "vix"})
    v["date"] = pd.to_datetime(v["date"]).dt.date
    s = pd.read_parquet(ed / "spot_NIFTY.parquet")
    d = s.merge(v, on="date").sort_values("date")
    d["vix_prev"] = d.vix.shift(1)
    d = d.dropna()
    d = d[d.date >= dt.date(2016, 1, 1)]
    sig = d.vix_prev / math.sqrt(252) / 100 * d.open
    oc, up, dn = (d.close - d.open).abs(), d.high - d.open, d.open - d.low
    out = {"days": int(len(d)), "from": str(d.date.min()), "to": str(d.date.max())}
    for m in (1.0, 1.5, 2.0):
        out[f"{m}x"] = {"closed_inside": round(100 * float((oc <= m * sig).mean()), 1),
                        "traded_outside": round(100 * float(((up > m * sig) | (dn > m * sig)).mean()), 1)}
    log(f"daily: {out['days']} days, traded outside 1x {out['1.0x']['traded_outside']}%, 1.5x {out['1.5x']['traded_outside']}%")
    return out


def _graded_alerts(data_dir):
    """Our live alerts with a chart plan, the outcome of their own exit style, the IV and the open at that moment."""
    db = ro_db(data_dir)
    oc = _own_outcomes(db)
    ivs = _metrics_iv(data_dir)
    rows = []
    for aid, day, sym, ts, kind, data in db.execute(
            "SELECT id, day, sym, ts, kind, data FROM alerts WHERE source='upstox' AND data LIKE '%\"plan\"%'"):
        try:
            d = json.loads(data)
        except Exception:
            continue
        pl = d.get("plan") or {}
        o = oc.get((aid, pl.get("style")))
        if not o or not pl.get("und_target") or not pl.get("und_entry") or day not in ivs:
            continue
        iv, op = _iv_at(ivs[day], sym, ts), ivs[day]["_open"].get(sym)
        if not iv or not op:
            continue
        e, tg = float(pl["und_entry"]), float(pl["und_target"])
        up = tg > e
        win = min(_ist_minutes_left(ts), float(pl.get("max_min") or 1e9))
        rows.append({"aid": aid, "day": day, "sym": sym, "idx": sym in INDEX, "kind": kind, "reason": o[0], "r": o[1],
                     "time_x": abs(tg - e) / priced_move(e, iv, win),
                     "open_x": ((tg - op) if up else (op - tg)) / priced_move(op, iv, 375)})
    t = pd.DataFrame(rows)
    t["hit"] = t.reason.str.contains("target")
    t["stop"] = t.reason.str.contains("stop")
    return t


def _table(g, col):
    g = g.assign(b=bucket(g[col]))
    s = g.groupby("b", observed=True).agg(n=("hit", "size"), target_hit=("hit", "mean"), stopped=("stop", "mean"), avg_R=("r", "mean"))
    return {str(k): {"n": int(r.n), "target_hit": round(100 * r.target_hit, 1), "stopped": round(100 * r.stopped, 1),
                     "avg_R": round(float(r.avg_R), 3)} for k, r in s.iterrows()}


def study_band(data_dir, log=print) -> dict:
    t = _graded_alerts(data_dir)
    out = {"alerts": int(len(t)), "days": int(t.day.nunique())}
    for name, g in (("all", t), ("index", t[t.idx]), ("stocks", t[~t.idx])):
        out[name] = {"target_vs_open": _table(g, "open_x"), "target_vs_time_range": _table(g, "time_x")}
    x = out["all"]["target_vs_time_range"]
    log(f"band: {out['alerts']} alerts; target hit by time-range bucket " + ", ".join(f"{k} {v['target_hit']}%" for k, v in x.items()))
    return out


def study_cap(data_dir, log=print, ks=(None, 0.5, 0.75, 1.0, 1.25, 1.5)) -> dict:
    """The same alerts walked again on the recorded minutes: target as now (2R / 3R) or capped at k x the time-range."""
    spec = {"atr2r": (2.0, None, 120), "bar2r": (2.0, None, 120), "be3r": (3.0, 1.0, 180)}   # lab/exits.py STYLES
    ins = json.load(gzip.open(sorted(glob.glob(str(Path(data_dir) / "instruments" / "NSE_*.json.gz")))[-1]))
    key = {}
    for x in ins:
        if x.get("segment") == "NSE_EQ" and x.get("instrument_type") in ("EQ", None):
            key.setdefault(x.get("trading_symbol"), x.get("instrument_key"))
    key.update({"NIFTY": "NSE_INDEX|Nifty 50", "BANKNIFTY": "NSE_INDEX|Nifty Bank"})
    db = ro_db(data_dir)
    alerts = {}
    for aid, day, ts, sym, direction, data in db.execute(
            "SELECT id, day, ts, sym, direction, data FROM alerts WHERE source='upstox' AND direction IN ('up','down') "
            "AND data LIKE '%plan_R%'"):
        alerts.setdefault(day, []).append((aid, ts, sym, 1 if direction == "up" else -1, data))
    ivs = _metrics_iv(data_dir)
    res = []
    for f in sorted(glob.glob(str(Path(data_dir) / "recordings" / "upstox_*_minutes.parquet"))):
        day = os.path.basename(f).split("_")[1]
        if day not in alerts or day not in ivs:
            continue
        mn = pd.read_parquet(f, columns=["ts", "key", "ltp"])
        mn = mn[mn.key.isin({key.get(a[2]) for a in alerts[day]} - {None})]
        path = {k: (g.ts.values, g.ltp.values.astype(float)) for k, g in mn.sort_values("ts").groupby("key")}
        for aid, ts, sym, d, data in alerts[day]:
            k_, iv = key.get(sym), _iv_at(ivs[day], sym, ts)
            if k_ not in path or not iv:
                continue
            dd = json.loads(data)
            T, P = path[k_]
            j0 = np.searchsorted(T, ts)
            if j0 >= len(T) - 2:
                continue
            s0 = float((dd.get("plan") or {}).get("und_entry") or P[j0])
            for st, (tr, be, mx) in spec.items():
                Rp = (dd.get("plan_R") or {}).get(st)
                if not Rp or Rp <= 0:
                    continue
                win = min(_ist_minutes_left(ts), mx)
                sig = priced_move(s0, iv, win)
                mv = d * (P[j0:np.searchsorted(T, ts + win * 60, side="right")] - s0)
                if len(mv) < 2:
                    continue
                for kk in ks:
                    tgt = tr * Rp if kk is None else min(tr * Rp, kk * sig)
                    best, out, why = 0.0, None, "time"
                    for x in mv[1:]:
                        stop = 0.0 if (be and best >= be * Rp) else -Rp
                        if x <= stop:
                            out, why = stop, "stop"
                            break
                        if x >= tgt:
                            out, why = tgt, "target"
                            break
                        best = max(best, x)
                    res.append((day, sym in INDEX, st, "now" if kk is None else f"cap {kk}x",
                                (mv[-1] if out is None else out) / Rp, why))
    t = pd.DataFrame(res, columns=["day", "idx", "style", "variant", "R", "why"])
    out = {"trades_per_variant": int(len(t) // len(ks)), "days": int(t.day.nunique())}
    base = t[t.variant == "now"].groupby("day").R.mean()
    for v, g in t.groupby("variant"):
        out[v] = {"avg_R": round(float(g.R.mean()), 3), "target_pct": round(100 * float((g.why == "target").mean()), 1),
                  "days_better": None if v == "now" else round(100 * float((g.groupby("day").R.mean() > base).mean()), 0)}
    log("cap: " + ", ".join(f"{v} {x['avg_R']:+.3f}R" for v, x in out.items() if isinstance(x, dict)))
    return out


def study_vp(data_dir, log=print) -> dict:
    """Volume profile claims on 5-min member-stock bars with volume (data/members; 3.47: recent days only)."""
    rng = np.random.default_rng(7)
    ev80, lv, nodes = [], [], []
    files = sorted(glob.glob(str(Path(data_dir) / "members" / "*.parquet")))
    for f in files:
        sym = os.path.basename(f)[:-8]
        d = pd.read_parquet(f).sort_values("ts")
        t = pd.to_datetime(d.ts, unit="s", utc=True).dt.tz_convert("Asia/Kolkata")
        d["day"], d["hm"] = t.dt.date, t.dt.hour * 60 + t.dt.minute
        d = d[(d.hm >= 555) & (d.hm <= 925) & (d.v > 0)]
        days = [g for _, g in d.groupby("day") if len(g) >= 60]
        for k in range(1, len(days)):
            y, g = days[k - 1], days[k]
            base, step = y.l.min(), y.c.iloc[-1] * 0.001
            prof, poc, vl, vh = value_area(y.h.values, y.l.values, y.v.values, step, base)
            VAL, VAH, POC = base + vl * step, base + (vh + 1) * step, base + (poc + 0.5) * step
            PDH, PDL = y.h.max(), y.l.min()
            o, H, L, C = g.o.values, g.h.values, g.l.values, g.c.values
            n, day = len(C), str(g.day.iloc[0])
            side = 1 if o[0] > VAH else (-1 if o[0] < VAL else 0)
            if side:                                     # the 80% rule
                ins, run, ent = (C >= VAL) & (C <= VAH), 0, None
                for i in range(min(n, 24)):
                    run = run + 1 if ins[i] else 0
                    if run == 6:
                        ent = i
                        break
                if ent is not None and ent < n - 1:
                    far = VAL if side > 0 else VAH
                    reached = (L[ent + 1:].min() <= far) if side > 0 else (H[ent + 1:].max() >= far)
                    ev80.append((sym, day, bool(reached), (C[-1] / C[ent] - 1) * 1e4 * (-side)))
            ctrl = PDL + rng.random() * (PDH - PDL)
            for name, L0 in (("VAH", VAH), ("VAL", VAL), ("POC", POC), ("PDH", PDH), ("PDL", PDL), ("random", ctrl)):
                if abs(o[0] / L0 - 1) < 0.001:
                    continue
                frm = 1 if o[0] < L0 else -1
                hit = np.where((H >= L0) & (L <= L0))[0]
                hit = hit[hit >= 1]
                if not len(hit) or hit[0] > n - 7:
                    continue
                i = hit[0]
                lv.append((day, name, bool((C[i + 6] < L0) if frm > 0 else (C[i + 6] > L0))))
            pct = np.percentile(prof, [25, 75])
            idx = np.floor((o - base) / step).astype(int)
            for i in np.where((idx >= 0) & (idx < len(prof)))[0][::3]:
                vb = prof[idx[i]]
                nodes.append(("LVN" if vb <= pct[0] else ("HVN" if vb >= pct[1] else "mid"), (H[i] - L[i]) / o[i] * 1e4))
    e = pd.DataFrame(ev80, columns=["sym", "day", "reached", "move"])
    l_ = pd.DataFrame(lv, columns=["day", "level", "held"])
    nd = pd.DataFrame(nodes, columns=["kind", "range_bp"])
    out = {"stocks": len(files), "rule80": {"setups": int(len(e)), "reached_pct": round(100 * float(e.reached.mean()), 1),
                                            "avg_move_bp": round(float(e.move.mean()), 1)},
           "levels_held_pct": {k: round(100 * float(g.held.mean()), 1) for k, g in l_.groupby("level")},
           "node_bar_range_bp": {k: round(float(g.range_bp.mean()), 1) for k, g in nd.groupby("kind")}}
    log(f"vp: 80% rule reached {out['rule80']['reached_pct']}% of {out['rule80']['setups']}; held {out['levels_held_pct']}")
    return out


def study_flow(data_dir, log=print) -> dict:
    """Footprint-style signals on the recorded minutes (last price, day volume, buy-minus-sell volume), each against
    the same situation without the signal. Forward returns in basis points."""
    ev = []
    for f in sorted(glob.glob(str(Path(data_dir) / "recordings" / "upstox_*_minutes.parquet"))):
        day = os.path.basename(f).split("_")[1]
        m = pd.read_parquet(f, columns=["ts", "key", "ltp", "vol", "cvd"])
        m = m[m.key.str.startswith("NSE_EQ|")]
        if m.empty or m.sort_values(["key", "ts"]).groupby("key").ltp.apply(lambda s: (s.diff() != 0).mean()).median() < 0.2:
            continue                                     # a recording with no NSE session (weekend)
        for _, g in m.groupby("key"):
            g = g.sort_values("ts").drop_duplicates("ts")
            ts, p = g.ts.values, g.ltp.values.astype(float)
            if len(p) < 200 or np.nanmin(p) <= 0:
                continue
            hm = np.array([(lambda x: x.hour * 60 + x.minute)(dt.datetime.fromtimestamp(t, IST)) for t in ts])
            cv = np.cumsum(np.clip(np.diff(g.vol.values.astype(float), prepend=g.vol.values[0]), 0, None))
            cd = np.cumsum(np.diff(g.cvd.values.astype(float), prepend=g.cvd.values[0]))
            hi, lo = np.maximum.accumulate(p), np.minimum.accumulate(p)
            last = {}
            for i in range(35, len(p) - 30):
                if not (585 <= hm[i] <= 900) or ts[i + 30] - ts[i] > 35 * 60:
                    continue
                f30 = (p[i + 30] / p[i] - 1) * 1e4
                v5, v15, v30 = cv[i] - cv[i - 5], cv[i] - cv[i - 15], (cv[i - 5] - cv[i - 35]) / 6
                if v30 <= 0 or v15 <= 0:
                    continue
                d5, d15, d30 = cd[i] - cd[i - 5], cd[i] - cd[i - 15], cd[i] - cd[i - 30]
                r5 = (p[i] / p[i - 5] - 1) * 1e4

                def add(name, sig, direction):
                    if i - last.get((name, sig), -99) >= 15:
                        last[(name, sig)] = i
                        ev.append((day, name, bool(sig), direction, f30))
                if p[i] >= hi[i - 1] and p[i] > p[i - 1]:
                    add("exhaustion_top", v5 < 0.5 * v30, -1)
                    add("divergence_top", d30 < 0, -1)
                if p[i] <= lo[i - 1] and p[i] < p[i - 1]:
                    add("exhaustion_bottom", v5 < 0.5 * v30, 1)
                    add("divergence_bottom", d30 > 0, 1)
                if p[i] <= lo[i] * 1.001 and v5 > 0:
                    add("absorption_low", d5 / v5 <= -0.3 and r5 >= -3, 1)
                if p[i] >= hi[i] * 0.999 and v5 > 0:
                    add("absorption_high", d5 / v5 >= 0.3 and r5 <= 3, -1)
                if i % 15 == 0 and abs(d15 / v15) >= 0.3:
                    add("delta_15m", True, 1 if d15 > 0 else -1)
    t = pd.DataFrame(ev, columns=["day", "name", "sig", "dir", "f30"])
    t["gain"] = t.f30 * t.dir
    out = {"days": int(t.day.nunique())}
    for name, g in t.groupby("name"):
        s, b = g[g.sig], g[~g.sig]
        out[name] = {"with": {"n": int(len(s)), "right_way_pct": round(100 * float((s.gain > 0).mean()), 1), "avg_bp": round(float(s.gain.mean()), 1)},
                     "without": {"n": int(len(b)), "right_way_pct": round(100 * float((b.gain > 0).mean()), 1),
                                 "avg_bp": round(float(b.gain.mean()), 1)} if len(b) else None}
    log("flow: " + ", ".join(f"{k} {v['with']['right_way_pct']}%" for k, v in out.items() if isinstance(v, dict)))
    return out


def _evidence_rows(data_dir):
    db = ro_db(data_dir)
    oc = _own_outcomes(db)
    rows = []
    for aid, day, kind, data in db.execute("SELECT id, day, kind, data FROM alerts WHERE source='upstox' AND data LIKE '%\"plan\"%'"):
        try:
            d = json.loads(data)
        except Exception:
            continue
        o = oc.get((aid, (d.get("plan") or {}).get("style")))
        if not o or o[1] is None:
            continue
        fl = [e for e in (d.get("evidence") or []) if "(order flow)" in str(e.get("label"))]
        fa = sum(1 for e in fl if e.get("agree"))
        rows.append({"aid": aid, "day": day, "kind": kind, "score": d.get("score"), "model": d.get("model_p") is not None,
                     "fa": fa, "fb": len(fl) - fa, "hit": "target" in o[0], "r": o[1]})
    return pd.DataFrame(rows)


def study_evidence(data_dir, log=print) -> dict:
    t = _evidence_rows(data_dir)
    t["tag"] = np.where(t.fa > 0, "flow agrees", np.where(t.fb > 0, "flow against", "no flow evidence"))
    out = {k: {"n": int(len(g)), "target_hit": round(100 * float(g.hit.mean()), 1), "avg_R": round(float(g.r.mean()), 3)}
           for k, g in t.groupby("tag")}
    of = t.kind.isin(["order_flow", "absorption"])
    out["order_flow_alert_types"] = {"n": int(of.sum()), "avg_R": round(float(t[of].r.mean()), 3)}
    out["other_alert_types"] = {"n": int((~of).sum()), "avg_R": round(float(t[~of].r.mean()), 3)}
    log("evidence: " + ", ".join(f"{k} {v['avg_R']:+.3f}R" for k, v in out.items()))
    return out


def study_score(data_dir, log=print) -> dict:
    """The alert score (live/record.py signal_score: +7 per agreeing fact, -9 per disagreeing one, halved when the
    learned model blends in) with and without the order-flow fact."""
    t = _evidence_rows(data_dir).dropna(subset=["score"])
    w = np.where(t.model, 0.5, 1.0)
    t["ch"] = np.clip(np.round(t.score - w * (7 * t.fa - 9 * t.fb)), 1, 99)
    out = {"alerts": int(len(t)), "changed_pct": round(100 * float((t.ch != t.score).mean()), 0)}
    for col, name in (("score", "current"), ("ch", "without_order_flow")):
        q = t[col].rank(pct=True)
        out[name] = {"auc_target": round(auc(t[col], t.hit), 3), "top30_avg_R": round(float(t[q >= 0.7].r.mean()), 3),
                     "bottom30_avg_R": round(float(t[q <= 0.3].r.mean()), 3)}
    log(f"score: top 30% avg R now {out['current']['top30_avg_R']:+.3f}, without order flow {out['without_order_flow']['top30_avg_R']:+.3f}")
    return out


def study_condor(data_dir, log=print) -> dict:
    """Iron condor with short strikes at k x the ATM straddle, the Expiry desk's entries, costs and walk-forward
    (lab/eod_study.py). One year file at a time, only the books the entries need (the Mac's VM has 4 GB)."""
    import pyarrow.parquet as pq
    from lab import eod_study as E
    from lab.data import UNDERLYINGS
    ed = Path(data_dir) / "history" / "eod"
    files = sorted(glob.glob(str(ed / "fo_*.parquet")))
    grid = {"short_x": [1.0, 1.25, 1.5, 2.0], "wing": [1.0, 2.0], "flt": ["none", "vrp"]}
    rows = []
    for sym in ("NIFTY", "BANKNIFTY"):
        exps = sorted(set().union(*[set(pq.read_table(f, columns=["expiry"], filters=[("sym", "=", sym), ("kind", "=", "OPT")])
                                        .to_pandas().expiry.unique()) for f in files]))
        spot = pd.read_parquet(ed / f"spot_{sym}.parquet")
        days = sorted(spot.date)
        close = dict(zip(spot.date, spot.close))
        ents, prev = [], None
        for e in exps:
            tdays = [d for d in days if (prev is None or d > prev) and d < e]
            j = np.searchsorted(np.array(days), e, side="right") - 1
            if j >= 0 and tdays:
                cand = {"after_expiry": tdays[0]} if prev is not None else {}
                for k in (1, 2):
                    if len(tdays) >= k:
                        cand[k] = tdays[-k]
                ents += [{"expiry": e, "key": key, "date": d, "S": close[d], "S_exp": close[days[j]]} for key, d in cand.items()]
            prev = e
        need = {(x["date"], x["expiry"]) for x in ents}
        books = {}
        for f in files:
            t = pq.read_table(f, columns=["date", "expiry", "strike", "side", "close", "settle", "volume"],
                              filters=[("sym", "=", sym), ("kind", "=", "OPT")]).to_pandas()
            t = t[[(a, b) in need for a, b in zip(t.date, t.expiry)]]
            t["px"] = np.where((t.volume > 0) & (t.close > 0), t.close, t.settle)
            for (d, e), g in t.groupby(["date", "expiry"]):
                books[(d, e)] = dict(zip(zip(g.strike.astype(float), g.side), g.px.astype(float)))
        lot, step = UNDERLYINGS[sym]["lot"], E.STEP[sym]
        by_key = {}
        for en in ents:
            if (en["date"], en["expiry"]) in books:
                by_key.setdefault(en["key"], []).append(en)
        for key, lst in by_key.items():
            past = []
            for en in sorted(lst, key=lambda x: x["date"]):
                book = books[(en["date"], en["expiry"])]
                im = E.implied_move(book, en["S"], step)
                rm = abs(en["S_exp"] / en["S"] - 1) * 100
                known = [r for d, r in past if d < en["date"]][-20:]
                vrp_ok = bool(known) and im == im and im > np.mean(known)
                past.append((en["expiry"], rm))
                if im != im:
                    continue
                k = E._rnd(en["S"], step)
                for sx, wg, flt in itertools.product(grid["short_x"], grid["wing"], grid["flt"]):
                    if flt == "vrp" and not vrp_ok:
                        continue
                    dd, w = max(step, E._rnd(sx * im / 100 * en["S"], step)), max(step, E._rnd(en["S"] * wg / 100, step))
                    pnl = E.simulate([(k + dd, "CE", -1), (k - dd, "PE", -1), (k + dd + w, "CE", 1), (k - dd - w, "PE", 1)],
                                     book, en["S_exp"], lot)
                    if pnl is not None:
                        rows.append({"sym": sym, "family": "iron_condor", "year": en["date"].year, "pnl": round(pnl, 1),
                                     "pid": f"condor_x|entry={key},flt={flt},short_x={sx},wing={wg}"})
        del books
    tr = pd.DataFrame(rows)
    wf = E.walk_forward(tr)
    out ={"walk_forward": {k: {"oos": v["oos"], "years": [(y["year"], y["pid"], y["trades"], y["pnl"]) for y in v["years"]]}
                            for k, v in wf.items()}}
    lit = tr[tr.pid.str.contains("short_x=1.5,") & tr.pid.str.contains("flt=none")]
    out["literal_1.5x"] = {f"{s} {p.split('|')[1]}": {**E._stats(g.pnl), "losing_years": int((g.groupby("year").pnl.sum() < 0).sum()),
                                                      "years": int(g.year.nunique())} for (s, p), g in lit.groupby(["sym", "pid"])}
    log("condor: walk-forward " + ", ".join(f"{k} {v['oos'].get('total')}" for k, v in out["walk_forward"].items()))
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.split("\n\n")[1])
        return 0
    data_dir, which = argv[0], argv[1:] or list(STUDIES)
    bad = [w for w in which if w not in STUDIES]
    if bad:
        print(f"unknown study: {', '.join(bad)} (choose from {', '.join(STUDIES)})")
        return 2
    res = {}
    for w in which:
        res[w] = globals()[f"study_{w}"](data_dir)
    print(json.dumps(res, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
