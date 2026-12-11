"""3.16 Disha (direction) forecaster: at 10:15 / 10:45 / 11:15, will the index end the session above where it is now?

Mandeep, 29 Nov 2026: "day type kaisa bhi ho put ya call buy ya sell ... smart banana hai". The day-type forecaster
(lab/daytype.py) says what kind of day it is; this says which way. The research behind it (tools/router_study.py):
with the day type known perfectly, the Day Router (live/router.py) pays only when the direction from the read to the
close is called right well over 60% of the time, and the morning's own move is right about half the time.

Gun: one row per index-day at each checkpoint from the Lab's bar table (the same 5-minute facts live and in the
backtest), the fact sources of lab/disha_facts.py joined on (yesterday's bhavcopy, NSE participant positions, global
markets, the index's own stocks), and a month-by-month walk-forward: a month is predicted only by a model trained on
the months before it. Bullets (rules/disha.json): the checkpoints, the facts, the candidate models, the sets of fact
sources tried, the money exit, the trust bar. Every candidate (model x source set) is scored each night; the best
log-loss skill on the unseen months is the live one (champion vs challenger), and the table says which source helped.

Honest numbers kept for every candidate: accuracy on the unseen days next to the base rate, accuracy on the 30% most
confident calls, and money: buying the called side's ATM option at the read with the money exit (the Lab's own
simulation, every cost), first half vs second half of the unseen days. On trial until 'trust' clears and the live
record (data/disha_live.json, graded at the close) agrees. Market data only: nothing here orders anything.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CFG_FILE = ROOT / "rules" / "disha.json"
MODEL = "disha.joblib"
OUT = "disha.json"
LIVE = "disha_live.json"
BASE = ["sym", "date", "tod", "dir", "gap", "day_ret", "day_range"]
_CF = {"m": None, "v": None}


def cfg() -> dict:
    m = CFG_FILE.stat().st_mtime
    if _CF["m"] != m:
        _CF.update(m=m, v=json.loads(CFG_FILE.read_text()))
    return _CF["v"]


def hhmm(at: int) -> str:
    t = 9 * 60 + 15 + int(at)
    return f"{t // 60:02d}:{t % 60:02d}"


def derive(vals: dict, med20, sym: str) -> dict:
    """Facts made from the bar facts: the move since the open, today's range vs a typical whole day, how cleanly it
    has moved so far, which index."""
    rng, mv = vals.get("day_range"), (vals.get("day_ret") or 0) - (vals.get("gap") or 0)
    ok = rng is not None and math.isfinite(float(rng))
    return {"mv_open": mv, "rel_range": float(rng) / med20 if ok and med20 else np.nan,
            "eff_now": abs(mv) / float(rng) if ok and rng > 0 else np.nan, "is_bank": 1.0 if sym == "BANKNIFTY" else 0.0}


def read_bars(data_dir, c: dict | None = None):
    """Only the columns needed, from the Lab's saved bar table (never builds it: the nightly Lab does)."""
    c = c or cfg()
    from .factory import cache_path
    import pyarrow.parquet as pq
    f = cache_path(data_dir)
    if not f.exists():
        return None
    have = set(pq.ParquetFile(f).schema.names)
    ex = "pnl_" + str((c.get("money") or {}).get("exit") or "trail")
    want = [k for k in dict.fromkeys(BASE + list(c["facts"]) + [ex]) if k in have]
    from . import histwin as _hw                          # 3.58: the recorded days only
    return _hw.frame(pq.read_table(f, columns=want, filters=[("sym", "in", list(c.get("syms") or ["NIFTY", "BANKNIFTY"]))]).to_pandas(),
                     "date")


