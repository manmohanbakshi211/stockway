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
    mvc = dict(MV.cfg())
    mvc["strikes"] = {"atm": mvc["strikes"]["atm"]}
    mvc["delays"] = list(c["delays"])
    D = MV.load_day(data_dir, day, mvc, c.get("source", "upstox"))
    if not D:
        return None
    src = c.get("source", "upstox")
    ts, by = _metrics_by_minute(data_dir, day, src)
    al = _alert_index(data_dir, day, src)
    news = _news(data_dir, day, src)
    from live import moments as _mo                         # 3.35 moment record ("t_" facts), from the day it exists
    mo = _mo.read(data_dir, src, day)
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
    return D


# ------------------------------------------------------------------ atoms and combos
def atoms(facts: list, kinds: list, c: dict) -> list:
    """[{"name", "fact", "op", "v"} | {"name", "kind"}]: each numeric fact above its upper / below its lower training
    quartile (both sides, so 'agree' and 'against' are both tried), 0/1 facts as yes / no, each alert type."""
    keys = sorted({k for f in facts for k, v in f.items() if isinstance(v, (int, float)) and not isinstance(v, bool)})
    lo_q, hi_q = c["quantiles"]
    out = []
    for k in keys:
        x = np.array([float(f[k]) for f in facts if isinstance(f.get(k), (int, float)) and math.isfinite(float(f[k]))])
        if len(x) < c["min_support"]:
            continue
        u = np.unique(x)
        if len(u) <= 2:
            out.append({"name": f"{k} yes", "fact": k, "op": ">", "v": float(u.min()) + (float(u.max()) - float(u.min())) / 2})
            continue
        lo, hi = float(np.quantile(x, lo_q)), float(np.quantile(x, hi_q))
        if hi > lo:
            out.append({"name": f"{k} high (>{hi:.3g})", "fact": k, "op": ">", "v": hi})
            out.append({"name": f"{k} low (<{lo:.3g})", "fact": k, "op": "<", "v": lo})
    ks = {}
    for ls in kinds:
        for k in ls:
            ks[k] = ks.get(k, 0) + 1
    for k, n in sorted(ks.items(), key=lambda kv: -kv[1]):
        if n >= c["min_support"]:
            out.append({"name": f"type {MV.kind_label(k)}", "kind": k})
    return out[: int(c.get("max_atoms", 140))]


def atom_mask(a: dict, facts: list, kinds: list) -> np.ndarray:
    if "kind" in a:
        return np.array([a["kind"] in ks for ks in kinds], bool)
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
        if a["fact"].startswith("news_"):
            return False
    return True


# ------------------------------------------------------------------ the search
def _exits(c: dict) -> list:
    return [tuple(x) for x in c["exits"]]


def _day_results(D: dict, combos: list, c: dict, rates: dict) -> np.ndarray:
    """(combos, delays*exits): the day's sum of net % and the trade count per combo, as arrays (s1, n)."""
    exits = _exits(c)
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
    s1s, ns = [], []
    for di, delay in enumerate(c["delays"]):
        R, j_end, valid, lv = MV.chunk_paths(D, "atm", di, int(delay))
        X = MV.net_pct(MV.outcomes(R, j_end, exits), lv, rates)
        s1, _s2, _w, n = MV.day_sums(F, X, valid)
        s1s.append(s1)
        ns.append(np.repeat(n[:, None], len(exits), axis=1))
    return np.concatenate(s1s, axis=1), np.concatenate(ns, axis=1)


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
    return " + ".join(a["name"] for a in cb)


def setup_words(delay: int, ex) -> str:
    return f"at-the-money, {'at once' if not delay else f'{delay} min later'}, {MV.exit_words(ex)}"


