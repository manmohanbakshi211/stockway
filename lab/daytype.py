"""Day-type forecaster (2.66): at 09:45, how likely is today to end a trend day, a range day or a quiet day?

Mandeep, 11 Nov 2026: "kya kya cheej bhot jaldi pakad sakta hai". The playbook depends on the day type, and the live
day type ("Market: Range") is only known as the day unfolds.

Gun: from the Lab's bar table (every 5-minute bar of the index history with the facts known at its close), each
day x index gets a label from how the whole day went (09:15 to 14:45):
  trend = it travelled cleanly (|move since the open| / day's range >= trend_eff) and its range was at least
          trend_rel x the index's typical day (median of the previous 20 days);
  quiet = range under quiet_rel x the typical day;   range = the rest.
The facts known at 09:45 (range so far vs the typical day, how cleanly it has moved so far, gap, VIX, days to expiry,
opening-range position, distance from yesterday's high / low, CPR width, ADX ...) go into each candidate model
(rules/daytype.json "models": logistic regression, small gradient-boosted trees). Each is judged walk-forward by month
(a month is predicted only by a model trained on the months before) against the plain base rates of the earlier
months; the one with the best log-loss skill is the live model (champion vs challenger, every night).
Honest numbers shown: how much better than the base rates, how often the 20% most trend-like mornings really trended.
Live: the 09:45 forecast for Nifty and Bank Nifty, graded at the close (data/daytype_live.json). Information only,
"on trial" until the walk-forward clears rules/daytype.json "trust" and the live record agrees. Market data only.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CFG_FILE = ROOT / "rules" / "daytype.json"
MODEL = "daytype.joblib"
OUT = "daytype.json"
LIVE = "daytype_live.json"
CLASSES = ["trend", "range", "quiet"]
DERIVED = ["rel_range", "eff_now", "is_bank"]
BASE_COLS = ["sym", "date", "tod", "dir", "gap", "day_ret", "day_range"]


def cfg() -> dict:
    return json.loads(CFG_FILE.read_text())


def label(gap, day_ret, day_range, med20, c: dict) -> str | None:
    """trend / range / quiet from the day's whole move and range (all in % of yesterday's close / the open)."""
    vals = (day_range, med20)
    if any(v is None or not math.isfinite(float(v)) for v in vals) or med20 <= 0:
        return None
    eff = abs((day_ret or 0) - (gap or 0)) / day_range if day_range > 0 else 0.0
    rel = day_range / med20
    if rel < float(c.get("quiet_rel", 0.6)):
        return "quiet"
    if eff >= float(c.get("trend_eff", 0.6)) and rel >= float(c.get("trend_rel", 0.8)):
        return "trend"
    return "range"


def derive(vals: dict, med20, sym: str) -> dict:
    """Facts made from the bar facts: range so far vs a typical whole day, how cleanly it has moved so far, which index."""
    rng = vals.get("day_range")
    mv = (vals.get("day_ret") or 0) - (vals.get("gap") or 0)
    ok = rng is not None and math.isfinite(float(rng))
    return {"rel_range": float(rng) / med20 if ok and med20 else np.nan,
            "eff_now": abs(mv) / float(rng) if ok and rng > 0 else np.nan,
            "is_bank": 1.0 if sym == "BANKNIFTY" else 0.0}


def table(df, c: dict):
    """One row per day x index: the facts at the forecast bar, the typical-day range before it, the label.
    The index facts are the same on a bar's call, put and no-option rows; one row per bar is kept (call first)."""
    at = int(c.get("at_tod", 30))
    d = df[df["sym"].isin(c.get("syms") or ["NIFTY", "BANKNIFTY"])]
    pref = d["dir"].map({1: 0, -1: 1, 0: 2}).fillna(3) if "dir" in d.columns else 0
    d = d.assign(_p=pref).sort_values(["date", "sym", "tod", "_p"]).drop_duplicates(["date", "sym", "tod"])
    feats = [f for f in c["facts"] if f in d.columns and f not in DERIVED]
    early = d[d["tod"] == at][["date", "sym"] + sorted(set(feats) | {"gap", "day_ret", "day_range"})].copy()
    last = d.groupby(["date", "sym"]).tail(1)[["date", "sym", "gap", "day_ret", "day_range"]]
    last = last.rename(columns={"gap": "g_end", "day_ret": "r_end", "day_range": "rng_end"})
    t = early.merge(last, on=["date", "sym"], how="inner").sort_values(["sym", "date"]).reset_index(drop=True)
    t["med20"] = t.groupby("sym")["rng_end"].transform(lambda s: s.shift(1).rolling(20, min_periods=10).median())
    der = [derive(r, m, s) for r, m, s in zip(t[["day_range", "day_ret", "gap"]].to_dict("records"), t["med20"], t["sym"])]
    for k in DERIVED:
        t[k] = [x[k] for x in der]
    t["label"] = [label(g, r, x, m, c) for g, r, x, m in zip(t["g_end"], t["r_end"], t["rng_end"], t["med20"])]
    t["trend_dir"] = np.sign(t["r_end"] - t["g_end"])
    t = t[t["label"].notna()].sort_values(["date", "sym"]).reset_index(drop=True)
    cols = [f for f in c["facts"] if f in t.columns]
    return t, cols