def table(df: pd.DataFrame, c: dict, at: int, data_dir=None) -> tuple[pd.DataFrame, list, dict]:
    """One row per index-day at bar `at`: its facts, the label (1 = the index closed the session higher than now),
    the rest-of-day move, and the money of buying the call / the put at that bar. Returns (table, bar fact columns,
    {source: report})."""
    ex = "pnl_" + str((c.get("money") or {}).get("exit") or "trail")
    end = int(c.get("end_tod", 330))
    d = df[df["sym"].isin(c.get("syms") or ["NIFTY", "BANKNIFTY"])]
    pref = d["dir"].map({1: 0, -1: 1, 0: 2}).fillna(3)
    one = d.assign(_p=pref).sort_values(["date", "sym", "tod", "_p"]).drop_duplicates(["date", "sym", "tod"])
    feats = [k for k in c["facts"] if k in one.columns]
    t = one[one["tod"] == at][["date", "sym"] + sorted(set(feats) | {"gap", "day_ret", "day_range"})].copy()
    last = one[one["tod"] <= end].groupby(["date", "sym"]).tail(1)[["date", "sym", "day_ret", "day_range"]]
    last = last.rename(columns={"day_ret": "r_end", "day_range": "rng_end"})
    t = t.merge(last, on=["date", "sym"], how="inner")
    if ex in d.columns:
        b = d[(d["tod"] == at) & (d["dir"] != 0)][["date", "sym", "dir", ex]]
        up = b[b["dir"] == 1].drop(columns="dir").rename(columns={ex: "pnl_up"})
        dn = b[b["dir"] == -1].drop(columns="dir").rename(columns={ex: "pnl_dn"})
        t = t.merge(up, on=["date", "sym"], how="left").merge(dn, on=["date", "sym"], how="left")
    else:
        t["pnl_up"], t["pnl_dn"] = np.nan, np.nan
    t = t.sort_values(["sym", "date"]).reset_index(drop=True)
    t["med20"] = t.groupby("sym")["rng_end"].transform(lambda s: s.shift(1).rolling(20, min_periods=10).median())
    der = [derive(r, m, s) for r, m, s in zip(t[["day_range", "day_ret", "gap"]].to_dict("records"), t["med20"], t["sym"])]
    for k in c.get("derived") or []:
        t[k] = [x.get(k, np.nan) for x in der]
    t["rest"] = t["r_end"] - t["day_ret"]
    dz = float(c.get("dead_zone_pct") or 0)
    t = t[t["rest"].abs() > dz].copy()
    t["y"] = (t["rest"] > 0).astype(int)
    t["date"] = t["date"].astype(str).str[:10]
    rep = {}
    if data_dir is not None:
        from . import disha_facts as DF
        t, _added, rep = DF.attach(t, data_dir, at)
    t = t.sort_values(["date", "sym"]).reset_index(drop=True)
    cols = [k for k in feats + list(c.get("derived") or []) if k in t.columns]
    return t, cols, rep


def source_cols(t: pd.DataFrame) -> dict:
    """The fact columns each source added to the table (by their prefixes)."""
    from . import disha_facts as DF
    keys = DF.cfg()["members"].get("keys") or []
    return {"bhav": [k for k in t.columns if k.startswith("bh_")],
            "participants": [k for k in t.columns if k.startswith("pt_")],
            "global": [k for k in t.columns if k.startswith("g_")],
            "members": [k for k in keys if k in t.columns]}


def make_model(name: str, spec: dict):
    if name.startswith("logit"):
        from sklearn.impute import SimpleImputer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                             LogisticRegression(C=float(spec.get("C", 0.05)), max_iter=2000))
    if name.startswith("hgb"):
        from sklearn.ensemble import HistGradientBoostingClassifier
        return HistGradientBoostingClassifier(max_iter=int(spec.get("iters", 60)), learning_rate=0.05,
                                              max_leaf_nodes=int(spec.get("leaves", 4)), min_samples_leaf=int(spec.get("leaf", 60)),
                                              l2_regularization=1.0, random_state=3)
    raise ValueError(f"unknown direction model {name!r}")


def _p_up(m, X) -> np.ndarray:
    pr = m.predict_proba(X)
    k = list(m.classes_)
    return pr[:, k.index(1)] if 1 in k else np.zeros(len(X))


