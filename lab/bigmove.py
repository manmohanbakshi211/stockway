"""Big move ahead (3.31, Phase 3 of the 5 Dec plan): how likely is it that this symbol's at-the-money option moves 20%
(up or down) in the next 60 minutes, from what is known right now?

Mandeep, 5 Dec 2026: "kya ulta seedha kisi bhi tarike se market ka probability nikali jaa sakti hai zada accuracy ke
saath actually movement se pehle" and then "sab banana hai moves wala". 74% of the app's alert options end flat (time
decay eats them): a reading of "a move is coming" before the move is the missing piece.

Research first (README "5 Dec big-move model"; claude/bigmove_research.md): 157 F&O stocks + Nifty + Bank Nifty, every
5 minutes 09:30-14:30, Sep 2024 - Dec 2026 (4.0 million moments), trained on the older days and judged on 8 months it
never saw. What it found:
  * The size of the next hour's move is very predictable: AUC 0.80 on the unseen months (top fifth of scores: 25%
    of live alerts end flat, bottom fifth: 90%).
  * Its direction is not: a high score means big wins AND big losses (the loss AUC is as high as the win AUC).
  * Buying at high scores looked profitable on the 1-minute history (traded prices), but the recorded bid / ask of
    the same moments (23 Nov) turned +7% into -10%: the high scores come mostly on expiry days in cheap options whose
    spread is 5%+ a side. As a stand-alone buy signal it FAILED.
  * As a filter it is a lead: among the conviction model's 50+ alerts (19 live days), the bottom third by this score
    hit 35% / missed 33%, the upper two thirds hit 57-62% / missed 33-41%. Too few days to trust: shadow account only.

Gun: extract (1-minute option history -> one row per symbol x 5-minute moment with the facts known then and what the
at-the-money call and put did next, cached per file), the facts (one function for the backtest and live), learn (train
on all but the newest days, judge on those), predict. Bullets in rules/bigmove.json. Market data only: nothing here
orders anything.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CFG_FILE = ROOT / "rules" / "bigmove.json"
MODEL = "bigmove.joblib"
OUT = "bigmove.json"
CACHE = Path("lab") / "bigmove"
CACHE_V = "v2"
INDEX = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX"}
FEATS = ["m", "r5d", "r10d", "r30d", "rng10d", "rng30d", "dayrng_n", "daymove_n", "gap_n", "pos", "iv", "iv_chg30",
         "prem_ce", "prem_pe", "med_dr", "is_index", "dow", "dte", "nf_r30d", "nf_rng30d", "nf_daymove_n", "br30", "act",
         "rel_mkt"]
RAW = ["r5", "r10", "r30", "rng10", "rng30", "dayhi", "daylo", "daymove", "iv", "iv_chg30"]


def cfg() -> dict:
    try:
        return json.loads(CFG_FILE.read_text())
    except Exception:
        return {}


# ------------------------------------------------------------------ calendar facts
def monthly_expiry(day: dt.date) -> dt.date:
    """NSE stock options' monthly expiry on or after `day`: the last Thursday of the month, the last Tuesday from
    September 2025 (holidays not moved: a day early at most)."""
    for k in range(3):
        y, mth = day.year + (day.month - 1 + k) // 12, (day.month - 1 + k) % 12 + 1
        last = (dt.date(y + (mth == 12), mth % 12 + 1, 1) - dt.timedelta(days=1))
        wd = 1 if (y, mth) >= (2025, 9) else 3
        e = last - dt.timedelta(days=(last.weekday() - wd) % 7)
        if e >= day:
            return e
    return day


def dte(sym: str, day: dt.date, exp_name: str | None = None) -> float:
    """Calendar days to the option's expiry: an index's weekly file is named by its expiry date; stocks are monthly."""
    if sym in INDEX and exp_name and len(exp_name) == 10:
        try:
            return float((dt.date.fromisoformat(exp_name) - day).days)
        except ValueError:
            pass
    return float((monthly_expiry(day) - day).days)


# ------------------------------------------------------------------ extraction (history -> moments)
def _day_rows(g: pd.DataFrame, c: dict) -> list:
    H = int(c.get("horizon_min", 60))
    win, loss = 1 + float(c.get("move_pct", 20)) / 100, 1 - float(c.get("move_pct", 20)) / 100
    pts = range(int(c.get("first_min", 15)), int(c.get("last_min", 315)) + 1, int(c.get("step_min", 5)))
    m = g["m"].to_numpy()
    side = g["side"].to_numpy()
    off = g["off"].to_numpy()
    ce0 = (off == 0) & (side == "CE")
    spot = np.full(375, np.nan)
    spot[m[ce0]] = g["spot"].to_numpy()[ce0]
    spot = pd.Series(spot).ffill().bfill().to_numpy()
    if np.isnan(spot).all():
        return []
    a0 = off == 0
    iv = np.full(375, np.nan)
    if "iv" in g:
        ivs = pd.DataFrame({"m": m[a0], "iv": g["iv"].to_numpy()[a0]}).groupby("m")["iv"].mean()
        iv[ivs.index.to_numpy()] = ivs.to_numpy()
        iv = pd.Series(iv).ffill().to_numpy()
    key = pd.Series(side).str.cat(pd.Series(g["strike"].to_numpy()).astype(str), sep="|").to_numpy()
    codes, uniq = pd.factorize(key)
    n = len(uniq)
    Hh, Ll, Cc, Oo = (np.full((n, 375), np.nan) for _ in range(4))
    Vv = np.zeros((n, 375))
    Hh[codes, m] = g["high"].to_numpy(); Ll[codes, m] = g["low"].to_numpy(); Cc[codes, m] = g["close"].to_numpy()
    Oo[codes, m] = g["open"].to_numpy(); Vv[codes, m] = g["volume"].to_numpy()
    atm = {}
    for s in ("CE", "PE"):
        k = np.full(375, -1)
        sel = (off == 0) & (side == s)
        k[m[sel]] = codes[sel]
        atm[s] = k
    o = spot[0]
    rows = []
    for t in pts:
        if t + 1 >= 375:
            continue
        w0, w1 = max(0, t - 29), t + 1
        r = {"m": int(t), "spot": spot[t], "open": o,
             "r5": spot[t] / spot[max(0, t - 5)] - 1, "r10": spot[t] / spot[max(0, t - 10)] - 1,
             "r30": spot[t] / spot[max(0, t - 30)] - 1,
             "rng10": (spot[max(0, t - 9):w1].max() - spot[max(0, t - 9):w1].min()) / spot[t],
             "rng30": (spot[w0:w1].max() - spot[w0:w1].min()) / spot[t],
             "dayhi": spot[:w1].max() / spot[t] - 1, "daylo": spot[:w1].min() / spot[t] - 1,
             "daymove": spot[t] / o - 1, "iv": iv[t], "iv_chg30": iv[t] - iv[max(0, t - 30)]}
        e1 = min(374, t + H)
        fs = spot[t + 1:e1 + 1]                         # 3.32: the underlying's furthest move up / down in the window
        r["fx_up"] = float(fs.max() / spot[t] - 1) if len(fs) else np.nan
        r["fx_dn"] = float(fs.min() / spot[t] - 1) if len(fs) else np.nan
        r["day_hi"], r["day_lo"] = float(spot.max()), float(spot.min())
        for s in ("CE", "PE"):
            k = atm[s][t]
            if k < 0 or not np.isfinite(Cc[k, t]) or Cc[k, t] <= 0:
                r[f"e_{s}"] = np.nan
                continue
            e = Cc[k, t]
            r[f"e_{s}"] = e
            hh, ll, cc = Hh[k, t + 1:e1 + 1], Ll[k, t + 1:e1 + 1], Cc[k, t + 1:e1 + 1]
            wi, li = np.where(hh >= win * e)[0], np.where(ll <= loss * e)[0]
            r[f"tw_{s}"] = int(wi[0]) + 1 if len(wi) else 99
            r[f"tl_{s}"] = int(li[0]) + 1 if len(li) else 99
            r[f"cov_{s}"] = int(np.isfinite(cc).sum())
            e2 = Oo[k, t + 1]                       # the next minute's open: a price that was there after the decision
            r[f"e2_{s}"] = e2
            r[f"v0_{s}"], r[f"v1_{s}"] = Vv[k, t], Vv[k, t + 1]
            ok = np.isfinite(cc)
            if np.isfinite(e2) and e2 > 0 and ok.any():
                r[f"h60_{s}"] = cc[ok][-1] / e2 - 1
        rows.append(r)
    return rows


def extract_file(path: Path, c: dict) -> pd.DataFrame:
    cols = ["ts", "off", "side", "open", "high", "low", "close", "volume", "strike", "spot"]
    try:
        d = pd.read_parquet(path)
    except Exception:
        return pd.DataFrame()
    if not set(cols) <= set(d.columns):
        return pd.DataFrame()
    d = d[cols + (["iv"] if "iv" in d.columns else [])]
    d["dt"] = pd.to_datetime(d["ts"], unit="s") + pd.Timedelta(hours=5, minutes=30)
    d["day"] = d["dt"].dt.date
    out = []
    for day, g in d.groupby("day", sort=True):
        g = g.drop_duplicates(["ts", "off", "side"])
        t0 = pd.Timestamp(day) + pd.Timedelta(hours=9, minutes=15)
        g = g.assign(m=((g["dt"] - t0).dt.total_seconds() // 60).astype(int))
        g = g[(g["m"] >= 0) & (g["m"] < 375)]
        if len(g) < int(c.get("min_rows_day", 2000)):
            continue
        rows = _day_rows(g, c)
        for r in rows:
            r["day"] = str(day)
        out += rows
    df = pd.DataFrame(out)
    if len(df):
        df["exp"] = path.stem[4:]
    return df


def sources(data_dir) -> dict:
    """symbol -> its raw option files in the app's own history (data/history): the stocks' monthly files and the
    indices' weekly ones; the nearest expiry is what an option buyer trades. 3.47: the 5-year Lab's files
    (data/lab5y/history) are no longer read: the 5-year code was cut on Mandeep's order of 11 Dec 2026."""
    data_dir = Path(data_dir)
    out = {}
    for sym in sorted(p.name for p in (data_dir / "history").glob("*") if p.is_dir()):
        if sym in INDEX or sym == "INDIAVIX":
            continue
        fs = _recent(sorted((data_dir / "history" / sym).glob("raw_*.parquet")))
        if fs:
            out[sym] = fs
    for sym in ("NIFTY", "BANKNIFTY"):
        fs = _recent(sorted((data_dir / "history" / sym).glob("raw_*.parquet")))
        if fs:
            out[sym] = fs
    return out