def run(data_dir, log=print, should_stop=lambda: False, days: list | None = None, c: dict | None = None,
        ideas: list | None = None) -> dict:
    c = c or cfg()
    t0 = time.time()
    days = days or MV.days_available(data_dir, c.get("source", "upstox"))
    if len(days) < int(c.get("min_days", 8)):
        return _save(data_dir, {"ok": False, "why": f"{len(days)} recorded days (needs {c.get('min_days', 8)})", "as_of": time.time()})
    n_train = max(2, int(round(len(days) * float(c["train_share"]))))
    train_days, test_days = days[:n_train], days[n_train:]
    # pass 1: atoms from the training days' facts only
    loaded = {}
    facts_tr, kinds_tr = [], []
    for i, d in enumerate(days):
        if should_stop():
            break
        log(f"fusion: reading day {i + 1} / {len(days)} ({d})")
        try:
            D = load(data_dir, d, c)
        except Exception as e:
            log(f"fusion: {d} skipped ({str(e)[:80]})")
            D = None
        if D:
            loaded[d] = D
            if d in train_days:
                facts_tr += D["facts"]
                kinds_tr += D["kinds"]
    if not facts_tr:
        return _save(data_dir, {"ok": False, "why": "no signals on the training days", "as_of": time.time()})
    A = atoms(facts_tr, kinds_tr, c)
    # single-atom screen on training days -> the strongest atoms are paired
    exits = _exits(c)
    E = len(exits) * len(c["delays"])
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
    combos = single + [[a, b] for a, b in itertools.combinations(strong, 2)
                       if not ("kind" in a and "kind" in b) and a.get("fact") != b.get("fact")]
    names = {json.dumps(cb, sort_keys=True) for cb in combos}
    ai_n = 0
    for idea in ideas if ideas is not None else load_ideas(data_dir):
        cb = idea_atoms(idea, A)
        if cb and json.dumps(cb, sort_keys=True) not in names:
            combos.append(cb)
            names.add(json.dumps(cb, sort_keys=True))
            ai_n += 1
    is_ai = np.array([False] * (len(combos) - ai_n) + [True] * ai_n)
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
        delay = c["delays"][e // len(exits)]
        ex = exits[e % len(exits)]
        r = {"combo": combos[k], "words": combo_words(combos[k]), "how": setup_words(delay, ex), "delay": delay, "exit": list(ex),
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
        r["live_ready"] = live_ready({"all": combos[k]})
        r["by_day"] = {d: (round(float(per_day[d][0][k, e] / per_day[d][1][k, e]), 2), int(per_day[d][1][k, e]))
                       for d in days if d in per_day and per_day[d][1][k, e] > 0}
        rows.append(r)
    passes = [r for r in rows if r["pass"]]
    ai_rows = [r for r in rows if r["ai"]]
    picks = [{"filter": {"all": r["combo"]}, "words": r["words"], "how": r["how"], "strike": "atm", "delay": r["delay"],
              "exit": r["exit"]} for r in passes if r["live_ready"]][: int(c["live_picks"])]
    res = {"ok": True, "as_of": time.time(), "secs": round(time.time() - t0), "days": days, "train_days": train_days,
           "test_days": test_days, "signals": int(sum(D["n"] for D in loaded.values())), "atoms": len(A), "combos": K,
           "ways": E, "setups": int(K * E), "ai_combos": ai_n, "top": rows, "atom_names": [a["name"] for a in A], "passes": len(passes), "live_picks": picks,
           "ai_record": {"in_top": len(ai_rows), "passed": sum(1 for r in ai_rows if r["pass"]),
                         "grid_in_top": len(rows) - len(ai_rows), "grid_passed": len(passes) - sum(1 for r in ai_rows if r["pass"])},
           "families": _families(A),
           "note": "Picked on the training days only; the top ones judged on later days they never saw (Bonferroni for "
                   "how many were judged). Every day counts once. Paper only."}
    _save(data_dir, res)
    try:
        with open(Path(data_dir) / RUNS, "a") as fh:
            fh.write(json.dumps({k: res[k] for k in ("as_of", "signals", "atoms", "combos", "setups", "passes", "ai_combos")}
                                | {"days": len(days), "best": rows[0]["words"] + " | " + rows[0]["how"] if rows else None}) + "\n")
    except Exception:
        pass
    log(f"fusion: {K * E:,} setups on {len(days)} days; {len(passes)} passed on the unseen days")
    return res


def _families(A: list) -> dict:
    out = {"alert types": 0, "signal facts": 0, "market / chart (m_)": 0, "alert reads (a_)": 0, "transcript votes": 0, "news": 0,
           "moment record (t_)": 0}
    for a in A:
        f = a.get("fact") or ""
        if "kind" in a:
            out["alert types"] += 1
        elif f.startswith("a_vote_"):
            out["transcript votes"] += 1
        elif f.startswith("a_"):
            out["alert reads (a_)"] += 1
        elif f.startswith("m_"):
            out["market / chart (m_)"] += 1
        elif f.startswith("news_"):
            out["news"] += 1
        elif f.startswith("t_"):
            out["moment record (t_)"] += 1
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
    """An AI idea names 2-3 atoms by name; unknown names are dropped (and the idea with them)."""
    by = {a["name"]: a for a in A}
    cb = [by[n] for n in idea.get("atoms") or [] if n in by]
    return cb if 2 <= len(cb) <= 3 and len(cb) == len(idea.get("atoms") or []) else None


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
              "reason (why it should help a buyer). Answer only JSON: {\"ideas\": [{\"atoms\": [..], \"why\": \"..\"}]}")
    try:
        txt = ai.ask(prompt, 900, task="fusion")
        j = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
        ideas = [x for x in j.get("ideas") or [] if isinstance(x, dict) and x.get("atoms")][: int(n or c["ai_ideas"])]
    except Exception as e:
        return {"queued": 0, "why": f"no ideas ({str(e)[:80]})"}
    old = load_ideas(data_dir)
    keep = (old + [{**x, "at": time.time()} for x in ideas])[-60:]
    p = Path(data_dir) / IDEAS
    p.write_text(json.dumps({"ideas": keep}, default=str))
    return {"queued": len(ideas)}


def _save(data_dir, res: dict) -> dict:
    p = Path(data_dir) / OUT
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    tmp.replace(p)
    return res


_C: dict = {}


def view(data_dir) -> dict:
    p = Path(data_dir) / OUT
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


def runs(data_dir, n: int = 60) -> list:
    try:
        return [json.loads(x) for x in (Path(data_dir) / RUNS).read_text().splitlines()[-n:] if x.strip()]
    except Exception:
        return []