def score(P: np.ndarray, Y: np.ndarray, B: np.ndarray, up: np.ndarray, dn: np.ndarray, share: float) -> dict:
    """Accuracy, log-loss skill vs the earlier months' base rate, the most confident share's accuracy, and money."""
    if not len(P):
        return {"n": 0}
    eps = 1e-6
    ll = -np.mean(Y * np.log(np.clip(P, eps, 1)) + (1 - Y) * np.log(np.clip(1 - P, eps, 1)))
    llb = -np.mean(Y * np.log(np.clip(B, eps, 1)) + (1 - Y) * np.log(np.clip(1 - B, eps, 1)))
    call = (P >= 0.5).astype(int)
    k = max(1, int(len(P) * share))
    top = np.argsort(-np.abs(P - 0.5))[:k]
    money = np.where(call == 1, up, dn)
    ok = np.isfinite(money)
    mt = money[top]
    okt = np.isfinite(mt)
    r = lambda x, n=1: round(float(x), n)
    return {"n": int(len(P)), "acc": r(100 * (call == Y).mean()), "base_up": r(100 * B.mean()),
            "acc_base": r(100 * ((B >= 0.5).astype(int) == Y).mean()),
            "skill": r((1 - ll / llb) * 100, 2) if llb > 0 else None,
            "acc_conf": r(100 * (call[top] == Y[top]).mean()), "conf_n": int(k),
            "money_avg": r(money[ok].mean(), 0) if ok.any() else None,
            "money_conf_avg": r(mt[okt].mean(), 0) if okt.any() else None,
            "money_conf_total": r(mt[okt].sum(), 0) if okt.any() else None,
            "coinflip_avg": r(np.nanmean((up + dn) / 2), 0) if np.isfinite(up).any() else None}


def walk(t: pd.DataFrame, cols: list, name: str, spec: dict, c: dict, preds: bool = False) -> dict:
    """Month-by-month walk-forward of one candidate; the second half of the unseen days scored on its own too."""
    X = t[cols].to_numpy(np.float32)
    y = t["y"].to_numpy(int)
    month = t["date"].astype(str).str[:7].to_numpy()
    months = sorted(set(month))
    P, Y, B, I = [], [], [], []
    for mo in months[int(len(months) * float(c.get("first_test_share", 0.5))):]:
        tr, te = month < mo, month == mo
        if tr.sum() < 80 or not te.any() or len(set(y[tr])) < 2:
            continue
        keep = ~np.all(np.isnan(X[tr]), axis=0)
        m = make_model(name, spec).fit(X[tr][:, keep], y[tr])
        P.append(_p_up(m, X[te][:, keep]))
        Y.append(y[te])
        B.append(np.full(int(te.sum()), y[tr].mean()))
        I.append(np.where(te)[0])
    if not P:
        return {"model": name, "n": 0}
    P, Y, B, I = (np.concatenate(v) for v in (P, Y, B, I))
    up, dn = t["pnl_up"].to_numpy(float)[I], t["pnl_dn"].to_numpy(float)[I]
    share = float((c.get("money") or {}).get("confident_share", 0.3))
    out = {"model": name, "facts": len(cols), **score(P, Y, B, up, dn, share),
           "first": str(t["date"].iloc[I[0]]), "last": str(t["date"].iloc[I[-1]])}
    h = len(P) // 2
    out["halves"] = [score(P[:h], Y[:h], B[:h], up[:h], dn[:h], share), score(P[h:], Y[h:], B[h:], up[h:], dn[h:], share)]
    if preds:
        out["_P"], out["_I"] = P, I
    return out


def trusted(w: dict, c: dict) -> bool:
    tc = c.get("trust") or {}
    if (w.get("n") or 0) < int(tc.get("min_tested_days", 200)):
        return False
    good = lambda s: (s.get("acc") or 0) >= float(tc.get("min_acc", 54)) and (s.get("acc_conf") or 0) >= float(tc.get("min_acc_conf", 56))
    if not good(w):
        return False
    if tc.get("both_halves", True) and not all(good(h) for h in w.get("halves") or []):
        return False
    return (w.get("skill") or 0) > 0