def _recent(fs: list) -> list:
    """3.57: option files of the history window's months only (raw_YYYY-MM or raw_YYYY-MM-DD: the recorded days)."""
    from . import histwin as _hw
    m0 = _hw.since().strftime("%Y-%m")
    return [f for f in fs if f.stem[4:11] >= m0]


def extract(data_dir, c: dict | None = None, log=print, should_stop=lambda: False, since: str | None = None) -> pd.DataFrame:
    """Every symbol's moments, cached per raw file (re-made only when the file changed)."""
    c = c or cfg()
    since = since or c.get("since", "2024-09-01")
    cache = Path(data_dir) / CACHE
    cache.mkdir(parents=True, exist_ok=True)
    parts, made = [], 0
    src = sources(data_dir)
    for i, (sym, files) in enumerate(src.items()):
        if should_stop():
            break
        if i % 10 == 0:
            log(f"big-move moments: {i} / {len(src)} symbols")
        for f in files:
            if f.stem[4:] < since[:7]:
                continue
            cf = cache / f"{sym}__{f.stem}__{CACHE_V}.parquet"     # 3.32: v2 adds fx_up / fx_dn / day_hi / day_lo
            try:
                fresh = cf.exists() and cf.stat().st_mtime >= f.stat().st_mtime
            except OSError:
                continue
            if fresh:
                try:
                    parts.append(pd.read_parquet(cf))
                    continue
                except Exception:
                    pass
            df = extract_file(f, c)
            if len(df):
                df.insert(0, "sym", sym)
                for k in df.columns:
                    if df[k].dtype == np.float64:
                        df[k] = df[k].astype(np.float32)
            df.to_parquet(cf, index=False)
            made += 1
            parts.append(df)
    if made:
        log(f"big-move moments: {made} history file(s) read again")
    parts = [p for p in parts if len(p)]
    if not parts:
        return pd.DataFrame()
    d = pd.concat(parts, ignore_index=True)
    d = d[d["day"] >= since].drop_duplicates(["sym", "day", "m"], keep="last")
    return d.sort_values(["sym", "day", "m"]).reset_index(drop=True)