def make_model(name: str, spec: dict):
    """The candidate models (bullets: rules/daytype.json "models")."""
    if name.startswith("logit"):
        from sklearn.impute import SimpleImputer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                             LogisticRegression(C=float(spec.get("C", 0.3)), max_iter=1000))
    if name.startswith("hgb"):
        from sklearn.ensemble import HistGradientBoostingClassifier
        return HistGradientBoostingClassifier(max_iter=int(spec.get("iters", 60)), learning_rate=0.05,
                                              max_leaf_nodes=int(spec.get("leaves", 4)), min_samples_leaf=int(spec.get("leaf", 40)),
                                              l2_regularization=1.0, random_state=3)
    raise ValueError(f"unknown day-type model {name!r}")


def _proba(m, X) -> np.ndarray:
    """Probabilities in CLASSES order (a class missing from the training months gets 0)."""
    out = np.zeros((len(X), len(CLASSES)))
    out[:, [int(k) for k in m.classes_]] = m.predict_proba(X)
    return out


def walk(t, cols: list, name: str, spec: dict, c: dict, preds: bool = False) -> dict:
    """Month-by-month walk-forward of one model next to the earlier months' base rates (preds: also the unseen-day
    probabilities and labels, for the 3.10 checkpoints' trend-call threshold)."""
    X = t[cols].to_numpy(np.float32)
    y = np.array([CLASSES.index(v) for v in t["label"]])
    month = t["date"].astype(str).str[:7].to_numpy()
    months = sorted(set(month))
    P, Y, B, M = [], [], [], []
    for mo in months[int(len(months) * float(c.get("first_test_share", 0.5))):]:
        tr, te = month < mo, month == mo
        if tr.sum() < 60 or not te.any():
            continue
        keep = ~np.all(np.isnan(X[tr]), axis=0)          # a fact missing in every earlier month cannot be learnt yet
        m = make_model(name, spec).fit(X[tr][:, keep], y[tr])
        P.append(_proba(m, X[te][:, keep]))
        Y.append(y[te])
        B.append(np.tile(np.bincount(y[tr], minlength=3) / tr.sum(), (int(te.sum()), 1)))
        M += [mo] * int(te.sum())
    if not P:
        return {"model": name, "tested_days": 0}
    P, Y, B = np.concatenate(P), np.concatenate(Y), np.concatenate(B)
    oh = np.eye(3)[Y]
    ll = -np.mean(np.log(np.clip((P * oh).sum(1), 1e-6, 1)))
    llb = -np.mean(np.log(np.clip((B * oh).sum(1), 1e-6, 1)))
    k = max(1, int(len(P) * 0.2))
    top_t, bot_t, top_q = np.argsort(-P[:, 0])[:k], np.argsort(P[:, 0])[:k], np.argsort(-P[:, 2])[:k]
    called = P.argmax(1)
    by = {}
    for i, cl in enumerate(CLASSES):
        cc, rr = called == i, Y == i
        by[cl] = {"called": int(cc.sum()), "real": int(rr.sum()),
                  "right_when_called": round(100 * float((cc & rr).sum()) / cc.sum(), 1) if cc.any() else None,
                  "caught": round(100 * float((cc & rr).sum()) / rr.sum(), 1) if rr.any() else None}
    out = {"model": name, "tested_days": int(len(Y)), "months": len(set(M)),
            "logloss_skill": round((1 - ll / llb) * 100, 1),
            "accuracy": round(100 * float((called == Y).mean()), 1),
            "base_accuracy": round(100 * float((B.argmax(1) == Y).mean()), 1),
            "trend_all": round(100 * float((Y == 0).mean()), 1), "quiet_all": round(100 * float((Y == 2).mean()), 1),
            "trend_top20": round(100 * float((Y[top_t] == 0).mean()), 1),
            "trend_bottom20": round(100 * float((Y[bot_t] == 0).mean()), 1),
            "quiet_top20": round(100 * float((Y[top_q] == 2).mean()), 1), "by_class": by}
    if preds:
        out["_P"], out["_Y"] = P, Y
    return out


