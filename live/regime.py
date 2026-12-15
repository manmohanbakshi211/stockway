"""3.61 market regime by clustering (Mandeep, 13 Dec 2026, 05:25: "Okay go" - the K-means pick of the second reel batch,
claude/reels_1213.md). "What kind of moment is this?" - trending, choppy or dead - found from the data, not from set
rules, and then checked: does the kind of the last half hour tell the rest of the day?

Gun (this file, own code, no library model):
  - every symbol's recorded 1-minute bars (data/recordings/<src>_<day>_bars.parquet) are cut into half-hour windows
    from 09:15; each window becomes three numbers: efficiency (|last close - first open| / the path travelled),
    activity (log of the average 1-minute range in % of price) and choppiness (log10(sum of true ranges / window range)
    / log10(minutes));
  - k-means (k clusters, k-means++ start with a fixed seed, several starts, the tightest kept) on the windows of the
    recorded days BEFORE the day being read (walk-forward: a day is never read with centroids that saw it); the numbers
    are scaled with those days' mean and spread;
  - the clusters are named from their centres: the most efficient = "trending", of the other two the quietest = "dead",
    the last = "choppy";
  - each window of the day gets its cluster; at each check time the last window is the read, its direction the
    window's own (up / down), graded on the rest of the day: did the close go on in that direction, by how much, and how
    efficiently (|close - price at the check| / the range after the check).
Shadow: computes and records only (data/regime/<src>_<day>.json, data/regime.json). The exit shadow's "regime"
challenger trails a five-account trade whose symbol was trending in its direction in the last window before entry
(live/exitshadow.py). Bullets: rules/regime.json.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path

import numpy as np

RULES = Path(__file__).resolve().parents[1] / "rules" / "regime.json"
DIR, FILE = "regime", "regime.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = {"on": True, "window_min": 30, "k": 3, "starts": 5, "iters": 60, "seed": 7, "min_train_days": 3,
           "checks": ["10:15", "11:15"], "min_bars": 300}
_LOCK = threading.Lock()


def cfg() -> dict:
    try:
        return {**DEFAULT, **json.loads(RULES.read_text())}
    except Exception:
        return dict(DEFAULT)


# ---------------------------------------------------------------------------- features
def window_facts(o, h, l, c) -> tuple | None:
    """(efficiency, log activity %, choppiness, direction) of one window of 1-minute bars."""
    o, h, l, c = (np.asarray(x, float) for x in (o, h, l, c))
    n = len(c)
    if n < 20 or not np.all(np.isfinite(c)) or c.mean() <= 0:
        return None
    if (h > l).mean() < 0.6 or (h - l).mean() / c.mean() < 5e-5:   # a frozen / illiquid window: not a market state
        return None
    path = np.abs(np.diff(np.r_[o[0], c])).sum()
    eff = abs(c[-1] - o[0]) / path if path > 0 else 0.0
    act = float(np.log(max(1e-6, (h - l).mean() / c.mean() * 100)))
    pc = np.r_[o[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc))).sum()
    rng = h.max() - l.min()
    chop = float(np.log10(tr / rng) / np.log10(n)) if rng > 0 and tr > 0 else 1.0
    return float(eff), act, chop, (1 if c[-1] > o[0] else -1 if c[-1] < o[0] else 0)


def day_windows(df, day: str, c: dict | None = None) -> dict:
    """{symbol: [window]} for one day's recorded bars; a window = {end, facts, dir, px} (end: epoch of its last minute's
    close)."""
    c = c or cfg()
    w = int(c.get("window_min", 30)) * 60
    from .session import bounds                # 3.66: the day's window from the calendar
    t915, t_close = bounds(day)
    out = {}
    s = df[(df.t >= t915) & (df.t < t_close)]
    for sym, g in s.groupby("sym"):
        g = g.sort_values("t")
        if len(g) < int(c.get("min_bars", 300)) * 0.5:
            continue
        k = ((g.t.to_numpy() - t915) // w).astype(int)
        ws = []
        for i in np.unique(k):
            m = k == i
            f = window_facts(g.o.to_numpy()[m], g.h.to_numpy()[m], g.l.to_numpy()[m], g.c.to_numpy()[m])
            if f:
                ws.append({"end": float(t915 + (i + 1) * w), "facts": list(f[:3]), "dir": f[3],
                           "px": float(g.c.to_numpy()[m][-1])})
        if ws:
            out[sym] = {"w": ws, "close": float(g.c.iloc[-1]), "full": len(g) >= int(c.get("min_bars", 300)) * 0.9,
                        "t": g.t.to_numpy(float), "h": g.h.to_numpy(float), "l": g.l.to_numpy(float)}
    return out


# ---------------------------------------------------------------------------- k-means (own)
def kmeans(X: np.ndarray, k: int, starts: int = 5, iters: int = 60, seed: int = 7) -> tuple:
    """(centres, inertia): Lloyd's k-means with a k-means++ start; the tightest of `starts` runs."""
    rng = np.random.default_rng(seed)
    best = (None, np.inf)
    n = len(X)
    if n < k:
        return None, np.inf
    for _ in range(max(1, starts)):
        cen = [X[rng.integers(n)]]
        for _ in range(1, k):
            d2 = np.min(((X[:, None, :] - np.array(cen)[None]) ** 2).sum(-1), axis=1)
            p = d2 / d2.sum() if d2.sum() > 0 else np.full(n, 1 / n)
            cen.append(X[rng.choice(n, p=p)])
        cen = np.array(cen)
        for _ in range(iters):
            lab = np.argmin(((X[:, None, :] - cen[None]) ** 2).sum(-1), axis=1)
            new = np.array([X[lab == j].mean(0) if (lab == j).any() else cen[j] for j in range(k)])
            if np.allclose(new, cen):
                break
            cen = new
        lab = np.argmin(((X[:, None, :] - cen[None]) ** 2).sum(-1), axis=1)
        inertia = float(((X - cen[lab]) ** 2).sum())
        if inertia < best[1]:
            best = (cen, inertia)
    return best