# ------------------------------------------------------------------ the facts (one place, backtest and live)
def day_stats(d: pd.DataFrame) -> pd.DataFrame:
    """Per symbol-day: the typical day (median range of the 20 days before) and yesterday's close."""
    g = d.groupby(["sym", "day"], sort=True)
    dd = g.agg(o=("open", "first"), hi=("spot", "max"), lo=("spot", "min"), c=("spot", "last")).reset_index()
    dd["dr"] = (dd.hi - dd.lo) / dd.o
    gs = dd.groupby("sym", sort=False)
    dd["med_dr"] = gs["dr"].transform(lambda x: x.rolling(20, min_periods=5).median().shift(1))
    dd["prev_c"] = gs["c"].shift(1)
    return dd[["sym", "day", "med_dr", "prev_c"]]


def derive(d: pd.DataFrame) -> pd.DataFrame:
    """The model's facts from the raw ones (vectorised; live passes one row per symbol). Needs RAW + spot, open,
    prev_c, med_dr, e_CE, e_PE, m, sym, day, dte."""
    md = d["med_dr"].replace(0, np.nan)
    for k in ("r5", "r10", "r30", "rng10", "rng30"):
        d[k + "d"] = d[k] / md
    d["dayrng_n"] = (d["dayhi"] - d["daylo"]) / md
    d["daymove_n"] = d["daymove"] / md
    d["gap_n"] = (d["open"] / d["prev_c"] - 1) / md
    rng = d["dayhi"] - d["daylo"]
    d["pos"] = (-d["daylo"] / rng).where(rng > 0)
    d["is_index"] = d["sym"].isin(INDEX).astype(np.int8)
    d["iv"] = d["iv"].where(d["is_index"] == 0)          # the index history has no IV: the same blank live
    d["iv_chg30"] = d["iv_chg30"].where(d["is_index"] == 0)
    d["prem_ce"] = d["e_CE"] / d["spot"]
    d["prem_pe"] = d["e_PE"] / d["spot"]
    d["dow"] = pd.to_datetime(d["day"]).dt.dayofweek
    return d


