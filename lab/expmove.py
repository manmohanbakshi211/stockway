"""Expected move today (3.31, Phase 2 of the 5 Dec plan): before 09:15, how big will Nifty's and Bank Nifty's day be?

Mandeep, 5 Dec 2026: news and events (also from the hours the market is shut) should set up the next session: "aaj ka
din kaisa hoga, kitna move aa sakta hai". The day's direction is not forecastable (lab/disha.py, the 5 Dec research);
its SIZE is: gaps, the VIX, overnight world markets, scheduled days (RBI, Budget, results of elections) and expiry
all change how far the index travels.

Gun: one row per index-day from the 1-minute history (data/history/<SYM>/minutes.parquet): the day's range (high - low
over the open) in units of the typical day (median of the 20 days before), and the facts known before the open:
Nifty's gap (live: the GIFT Nifty / pre-open estimate, live/opengap.py), yesterday's and the last 5 days' range, India
VIX and its change, the US / Asia / oil / dollar / rupee moves of the previous session (data/history/global_daily.parquet,
lab/disha_facts.py), the scheduled day (rules/events.json), expiry day, the weekday, a holiday before. Judged year by
year on years the model never saw (walk-forward); the band is the model's own unseen misses. Information only:
nothing here trades or orders.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
MODEL = "expmove.joblib"
OUT = "expmove.json"
LIVE = "expmove_live.json"
SYMS = ("NIFTY", "BANKNIFTY")
GLOBAL = ("spx", "ndx", "usvix", "nikkei", "hsi", "brent", "dxy", "usdinr", "us10y")
FEATS = ["gap_n", "gap_abs_n", "prev_x", "avg5_x", "vix", "vix_chg", "vix_rel", "spx", "ndx", "usvix_chg", "nikkei", "hsi",
         "brent", "dxy", "usdinr", "ev_rbi", "ev_budget", "ev_vote", "expiry", "dow", "after_break", "is_bank"]


def events(path: Path | None = None) -> dict:
    try:
        ev = json.loads((path or ROOT / "rules" / "events.json").read_text()).get("events") or []
    except Exception:
        ev = []
    return {e["date"]: e["name"] for e in ev if e.get("date")}


def expiry_day(sym: str, d: dt.date) -> bool:
    """Approximate index expiry calendar for the history (live uses the real expiry list)."""
    from .bigmove import monthly_expiry
    if sym == "NIFTY":
        return d.weekday() == (1 if d >= dt.date(2025, 9, 1) else 3)
    if d < dt.date(2024, 11, 20):
        return d.weekday() == 2
    return monthly_expiry(d) == d


def daily_from_minutes(path: Path) -> pd.DataFrame:
    from . import histwin as _hw                     # 3.57: recorded days only
    m = _hw.minutes(path, columns=["ts", "open", "high", "low", "close"])
    t = pd.to_datetime(m["ts"], unit="s") + pd.Timedelta(hours=5, minutes=30)
    m = m.assign(day=t.dt.date, hm=t.dt.strftime("%H:%M"))
    m = m[(m.hm >= "09:15") & (m.hm <= "15:29")]
    g = m.groupby("day")
    d = pd.DataFrame({"o": g["open"].first(), "h": g["high"].max(), "l": g["low"].min(), "c": g["close"].last(),
                      "n": g.size()}).reset_index()
    return d[d["n"] >= 300].drop(columns="n").reset_index(drop=True)


def _prev_global(glob: pd.DataFrame, days: list) -> pd.DataFrame:
    """For each India day: every market's last close strictly before it, as a % change on the close before that."""
    out = pd.DataFrame({"day": days})
    if glob is None or not len(glob):
        for k in GLOBAL:
            out[k] = np.nan
        return out
    g = glob.copy()
    g["date"] = pd.to_datetime(g["date"]).dt.date
    for k in GLOBAL:
        s = g[g["name"] == k].sort_values("date")
        if s.empty:
            out[k] = np.nan
            continue
        s = s.assign(chg=s["close"].pct_change() * 100)
        dates = s["date"].to_numpy()
        idx = np.searchsorted(dates, np.array(days, dtype=object), side="left") - 1
        vals = s["chg"].to_numpy()
        lvl = s["close"].to_numpy()
        out[k] = [vals[i] if i >= 0 else np.nan for i in idx]
        if k == "usvix":
            out["usvix_lvl"] = [lvl[i] if i >= 0 else np.nan for i in idx]
    return out