def learn_at(df, c: dict, at: int, data_dir, log=print) -> tuple[dict, dict | None]:
    """Every candidate (model x source set) at one checkpoint; the champion is fitted on all days."""
    t, base_cols, rep = table(df, c, at, data_dir)
    sc = source_cols(t)
    share_ok = lambda k: t[k].notna().mean() >= float(c.get("min_fact_share", 0.4))
    base_cols = [k for k in base_cols if share_ok(k)]
    if len(t) < int(c.get("min_days", 150)):
        return {"hhmm": hhmm(at), "days": int(len(t)), "note": f"needs {c.get('min_days', 150)}+ index days", "sources": rep}, None
    runs = []
    for set_name, srcs in (c.get("source_sets") or {"bars": []}).items():
        extra = [k for s in srcs for k in sc.get(s, []) if share_ok(k)]
        if srcs and not extra:
            runs.append({"set": set_name, "note": "its sources have no data yet"})
            continue
        cols = base_cols + [k for k in extra if k not in base_cols]
        for name, spec in (c.get("models") or {"logit": {}}).items():
            try:
                w = walk(t, cols, name, spec, c)
                w.update(set=set_name, cols=cols)
                runs.append(w)
            except Exception as e:                       # one broken candidate is skipped, the rest still run
                runs.append({"set": set_name, "model": name, "error": str(e)[:160]})
    ok = [w for w in runs if w.get("n") and w.get("skill") is not None]
    if not ok:
        return {"hhmm": hhmm(at), "days": int(len(t)), "note": "no candidate could be tested", "runs": _slim(runs),
                "sources": rep}, None
    champ = max(ok, key=lambda w: w["skill"])
    cols = champ["cols"]
    model = make_model(champ["model"], (c.get("models") or {}).get(champ["model"]) or {}).fit(
        t[cols].to_numpy(np.float32), t["y"].to_numpy(int))
    bars = max([w for w in ok if w["set"] == "bars"], key=lambda w: w["skill"], default=None)
    gain = {s: round(max([w["skill"] for w in ok if w["set"] == s], default=np.nan) - (bars or {}).get("skill", np.nan), 2)
            for s in (c.get("source_sets") or {}) if s != "bars"}
    info = {"hhmm": hhmm(at), "at": int(at), "days": int(len(t)), "first": str(t["date"].min()), "last": str(t["date"].max()),
            "up_share": round(100 * float(t["y"].mean()), 1), "champion": {k: v for k, v in champ.items() if k != "cols"},
            "champion_cols": cols, "trusted": trusted(champ, c), "skill_gain_vs_bars": gain, "runs": _slim(runs), "sources": rep}
    med = t.groupby("sym")["rng_end"].apply(lambda s: float(s.tail(20).median())).to_dict()
    log(f"Disha {hhmm(at)}: {len(t)} index days; champion {champ['model']} on {champ['set']}: {champ['n']} unseen days, "
        f"right {champ['acc']}% (base {champ['acc_base']}%), most confident {champ['acc_conf']}%, skill {champ['skill']:+.2f}%; "
        f"{'trusted' if info['trusted'] else 'on trial'}")
    return info, {"model": model, "cols": cols, "med20": med, "info": info}


def _slim(runs: list) -> list:
    return [{k: v for k, v in w.items() if k not in ("cols", "_P", "_I")} for w in runs]


def learn(data_dir, log=print, df=None, c: dict | None = None) -> dict:
    """The nightly job: every checkpoint, every candidate; the champions saved for the live reads."""
    t0 = time.time()
    c = c or cfg()
    data_dir = Path(data_dir)
    if df is None:
        df = read_bars(data_dir, c)
    if df is None or not len(df):
        return _save(data_dir, {"note": "No Lab bar table here yet.", "made": time.time()}, keep=True)
    res, models = {"made": time.time(), "checkpoints": {}}, {}
    for at in c.get("checkpoints") or [60]:
        try:
            info, mdl = learn_at(df, c, int(at), data_dir, log=log)
        except Exception as e:                            # one checkpoint failing never stops the rest
            info, mdl = {"hhmm": hhmm(int(at)), "error": str(e)[:200]}, None
        res["checkpoints"][str(at)] = info
        if mdl:
            models[str(at)] = mdl
    res["secs"] = round(time.time() - t0, 1)
    res["trusted_any"] = any((v or {}).get("trusted") for v in res["checkpoints"].values())
    if models:
        try:
            import joblib
            joblib.dump({"checkpoints": models, "made": res["made"]}, data_dir / MODEL)
        except Exception as e:
            res["save_error"] = str(e)[:120]
    return _save(data_dir, res, keep=not models)          # 3.58: nothing learnt (too few days): the trained model stays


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