def market(d: pd.DataFrame) -> pd.DataFrame:
    """Nifty's own move at the same minute and how broad the move is across the stocks."""
    n = d[d.sym == "NIFTY"][["day", "m", "r30d", "rng30d", "daymove_n"]].rename(
        columns={"r30d": "nf_r30d", "rng30d": "nf_rng30d", "daymove_n": "nf_daymove_n"})
    d = d.drop(columns=[k for k in ("nf_r30d", "nf_rng30d", "nf_daymove_n", "br30", "act") if k in d]).merge(
        n, on=["day", "m"], how="left")
    st = d[d.is_index == 0]
    b = st.groupby(["day", "m"]).agg(br30=("r30", lambda x: float(np.sign(x).mean())), act=("rng30d", "median")).reset_index()
    d = d.merge(b, on=["day", "m"], how="left")
    d["rel_mkt"] = d["r30d"] - d["nf_r30d"]
    return d


def table(d: pd.DataFrame) -> pd.DataFrame:
    d = d.merge(day_stats(d), on=["sym", "day"], how="left")
    d["exp"] = d["exp"].astype(str)
    u = d[["sym", "day", "exp"]].drop_duplicates()
    u["dte"] = [dte(s, dt.date.fromisoformat(x), e) for s, x, e in zip(u["sym"], u["day"], u["exp"])]
    d = d.merge(u, on=["sym", "day", "exp"], how="left")
    return market(derive(d))


def labels(d: pd.DataFrame, c: dict | None = None) -> pd.DataFrame:
    c = c or cfg()
    H = int(c.get("horizon_min", 60))
    for s in ("CE", "PE"):
        tw, tl = d[f"tw_{s}"], d[f"tl_{s}"]
        d[f"win_{s}"] = ((tw < tl) & (tw <= H)).astype(np.int8)
        d[f"loss_{s}"] = ((tl < tw) & (tl <= H)).astype(np.int8)
        d[f"ok_{s}"] = (d[f"win_{s}"].astype(bool) | d[f"loss_{s}"].astype(bool) | (d[f"cov_{s}"] >= 50)) & (d[f"e_{s}"] > 0)
    d["y_any"] = (d.win_CE.astype(bool) | d.win_PE.astype(bool)).astype(np.int8)
    d["flat"] = ((d.win_CE == 0) & (d.win_PE == 0) & (d.loss_CE == 0) & (d.loss_PE == 0)).astype(np.int8)
    return d


# ------------------------------------------------------------------ learning
def _model(c: dict):
    from sklearn.ensemble import HistGradientBoostingClassifier
    p = c.get("model") or {}
    return HistGradientBoostingClassifier(max_iter=int(p.get("max_iter", 300)), learning_rate=float(p.get("lr", 0.06)),
                                          max_leaf_nodes=int(p.get("leaves", 48)),
                                          min_samples_leaf=int(p.get("min_leaf", 400)),
                                          l2_regularization=float(p.get("l2", 1.0)), random_state=1)