def table(daily: dict, vix: pd.DataFrame | None, glob: pd.DataFrame | None, ev: dict | None = None) -> pd.DataFrame:
    """One row per index-day with the facts known before the open and the day's range in typical-day units."""
    ev = ev if ev is not None else events()
    nifty = daily.get("NIFTY")
    ngap = {}
    if nifty is not None and len(nifty):
        n = nifty.sort_values("day")
        ngap = dict(zip(n["day"], n["o"] / n["c"].shift(1) - 1))
    rows = []
    for sym, d in daily.items():
        d = d.sort_values("day").reset_index(drop=True)
        d["rng"] = (d["h"] - d["l"]) / d["o"]
        d["med20"] = d["rng"].rolling(20, min_periods=10).median().shift(1)
        d["prev_x"] = (d["rng"] / d["med20"]).shift(1)
        d["avg5_x"] = (d["rng"].shift(1).rolling(5).mean()) / d["med20"]
        d["prev_day"] = d["day"].shift(1)
        d["sym"] = sym
        rows.append(d)
    t = pd.concat(rows, ignore_index=True)
    t = t[t["med20"].notna()].copy()
    t["gap"] = [ngap.get(x, np.nan) for x in t["day"]]           # Nifty's gap for both (live has Nifty's estimate)
    t["gap_n"] = t["gap"] / t["med20"]
    t["gap_abs_n"] = t["gap_n"].abs()
    t["y"] = np.log((t["rng"] / t["med20"]).clip(lower=1e-3))
    if vix is not None and len(vix):
        v = vix.copy()
        v["day"] = pd.to_datetime(v["date"]).dt.date
        v = v.sort_values("day")
        v["vix_chg"] = v["close"].pct_change() * 100
        v["vix_rel"] = v["close"] / v["close"].rolling(60, min_periods=20).median()
        vd = v["day"].to_numpy()
        idx = np.searchsorted(vd, t["day"].to_numpy(), side="left") - 1
        for k, col in (("vix", "close"), ("vix_chg", "vix_chg"), ("vix_rel", "vix_rel")):
            arr = v[col].to_numpy()
            t[k] = [arr[i] if i >= 0 else np.nan for i in idx]
    else:
        t["vix"] = t["vix_chg"] = t["vix_rel"] = np.nan
    gl = _prev_global(glob, sorted(set(t["day"])))
    t = t.merge(gl.rename(columns={"usvix": "usvix_chg"}), on="day", how="left")
    t["ev_rbi"] = [int("RBI" in ev.get(x.isoformat(), "")) for x in t["day"]]
    t["ev_budget"] = [int("Budget" in ev.get(x.isoformat(), "")) for x in t["day"]]
    t["ev_vote"] = [int("Election" in ev.get(x.isoformat(), "")) for x in t["day"]]
    t["expiry"] = [int(expiry_day(s, x)) for s, x in zip(t["sym"], t["day"])]
    t["dow"] = [x.weekday() for x in t["day"]]
    t["after_break"] = [int((x - p).days > 3) if isinstance(p, dt.date) else 0 for x, p in zip(t["day"], t["prev_day"])]
    t["is_bank"] = (t["sym"] == "BANKNIFTY").astype(int)
    return t.reset_index(drop=True)


def _model():
    from sklearn.ensemble import HistGradientBoostingRegressor
    return HistGradientBoostingRegressor(max_iter=200, learning_rate=0.04, max_depth=3, min_samples_leaf=40,
                                         l2_regularization=1.0, random_state=1)


def _X(t: pd.DataFrame, zero: list | None = None) -> pd.DataFrame:
    """The model's facts; a fact missing on every training day (no VIX / world file yet) is a constant 0."""
    X = t[FEATS].astype(float).copy()
    for k in (zero if zero is not None else [k for k in FEATS if X[k].isna().all()]):
        X[k] = 0.0
    return X