def trend_threshold(P, Y, c: dict) -> dict:
    """3.10: the lowest p(trend) at which a "trend day" call was right often enough on days the model never saw
    (rules/daytype.json "trend_call": min_right % of the calls, at least min_called calls); the one catching the most
    trend days wins (equal: the one right more often). None: at this time of day the model cannot call a trend day honestly."""
    tc = c.get("trend_call") or {}
    best = None
    for th in tc.get("grid") or [0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8]:
        cl = P[:, 0] >= th
        n = int(cl.sum())
        if n < int(tc.get("min_called", 30)):
            continue
        right = 100 * float((Y[cl] == 0).mean())
        caught = 100 * float((cl & (Y == 0)).sum()) / max(1, int((Y == 0).sum()))
        if right >= float(tc.get("min_right", 55)) and (best is None or (caught, right) > (best["caught"], best["right"])):
            best = {"threshold": th, "called": n, "right": round(right, 1), "caught": round(caught, 1),
                    "called_share": round(100 * n / len(Y), 1)}
    return best or {"threshold": None}


def learn_checkpoints(df, c: dict, log=print) -> tuple[dict, dict]:
    """3.10 (Mandeep, 26 Nov: "ye sab solve karo"): the same forecaster at later times of the morning
    (rules/daytype.json "checkpoints", minutes after the open). At 09:45 it cannot spot a trend day (its trend calls
    were right 37% of the time, all days 30%); by 10:45-12:15 the day's own path says much more. Each checkpoint:
    walk-forward by month, the best model, and the p(trend) above which a trend-day call was right min_right % of
    the time on unseen days. Returns (models for the joblib, summary for daytype.json)."""
    models, summary = {}, {}
    for at in c.get("checkpoints") or []:
        try:
            ck = {**c, "at_tod": int(at)}
            t, cols = table(df, ck)
            cols = [k for k in cols if t[k].notna().mean() >= float(c.get("min_fact_share", 0.5))]
            if len(t) < int(c.get("min_days", 120)):
                summary[str(at)] = {"note": f"needs {c.get('min_days', 120)}+ index days (has {len(t)})"}
                continue
            runs = [walk(t, cols, name, spec, ck, preds=True) for name, spec in (c.get("models") or {"logit": {}}).items()]
            ok = [w for w in runs if w.get("tested_days")]
            if not ok:
                continue
            champ = max(ok, key=lambda w: w["logloss_skill"])
            thr = trend_threshold(champ.pop("_P"), champ.pop("_Y"), c)
            for w in runs:
                w.pop("_P", None), w.pop("_Y", None)
            X = t[cols].to_numpy(np.float32)
            y = np.array([CLASSES.index(v) for v in t["label"]])
            m = make_model(champ["model"], (c.get("models") or {}).get(champ["model"]) or {}).fit(X, y)
            mv = np.sign(t["day_ret"].fillna(0) - t["gap"].fillna(0)).to_numpy()
            tr = (t["label"] == "trend").to_numpy()
            info = {"at": int(at), "hhmm": _hhmm(int(at)), "walk": champ, "call": thr,
                    "dir_right": round(100 * float((mv == t["trend_dir"].to_numpy())[tr].mean()), 1) if tr.any() else None}
            models[str(at)] = {"model": m, "cols": cols, "info": info}
            summary[str(at)] = info
            log(f"Day type at {info['hhmm']}: {champ['tested_days']} unseen days, skill {champ['logloss_skill']:+.1f}%; "
                + (f"trend-day call from p >= {thr['threshold']:.2f}: right {thr['right']}%, caught {thr['caught']}% of trend days"
                   if thr.get("threshold") is not None else "no honest trend-day call yet"))
        except Exception as e:                            # one checkpoint failing never stops the rest
            summary[str(at)] = {"error": str(e)[:160]}
    return models, summary


