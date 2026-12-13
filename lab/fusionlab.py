"""Fusion Lab (3.35): every combination of what the app knows, tested on every recorded day, honestly.

Mandeep, 5 Dec 2026: "fusion engine ... alag alag possibility se analysis kare, alag alag posibilites ke alerts ...
trades ... alag alag combos ... jo live recorded day hai us par replay karke ... saraa data ek tab mein", then "jo humne
transcript upload ki hai uska kaam", "ek ai lagana chahiye jo naye combs design kare" and "saare combinations note bhi
karna ... har month jaise jaise data badha hota jaaye ... starting se lekar latest tak sab fusions test kar sakein ...
pura ecosystem ek hi kaam ke liye: green day, profitability".

Gun (knows no strategy; reuses the Multiverse's universe and path maths, lab/multiverse.py):
  1. Universe: every directional test-bench signal of every recorded day, its at-the-money option valued minute by minute
     at the recorded bid (bought at the ask), the same as the Multiverse.
  2. Facts per signal, four families, each made the same way live (offer time) and here:
       bench   the signal's own facts (alert type, strength, Nifty / sector / breadth agreement, volume, IV ...);
       m_      the market and the stock at that minute from the recorded metrics snapshot (relative volume, IV vs
               realised, VWAP side, 5 / 15-minute move, buildup, PCR, heat, how many stocks are up, Nifty vs VWAP);
       a_      the alert's own reads when the signal was an alert (conviction model, reward:risk, quality, big-move
               chance, peers agreeing, target odds, day's high / low in, every transcript vote "x_" of the Vote Lab);
       news_   company news in the hour before (count, kind from lab/newsreact.py).
  3. Atoms: each fact above / below its training-days quartile (and each alert type); combos: every single atom, every
     pair of the strongest `pair_atoms`, and the AI's ideas (up to 3 atoms each).
  4. Each combo x delay x exit is a setup. Picked on the first `train_share` of the days only; the best `top_k` by a
     day-level lower bound are then judged on the later days they never saw, with a Bonferroni correction for top_k.
  5. Passes (and "live-ready": all atoms available at offer time) go to the paper account "Fusion pick" (shadow).
  6. Everything is kept: data/fusion.json (summary, leaderboard, per-month), data/fusion_runs.jsonl (every night).
Information and paper only: nothing here orders anything.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import math
import sqlite3
import time
from pathlib import Path

import numpy as np

from . import multiverse as MV

ROOT = Path(__file__).resolve().parents[1]
CFG_FILE = ROOT / "rules" / "fusion.json"
OUT = "fusion.json"
RUNS = "fusion_runs.jsonl"
IDEAS = "fusion_ideas.json"
LIVE_FAMILIES = ("", "m_", "a_", "t_")    # facts the live offer has (news_ facts are research-only for now)
# 3.68 (Mandeep, 13 Dec 2026: "isko bhi fusion lab me daalna hai alag alag nuralinks banake quantam ke tarike se test
# karne ke liye"): the shadow tests of 3.59-3.63 as facts, each known at the signal's own minute, never later:
#   d_  day reads: the gap from the previous close (with / against the signal, size, an early big gap), the opening size
#       (from the end of the first 15 minutes), the opening door (from its 09:45 read), the last finished half hour's
#       regime, VIX/16;
#   g_  the Greek check: pass, expiry day, IV dear, IV falling, theta's share of the premium a day;
#   f_  footprint: the last closed 5-minute candle's delta with / against the signal.
# Appended after the max_atoms cut (late_atoms of their own) so the atoms of the older families stay exactly as before.
LATE_FAMILIES = ("d_", "g_", "f_")
_IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
RESEARCH_ONLY = ("news_", "q_", "rub_", "d_", "g_", "f_")   # not offered live until the live offer computes them


def cfg() -> dict:
    return json.loads(CFG_FILE.read_text())


# ------------------------------------------------------------------ fact families (one code path, live and here)
def metric_facts(rows: dict, sym: str, direction: str) -> dict:
    """rows: symbol -> metrics dict at one minute (the app's metrics, live or the recorded snapshot)."""
    sg = 1.0 if direction == "up" else -1.0
    m = rows.get(sym) or {}
    f = {}
    def num(k):
        v = m.get(k)
        return float(v) if isinstance(v, (int, float)) and v is not None and math.isfinite(float(v)) else None
    for k in ("rel_vol", "iv_hv", "pcr", "heat", "score", "iv_chg_15m"):
        v = num(k)
        if v is not None:
            f["m_" + k] = v
    for k in ("vs_vwap_pct", "ret_15m", "ret_5m", "buildup_sign", "chg_pct"):
        v = num(k)
        if v is not None:
            f["m_" + k + "_al"] = v * sg                     # with the trade's direction = positive
    if m.get("unusual") is not None:
        f["m_unusual"] = 1.0 if m.get("unusual") else 0.0
    st = [x for x in rows.values() if isinstance(x, dict) and not x.get("is_index") and x.get("chg_pct") is not None]
    if len(st) >= 20:
        f["m_breadth_al"] = (2 * sum(1 for x in st if x["chg_pct"] > 0) / len(st) - 1) * sg
        f["m_vwap_breadth_al"] = (2 * sum(1 for x in st if (x.get("vs_vwap_pct") or 0) > 0) / len(st) - 1) * sg
    n = rows.get("NIFTY") or {}
    for k in ("vs_vwap_pct", "ret_15m"):
        if isinstance(n.get(k), (int, float)):
            f[f"m_nifty_{k}_al"] = float(n[k]) * sg
    return f


def alert_facts(d: dict | None) -> dict:
    """The alert's own reads (a.data): the same keys live and in the store."""
    d = d or {}
    f = {}
    def put(k, v):
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
            f["a_" + k] = float(v)
        elif isinstance(v, bool):
            f["a_" + k] = 1.0 if v else 0.0
    put("model_p", d.get("model_p"))
    put("rr", (d.get("levels") or {}).get("rr"))
    put("quality", (d.get("quality") or {}).get("q"))
    put("bigmove", (d.get("bigmove") or {}).get("p"))
    pe = d.get("peers") or {}
    if pe.get("of"):
        put("peers_agree", pe.get("agree", 0) / pe["of"])
    rc = d.get("reach") or {}
    put("target_1h", rc.get("target_1h"))
    put("end_in", rc.get("end_in"))
    put("strict", bool(d.get("strict")))
    put("inplay", bool(d.get("inplay")))
    for k, v in (((d.get("pro") or {}).get("votes")) or {}).items():   # every transcript vote of the Vote Lab
        if str(k).startswith("x_"):
            vv = v.get("v") if isinstance(v, dict) else v
            if isinstance(vv, (int, float, bool)):
                put("vote_" + str(k)[2:], float(vv))
    return f


def news_facts(items: list, sym: str, t: float) -> dict:
    """Company news in the hour before the signal (recorded headlines), with the newsreact kind of the latest one."""
    from . import newsreact as N
    hits = [x for x in items if sym in (x.get("syms") or []) and t - 3600 <= float(x.get("ts") or 0) <= t]
    f = {"news_n": float(len(hits))}
    if hits:
        k = N.classify(None, hits[-1].get("title"))
        if k and k != "noise":
            f["news_kind_" + k] = 1.0
    return f


def vote_facts(rows: list, direction: str, t: float, prev: dict | None = None) -> dict:
    """3.36: the Vote Lab's transcript votes (live/provotes.py: EMA videos, Ghanshyam, Aseem 51, candles) on ANY signal,
    from today's 1-minute bars [[minute_epoch, o, h, l, c, v], ...] closed before t, made into 5-minute bars, and
    yesterday's {"h","l","c"}. Today's bars only (no earlier days), so the Lab and the live account compute the same
    thing; votes that need a breakout level (gh_pause, gh_3touch, as_retest) are left out. Facts "v_<vote>"."""
    from live import provotes as PV
    from lab.rider import atr as _atr
    if rows is None or len(rows) == 0:
        return {}
    a = np.asarray([r[:6] for r in rows if float(r[0]) + 60 <= t], float)
    if len(a) < 10:
        return {}
    slot = (a[:, 0] // 300).astype(np.int64)
    last = int(t // 300)                                    # only 5-minute bars already closed at t
    keep = slot < last
    a, slot = a[keep], slot[keep]
    if len(a) < 10:
        return {}
    cut = np.r_[0, np.flatnonzero(np.diff(slot)) + 1]
    ends = np.r_[cut[1:], len(a)]
    b = {"o": a[cut, 1], "h": np.maximum.reduceat(a[:, 2], cut), "l": np.minimum.reduceat(a[:, 3], cut),
         "c": a[ends - 1, 4], "v": np.add.reduceat(a[:, 5], cut)}
    if len(b["c"]) < 2:
        return {}
    at = _atr(b["h"], b["l"], b["c"])
    v = PV.compute(b, 1 if direction == "up" else -1, None, at, prev, None)
    return {"v_" + k: float(x) for k, x in v.items() if not k.startswith("_")}


def day_read_facts(data_dir, day: str, source: str):
    """3.68: facts_at(sym, t, d) -> the d_ and f_ facts known at time t for a signal in direction d (+1 / -1).
    Every read comes from the same gun pieces the shadow tests use (live/openfacts, doors, regime, effort)."""
    from live import doors as _dr, effort as _ef, exitshadow as _xs, openfacts as _of, regime as _rg, session as _ss
    oc = _of.cfg()
    t0 = _ss.bounds(day)[0]
    t_first = t0 + 60 * int(oc["first_min"])
    try:
        x = json.loads((Path(data_dir) / _of.DIR / f"{source}_{day}.json").read_text())
        if x.get("v") != _of.DAY_V:
            raise ValueError("old day file")
    except Exception:
        try:
            x = _of.day_facts(data_dir, source, day, oc)
        except Exception:
            x = {}
    syms = x.get("syms") or {}
    vix = x.get("vix")
    usual = _of.usual_first15(data_dir, source, day, int(oc["lookback"]), int(oc["min_days"]))
    gw = ((_xs.cfg().get("challengers") or {}).get("gap_wait") or {})
    gap_big = float(gw.get("gap_pct", 0.6))
    hh, mm = map(int, str(gw.get("until", "09:45")).split(":"))
    early_end = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hh, mm), _IST).timestamp()
    ch, cm = map(int, str(_dr.cfg().get("check", "09:45")).split(":"))
    door_ts = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(ch, cm), _IST).timestamp()
    try:
        doors_ = _dr.reads_for(data_dir, source, day)
    except Exception:
        doors_ = {}
    regwin = _rg.windows_for(data_dir, source, day)
    try:
        deltas = _ef.candle_deltas(data_dir, day)
    except Exception:
        deltas = {}

    def at(sym: str, t: float, d: int) -> dict:
        f = {}
        s = syms.get(sym) or {}
        g = s.get("gap")
        if g is not None:
            f["d_gap_al"] = round(float(g) * d, 4)
            f["d_gap_abs"] = round(abs(float(g)), 4)
            f["d_early_gap"] = 1 if abs(float(g)) >= gap_big and t < early_end else 0
        if s.get("r15") is not None and t >= t_first and usual.get(sym):
            f["d_open_size"] = round(float(s["r15"]) / usual[sym], 3)
        if vix:
            f["d_vix16"] = round(float(vix) / 16, 3)
        rd = doors_.get(sym) or {}
        if rd.get("door") and t >= door_ts:
            tr = rd.get("read") == "trend"
            f["d_door_al"] = (1 if int(rd.get("dir") or 0) == d else -1) if tr else 0
        ws = [w for w in regwin.get(sym, []) if w[0] <= t]
        if ws:
            lab, wd = ws[-1][1], int(ws[-1][2] or 0)
            f["d_regime_al"] = (1 if wd == d else -1) if lab == "trending" else 0
            f["d_regime_dead"] = 1 if lab == "dead" else 0
        cs = [dl for st_, dl in deltas.get(sym, []) if st_ + 300 <= t]
        if cs and cs[-1]:
            f["f_delta_al"] = 1 if cs[-1] * d > 0 else -1
        return f
    return at