def predict_at(dirs, sym: str, f_now: dict, at: int) -> dict | None:
    """The live read at a checkpoint. f_now: today's facts at that bar (bar facts + the sources' facts). Of the models
    in `dirs` (3.47: the Lab's folder) the one with the best walk-forward skill there answers."""
    best = None
    for d in dirs if isinstance(dirs, (list, tuple)) else [dirs]:
        o = _load(Path(d) / MODEL)
        ck = ((o or {}).get("checkpoints") or {}).get(str(at))
        if ck and sym in (ck.get("med20") or {}):
            sk = (ck["info"]["champion"].get("skill") or -99)
            if best is None or sk > (best["info"]["champion"].get("skill") or -99):
                best = ck
    if best is None:
        return None
    vals = {k: float(v) for k, v in f_now.items() if isinstance(v, (int, float, np.floating)) and not isinstance(v, bool)}
    vals.update(derive(vals, best["med20"].get(sym), sym))
    x = np.array([[vals[k] if k in vals and math.isfinite(vals[k]) else np.nan for k in best["cols"]]], np.float32)
    p = float(_p_up(best["model"], x)[0])
    ch = best["info"]["champion"]
    have = sum(1 for k in best["cols"] if k in vals and math.isfinite(vals[k]))
    return {"at": int(at), "hhmm": hhmm(at), "p_up": round(100 * p, 1), "side": "up" if p >= 0.5 else "down",
            "conf": round(abs(p - 0.5) * 200, 1), "trusted": bool(best["info"].get("trusted")), "model": ch.get("model"),
            "set": ch.get("set"), "acc": ch.get("acc"), "acc_conf": ch.get("acc_conf"), "acc_base": ch.get("acc_base"),
            "skill": ch.get("skill"), "facts_known": have, "facts": len(best["cols"]), "days": best["info"].get("days")}


NOW: dict = {}           # the latest read per index today (set by live/chartdata.py; read by the Day Router)


def set_now(sym: str, day: str, row: dict):
    NOW[sym] = {"day": day, "at": row.get("hhmm"), "p_up": row.get("p_up"), "side": row.get("side"), "conf": row.get("conf"),
                "trusted": bool(row.get("trusted"))}


def now_read(sym: str, day: str) -> dict | None:
    r = NOW.get(sym)
    return r if r and r.get("day") == day else None


# ------------------------------------------------------------------ live record (graded at the close)
def live_load(data_dir) -> list:
    try:
        return json.loads((Path(data_dir) / LIVE).read_text()).get("days", [])
    except Exception:
        return []


def live_save(data_dir, rows: list):
    p = Path(data_dir) / LIVE
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"days": rows[-3000:]}))
    tmp.replace(p)


def grade(row: dict, r_end: float | None) -> dict:
    """The close's verdict on one live read: was the index higher at the Lab's last bar than at the read?"""
    if r_end is None or row.get("r_at") is None or not math.isfinite(float(r_end)):
        return row
    rest = float(r_end) - float(row["r_at"])
    row["rest"] = round(rest, 3)
    row["right"] = bool((rest > 0) == (row.get("side") == "up")) if rest != 0 else None
    return row


def live_view(data_dir) -> dict:
    rows = [r for r in live_load(data_dir) if r.get("right") is not None]
    out = {"graded": len(rows)}
    if rows:
        out["right"] = round(100 * sum(1 for r in rows if r["right"]) / len(rows), 1)
        by = {}
        for r in rows:
            by.setdefault(r.get("hhmm") or str(r.get("at")), []).append(r["right"])
        out["by_time"] = {k: {"n": len(v), "right": round(100 * sum(v) / len(v), 1)} for k, v in sorted(by.items())}
    return out


def view(data_dir, dirs=None) -> dict:
    """The research and live record for the page (3.47: the 1-year Lab only; the 5-year Lab is cut)."""
    def one(d):
        try:
            return json.loads((Path(d) / OUT).read_text())
        except Exception:
            return None
    dirs = (dirs or [data_dir])[:1]
    out = {"labs": {}, "live": live_view(data_dir), "now": dict(NOW), "rules": {k: cfg().get(k) for k in ("checkpoints", "trust")}}
    for d in dirs:
        r = one(d)
        if r:
            out["labs"]["1y"] = {
                "made": r.get("made"), "trusted_any": r.get("trusted_any"), "note": r.get("note"),
                "checkpoints": {k: {kk: vv for kk, vv in (v or {}).items() if kk not in ("runs", "champion_cols")}
                                for k, v in (r.get("checkpoints") or {}).items()}}
    try:
        from . import disha_facts as DF
        out["sources"] = DF.status(data_dir)
    except Exception as e:
        out["sources"] = {"error": str(e)[:80]}
    return out