def _hhmm(at: int) -> str:
    m = 9 * 60 + 15 + int(at)
    return f"{m // 60:02d}:{m % 60:02d}"


def trusted(w: dict, c: dict) -> bool:
    tc = c.get("trust") or {}
    return bool(w.get("tested_days", 0) >= int(tc.get("min_tested_days", 200))
                and (w.get("logloss_skill") or 0) >= float(tc.get("min_logloss_skill", 3))
                and (w.get("trend_top20") or 0) >= (w.get("trend_all") or 0) + float(tc.get("min_trend_lift", 5)))


def _read_table(data_dir, c: dict):
    """Only the columns needed, from the Lab's cached bar table (never builds it: the nightly Lab does that)."""
    import pandas as pd
    from .factory import cache_path
    f = cache_path(data_dir)
    if not f.exists():
        return None
    import pyarrow.parquet as pq
    have = set(pq.ParquetFile(f).schema.names)
    want = [k for k in dict.fromkeys(BASE_COLS + list(c["facts"])) if k in have]
    from . import histwin as _hw                          # 3.58: the recorded days only
    return _hw.frame(pd.read_parquet(f, columns=want), "date")


def learn(data_dir, log=print, df=None, c: dict | None = None) -> dict:
    t0 = time.time()
    c = c or cfg()
    data_dir = Path(data_dir)
    if df is None:
        df = _read_table(data_dir, c)
    if df is None or not len(df):                         # nothing to learn from: an earlier result and model stay
        return _save(data_dir, {"note": "No Lab bar table here yet.", "made": time.time()}, keep=True)
    t, cols = table(df, c)
    cols = [k for k in cols if t[k].notna().mean() >= float(c.get("min_fact_share", 0.5))]   # facts this history really has
    if len(t) < int(c.get("min_days", 120)):              # 3.58: a trained model stays (keep) until the window has enough
        return _save(data_dir, {"note": f"needs {c.get('min_days', 120)}+ index days with a label (has {len(t)})", "made": time.time()},
                     keep=True)
    runs = []
    for name, spec in (c.get("models") or {"logit": {}}).items():
        try:
            runs.append(walk(t, cols, name, spec, c))
        except Exception as e:                            # one broken candidate is skipped, the rest still run
            runs.append({"model": name, "error": str(e)[:160], "tested_days": 0})
    ok = [w for w in runs if w.get("tested_days")]
    if not ok:
        return _save(data_dir, {"note": "no model could be tested", "runs": runs, "made": time.time()})
    champ = max(ok, key=lambda w: w["logloss_skill"])
    X = t[cols].to_numpy(np.float32)
    y = np.array([CLASSES.index(v) for v in t["label"]])
    model = make_model(champ["model"], (c.get("models") or {}).get(champ["model"]) or {}).fit(X, y)
    med = t.groupby("sym")["rng_end"].apply(lambda s: float(s.tail(20).median())).to_dict()
    tr_days = t[t["label"] == "trend"]
    hint = np.sign(tr_days["day_ret"].fillna(0) - tr_days["gap"].fillna(0)) == tr_days["trend_dir"]
    res = {"made": time.time(), "secs": round(time.time() - t0, 1), "days": int(len(t)), "syms": sorted(t["sym"].unique().tolist()),
           "first": str(t["date"].min()), "last": str(t["date"].max()), "facts": cols, "at_tod": int(c.get("at_tod", 30)),
           "share": {k: round(float((t["label"] == k).mean()) * 100, 1) for k in CLASSES},
           "runs": runs, "champion": champ["model"], "walk": champ, "trusted": trusted(champ, c),
           "trend_dir_hint": round(float(hint.mean()) * 100, 1) if len(tr_days) else None}
    ck_models, res["checkpoints"] = learn_checkpoints(df, c, log=log)
    try:
        import joblib
        joblib.dump({"model": model, "cols": cols, "med20": med, "info": res, "checkpoints": ck_models}, data_dir / MODEL)
    except Exception as e:
        res["save_error"] = str(e)[:120]
    log(f"Day type: {len(t)} index days; champion {champ['model']}: {champ['tested_days']} unseen days, "
        f"{champ['logloss_skill']:+.1f}% better than the base rates; the 20% most trend-like mornings trended "
        f"{champ['trend_top20']}% (all days {champ['trend_all']}%); {'trusted' if res['trusted'] else 'on trial'}")
    return _save(data_dir, res)