def greek_facts(f: dict, day: str, t: float, d: int) -> dict:
    """3.68: the Greek check (live/greekcheck.py) on a signal's own facts (days to expiry, IV / HV, the IV change)."""
    from live import greekcheck as _gk
    dte, ivhv, ivc = f.get("dte"), f.get("iv_hv"), f.get("iv_chg15")
    if dte is None and ivhv is None and ivc is None:
        return {}
    v = _gk.verdict({"dte": dte, "iv_hv": ivhv, "iv_chg": ivc})
    out = {"g_pass": int(v["pass"]), "g_expiry": int("expiry_day" in v["fails"]), "g_iv_dear": int("iv_dear" in v["fails"]),
           "g_iv_falling": int("iv_falling" in v["fails"])}
    try:
        if dte is not None and f.get("spot") and f.get("iv") and f.get("opt_px"):
            exp = (dt.date.fromisoformat(day) + dt.timedelta(days=int(dte))).isoformat()
            tp = _gk.theta_pct_bs(f["spot"], f["spot"], exp, t, f["iv"], "CE" if d > 0 else "PE", f["opt_px"])
            if tp is not None:
                out["g_theta_pct"] = tp
    except Exception:
        pass
    return out


def _day_spread(data_dir, day: str, source: str) -> float | None:
    """The day's median (ask - bid) / mid over every recorded option minute: a normal day is ~1-3%; a day far above
    that (stale or half-empty quotes) would charge every setup a spread the market never had."""
    import pandas as pd
    f = Path(data_dir) / "recordings" / f"{source}_{day}_minutes.parquet"
    try:
        m = pd.read_parquet(f, columns=["bid", "ask"])
    except Exception:
        return None
    m = m[(m["bid"] > 0) & (m["ask"] > 0)]
    if not len(m):
        return None
    return float(((m["ask"] - m["bid"]) / ((m["ask"] + m["bid"]) / 2)).median())