def name_clusters(cen_raw: np.ndarray) -> list:
    """Names from the centres in raw units (efficiency, activity, choppiness): most efficient = trending, the quietest
    of the rest = dead, the others = choppy."""
    k = len(cen_raw)
    names = ["choppy"] * k
    tr = int(np.argmax(cen_raw[:, 0]))
    names[tr] = "trending"
    rest = [i for i in range(k) if i != tr]
    if rest:
        names[min(rest, key=lambda i: cen_raw[i, 1])] = "dead"
    return names


class Model:
    """Centres fitted on the training windows; each fact clipped to its 1st-99th percentile of those windows first, so a
    few odd windows cannot pull a centre to themselves."""
    def __init__(self, X_raw: np.ndarray, c: dict):
        self.lo, self.hi = np.percentile(X_raw, 1, axis=0), np.percentile(X_raw, 99, axis=0)
        Xc = np.clip(X_raw, self.lo, self.hi)
        self.mu, self.sd = Xc.mean(0), Xc.std(0)
        self.sd[self.sd == 0] = 1
        cen, self.inertia = kmeans((Xc - self.mu) / self.sd, int(c["k"]), int(c["starts"]), int(c["iters"]), int(c["seed"]))
        self.cen = cen
        self.names = name_clusters(cen * self.sd + self.mu) if cen is not None else []
        self.n = len(X_raw)

    def label(self, facts) -> str | None:
        if self.cen is None:
            return None
        z = (np.clip(np.asarray(facts, float), self.lo, self.hi) - self.mu) / self.sd
        return self.names[int(np.argmin(((self.cen - z) ** 2).sum(-1)))]

    def centres(self) -> list:
        raw = self.cen * self.sd + self.mu
        return [{"name": nm, "efficiency": round(float(r[0]), 3), "activity_pct": round(float(np.exp(r[1])), 4),
                 "choppiness": round(float(r[2]), 3)} for nm, r in zip(self.names, raw)]


# ---------------------------------------------------------------------------- reading and grading
def read_day(win: dict, model: Model, day: str, c: dict | None = None) -> dict:
    """{symbol: {"windows": [[end, label, dir]], "reads": {check: {...graded}}}}."""
    c = c or cfg()
    out = {}
    for sym, d in win.items():
        ws = [[w["end"], model.label(w["facts"]), w["dir"]] for w in d["w"]]
        reads = {}
        for chk in c.get("checks") or []:
            hh, mm = (int(x) for x in str(chk).split(":"))
            ts = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hh, mm), IST).timestamp()
            last = [w for w in d["w"] if w["end"] <= ts + 1]
            if not last or abs(last[-1]["end"] - ts) > 60:
                continue
            w0 = last[-1]
            r = {"label": model.label(w0["facts"]), "dir": w0["dir"], "px": round(w0["px"], 2)}
            if d["full"] and w0["dir"]:
                after = d["t"] >= ts
                if after.any():
                    hi, lo = float(d["h"][after].max()), float(d["l"][after].min())
                    mv = (d["close"] / w0["px"] - 1) * 100 * w0["dir"]
                    r["graded"] = {"follow": bool(mv > 0), "move_pct": round(mv, 3),
                                   "rest_eff": round(abs(d["close"] - w0["px"]) / (hi - lo), 3) if hi > lo else 0.0}
            reads[chk] = r
        out[sym] = {"windows": ws, "reads": reads}
    return out