def _save(data_dir, res: dict, keep: bool = False) -> dict:
    p = Path(data_dir) / OUT
    if keep and (Path(data_dir) / MODEL).exists():
        return res
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    tmp.replace(p)
    return res


_C: dict = {}


def _load(p: Path):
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


def predict(dirs, sym: str, f_now: dict) -> dict | None:
    """f_now: today's index facts at the 09:45 bar. Of the models in `dirs` (3.47: the Lab's folder) that know this
    index, the one with the best walk-forward skill answers. None without a model."""
    best = None
    for d in dirs if isinstance(dirs, (list, tuple)) else [dirs]:
        o = _load(Path(d) / MODEL)
        if o and sym in (o.get("med20") or {}):
            if best is None or (o["info"]["walk"].get("logloss_skill") or -99) > (best["info"]["walk"].get("logloss_skill") or -99):
                best = o
    if best is None:
        return None
    vals = {k: float(v) for k, v in f_now.items() if isinstance(v, (int, float, np.floating)) and not isinstance(v, bool)}
    vals.update(derive(vals, best["med20"].get(sym), sym))
    x = np.array([[vals[k] if k in vals and math.isfinite(vals[k]) else np.nan for k in best["cols"]]], np.float32)
    pr = _proba(best["model"], x)[0]
    w = best["info"]["walk"]
    probs = {k: round(float(v) * 100, 1) for k, v in zip(CLASSES, pr)}
    return {"probs": probs, "call": max(probs, key=probs.get), "usual": best["info"].get("share"),
            "trusted": bool(best["info"].get("trusted")), "model": best["info"].get("champion"),
            "skill": w.get("logloss_skill"), "trend_top20": w.get("trend_top20"), "trend_all": w.get("trend_all"),
            "dir_hint": int(np.sign(vals.get("day_ret", 0) - vals.get("gap", 0))), "med20": best["med20"].get(sym),
            "days": best["info"].get("days")}


