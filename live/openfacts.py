"""3.63 opening facts on the recorded days (Mandeep, 13 Dec 2026, 06:23: "apne abhi ke last results ke suggestions
banao"; the third reel batch, claude/reels_1213.md).

Gun (this file): one pass over each recorded day's 1-minute bars gives, per symbol:
  - the first 15 minutes' range and the rest of the day's range (% of the open);
  - the gap from the previous session's close (the official / auction close of 3.62 when saved, else the last
    recorded 1-minute close; only when the previous session is recorded too), whether it filled the same day, how
    many minutes it took, and whether the day closed beyond its open the gap's way;
  - India VIX at the open (Nifty's day).
Three reads from those facts, all recorded only, nothing alerts or trades:
  1. Opening size: the first 15 minutes against the symbol's usual first 15 minutes (median of the recorded days
     before, walk-forward) = big / normal / small; graded on the rest of the day against its usual. The exit shadow's
     "size switch" (rules/exit_shadow.json size15) trails the whole trade on a big opening.
  2. Gap fill by gap size, every F&O stock and index (live/opengap.py keeps Nifty's own table).
  3. VIX/16: Nifty's implied one-day move = previous close x VIX / 1600 (one standard deviation); graded on the day's
     close-to-close move and range, next to the morning's expected-move forecast (data/expmove_live.json).
Bullets: rules/open_facts.json. Day files: data/open_facts/<source>_<day>.json; summary: data/open_facts.json.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path

import numpy as np

RULES = Path(__file__).resolve().parents[1] / "rules" / "open_facts.json"
DIR, FILE = "open_facts", "open_facts.json"
DAY_V = 2                     # 3.66: day files made before the one previous close (closes.prev_closes) are made again
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = {"on": True, "first_min": 15, "big_ratio": 1.25, "small_ratio": 0.8, "min_days": 3, "lookback": 20,
           "big_rest": 1.3, "gap_bins": [0.3, 0.6, 1.0], "fill_within": 60, "min_gap": 0.02,
           "vix_key": "NSE_INDEX|India VIX", "vix_sym": "NIFTY", "vix_div": 1600}
_LOCK = threading.Lock()


def cfg() -> dict:
    try:
        return {**DEFAULT, **json.loads(RULES.read_text())}
    except Exception:
        return dict(DEFAULT)


def _t915(day: str) -> float:
    from .session import bounds                # 3.66: the day's open from the calendar
    return bounds(day)[0]


def _bars(data_dir, source: str, day: str):
    import pandas as pd
    from .session import bounds
    f = Path(data_dir) / "recordings" / f"{source}_{day}_bars.parquet"
    if not f.exists():
        return None
    b = pd.read_parquet(f, columns=["sym", "t", "o", "h", "l", "c"])
    t0, t1 = bounds(day)
    return b[(b.t >= t0) & (b.t < t1) & (b.c > 0)].sort_values("t")


def _vix_open(data_dir, source: str, day: str, key: str) -> float | None:
    import pyarrow.parquet as pq
    f = Path(data_dir) / "recordings" / f"{source}_{day}_minutes.parquet"
    if not f.exists():
        return None
    try:
        m = pq.read_table(f, columns=["ts", "key", "ltp"], filters=[("key", "==", key)]).to_pandas()
    except Exception:
        return None
    m = m[(m.ts >= _t915(day)) & (m.ltp > 0)].sort_values("ts")
    return round(float(m.ltp.iloc[0]), 2) if len(m) else None


def day_facts(data_dir, source: str, day: str, c: dict | None = None) -> dict:
    """{"syms": {sym: facts}, "vix": VIX at the open, "prev": previous session (when recorded)}."""
    from . import closes as _cl
    from .session import prev_session
    c = c or cfg()
    b = _bars(data_dir, source, day)
    if b is None or not len(b):
        return {}
    prev = prev_session(dt.date.fromisoformat(day)).isoformat()
    pb = _bars(data_dir, source, prev)
    pclose, psrc = {}, {}
    if pb is not None and len(pb):                     # last resort: the previous session's last recorded 1-minute close
        for s, g in pb.groupby("sym"):
            if len(g) >= 300:
                pclose[s], psrc[s] = float(g.c.iloc[-1]), "last 1-minute close"
    for s, (px, where) in _cl.prev_closes(data_dir, source, day).items():   # 3.66: official / auction / feed first
        pclose[s], psrc[s] = px, where
    t0 = _t915(day)
    t_first = t0 + 60 * int(c["first_min"])
    out = {}
    for s, g in b.groupby("sym"):
        if len(g) < 300:
            continue
        T, H, L, C = g.t.to_numpy(float), g.h.to_numpy(float), g.l.to_numpy(float), g.c.to_numpy(float)
        o = float(g.o.iloc[0]) or float(C[0])
        first, rest = T < t_first, T >= t_first
        if not first.any() or not rest.any():
            continue
        f = {"o": round(o, 2), "c": round(float(C[-1]), 2), "h": round(float(H.max()), 2), "l": round(float(L.min()), 2),
             "r15": round((H[first].max() - L[first].min()) / o * 100, 4),
             "rest": round((H[rest].max() - L[rest].min()) / o * 100, 4)}
        pc = pclose.get(s)
        if pc:
            gap = (o / pc - 1) * 100
            f.update(pc=round(pc, 2), gap=round(gap, 4), pc_from=psrc.get(s))
            if abs(gap) >= float(c["min_gap"]):
                hit = (L <= pc) if gap > 0 else (H >= pc)
                f["filled"] = bool(hit.any())
                f["fill_min"] = round((T[np.argmax(hit)] - t0) / 60) if hit.any() else None
                f["kept"] = bool(np.sign(C[-1] - o) == np.sign(gap))
        out[s] = f
    return {"syms": out, "vix": _vix_open(data_dir, source, day, str(c["vix_key"])), "prev": prev if pclose else None, "v": DAY_V}


def _days(data_dir, source: str) -> list:
    from lab import histwin as _hw
    rec = Path(data_dir) / "recordings"
    since = _hw.since().isoformat()
    return sorted(d for d in (f.name[len(source) + 1:len(source) + 11]
                              for f in rec.glob(f"{source}_????-??-??_bars.parquet")) if d >= since) if rec.exists() else []


def size_reads(days: dict, c: dict | None = None) -> dict:
    """Walk-forward: each day's first 15 minutes against the symbol's usual (median of up to `lookback` recorded days
    before, at least `min_days`). {day: {sym: {"ratio", "size", "rest_ratio"}}}."""
    c = c or cfg()
    hist, out = {}, {}
    for day in sorted(days):
        rd = {}
        for s, f in ((days[day] or {}).get("syms") or {}).items():
            h = hist.get(s) or []
            if len(h) >= int(c["min_days"]):
                u15 = float(np.median([x[0] for x in h[-int(c["lookback"]):]]))
                ur = float(np.median([x[1] for x in h[-int(c["lookback"]):]]))
                if u15 > 0 and ur > 0:
                    ratio = f["r15"] / u15
                    size = "big" if ratio >= float(c["big_ratio"]) else "small" if ratio <= float(c["small_ratio"]) else "normal"
                    rd[s] = {"ratio": round(ratio, 3), "size": size, "rest_ratio": round(f["rest"] / ur, 3)}
            hist.setdefault(s, []).append((f["r15"], f["rest"]))
        out[day] = rd
    return out


def _gap_bin(g: float, bins: list) -> str:
    a = abs(g)
    lo = 0.0
    for b in bins:
        if a < b:
            return f"{lo:g}-{b:g}%"
        lo = b
    return f"{bins[-1]:g}%+"


def summarise(days: dict, reads: dict, data_dir=None, c: dict | None = None) -> dict:
    c = c or cfg()
    # 1. opening size
    rows = [r for d in reads.values() for r in d.values()]
    size = []
    for lab in ("big", "normal", "small"):
        g = [r for r in rows if r["size"] == lab]
        if g:
            rr = np.array([r["rest_ratio"] for r in g])
            size.append({"size": lab, "n": len(g), "rest_median": round(float(np.median(rr)), 2),
                         "big_rest_pct": round(float((rr >= float(c["big_rest"])).mean()) * 100, 1)})
    link = None
    if len(rows) >= 30:
        import pandas as pd
        link = round(float(pd.DataFrame({"a": [r["ratio"] for r in rows], "b": [r["rest_ratio"] for r in rows]})
                           .corr(method="spearman").iloc[0, 1]), 3)
    # 2. gap fill by size
    bins = [float(x) for x in c["gap_bins"]]
    labels = [_gap_bin(b - 1e-9, bins) for b in bins] + [f"{bins[-1]:g}%+"]
    gaps = {k: {"bin": k, "n": 0, "filled": 0, "within": 0, "kept": 0} for k in labels}
    for d in days.values():
        for f in ((d or {}).get("syms") or {}).values():
            if "filled" not in f:
                continue
            g = gaps[_gap_bin(f["gap"], bins)]
            g["n"] += 1
            g["filled"] += f["filled"]
            g["within"] += bool(f["filled"] and f.get("fill_min") is not None and f["fill_min"] <= int(c["fill_within"]))
            g["kept"] += f["kept"]
    gap_rows = [{"bin": g["bin"], "n": g["n"], "filled_pct": round(g["filled"] / g["n"] * 100, 1),
                 "within_pct": round(g["within"] / g["n"] * 100, 1), "kept_pct": round(g["kept"] / g["n"] * 100, 1)}
                for g in gaps.values() if g["n"]]
    # 3. VIX/16 on Nifty, next to the expected-move forecast
    em = {}
    try:
        for r in json.loads((Path(data_dir) / "expmove_live.json").read_text()) if data_dir else []:
            if r.get("sym") == c["vix_sym"] and r.get("pct"):
                em[str(r["day"])[:10]] = float(r["pct"])
    except Exception:
        pass
    vrows, ratios = [], []
    for day in sorted(days):
        d = days[day] or {}
        f = (d.get("syms") or {}).get(c["vix_sym"])
        if not f or not d.get("vix") or not f.get("pc"):
            continue
        imp = f["pc"] * float(d["vix"]) / float(c["vix_div"])
        rng, mv = f["h"] - f["l"], abs(f["c"] - f["pc"])
        row = {"day": day, "vix": d["vix"], "implied": round(imp, 1), "range": round(rng, 1), "move": round(mv, 1),
               "inside": bool(mv <= imp), "ratio": round(rng / imp, 2)}
        if len(ratios) >= int(c["min_days"]):             # the VIX range scaled by the ratio of the days before
            k = float(np.median(ratios))
            row["vix_fc"] = round(imp * k, 1)
            row["vix_err"] = round(abs(imp * k - rng) / rng * 100, 1) if rng else None
        if day in em:
            row["em_fc"] = round(em[day] / 100 * f["o"], 1)
            row["em_err"] = round(abs(row["em_fc"] - rng) / rng * 100, 1) if rng else None
        ratios.append(rng / imp)
        vrows.append(row)
    both = [r for r in vrows if r.get("vix_err") is not None and r.get("em_err") is not None]
    vix = {"days": len(vrows), "inside_pct": round(sum(r["inside"] for r in vrows) / len(vrows) * 100, 1) if vrows else None,
           "ratio_median": round(float(np.median([r["ratio"] for r in vrows])), 2) if vrows else None,
           "vix_err": round(float(np.mean([r["vix_err"] for r in vrows if r.get("vix_err") is not None])), 1)
           if any(r.get("vix_err") is not None for r in vrows) else None,
           "both_days": len(both), "both_vix_err": round(float(np.mean([r["vix_err"] for r in both])), 1) if both else None,
           "both_em_err": round(float(np.mean([r["em_err"] for r in both])), 1) if both else None,
           "rows": vrows[-15:][::-1]}
    vix["dates"] = sorted(str(r.get("day")) for r in vrows if r.get("day"))         # 3.74: which days, not only how many
    return {"days": len(days), "dates": sorted(str(d) for d in days), "size": size, "size_link": link, "size_n": len(rows),
            "gaps": gap_rows, "vix": vix,
            "big_ratio": c["big_ratio"], "small_ratio": c["small_ratio"], "big_rest": c["big_rest"],
            "fill_within": c["fill_within"]}


def build(data_dir, source: str = "upstox", log=print, today: str | None = None) -> dict:
    c = cfg()
    if not c.get("on", True):
        return {}
    data_dir = Path(data_dir)
    with _LOCK:
        d = data_dir / DIR
        d.mkdir(parents=True, exist_ok=True)
        days, made = {}, 0
        for day in _days(data_dir, source):
            f = d / f"{source}_{day}.json"
            if f.exists() and day != today:
                try:
                    x = json.loads(f.read_text())
                    if x.get("v") == DAY_V:
                        days[day] = x
                        continue
                except Exception:
                    pass
            try:
                x = day_facts(data_dir, source, day, c)
            except Exception as e:
                log(f"Opening facts: {day} skipped: {e}")
                continue
            if x:
                f.write_text(json.dumps(x))
                made += 1
                days[day] = x
        reads = size_reads(days, c)
        out = {"made": time.time(), "source": source, **summarise(days, reads, data_dir, c)}
        (d / f"{source}_reads.json").write_text(json.dumps(reads))
        (data_dir / FILE).write_text(json.dumps(out))
    if made:
        log(f"Opening facts: {made} day(s); size reads {out['size_n']}, gaps {sum(g['n'] for g in out['gaps'])}, "
            f"VIX days {out['vix']['days']}")
    return out


def vix_today(engine) -> dict:
    """3.65: today's VIX/16 for Nifty from the live feed (India VIX now x the previous close / 1600), with its record
    on the recorded days (data/open_facts.json)."""
    c = cfg()
    out = {}
    try:
        st, m = getattr(engine, "state", None), (getattr(engine, "metrics", None) or {}).get(c["vix_sym"]) or {}
        i = st.get(str(c["vix_key"])) if st else None
        vix, pc = (float(i.ltp) if i is not None and i.ltp else None), (float(m["cp"]) if m.get("cp") else None)
        if vix and pc:
            imp = pc * vix / float(c["vix_div"])
            out = {"vix": round(vix, 2), "prev_close": round(pc, 2), "implied_pts": round(imp), "implied_pct": round(imp / pc * 100, 2),
                   "lo": round(pc - imp), "hi": round(pc + imp)}
    except Exception:
        out = {}
    v = (summary(engine.data_dir) or {}).get("vix") or {}
    out.update(record={k: v.get(k) for k in ("days", "inside_pct", "ratio_median", "vix_err", "both_days", "both_vix_err", "both_em_err")},
               rows=(v.get("rows") or [])[:8])
    return out


_USUAL: dict = {}


def usual_first15(data_dir, source: str, before: str, lookback: int, min_days: int) -> dict:
    """{sym: median first-15 range %} over up to `lookback` recorded days before `before` (cached per day)."""
    from lab import histwin
    since = histwin.since().isoformat()
    key = (str(data_dir), source, before, lookback, min_days, since)
    if key in _USUAL:
        return _USUAL[key]
    d = Path(data_dir) / DIR
    days = sorted(f.stem[len(source) + 1:] for f in d.glob(f"{source}_????-??-??.json")) if d.exists() else []
    hist = {}
    for day in [x for x in days if since <= x < before][-int(lookback):]:
        try:
            for s, f in (json.loads((d / f"{source}_{day}.json").read_text()).get("syms") or {}).items():
                hist.setdefault(s, []).append(float(f["r15"]))
        except Exception:
            continue
    out = {s: float(np.median(v)) for s, v in hist.items() if len(v) >= int(min_days)}
    _USUAL.clear()
    _USUAL[key] = out
    return out


def size_today(engine, syms: list | None = None, *, at_time=None, bars=None) -> dict:
    """3.67 Day read: today's opening size live, once the first 15 minutes are over: each index's first-15 range
    against its usual (the recorded days before today). {"from": "HH:MM", "rows": [...]} or {"wait": "..."}."""
    from .session import bounds
    c = cfg()
    now = at_time or (engine.clock.now() if getattr(engine, "clock", None) else dt.datetime.now(IST))
    day = now.date().isoformat()
    t0 = bounds(day)[0]
    t_first = t0 + 60 * int(c["first_min"])
    at = dt.datetime.fromtimestamp(t_first, IST).strftime("%H:%M")
    if now.timestamp() < t_first or not getattr(engine, "charts", None):
        return {"wait": f"after {at}", "from": at}
    if syms is None:
        uni = getattr(engine, "uni", None)
        syms = [u.symbol for u in uni.indices] if uni else ["NIFTY", "BANKNIFTY"]
    usual = usual_first15(engine.data_dir, getattr(engine, "source", None) or "upstox", day, int(c["lookback"]), int(c["min_days"]))
    rows = []
    for s in syms:
        try:
            b = [r for r in (bars[s] if bars is not None else engine.charts.today_bars(s)) if t0 <= r[0] < t_first]
        except Exception:
            b = []
        if not b or not usual.get(s):
            continue
        o = float(b[0][1]) or float(b[0][4])
        r15 = (max(float(r[2]) for r in b) - min(float(r[3]) for r in b)) / o * 100
        ratio = r15 / usual[s]
        size = "big" if ratio >= float(c["big_ratio"]) else "small" if ratio <= float(c["small_ratio"]) else "normal"
        rows.append({"sym": s, "r15": round(r15, 3), "usual": round(usual[s], 3), "ratio": round(ratio, 2), "size": size})
    return {"from": at, "rows": rows}


def sizes_for(data_dir, source: str, day: str) -> dict:
    """The opening size read of every symbol on `day` (after build)."""
    try:
        return (json.loads((Path(data_dir) / DIR / f"{source}_reads.json").read_text()) or {}).get(day) or {}
    except Exception:
        return {}


def summary(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / FILE).read_text())
    except Exception:
        return {}