def _bars_of(data_dir, day: str, source: str) -> dict:
    """sym -> today's 1-minute rows from the day's recording (the same rows the live state holds)."""
    import pandas as pd
    f = Path(data_dir) / "recordings" / f"{source}_{day}_bars.parquet"
    if not f.exists():
        return {}
    df = pd.read_parquet(f, columns=["sym", "t", "o", "h", "l", "c", "v"]).sort_values(["sym", "t"])
    return {s: g[["t", "o", "h", "l", "c", "v"]].to_numpy(float) for s, g in df.groupby("sym")}


def _prev_daily(data_dir, day: str, source: str) -> dict:
    """sym -> the previous recorded session's {"h","l","c"} (only when it is within 5 calendar days)."""
    import datetime as _dt
    import pandas as pd
    rec = Path(data_dir) / "recordings"
    days = sorted(p.name[len(source) + 1: len(source) + 11] for p in rec.glob(f"{source}_*_bars.parquet"))
    prior = [d for d in days if d < day]
    if not prior or (_dt.date.fromisoformat(day) - _dt.date.fromisoformat(prior[-1])).days > 5:
        return {}
    df = pd.read_parquet(rec / f"{source}_{prior[-1]}_bars.parquet", columns=["sym", "t", "h", "l", "c"]).sort_values(["sym", "t"])
    g = df.groupby("sym")
    return {s: {"h": float(h), "l": float(l), "c": float(c)} for s, h, l, c in zip(g["h"].max().index, g["h"].max(), g["l"].min(), g["c"].last())}