def predict_at(dirs, sym: str, f_now: dict, at: int) -> dict | None:
    """3.10: the read at a later checkpoint (minutes after the open). Of the models that have this checkpoint, the one
    with the best walk-forward skill there answers; trend_call only where the threshold cleared min_right."""
    best = None
    for d in dirs if isinstance(dirs, (list, tuple)) else [dirs]:
        o = _load(Path(d) / MODEL)
        ck = ((o or {}).get("checkpoints") or {}).get(str(at))
        if o and ck and sym in (o.get("med20") or {}):
            if best is None or (ck["info"]["walk"].get("logloss_skill") or -99) > (best[1]["info"]["walk"].get("logloss_skill") or -99):
                best = (o, ck)
    if best is None:
        return None
    o, ck = best
    vals = {k: float(v) for k, v in f_now.items() if isinstance(v, (int, float, np.floating)) and not isinstance(v, bool)}
    vals.update(derive(vals, o["med20"].get(sym), sym))
    x = np.array([[vals[k] if k in vals and math.isfinite(vals[k]) else np.nan for k in ck["cols"]]], np.float32)
    pr = _proba(ck["model"], x)[0]
    probs = {k: round(float(v) * 100, 1) for k, v in zip(CLASSES, pr)}
    info = ck["info"]
    th = (info.get("call") or {}).get("threshold")
    tcall = th is not None and pr[0] >= th
    return {"at": int(at), "hhmm": info.get("hhmm"), "probs": probs, "trend_call": bool(tcall),
            "call": "trend" if tcall else ("range" if probs["range"] >= probs["quiet"] else "quiet"),
            "threshold": th, "right_when_called": (info.get("call") or {}).get("right"),
            "caught": (info.get("call") or {}).get("caught"), "dir_right": info.get("dir_right"),
            "skill": info["walk"].get("logloss_skill"), "usual": o["info"].get("share"),
            "dir_hint": int(np.sign(vals.get("day_ret", 0) - vals.get("gap", 0))), "med20": o["med20"].get(sym),
            "model": info["walk"].get("model"), "trusted": bool(o["info"].get("trusted")), "days": o["info"].get("days")}


NOW: dict = {}           # 3.10: the latest read per index today (set by live/chartdata.py; read by paper exits / accounts)


def set_now(sym: str, day: str, row: dict):
    NOW[sym] = {"day": day, "at": row.get("hhmm"), "trend": bool(row.get("trend_call")), "dir": int(row.get("dir_hint") or 0),
                "p": (row.get("probs") or {}).get("trend"), "probs": dict(row.get("probs") or {})}   # 3.16: all three (Day Router)


def trend_now(sym: str, ts: float | None = None) -> dict | None:
    """Today's read for this index when it calls a trend day (with its direction), else None.
    3.72 (Mandeep, 15 Dec 2026: "iska kya solutions hai, solve this"): from confirm.valid_from the call also has to be
    confirmed by the price now (confirm()): a call the index has since walked away from is paused, not kept all day."""
    r = trend_raw(sym, ts)
    if r is None:
        return None
    ok = confirm(sym, r, ts if ts else time.time())
    return None if ok.get("ok") is False else r


def trend_raw(sym: str, ts: float | None = None) -> dict | None:
    """The read as it was before 3.72: the last checkpoint's call stands for the rest of the day."""
    import datetime as _dt
    r = NOW.get(sym)
    if not r or not r.get("trend") or not r.get("dir"):
        return None
    day = _dt.datetime.fromtimestamp(ts if ts else time.time(), _dt.timezone(_dt.timedelta(hours=5, minutes=30))).date().isoformat()
    return r if r.get("day") == day else None


BARS = None              # 3.72: sym -> today's 1-minute bars [ts, o, h, l, c, ...] (set by the live engine; None elsewhere)
LOG = None               # 3.72: the engine's log (a paused / resumed call is said once)
_CONF: dict = {"at": 0.0, "cfg": None, "memo": {}, "said": {}}