def evaluate(d: pd.DataFrame, models: dict) -> dict:
    from sklearn.metrics import roc_auc_score
    X = d[FEATS].astype(np.float32)
    out = {}
    for y, mdl in models.items():
        p = mdl.predict_proba(X)[:, 1]
        out[y] = {"auc": round(float(roc_auc_score(d[y], p)), 3), "base": round(float(d[y].mean()), 3)}
        if y == "y_any":
            q = pd.qcut(p, 5, labels=False, duplicates="drop")
            t = pd.DataFrame({"q": q, "y": d[y].to_numpy(), "flat": d["flat"].to_numpy(), "p": p}).groupby("q").agg(
                p=("p", "mean"), move=("y", "mean"), flat=("flat", "mean"))
            out[y]["fifths"] = [{k: round(float(v), 3) for k, v in r.items()} for r in t.to_dict("records")]
    return out


def learn(data_dir, log=print, should_stop=lambda: False, d: pd.DataFrame | None = None) -> dict:
    """Train on all but the newest `test_days`, judge on those, then (if it clears the bar) refit on everything for
    live use. Saves data/bigmove.joblib and data/bigmove.json."""
    c = cfg()
    t0 = time.time()
    if d is None:
        d = extract(data_dir, c, log=log, should_stop=should_stop)
    if d is None or not len(d):
        res = {"ok": False, "why": "no option history yet (data/history)", "as_of": time.time()}
        _save(data_dir, res)
        return res
    d = labels(table(d), c)
    d = d[d.med_dr.notna() & d.ok_CE & d.ok_PE].reset_index(drop=True)
    days = sorted(d.day.unique())
    nt = int(c.get("test_days", 120))
    if len(days) < nt + 60:
        res = {"ok": False, "why": f"only {len(days)} days", "as_of": time.time()}
        _save(data_dir, res)
        return res
    cut = days[-nt]
    tr, te = d[d.day < cut], d[d.day >= cut]
    ys = ("y_any", "win_CE", "win_PE")
    models = {}
    for y in ys:
        models[y] = _model(c).fit(tr[FEATS].astype(np.float32), tr[y])
    ev = evaluate(te, models)
    log(f"big move ahead: unseen {te.day.nunique()} days, move AUC {ev['y_any']['auc']}, call {ev['win_CE']['auc']}, put {ev['win_PE']['auc']}")
    trusted = ev["y_any"]["auc"] >= float(c.get("trust_auc", 0.70))
    final = {y: _model(c).fit(d[FEATS].astype(np.float32), d[y]) for y in ys} if trusted else models
    # cut points on the newest days' scores, so "high" means the same thing live
    pa = final["y_any"].predict_proba(te[FEATS].astype(np.float32))[:, 1]
    cuts = {str(q): round(float(np.quantile(pa, q)), 4) for q in (0.33, 0.5, 0.67, 0.8, 0.9)}
    import joblib
    tmp = Path(data_dir) / (MODEL + ".tmp")
    joblib.dump({"models": final, "feats": FEATS, "cuts": cuts, "as_of": time.time(), "train_to": cut}, tmp)
    tmp.replace(Path(data_dir) / MODEL)
    res = {"ok": True, "trusted": trusted, "as_of": time.time(), "secs": round(time.time() - t0),
           "rows": int(len(d)), "symbols": int(d.sym.nunique()), "days": len(days), "first": days[0], "last": days[-1],
           "test_from": cut, "test": ev, "cuts": cuts,
           "note": "Size of the next hour's move, not its direction. Shadow only (rules/paper_books.json best_buy_bm)."}
    _save(data_dir, res)
    return res


def _save(data_dir, res: dict) -> dict:
    p = Path(data_dir) / OUT
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    tmp.replace(p)
    return res


_C: dict = {}


def load(data_dir):
    p = Path(data_dir) / MODEL
    try:
        mt = p.stat().st_mtime
    except OSError:
        return None
    hit = _C.get(str(p))
    if hit and hit[0] == mt:
        return hit[1]
    try:
        import joblib
        obj = joblib.load(p)
    except Exception:
        obj = None
    _C[str(p)] = (mt, obj)
    return obj


def predict(obj: dict, rows: pd.DataFrame) -> pd.DataFrame:
    """p_any / p_ce / p_pe for rows that already have FEATS."""
    X = rows[obj.get("feats") or FEATS].astype(np.float32)
    out = pd.DataFrame(index=rows.index)
    for y, name in (("y_any", "p_any"), ("win_CE", "p_ce"), ("win_PE", "p_pe")):
        out[name] = obj["models"][y].predict_proba(X)[:, 1]
    return out


def band(p: float, cuts: dict) -> str:
    if p is None or not math.isfinite(p):
        return "?"
    if p >= float(cuts.get("0.8", 1)):
        return "high"
    if p < float(cuts.get("0.33", 0)):
        return "low"
    return "normal"


def view(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / OUT).read_text())
    except Exception:
        return {"ok": False, "why": "not learned yet"}