def walk(t: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    """Each calendar year predicted by a model trained only on the years before it."""
    t = t.assign(year=[x.year for x in t["day"]])
    zero = [k for k in FEATS if t[k].isna().all()]
    years = sorted(t["year"].unique())
    preds = []
    for y in years[1:]:
        tr, te = t[t["year"] < y], t[t["year"] == y]
        if len(tr) < 200 or not len(te):
            continue
        m = _model().fit(_X(tr, zero), tr["y"])
        preds.append(te.assign(pred=m.predict(_X(te, zero))))
    p = pd.concat(preds, ignore_index=True) if preds else pd.DataFrame()
    if not len(p):
        return {}, p
    res = p["y"] - p["pred"]
    lo, hi = float(np.quantile(res, 0.16)), float(np.quantile(res, 0.84))
    per = []
    for y, g in p.groupby("year"):
        r = g["y"] - g["pred"]
        per.append({"year": int(y), "days": int(len(g)), "mae": round(float(r.abs().mean()), 3),
                    "mae_naive": round(float(g["y"].abs().mean()), 3),
                    "corr": round(float(np.corrcoef(g["pred"], g["y"])[0, 1]), 3),
                    "in_band": round(float(((r >= lo) & (r <= hi)).mean()), 3)})
    big = p["pred"] >= np.quantile(p["pred"], 0.8)
    small = p["pred"] <= np.quantile(p["pred"], 0.2)
    ev = {"years": per, "band_log": [round(lo, 3), round(hi, 3)],
          "top_fifth_x": round(float(np.exp(p.loc[big, "y"]).median()), 2),
          "bottom_fifth_x": round(float(np.exp(p.loc[small, "y"]).median()), 2),
          "mae": round(float((p["y"] - p["pred"]).abs().mean()), 3), "mae_naive": round(float(p["y"].abs().mean()), 3),
          "corr": round(float(np.corrcoef(p["pred"], p["y"])[0, 1]), 3)}
    return ev, p


def inputs(data_dir) -> tuple[dict, pd.DataFrame | None, pd.DataFrame | None]:
    h = Path(data_dir) / "history"
    daily = {s: daily_from_minutes(h / s / "minutes.parquet") for s in SYMS if (h / s / "minutes.parquet").exists()}
    from . import histwin as _hw
    vix = _hw.frame(pd.read_parquet(h / "INDIAVIX" / "daily.parquet"), "date") if (h / "INDIAVIX" / "daily.parquet").exists() else None
    glob = _hw.frame(pd.read_parquet(h / "global_daily.parquet"), "date") if (h / "global_daily.parquet").exists() else None
    return daily, vix, glob


def learn(data_dir, log=print, should_stop=lambda: False, parts: tuple | None = None) -> dict:
    t0 = time.time()
    daily, vix, glob = parts or inputs(data_dir)
    if "NIFTY" not in daily:
        return _save(data_dir, {"ok": False, "why": "no Nifty 1-minute history", "as_of": time.time()})
    t = table(daily, vix, glob)
    ev, p = walk(t)
    if not ev:                                            # 3.58: a trained model stays until the window has enough days
        return _save(data_dir, {"ok": False, "why": "not enough years", "as_of": time.time()}, keep=True)
    zero = [k for k in FEATS if t[k].isna().all()]
    m = _model().fit(_X(t, zero), t["y"])
    ev["events"] = event_x(t)
    import joblib
    tmp = Path(data_dir) / (MODEL + ".tmp")
    joblib.dump({"model": m, "feats": FEATS, "zero": zero, "band_log": ev["band_log"], "events": ev["events"],
                 "as_of": time.time()}, tmp)
    tmp.replace(Path(data_dir) / MODEL)
    log(f"expected move: walk-forward error {ev['mae']} vs {ev['mae_naive']} for 'a normal day', correlation {ev['corr']}")
    return _save(data_dir, {"ok": True, "as_of": time.time(), "secs": round(time.time() - t0), "days": int(len(t)),
                            "first": str(t["day"].min()), "last": str(t["day"].max()), "test": ev,
                            "useful": ev["mae"] < ev["mae_naive"] * 0.95})


def event_x(t: pd.DataFrame) -> dict:
    """Scheduled days are too rare for the model to learn: how big each kind of day really was (median, x normal)."""
    out = {}
    for k, name in (("ev_budget", "Union Budget"), ("ev_rbi", "RBI policy decision"), ("ev_vote", "election results"),
                    ("expiry", "expiry day")):
        g = t[t[k] == 1]
        if len(g):
            out[k] = {"name": name, "x": round(float(np.exp(g["y"]).median()), 2), "n": int(len(g))}
    return out


def _save(data_dir, res: dict, keep: bool = False) -> dict:
    p = Path(data_dir) / OUT
    if keep and (Path(data_dir) / MODEL).exists():
        return res
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=str))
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


def reasons(f: dict) -> list:
    """Plain words for the facts that make today bigger or smaller than usual (the model decides the number)."""
    out = []
    g = f.get("gap_n")
    if g is not None and math.isfinite(g) and abs(g) >= 0.5:
        out.append(f"gap {'up' if g > 0 else 'down'} of {abs(g):.1f}x a normal day's range")
    if f.get("ev_rbi"):
        out.append("RBI policy decision today")
    if f.get("ev_budget"):
        out.append("Union Budget today")
    if f.get("ev_vote"):
        out.append("election results today")
    if f.get("expiry"):
        out.append("expiry day")
    vc = f.get("vix_chg")
    if vc is not None and math.isfinite(vc) and abs(vc) >= 5:
        out.append(f"India VIX {'up' if vc > 0 else 'down'} {abs(vc):.0f}% yesterday")
    for k, name in (("spx", "S&P 500"), ("ndx", "Nasdaq"), ("nikkei", "Nikkei"), ("hsi", "Hang Seng")):
        v = f.get(k)
        if v is not None and math.isfinite(v) and abs(v) >= 1.2:
            out.append(f"{name} {v:+.1f}% last session")
    px = f.get("prev_x")
    if px is not None and math.isfinite(px) and (px >= 1.6 or px <= 0.6):
        out.append(f"yesterday's range {px:.1f}x normal")
    if f.get("after_break"):
        out.append("first day after a break")
    return out[:5]