def _confirm_cfg() -> dict:
    if time.time() - _CONF["at"] > 60:
        try:
            _CONF["cfg"] = dict(cfg().get("confirm") or {})
        except Exception:
            _CONF["cfg"] = {}
        _CONF["at"] = time.time()
    return _CONF["cfg"] or {}


def confirm(sym: str, r: dict, ts: float) -> dict:
    """3.72: does the price still agree with today's trend call? {"ok": True / False / None, "pos", "why"}.
    pos = where the index is in today's range so far (0 = the day's low, 1 = its high). A down call holds while the index
    is in the lower part (pos <= half), an up call while it is in the upper part (pos >= 1 - half). ok None (no price
    known, a day before valid_from, outside the live app): the call stands exactly as before 3.72."""
    import datetime as _dt
    c = _confirm_cfg()
    ist = _dt.timezone(_dt.timedelta(hours=5, minutes=30))
    day = _dt.datetime.fromtimestamp(ts, ist).date().isoformat()
    if not c or not c.get("valid_from") or day < str(c["valid_from"]) or BARS is None:
        return {"ok": None}
    key = (sym, day, int(ts // 20))
    if key in _CONF["memo"]:
        return _CONF["memo"][key]
    out = {"ok": None}
    try:
        t0 = _dt.datetime.fromisoformat(day).replace(hour=9, minute=15, tzinfo=ist).timestamp()
        rows = [x for x in (BARS(sym) or []) if x and len(x) >= 5 and t0 <= float(x[0]) <= ts]
        if rows and ts - float(rows[-1][0]) <= float(c.get("stale_s", 600)):
            hi, lo, px = max(float(x[2]) for x in rows), min(float(x[3]) for x in rows), float(rows[-1][4])
            if hi > lo:
                pos = (px - lo) / (hi - lo)
                half = float(c.get("half", 0.5))
                ok = pos <= half if int(r.get("dir") or 0) < 0 else pos >= 1 - half
                out = {"ok": bool(ok), "pos": round(pos, 2), "px": px, "hi": hi, "lo": lo,
                       "why": f"{sym} {px:,.2f} in today's range {lo:,.2f}-{hi:,.2f} ({pos:.0%} up from the low)"}
    except Exception:
        out = {"ok": None}
    if len(_CONF["memo"]) > 500:
        _CONF["memo"].clear()
    _CONF["memo"][key] = out
    said = _CONF["said"].get((sym, day, r.get("at")))
    if out.get("ok") is not None and said != out["ok"] and LOG is not None:
        _CONF["said"][(sym, day, r.get("at"))] = out["ok"]
        side = "down" if int(r.get("dir") or 0) < 0 else "up"
        try:
            if out["ok"] and said is None:
                pass                                     # the first look agrees: nothing new to say
            elif out["ok"]:
                LOG(f"Day type {sym}: the {r.get('at')} trend call ({side}) holds again: {out['why']}")
            else:
                LOG(f"Day type {sym}: the {r.get('at')} trend call ({side}) is paused: the price no longer agrees, "
                    f"{out['why']}. Accounts and exits treat it as no call until it does.")
        except Exception:
            pass
    elif out.get("ok") is not None:
        _CONF["said"][(sym, day, r.get("at"))] = out["ok"]
    return out


def ctx_index(sym: str) -> str:
    """The index whose day type a trade follows: Bank Nifty for its own options, Nifty for everything else."""
    return "BANKNIFTY" if sym == "BANKNIFTY" else "NIFTY"


# ------------------------------------------------------------------ live record (graded at the close)
def live_load(data_dir) -> list:
    try:
        return json.loads((Path(data_dir) / LIVE).read_text()).get("days", [])
    except Exception:
        return []


def live_save(data_dir, rows: list):
    p = Path(data_dir) / LIVE
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"days": rows[-1000:]}, default=str))
    tmp.replace(p)