# ------------------------------------------------------------------ the universe
def _alert_index(data_dir, day: str, source: str) -> dict:
    """(sym, direction, minute) -> alert data, read-only from the app's own store (same machine)."""
    p = Path(data_dir) / "live.db"
    out = {}
    if not p.exists():
        return out
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=30)
    try:
        for ts, sym, d, data in con.execute("SELECT ts, sym, direction, data FROM alerts WHERE source=? AND day=? AND "
                                            "direction IN ('up','down')", (source, day)):
            try:
                out.setdefault((sym, d, int(float(ts) // 60)), json.loads(data or "{}") or {})
            except Exception:
                continue
    finally:
        con.close()
    return out


def _metrics_by_minute(data_dir, day: str, source: str):
    import pandas as pd
    f = Path(data_dir) / "recordings" / f"{source}_{day}_metrics.parquet"
    if not f.exists():
        return None, None
    m = pd.read_parquet(f, columns=["ts", "sym", "data"])
    ts = np.array(sorted(m["ts"].unique()), float)
    by = {}
    for t, g in m.groupby("ts"):
        rows = {}
        for s, d in zip(g["sym"], g["data"]):
            try:
                rows[s] = json.loads(d) if isinstance(d, str) else d
            except Exception:
                continue
        by[float(t)] = rows
    return ts, by


def _news(data_dir, day: str, source: str) -> list:
    import pandas as pd
    f = Path(data_dir) / "recordings" / f"{source}_{day}_news.parquet"
    if not f.exists():
        return []
    try:
        n = pd.read_parquet(f)
    except Exception:
        return []
    out = []
    for r in n.to_dict("records"):
        syms = r.get("syms")
        if isinstance(syms, str):
            try:
                syms = json.loads(syms)
            except Exception:
                syms = [syms]
        out.append({"ts": r.get("ts"), "title": r.get("title"), "syms": list(syms) if syms is not None else []})
    return out


def load(data_dir, day: str, c: dict) -> dict | None:
    """One day: the Multiverse's signals and paths (at-the-money only) plus the four fact families."""
    from . import levelplay as LP
    mvc = dict(MV.cfg())
    mvc["strikes"] = {"atm": mvc["strikes"]["atm"]}
    mvc["delays"] = list(c["delays"])
    mvc["keep_ask"] = True                                  # 3.37: entries that wait need the ask path
    mvc["extra_w"] = LP.max_wait(c)
    D = MV.load_day(data_dir, day, mvc, c.get("source", "upstox"))
    if not D:
        return None
    src = c.get("source", "upstox")
    ts, by = _metrics_by_minute(data_dir, day, src)
    al = _alert_index(data_dir, day, src)
    news = _news(data_dir, day, src)
    from live import moments as _mo                         # 3.35 moment record ("t_" facts), from the day it exists
    mo = _mo.read(data_dir, src, day)
    try:                                                    # 3.36 transcript votes from the recorded 1-minute bars
        bars, prev = _bars_of(data_dir, day, src), _prev_daily(data_dir, day, src)
    except Exception:
        bars, prev = {}, {}
    vcache: dict = {}
    dirs = ["up" if f.get("dir", 1) > 0 else "down" for f in D["facts"]]
    for i, f in enumerate(D["facts"]):
        t = float(D["t0"][i])
        sym = str(D["sym"][i])
        if ts is not None and len(ts):
            j = int(np.searchsorted(ts, t, side="right") - 1)
            if j >= 0 and t - ts[j] <= 180:
                f.update(metric_facts(by[float(ts[j])], sym, dirs[i]))
        a = al.get((sym, dirs[i], int(t // 60))) or al.get((sym, dirs[i], int(t // 60) - 1))
        if a:
            f.update(alert_facts(a))
        f.update(news_facts(news, sym, t))
        f.update(_mo.facts_at(mo, sym, t, dirs[i]))
        if sym in bars:
            key = (sym, dirs[i], int(t // 300))
            if key not in vcache:
                try:
                    vcache[key] = vote_facts(bars[sym], dirs[i], t, prev.get(sym))
                except Exception:
                    vcache[key] = {}
            f.update(vcache[key])
    try:                                                    # 3.68: day reads, Greek check, footprint ("d_", "g_", "f_")
        dr = day_read_facts(data_dir, day, src)
        for i, f in enumerate(D["facts"]):
            d_ = 1 if dirs[i] == "up" else -1
            t = float(D["t0"][i])
            f.update(dr(str(D["sym"][i]), t, d_))
            f.update(greek_facts(f, day, t, d_))
    except Exception:
        pass
    try:                                                    # 3.44: rub-off facts ("rub_", lab/rubboff.py)
        if bars:
            from . import rubboff as _rb
            rd = _rb.Day(bars, prev)
            for i, f in enumerate(D["facts"]):
                f.update(rd.facts(str(D["sym"][i]), float(D["t0"][i]), 1.0 if dirs[i] == "up" else -1.0))
    except Exception:
        pass
    try:                                                    # 3.38: the option's own quote at the signal ("q_" facts)
        st0 = D["strikes"]["atm"]
        a0 = st0["ask"][:, 0].astype(float) if st0.get("ask") is not None else np.full(D["n"], np.nan)
        b0 = st0["bid"][:, 0].astype(float)
        sp0 = np.where((a0 > 0) & (b0 > 0) & (a0 >= b0), (a0 - b0) / ((a0 + b0) / 2) * 100, np.nan)
        for i, f in enumerate(D["facts"]):
            if np.isfinite(sp0[i]):
                f["q_spread"] = float(sp0[i])
    except Exception:
        pass
    try:                                                    # 3.37: the underlying next to the option (chart levels)
        U = LP.prepare(D, bars, prev, D["strikes"]["atm"]["bid"].shape[1]) if bars else None
    except Exception:
        U = None
    D["X"], D["V"] = LP.ways_matrix(D, LP.ways(c), U, _rates(day))
    mp = float(c.get("min_premium", 0) or 0)                # 3.42: a near-worthless option is not a trade
    if mp > 0:
        fp = D["strikes"]["atm"]["entry"][:, 0].astype(float)
        D["V"][~(fp >= mp)] = False
    try:
        D["drag"] = LP.drag(D, _rates(day))
    except Exception:
        D["drag"] = None
    D["level_ok"] = int(np.isfinite(U["lv"]["atr"]).sum()) if U is not None else 0
    D.pop("strikes", None)                                  # every way is in X / V now; the paths are not kept
    return D


# ------------------------------------------------------------------ atoms and combos
def atoms(facts: list, kinds: list, c: dict) -> list:
    """[{"name", "fact", "op", "v"} | {"name", "kind"}]: each numeric fact above its upper / below its lower training
    quartile (both sides, so 'agree' and 'against' are both tried), 0/1 facts as yes / no, each alert type.
    3.68: the late families (d_, g_, f_) come after the max_atoms cut, with their own late_atoms allowance, so the
    older families' atoms are exactly what they were."""
    if _is_frame(facts):                                     # 3.41: the 5-year facts come as columns
        keys = sorted(k for k in facts.columns if facts[k].dtype.kind in "fiu")
    else:
        keys = sorted({k for f in facts for k, v in f.items() if isinstance(v, (int, float)) and not isinstance(v, bool)})
    late = [k for k in keys if k.startswith(LATE_FAMILIES)]
    keys = [k for k in keys if not k.startswith(LATE_FAMILIES)]
    lo_q, hi_q = c["quantiles"]

    def build(ks: list) -> list:
        out = []
        for k in ks:
            if _is_frame(facts):
                x = facts[k].to_numpy(float)
                x = x[np.isfinite(x)]
            else:
                x = np.array([float(f[k]) for f in facts if isinstance(f.get(k), (int, float)) and math.isfinite(float(f[k]))])
            if len(x) < c["min_support"]:
                continue
            u = np.unique(x)
            if len(u) <= 3 and np.all(u == np.round(u)) and u.min() >= -1 and u.max() <= 1:   # 3.36: flags and votes
                if u.max() > 0:
                    out.append({"name": f"{k} yes", "fact": k, "op": ">", "v": 0.5 if u.min() >= 0 else 0.0})
                if u.min() < 0:
                    out.append({"name": f"{k} against", "fact": k, "op": "<", "v": -0.5 if u.max() <= 0 else 0.0})
                if u.min() == 0 and u.max() > 0:                # a 0/1 flag: "no" = not set
                    out.append({"name": f"{k} no", "fact": k, "op": "<", "v": 0.5})
                elif u.max() == 0 and u.min() < 0:              # a 0/-1 warning (e.g. stretched): "no" = not warned
                    out.append({"name": f"{k} no", "fact": k, "op": ">", "v": -0.5})
                continue
            if len(u) <= 2:
                out.append({"name": f"{k} yes", "fact": k, "op": ">", "v": float(u.min()) + (float(u.max()) - float(u.min())) / 2})
                continue
            lo, hi = float(np.quantile(x, lo_q)), float(np.quantile(x, hi_q))
            if hi > lo:
                out.append({"name": f"{k} high (>{hi:.3g})", "fact": k, "op": ">", "v": hi})
                out.append({"name": f"{k} low (<{lo:.3g})", "fact": k, "op": "<", "v": lo})
        return out

    out = build(keys)
    ks = {}
    for ls in kinds:
        for k in ls:
            ks[k] = ks.get(k, 0) + 1
    for k, n in sorted(ks.items(), key=lambda kv: -kv[1]):
        if n >= c["min_support"]:
            out.append({"name": f"type {MV.kind_label(k)}", "kind": k})
    out = out[: int(c.get("max_atoms", 140))] if c.get("max_atoms") is not None else out
    return out + build(late)[: int(c.get("late_atoms", 60))]


def stem(name: str) -> str:
    """'a_model_p high (>0.62)' -> 'a_model_p high': a combo written before the data names its atoms this way."""
    return str(name).split(" (", 1)[0].strip()


def _is_frame(facts) -> bool:
    return hasattr(facts, "columns") and hasattr(facts, "iloc")


def atom_mask(a: dict, facts, kinds: list) -> np.ndarray:
    if "kind" in a:
        return np.array([a["kind"] in ks for ks in kinds], bool)
    if _is_frame(facts):
        x = facts[a["fact"]].to_numpy(float) if a["fact"] in facts.columns else np.full(len(facts), np.nan)
    else:
        x = np.array([float(f.get(a["fact"])) if isinstance(f.get(a["fact"]), (int, float)) and f.get(a["fact"]) is not None
                      else np.nan for f in facts])
    m = (x > a["v"]) if a["op"] == ">" else (x < a["v"])
    return m & np.isfinite(x)


def matches(fdef: dict, kinds, facts: dict) -> bool:
    """Live: a fusion pick's atoms on one signal (the same tests as atom_mask)."""
    ks = kinds if isinstance(kinds, (list, tuple, set)) else [kinds]
    for a in fdef.get("all") or []:
        if "kind" in a:
            if a["kind"] not in ks:
                return False
            continue
        x = facts.get(a["fact"])
        if not isinstance(x, (int, float)) or x is None or not math.isfinite(float(x)):
            return False
        if not (float(x) > a["v"] if a["op"] == ">" else float(x) < a["v"]):
            return False
    return bool(fdef.get("all"))


def live_ready(fdef: dict) -> bool:
    for a in fdef.get("all") or []:
        if "kind" in a:
            continue
        if a["fact"].startswith(RESEARCH_ONLY):           # research-only until the live offer has them (rub_: 3.44; d_ g_ f_: 3.68)
            return False
    return True


# ------------------------------------------------------------------ the search
def _exits(c: dict) -> list:
    return [tuple(x) for x in c["exits"]]


def _day_results(D: dict, combos: list, c: dict, rates: dict) -> np.ndarray:
    """(combos, ways): the day's sum of net % and the trade count per combo and way (entry x exit), as (s1, n)."""
    kinds, facts = D["kinds"], D["facts"]
    cache = {}
    def mask(a):
        key = json.dumps(a, sort_keys=True)
        if key not in cache:
            cache[key] = atom_mask(a, facts, kinds)
        return cache[key]
    F = np.zeros((D["n"], len(combos)), np.float32)
    for j, cb in enumerate(combos):
        m = np.ones(D["n"], bool)
        for a in cb:
            m &= mask(a)
        F[:, j] = m
    V = D["V"].astype(np.float32)
    return F.T @ (D["X"] * V), F.T @ V


def _rates(day: str | None = None):
    try:
        from .rules import costs
        return costs(day)
    except Exception:
        return {"brokerage_per_order": 20, "exchange": 0.0003503, "sebi": 0.000001, "gst": 0.18, "stamp_buy": 0.00003,
                "stt_sell": 0.001}


def _lcb(day_avgs: np.ndarray, z: float) -> tuple:
    """Day-level mean of the day's average a trade, its lower bound (every day counts once)."""
    k = len(day_avgs)
    if k < 2:
        return (float(day_avgs.mean()) if k else 0.0), -1e9
    m = float(day_avgs.mean())
    sd = float(day_avgs.std(ddof=1))
    return m, m - z * sd / math.sqrt(k)


def combo_words(cb: list) -> str:
    return " + ".join(a["name"] for a in cb) if cb else "every signal"


def setup_words(delay: int, ex) -> str:
    return f"at-the-money, {'at once' if not delay else f'{delay} min later'}, {MV.exit_words(ex)}"


def run(data_dir, log=print, should_stop=lambda: False, days: list | None = None, c: dict | None = None,
        ideas: list | None = None, loader=None, out: str | None = None, runs: str | None = None) -> dict:
    """loader(day) -> the day's signals (default: the recorded day, load()); out / runs: the result files (3.41; the
    5-year Fusion that wrote its own is cut in 3.47)."""
    c = c or cfg()
    out, runs_f = out or OUT, runs or RUNS
    _sv = lambda r: _save(data_dir, r, out=out)
    idea_list = ideas if ideas is not None else load_ideas(data_dir)
    c = with_ai_ways(c, idea_list)                          # 3.38: the AI's entry / exit scenarios join the ways
    t0 = time.time()
    days = days or MV.days_available(data_dir, c.get("source", "upstox"))
    if len(days) < int(c.get("min_days", 8)):
        return _sv({"ok": False, "why": f"{len(days)} recorded days (needs {c.get('min_days', 8)})", "as_of": time.time()})
    bad = []                                                # 3.36: a day whose recorded option quotes look broken
    lim = c.get("max_day_spread")
    if lim and loader is None:
        ok_days = []
        for d in days:
            sp = _day_spread(data_dir, d, c.get("source", "upstox"))
            (bad.append({"day": d, "spread": round(sp, 4)}) if sp is not None and sp > float(lim) else ok_days.append(d))
        days = ok_days
        if len(days) < int(c.get("min_days", 8)):
            return _sv({"ok": False, "why": f"{len(days)} usable recorded days (needs {c.get('min_days', 8)})",
                                    "bad_days": bad, "as_of": time.time()})
    n_train = max(2, int(round(len(days) * float(c["train_share"]))))
    train_days, test_days = days[:n_train], days[n_train:]
    # pass 1: atoms from the training days' facts only
    loaded = {}
    facts_tr, kinds_tr = [], []
    load_day = loader or (lambda d: load(data_dir, d, c))
    for i, d in enumerate(days):
        if should_stop():
            break
        log(f"fusion: reading day {i + 1} / {len(days)} ({d})")
        try:
            D = load_day(d)
        except Exception as e:
            log(f"fusion: {d} skipped ({str(e)[:80]})")
            D = None
        if D:
            loaded[d] = D
            if d in train_days:
                facts_tr.append(D["facts"]) if _is_frame(D["facts"]) else facts_tr.extend(D["facts"])
                kinds_tr += D["kinds"]
    if facts_tr and _is_frame(facts_tr[0]):
        import pandas as pd
        facts_tr = pd.concat(facts_tr, ignore_index=True)
    if not len(facts_tr):
        return _sv({"ok": False, "why": "no signals on the training days", "as_of": time.time()})
    A = atoms(facts_tr, kinds_tr, c)
    # single-atom screen on training days -> the strongest atoms are paired
    from . import levelplay as LP
    WAYS = LP.ways(c)
    E = len(WAYS)
    single = [[a] for a in A]
    tr_s1 = np.zeros((len(single), E))
    tr_n = np.zeros((len(single), E))
    for d in train_days:
        if d in loaded:
            s1, n = _day_results(loaded[d], single, c, _rates(d))
            tr_s1 += s1
            tr_n += n
    avg = np.where(tr_n > 0, tr_s1 / np.maximum(tr_n, 1), -1e9)
    order = np.argsort(-avg.max(axis=1))
    strong = [A[i] for i in order[: int(c["pair_atoms"])]]
    combos = [[]] + single + [[a, b] for a, b in itertools.combinations(strong, 2)
                       if not ("kind" in a and "kind" in b) and a.get("fact") != b.get("fact")]
    names = {json.dumps(cb, sort_keys=True) for cb in combos}
    ai_n = 0
    for idea in idea_list:
        cb = idea_atoms(idea, A)
        if cb and json.dumps(cb, sort_keys=True) not in names:
            combos.append(cb)
            names.add(json.dumps(cb, sort_keys=True))
            ai_n += 1
    is_ai = np.array([False] * (len(combos) - ai_n) + [True] * ai_n)
    seeds = seed_combos(c, atoms(facts_tr, kinds_tr, {**c, "max_atoms": None}))
    seed_idx = {}
    for sd in seeds:
        if sd["combo"]:
            key = json.dumps(sd["combo"], sort_keys=True)
            if key not in names:
                combos.append(sd["combo"])
                names.add(key)
                is_ai = np.append(is_ai, False)
            seed_idx[sd["id"]] = [json.dumps(cb, sort_keys=True) for cb in combos].index(key)
    log(f"fusion: {len(A)} atoms, {len(combos):,} combos ({ai_n} from the AI) x {E} ways on {len(loaded)} days")
    # day-level results for every combo x way
    K = len(combos)
    per_day = {}
    for i, d in enumerate(days):
        if should_stop():
            break
        if d not in loaded:
            continue
        if i % 3 == 0:
            log(f"fusion: testing day {i + 1} / {len(days)}")
        s1, n = _day_results(loaded[d], combos, c, _rates(d))
        per_day[d] = (s1.astype(np.float32), n.astype(np.float32))
    import warnings
    warnings.filterwarnings("ignore", message="Mean of empty slice")
    warnings.filterwarnings("ignore", message="Degrees of freedom")

    def stats(ds):
        avgs = [np.where(per_day[d][1] > 0, per_day[d][0] / np.maximum(per_day[d][1], 1), np.nan) for d in ds if d in per_day]
        if not avgs:
            return None
        Y = np.stack(avgs)                                 # (days, K, E): the day's average net % a trade
        N = np.stack([per_day[d][1] for d in ds if d in per_day])
        days_with = np.isfinite(Y).sum(axis=0)
        mean = np.nanmean(np.where(np.isfinite(Y), Y, np.nan), axis=0)
        sd = np.nanstd(np.where(np.isfinite(Y), Y, np.nan), axis=0, ddof=1)
        lcb = mean - float(c["z"]) * sd / np.sqrt(np.maximum(days_with, 1))
        return {"mean": np.nan_to_num(mean, nan=-1e9), "lcb": np.where(days_with >= 2, np.nan_to_num(lcb, nan=-1e9), -1e9),
                "days": days_with, "trades": N.sum(axis=0), "green": (np.nan_to_num(Y, nan=0) > 0).sum(axis=0)}
    tr = stats(train_days)
    te = stats(test_days)
    ok = (tr["trades"] >= c["min_train_trades"]) & (tr["days"] >= c["min_train_days"])
    score = np.where(ok, tr["lcb"], -1e9)
    flat = np.argsort(-score, axis=None)[: int(c["top_k"])]
    rows = []
    for idx in flat:
        k, e = np.unravel_index(idx, score.shape)
        if score[k, e] <= -1e8:
            continue
        w = WAYS[e]
        delay, ex = w["delay"], w["exit"]
        r = {"combo": combos[k], "words": combo_words(combos[k]), "how": w["words"], "delay": delay, "exit": list(ex),
             "entry": w["entry"], "exit_kind": w["exit_kind"], "ai_way": bool(w.get("ai")),
             "ai": bool(is_ai[k]), "train": {"days": int(tr["days"][k, e]), "trades": int(tr["trades"][k, e]),
                                            "avg": round(float(tr["mean"][k, e]), 2), "lcb": round(float(tr["lcb"][k, e]), 2),
                                            "green_days": int(tr["green"][k, e])}}
        if te is not None:
            tk = te["days"][k, e]
            m = float(te["mean"][k, e]) if tk else None
            ys = [per_day[d][0][k, e] / per_day[d][1][k, e] for d in test_days if d in per_day and per_day[d][1][k, e] > 0]
            p = _p_one_sided(np.array(ys)) if len(ys) >= 2 else 1.0
            r["test"] = {"days": int(tk), "trades": int(te["trades"][k, e]), "avg": round(m, 2) if m is not None and m > -1e8 else None,
                         "green_days": int(te["green"][k, e]), "p": round(min(1.0, p * len(flat)), 4)}
            r["pass"] = bool(m is not None and m > 0 and r["test"]["p"] < 0.05 and tk >= 3)
        else:
            r["test"], r["pass"] = None, False
        r["live_ready"] = bool(combos[k]) and live_ready({"all": combos[k]}) and w["live"]
        r["by_day"] = {d: (round(float(per_day[d][0][k, e] / per_day[d][1][k, e]), 2), int(per_day[d][1][k, e]))
                       for d in days if d in per_day and per_day[d][1][k, e] > 0}
        rows.append(r)
    passes = [r for r in rows if r["pass"]]
    ai_rows = [r for r in rows if r["ai"]]
    seed_rows = _judge_seeds(seeds, seed_idx, tr, te, per_day, days, test_days, c, WAYS)
    ways_table = {"ways": [{"entry": w["entry"], "exit": w["exit"], "exit_kind": w["exit_kind"], "live": w["live"], "ai": bool(w.get("ai")),
                            "entry_words": LP.entry_words(w["entry"]), "exit_words": LP.exit_words(w["exit_kind"], w["exit"])}
                           for w in WAYS]}
    def _cell(k, e):
        f = lambda st: (round(float(st["mean"][k, e]), 2) if st is not None and st["days"][k, e] else None)
        return {"train": f(tr), "test": f(te), "train_trades": int(tr["trades"][k, e]),
                "test_trades": int(te["trades"][k, e]) if te is not None else 0}
    ways_table["every signal"] = [_cell(0, e) for e in range(E)]
    picks = [{"filter": {"all": r["combo"]}, "words": r["words"], "how": r["how"], "strike": "atm", "delay": r["delay"],
              "exit": r["exit"]} for r in passes if r["live_ready"]]
    have = {json.dumps(p["filter"], sort_keys=True) for p in picks}
    picks += [{"filter": {"all": r["combo"]}, "words": r["words"], "how": r["how"], "strike": "atm", "delay": r["delay"],
               "exit": r["exit"], "seed": r["id"]} for r in seed_rows
              if r.get("pass") and r.get("live_ready") and json.dumps({"all": r["combo"]}, sort_keys=True) not in have]
    picks = picks[: int(c["live_picks"])]
    res = {"ok": True, "as_of": time.time(), "secs": round(time.time() - t0), "days": days, "train_days": train_days,
           "test_days": test_days, "signals": int(sum(D["n"] for D in loaded.values())), "atoms": len(A), "combos": K,
           "ways": E, "setups": int(K * E), "ai_combos": ai_n, "top": rows, "seeds": seed_rows, "bad_days": bad, "ways_table": ways_table,
           "level_signals": int(sum(D.get("level_ok", 0) for D in loaded.values())),
           "drag": _drag_avg([loaded[d].get("drag") for d in days if d in loaded]), "atom_names": [a["name"] for a in A], "passes": len(passes), "live_picks": picks,
           "ai_ways": {"entries": len(c.get("ai_entries") or []), "exits": len(c.get("ai_exits") or []),
                       "in_top": sum(1 for r in rows if r.get("ai_way")), "passed": sum(1 for r in rows if r.get("ai_way") and r["pass"])},
           "ai_record": {"in_top": len(ai_rows), "passed": sum(1 for r in ai_rows if r["pass"]),
                         "grid_in_top": len(rows) - len(ai_rows), "grid_passed": len(passes) - sum(1 for r in ai_rows if r["pass"])},
           "families": _families(A),
           "note": "Picked on the training days only; the top ones judged on later days they never saw (Bonferroni for "
                   "how many were judged). Every day counts once. Paper only."}
    _sv(res)
    try:
        with open(Path(data_dir) / runs_f, "a") as fh:
            fh.write(json.dumps({k: res[k] for k in ("as_of", "signals", "atoms", "combos", "setups", "passes", "ai_combos")}
                                | {"days": len(days), "best": rows[0]["words"] + " | " + rows[0]["how"] if rows else None}) + "\n")
    except Exception:
        pass
    log(f"fusion: {K * E:,} setups on {len(days)} days; {len(passes)} passed on the unseen days")
    return res


def _drag_avg(xs: list) -> dict | None:
    """Every day counts once: the average over days of each day's average signal (60 minutes, bought now)."""
    xs = [x for x in xs if x]
    if not xs:
        return None
    m = lambda k: round(float(np.mean([x[k] for x in xs])), 2)
    return {"days": len(xs), "mid": m("mid"), "spread": round(m("bidask") - m("mid"), 2), "fees": round(m("net") - m("bidask"), 2),
            "net": m("net"), "lot_value": round(float(np.median([x["lot_value"] for x in xs])))}


def _judge_seeds(seeds, seed_idx, tr, te, per_day, days, test_days, c, WAYS) -> list:
    """Each hand-written combo is judged once, on its own written-down way (or, without one, the best way on the
    training days); its unseen-day p is multiplied by how many seeds were judged (Bonferroni)."""
    out = []
    judged = sum(1 for sd in seeds if sd["id"] in seed_idx)
    for sd in seeds:
        r = {"id": sd["id"], "name": sd["name"], "why": sd["why"], "atoms": sd["atoms"], "how": sd["how"]}
        if sd["id"] not in seed_idx:
            r.update(status="waiting", note="not on enough training signals yet: " + ", ".join(sd["missing"]))
            out.append(r)
            continue
        k = seed_idx[sd["id"]]
        e = sd["way"] if sd["way"] is not None else int(np.argmax(tr["lcb"][k]))
        w = WAYS[e]
        r.update(combo=sd["combo"], words=combo_words(sd["combo"]), how=w["words"], delay=w["delay"], exit=list(w["exit"]),
                 entry=w["entry"], live_ready=live_ready({"all": sd["combo"]}) and w["live"],
                 train={"days": int(tr["days"][k, e]), "trades": int(tr["trades"][k, e]),
                        "avg": round(float(tr["mean"][k, e]), 2) if tr["days"][k, e] else None,
                        "green_days": int(tr["green"][k, e])},
                 by_day={d: (round(float(per_day[d][0][k, e] / per_day[d][1][k, e]), 2), int(per_day[d][1][k, e]))
                         for d in days if d in per_day and per_day[d][1][k, e] > 0})
        ys = [per_day[d][0][k, e] / per_day[d][1][k, e] for d in test_days if d in per_day and per_day[d][1][k, e] > 0]
        if te is not None and ys:
            p = _p_one_sided(np.array(ys)) if len(ys) >= 2 else 1.0
            m = float(np.mean(ys))
            r["test"] = {"days": len(ys), "trades": int(te["trades"][k, e]), "avg": round(m, 2),
                         "green_days": int(sum(1 for y in ys if y > 0)), "p": round(min(1.0, p * max(judged, 1)), 4)}
            r["pass"] = bool(m > 0 and r["test"]["p"] < 0.05 and len(ys) >= 3)
            r["status"] = "passed" if r["pass"] else ("not proven" if m > 0 else "failed")
        else:
            r["test"], r["pass"], r["status"] = None, False, "waiting"
            r["note"] = "no trades on the unseen days yet"
        out.append(r)
    return out


def _families(A: list) -> dict:
    out = {"alert types": 0, "signal facts": 0, "market / chart (m_)": 0, "alert reads (a_)": 0, "transcript votes": 0, "news": 0,
           "moment record (t_)": 0}
    for a in A:
        f = a.get("fact") or ""
        if "kind" in a:
            out["alert types"] += 1
        elif f.startswith("a_vote_") or f.startswith("v_"):
            out["transcript votes"] += 1
        elif f.startswith("a_"):
            out["alert reads (a_)"] += 1
        elif f.startswith("m_"):
            out["market / chart (m_)"] += 1
        elif f.startswith("news_"):
            out["news"] += 1
        elif f.startswith("t_"):
            out["moment record (t_)"] += 1
        elif f.startswith("q_"):
            out["option quote (q_)"] = out.get("option quote (q_)", 0) + 1
        elif f.startswith("d_"):                                  # 3.68
            out["day reads (d_)"] = out.get("day reads (d_)", 0) + 1
        elif f.startswith("g_"):
            out["Greek check (g_)"] = out.get("Greek check (g_)", 0) + 1
        elif f.startswith("f_"):
            out["footprint (f_)"] = out.get("footprint (f_)", 0) + 1
        else:
            out["signal facts"] += 1
    return out


def _p_one_sided(x: np.ndarray) -> float:
    """P(mean <= 0) from the day averages (t approximation)."""
    k = len(x)
    if k < 2:
        return 1.0
    sd = float(x.std(ddof=1))
    if sd <= 0:
        return 0.0 if x.mean() > 0 else 1.0
    t = float(x.mean()) / (sd / math.sqrt(k))
    return 0.5 * math.erfc(t / math.sqrt(2))


# ------------------------------------------------------------------ the AI designer
def load_ideas(data_dir) -> list:
    try:
        return (json.loads((Path(data_dir) / IDEAS).read_text()) or {}).get("ideas") or []
    except Exception:
        return []


def idea_atoms(idea: dict, A: list) -> list | None:
    """An AI idea names 2-3 atoms by name (with or without the threshold); unknown names drop the idea."""
    by = {a["name"]: a for a in A}
    by_stem = {}
    for a in A:
        by_stem.setdefault(stem(a["name"]), a)
    cb = [by.get(n) or by_stem.get(stem(n)) for n in idea.get("atoms") or []]
    cb = [a for a in cb if a]
    return cb if 2 <= len(cb) <= 3 and len(cb) == len(idea.get("atoms") or []) else None


def seed_combos(c: dict, A_all: list) -> list:
    """3.36: hand-written combos (rules/fusion.json "seeds"), written down before any result: their atoms (by stem;
    the threshold comes from the training days like every other atom), their one exit and entry delay. A seed whose
    fact is not on enough training signals yet is kept as 'waiting for data', never dropped."""
    import re
    by_stem = {}
    for a in A_all:
        by_stem.setdefault(stem(a["name"]), a)
    known = {a.get("fact") for a in A_all if a.get("fact")}

    def one(n):                                   # "a_model_p high" (training quartile) or "a_model_p > 50" (written)
        m = re.match(r"^\s*([A-Za-z0-9_]+)\s*([<>])\s*(-?[0-9.]+)\s*$", str(n))
        if m:
            return {"name": f"{m[1]} {m[2]} {m[3]}", "fact": m[1], "op": m[2], "v": float(m[3])} if m[1] in known else None
        return by_stem.get(stem(n))
    from . import levelplay as LP
    WAYS = LP.ways(c)
    out = []
    for sd in c.get("seeds") or []:
        if not sd.get("on", True):
            continue
        cb = [one(n) for n in sd.get("atoms") or []]
        miss = [n for n, a in zip(sd.get("atoms") or [], cb) if a is None]
        ex = list(sd.get("exit") or ())
        en = list(sd.get("entry") or (["now"] if int(sd.get("delay", 0)) == 0 else ["late", int(sd.get("delay", 0))]))
        way = next((i for i, w in enumerate(WAYS) if w["entry"] == en and list(w["exit"]) == ex), None)
        out.append({"id": sd.get("id"), "name": sd.get("name"), "why": sd.get("why"), "atoms": list(sd.get("atoms") or []),
                    "combo": None if miss else cb, "missing": miss, "way": way,
                    "how": WAYS[way]["words"] if way is not None else f"best of the {len(WAYS)} ways on the training days"})
    return out


def with_ai_ways(c: dict, ideas: list) -> dict:
    """3.38: the AI's scenarios (an entry and / or an exit in the grammar of lab/levelplay.py) added to the ways tested
    (the newest valid ones, at most c["ai_ways"] new entries and as many new exits); a scenario outside the grammar is
    never run. Marked so the page and the record can tell the AI's ways from the written ones."""
    from . import levelplay as LP
    c = dict(c)
    ents = [list(e) for e in (c.get("entries") or [["now"] if int(d) == 0 else ["late", int(d)] for d in c["delays"]])]
    prem, lev = [list(x) for x in c["exits"]], [list(x) for x in c.get("level_exits") or []]
    lad = [list(x) for x in c.get("ladder_exits") or []]                     # 3.44
    cap = int(c.get("ai_ways", 5))
    ai_e, ai_x = [], []
    for idea in reversed(ideas or []):
        en, ex = idea.get("entry"), idea.get("exit")
        if en is not None and LP.valid_entry(en) and en not in ents and en not in ai_e and len(ai_e) < cap:
            ai_e.append(list(en))
        kind = LP.valid_exit(ex) if ex is not None else None
        if kind and ex not in prem and ex not in lev and ex not in lad and ex not in ai_x and len(ai_x) < cap:
            ai_x.append(list(ex))
    c["entries"] = ents + ai_e
    c["exits"] = prem + [x for x in ai_x if LP.valid_exit(x) == "prem"]
    c["level_exits"] = lev + [x for x in ai_x if LP.valid_exit(x) == "level"]
    c["ladder_exits"] = lad + [x for x in ai_x if LP.valid_exit(x) == "ladder"]
    c["ai_entries"], c["ai_exits"] = ai_e, ai_x
    return c


def ask_ideas(data_dir, ai, n: int | None = None, log=print) -> dict:
    """Claude sees the training days' summary only (never the later days) and proposes new 2-3 atom combos with a
    reason. Kept in data/fusion_ideas.json; tested in the next run like every other combo."""
    c = cfg()
    v = view(data_dir)
    if not v.get("ok"):
        return {"queued": 0, "why": "no Fusion Lab run yet"}
    atoms_list = [r["words"] for r in v.get("top") or []][:15]
    singles = [r for r in v.get("top") or [] if len(r["combo"]) == 1][:10]
    names = list(v.get("atom_names") or sorted({a["name"] for r in v.get("top") or [] for a in r["combo"]}))
    prompt = ("You design option-buying filters for an Indian F&O paper-trading research tool. Facts are yes/no atoms on "
              "each signal. Here are the strongest setups on the TRAINING days only (net % a trade after costs, day "
              "lower bound):\n" + "\n".join(f"- {r['words']} | {r['how']} | train avg {r['train']['avg']}%, "
              f"lcb {r['train']['lcb']}, {r['train']['days']} days" for r in (v.get("top") or [])[:15]) +
              "\nAtom names you may use (exactly as written): " + "; ".join(names[:160]) +
              f"\nPropose {n or c['ai_ideas']} NEW combinations of 2 or 3 atoms not listed above, each with a one-line market "
              "reason (why it should help a buyer)." + _scenario_prompt(v, c) +
              "\nAnswer only JSON: {\"ideas\": [{\"atoms\": [..], \"why\": \"..\"}], \"scenarios\": [{\"entry\": [..], "
              "\"exit\": [..], \"atoms\": [optional 2-3 atoms], \"why\": \"..\"}]}")
    from . import levelplay as LP
    try:
        txt = ai.ask(prompt, 1600, task="fusion")
        j = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
        ideas = [x for x in j.get("ideas") or [] if isinstance(x, dict) and x.get("atoms")][: int(n or c["ai_ideas"])]
        scen = []
        for x in j.get("scenarios") or []:                   # only what fits the grammar is kept
            if not isinstance(x, dict):
                continue
            en, ex = x.get("entry"), x.get("exit")
            ok_e = en is None or LP.valid_entry(en)
            ok_x = ex is None or LP.valid_exit(ex)
            if (en is not None or ex is not None) and ok_e and ok_x:
                scen.append({k: x[k] for k in ("entry", "exit", "atoms", "why") if x.get(k) is not None} | {"scenario": True})
        ideas += scen[: int(c.get("ai_scenarios", 5))]
    except Exception as e:
        return {"queued": 0, "why": f"no ideas ({str(e)[:80]})"}
    old = load_ideas(data_dir)
    keep = (old + [{**x, "at": time.time()} for x in ideas])[-60:]
    p = Path(data_dir) / IDEAS
    p.write_text(json.dumps({"ideas": keep}, default=str))
    return {"queued": len(ideas)}


def _scenario_prompt(v: dict, c: dict) -> str:
    """The entry / exit grammar and how each way did on the TRAINING days only (every signal)."""
    from . import levelplay as LP
    wt = v.get("ways_table") or {}
    rows = [(w, cell.get("train")) for w, cell in zip(wt.get("ways") or [], wt.get("every signal") or [])
            if cell.get("train") is not None]
    rows.sort(key=lambda x: -x[1])
    show = rows[:8] + rows[-4:] if len(rows) > 12 else rows
    lines = "\n".join(f"- entry {json.dumps(w['entry'])} exit {json.dumps(w['exit'])}: train avg {t}% a signal" for w, t in show)
    kinds = ", ".join(LP.LEVEL_KINDS)
    return ("\n\nALSO design entry / exit SCENARIOS for a buyer. Ways already tested on the training days (every signal, "
            "net % a signal after spread and fees):\n" + lines +
            "\nGrammar (anything else is refused). Entries: [\"now\"]; [\"late\", 1-10 min]; [\"trail\", 1-20 % off the "
            "premium's low, 3-30 min]; [\"confirm5\"]; [\"retest\", 0-0.5 ATR, 5-30 min]; [\"level\", KIND, \"bounce\" or "
            "\"break\", 0-0.5 ATR, 5-45 min]. Exits on the premium: [\"tsh\", target 5-200 % or null, null, stop 5-60 % or "
            "null, hold 5-360 min or null]; [\"trail\", start 5-100 %, keep 0.2-0.9, stop 5-60 % or null, hold or null]. "
            "Exits on the chart: [STOP, TARGET, TRAIL, hold or null] with STOP one of sigbar, swing, vwap, atr1, lvl:KIND or "
            "null; TARGET next, 2R, lvl:KIND or null; TRAIL structure, chand:1-5 or null. Exit ladders: [\"ladder\", "
            "stop 5-60 % or null, [[start 3-200 %, keep 0.2-0.95], ... 1-5 slabs, starts rising], hold or null, options "
            "from \"climax:1-6\", \"div:0.5-0.98\", \"persist:2-5\", \"half:5-200\", \"nomove:5-60\", "
            "\"chart:sigbar|swing|vwap|atr1\"]. KIND is one of: " + kinds +
            f". Propose up to {c.get('ai_scenarios', 5)} NEW scenarios (an entry, an exit, or both, optionally with 2-3 "
            "atoms), each with a one-line reason.")


def _save(data_dir, res: dict, out: str | None = None) -> dict:
    p = Path(data_dir) / (out or OUT)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    tmp.replace(p)
    return res


_C: dict = {}


def view(data_dir, out: str | None = None) -> dict:
    p = Path(data_dir) / (out or OUT)
    try:
        mt = p.stat().st_mtime
    except OSError:
        return {"ok": False, "why": "not run yet"}
    hit = _C.get(str(p))
    if hit and hit[0] == mt:
        return hit[1]
    try:
        v = json.loads(p.read_text())
    except Exception:
        v = {"ok": False, "why": "unreadable"}
    _C[str(p)] = (mt, v)
    return v


def runs(data_dir, n: int = 60, name: str | None = None) -> list:
    try:
        return [json.loads(x) for x in (Path(data_dir) / (name or RUNS)).read_text().splitlines()[-n:] if x.strip()]
    except Exception:
        return []