def predict(obj: dict, f: dict, med20: float, ref: float) -> dict:
    X = _X(pd.DataFrame([{k: f.get(k, np.nan) for k in FEATS}]), obj.get("zero") or [])
    y = float(obj["model"].predict(X)[0])
    lo, hi = obj.get("band_log") or [-0.4, 0.4]
    why_ev = []
    for k, e in (obj.get("events") or {}).items():         # a scheduled day the model saw too rarely: its own history
        if f.get(k) and int(e.get("n") or 0) >= 5 and float(e.get("x") or 0) > math.exp(y):
            y = math.log(float(e["x"]))
            why_ev.append(f"{e['name']} days moved {e['x']}x normal ({e['n']} past days)")
    x, xlo, xhi = math.exp(y), math.exp(y + lo), math.exp(y + hi)
    return {"x_normal": round(x, 2), "pct": round(100 * med20 * x, 2), "lo_pct": round(100 * med20 * xlo, 2),
            "hi_pct": round(100 * med20 * xhi, 2), "normal_pct": round(100 * med20, 2),
            "pts": round(ref * med20 * x), "lo_pts": round(ref * med20 * xlo), "hi_pts": round(ref * med20 * xhi),
            "word": "big day" if x >= 1.3 else "quiet day" if x <= 0.85 else "normal day", "why": (why_ev + reasons(f))[:5]}


def view(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / OUT).read_text())
    except Exception:
        return {"ok": False, "why": "not learned yet"}


# ------------------------------------------------------------------ live (called by the engine before the open)
def facts_now(day: dt.date, sym: str, d_ohlc: list, vix_closes: list, gap_pct: float | None, glob: pd.DataFrame | None,
              is_expiry: bool, ev: dict | None = None) -> tuple[dict, float | None, float | None]:
    """The same facts as table() for today, from the app's daily candles, VIX closes, the opening estimate and the
    previous session's world markets. Returns (facts, med20, previous close)."""
    ev = ev if ev is not None else events()
    done = [r for r in (d_ohlc or []) if str(r[0])[:10] < day.isoformat() and r[1]]
    if len(done) < 12:
        return {}, None, None
    rng = [(float(r[2]) - float(r[3])) / float(r[1]) for r in done]
    med20 = float(np.median(rng[-20:]))
    f = {"prev_x": rng[-1] / med20, "avg5_x": float(np.mean(rng[-5:])) / med20,
         "gap_n": (gap_pct / 100) / med20 if gap_pct is not None else np.nan}
    f["gap_abs_n"] = abs(f["gap_n"]) if math.isfinite(f["gap_n"]) else np.nan
    vc = [float(x) for x in (vix_closes or []) if x]
    if len(vc) >= 2:
        f.update(vix=vc[-1], vix_chg=(vc[-1] / vc[-2] - 1) * 100, vix_rel=vc[-1] / float(np.median(vc[-60:])))
    gl = _prev_global(glob, [day]).iloc[0].to_dict()
    for k in ("spx", "ndx", "nikkei", "hsi", "brent", "dxy", "usdinr"):
        f[k] = gl.get(k, np.nan)
    f["usvix_chg"] = gl.get("usvix", np.nan)
    name = ev.get(day.isoformat(), "")
    f.update(ev_rbi=int("RBI" in name), ev_budget=int("Budget" in name), ev_vote=int("Election" in name),
             expiry=int(bool(is_expiry)), dow=day.weekday(), is_bank=int(sym == "BANKNIFTY"),
             after_break=int((day - dt.date.fromisoformat(str(done[-1][0])[:10])).days > 3))
    return f, med20, float(done[-1][4])


def live_add(data_dir, row: dict, keep: int = 250) -> list:
    """Keep the morning's forecast next to how the day really went (data/expmove_live.json)."""
    p = Path(data_dir) / LIVE
    try:
        rows = json.loads(p.read_text())
    except Exception:
        rows = []
    rows = [r for r in rows if not (r.get("day") == row.get("day") and r.get("sym") == row.get("sym"))] + [row]
    rows = rows[-keep:]
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, default=str))
    tmp.replace(p)
    return rows


def live_view(data_dir) -> dict:
    try:
        rows = json.loads((Path(data_dir) / LIVE).read_text())
    except Exception:
        rows = []
    g = [r for r in rows if r.get("actual_pct") is not None]
    inside = sum(1 for r in g if r["lo_pct"] <= r["actual_pct"] <= r["hi_pct"])
    return {"rows": rows[-40:][::-1], "graded": len(g), "inside": inside,
            "note": "The morning's forecast of the day's size (high - low over the open) next to the real day. Information only."}