def summarise(rows: list, c: dict | None = None) -> dict:
    c = c or cfg()
    out = {"checks": {}}
    for chk in c.get("checks") or []:
        g = [r["reads"][chk] for r in rows if chk in r["reads"] and r["reads"][chk].get("graded")]
        by = {}
        for nm in ("trending", "choppy", "dead"):
            xs = [x for x in g if x["label"] == nm]
            if xs:
                by[nm] = {"n": len(xs), "follow_pct": round(100 * sum(x["graded"]["follow"] for x in xs) / len(xs), 1),
                          "move_avg_pct": round(float(np.mean([x["graded"]["move_pct"] for x in xs])), 3),
                          "rest_eff": round(float(np.mean([x["graded"]["rest_eff"] for x in xs])), 3)}
        allx = {"n": len(g), "follow_pct": round(100 * sum(x["graded"]["follow"] for x in g) / len(g), 1) if g else None,
                "rest_eff": round(float(np.mean([x["graded"]["rest_eff"] for x in g])), 3) if g else None}
        out["checks"][chk] = {"all": allx, "by": by}
    out["days"] = len({r["day"] for r in rows})
    out["dates"] = sorted({str(r["day"]) for r in rows})                    # 3.74: which days
    out["n"] = len(rows)
    return out


def _days(data_dir, source: str) -> list:
    from lab import histwin as _hw
    rec = Path(data_dir) / "recordings"
    ds = sorted(f.name[len(source) + 1:len(source) + 11] for f in rec.glob(f"{source}_????-??-??_bars.parquet")) if rec.exists() else []
    return [d for d in ds if d >= _hw.since().isoformat()]


def build(data_dir, source: str = "upstox", log=print, today: str | None = None) -> dict:
    """Every recorded day not read yet (today's again), each read with centroids from the days before it."""
    import pandas as pd
    c = cfg()
    if not c.get("on", True):
        return {}
    data_dir = Path(data_dir)
    rec = data_dir / "recordings"
    with _LOCK:
        d = data_dir / DIR
        d.mkdir(parents=True, exist_ok=True)
        days = _days(data_dir, source)
        rows, made, facts_by_day, last_model = [], 0, {}, None
        cols = ["sym", "t", "o", "h", "l", "c"]
        for i, day in enumerate(days):
            f = d / f"{source}_{day}.json"
            need = not f.exists() or day == today
            win = None
            if need or i + 1 < len(days):            # the day's windows are training data for the days after it
                try:
                    win = day_windows(pd.read_parquet(rec / f"{source}_{day}_bars.parquet", columns=cols), day, c)
                except Exception as e:
                    log(f"Regime: {day} skipped: {e}")
                    win = {}
            if not need:
                try:
                    rows += json.loads(f.read_text())
                except Exception:
                    need = True
            if need:
                prior = [x for dd in days[:i] for x in facts_by_day.get(dd, [])]
                if len([dd for dd in days[:i] if facts_by_day.get(dd)]) >= int(c["min_train_days"]) and win:
                    model = Model(np.array(prior), c)
                    last_model = model
                    rr = [{"sym": s, "day": day, **v} for s, v in read_day(win, model, day, c).items()]
                    f.write_text(json.dumps(rr))
                    made += 1
                    rows += rr
            if win:
                facts_by_day[day] = [w["facts"] for v in win.values() for w in v["w"]]
        out = {"made": time.time(), "source": source, **summarise(rows, c),
               "centres": last_model.centres() if last_model else None}
        (data_dir / FILE).write_text(json.dumps(out))
    if made:
        log(f"Regime: {made} day(s) read")
    return out


def windows_for(data_dir, source: str, day: str) -> dict:
    """{symbol: [[end, label, dir], ...]} of one read day (empty when not read)."""
    try:
        return {r["sym"]: r["windows"] for r in json.loads((Path(data_dir) / DIR / f"{source}_{day}.json").read_text())}
    except Exception:
        return {}


def summary(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / FILE).read_text())
    except Exception:
        return {}