def grade(row: dict, f_last: dict, c: dict) -> dict:
    """Close of the day: the real label from the last bar's facts and the morning's typical-day range."""
    lab = label(f_last.get("gap"), f_last.get("day_ret"), f_last.get("day_range"), row.get("med20"), c)
    if lab is None:
        return row
    p = (row.get("probs") or {}).get(lab)
    row.update(label=lab, right=row.get("call") == lab, p_real=p,
               trend_dir=int(np.sign((f_last.get("day_ret") or 0) - (f_last.get("gap") or 0))))
    return row


def live_view(data_dir) -> dict:
    allr = live_load(data_dir)
    rows = [r for r in allr if r.get("at") in (None, 30)]      # the 09:45 forecast's own record (3.10: checkpoints apart)
    g = [r for r in rows if r.get("label")]
    out = {"forecasts": len(rows), "graded": len(g), "today": [r for r in rows[-4:] if not r.get("label")]}
    if g:
        out["right_pct"] = round(100 * sum(1 for r in g if r["right"]) / len(g), 1)
        usual = [r for r in g if r.get("usual")]
        if usual:      # log-loss skill of the live forecasts next to the usual shares known that morning
            ll = -np.mean([math.log(max(1e-4, (r.get("p_real") or 0) / 100)) for r in usual])
            llb = -np.mean([math.log(max(1e-4, (r["usual"].get(r["label"]) or 0) / 100)) for r in usual])
            out["skill"] = round((1 - ll / llb) * 100, 1) if llb else None
        out["recent"] = g[-10:][::-1]
    ck = {}
    for r in allr:                                         # 3.10: each later checkpoint's live trend-day calls
        if r.get("at") in (None, 30) or not r.get("label"):
            continue
        k = ck.setdefault(str(r["at"]), {"hhmm": r.get("hhmm"), "graded": 0, "trend_calls": 0, "right_calls": 0, "trend_days": 0, "caught": 0})
        k["graded"] += 1
        k["trend_days"] += r["label"] == "trend"
        if r.get("trend_call"):
            k["trend_calls"] += 1
            k["right_calls"] += r["label"] == "trend"
            k["caught"] += r["label"] == "trend"
    out["checkpoints"] = ck
    return out


def today(data_dir, day: str) -> dict:
    """Today's forecasts with the live record so far; 'trusted' only when the walk-forward cleared the trust rule AND the
    live record has min_live_days graded days and beats the usual shares."""
    c = cfg()
    lv = live_view(data_dir)
    ok_live = lv["graded"] >= int((c.get("trust") or {}).get("min_live_days", 20)) and (lv.get("skill") or 0) > 0
    rows = [dict({k: r.get(k) for k in ("sym", "probs", "call", "usual", "dir_hint", "late", "label", "right", "skill",
                                        "trend_top20", "trend_all", "model")}, trusted=bool(ok_live and r.get("trusted")))
            for r in live_load(data_dir) if r.get("day") == day and r.get("at") in (None, 30)]
    reads = [{k: r.get(k) for k in ("sym", "at", "hhmm", "probs", "trend_call", "call", "threshold", "right_when_called",
                                    "caught", "dir_hint", "dir_right", "label", "right")}
             for r in live_load(data_dir) if r.get("day") == day and r.get("at") not in (None, 30)]
    return {"rows": rows, "reads": reads, "live_graded": lv["graded"], "live_right": lv.get("right_pct"),
            "live_skill": lv.get("skill"), "checkpoints": lv.get("checkpoints")}


def view(data_dir, dirs=None) -> dict:
    def one(d):
        try:
            return json.loads((Path(d) / OUT).read_text())
        except Exception:
            return {"note": "Not trained yet: it trains in each nightly Lab round."}
    dirs = dirs or [data_dir]                             # 3.47: one Lab (the 5-year Lab is cut)
    return {"labs": {"1y": one(dirs[0])}, "live": live_view(data_dir)}
