"""3.22 Decision score (gun): one number per alert, with its reasons.

Mandeep, 2 Dec 2026 (plan step 3, "go with flow"): ten judges look at every alert (strength, Focus, risk check, strict,
quality, situation, Pro votes, Trend Rider, day type, Disha) and every paper account picks its own few, so "take it or
not?" has no one answer. The decision score starts from the alert quality score (3.19: how this alert type, on an index
or a stock, at this time of day, did before) and adds what each other judge has been worth ON TOP of it, learned from
the graded record:

  risk     the risk check's verdict (PASS / BLOCK)
  regime   the market at that moment (trend with / against the alert, range, quiet, opening, volatile), per alert type
  daytype  the day-type model's call for the day so far (trend / range / quiet), per alert type
  disha    the Disha direction read: agrees / against the alert, strongly or not, or no read yet

Each judge's worth = the average, over days, of what was left over (the alert's option 60 minutes later minus its
quality score), shrunk toward zero by `shrink` days (a judge with a few days of record is worth ~0: alerts of one day
move together, so they count as one) and fitted one after another twice (backfitting) so two
judges saying the same thing are not counted twice. Learned once a day from the days before today only (read-only).
Score = quality + every judge's part; the parts are the reasons shown with the alert.

Challenger only: nothing trades or goes to Telegram on it. Every day after the close it is re-checked walk-forward
against the quality score alone on the same number of alerts (data/decision_check.json, Trials scoreboard). Before
release (12 days, 12 Nov to 2 Dec) it LOST: +1.02% vs +1.40% (the other judges add nothing the quality score doesn't
already have, and Disha / day type have only a few live days). It is re-checked as their record grows; it replaces the
quality score only if it wins there, on Mandeep's say-so. Bullets: rules/decision.json.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

from . import quality as QL
from .clock import IST

RULES = Path(__file__).resolve().parents[1] / "rules" / "decision.json"
DEFAULTS = {"factors": ["risk", "regime", "daytype", "disha"], "shrink": 5.0, "passes": 2, "min_score": 2.0,
            "disha_strong": 10.0, "valid_from": None}
INDEX_OF = {"BANKNIFTY": "BANKNIFTY"}            # other symbols read the Nifty's day type / Disha


def cfg() -> dict:
    try:
        c = json.loads(RULES.read_text())
    except Exception:
        c = {}
    return {**DEFAULTS, **{k: v for k, v in c.items() if k in DEFAULTS}}


# ------------------------------------------------------------------ each judge's category for an alert
def _sign(direction) -> int:
    return 1 if direction == "up" else -1


def regime_cat(label, direction) -> str:
    lab = str(label or "none")
    if lab.startswith("Trend up"):
        return "trend with the alert" if direction == "up" else "trend against the alert"
    if lab.startswith("Trend down"):
        return "trend with the alert" if direction == "down" else "trend against the alert"
    return lab


def daytype_call(probs) -> str:
    pr = {k: v for k, v in (probs or {}).items() if v is not None}
    return max(pr, key=pr.get) if pr else "no read yet"


def disha_cat(p_up, direction, strong: float = 10.0) -> str:
    if p_up is None:
        return "no read yet"
    a = (float(p_up) - 50) * _sign(direction)
    if a >= strong:
        return "agrees strongly"
    if a > 0:
        return "agrees"
    if a > -strong:
        return "against"
    return "against strongly"


def paths(kind, direction, risk, regime, dt_probs, ds_p_up, c: dict | None = None) -> dict:
    """{judge: (category, finer category...)}: the keys each judge's worth is looked up by (coarse first)."""
    c = c or cfg()
    out = {"risk": (str(risk or "none"),),
           "regime": (regime_cat(regime, direction), str(kind)),
           "daytype": (daytype_call(dt_probs), str(kind)),
           "disha": (disha_cat(ds_p_up, direction, float(c["disha_strong"])),)}
    return {f: out[f] for f in c["factors"] if f in out}


# ------------------------------------------------------------------ fit / score
def _key(p) -> str:
    return "|".join(p)


def fit_factor(rows_paths, resid, days) -> dict:
    """Per category level and day: {"a": {day: [sum, n]}, "a|b": {...}}. Alerts of one day move together (one market),
    so a judge's worth is counted in days, not alerts."""
    s: dict = {}
    for p, r, d in zip(rows_paths, resid, days):
        for lvl in range(1, len(p) + 1):
            a = s.setdefault(_key(p[:lvl]), {}).setdefault(d, [0.0, 0])
            a[0] += r
            a[1] += 1
    return s


def _day_means(cell: dict, minus: dict | None = None) -> list:
    out = []
    for d, (sm, n) in (cell or {}).items():
        if minus and d in minus:
            sm, n = sm - minus[d][0], n - minus[d][1]
        if n > 0:
            out.append(sm / n)
    return out


def effect(s: dict, p, k: float) -> float:
    """A judge's worth for a category path, from its days' average leftovers: level 1 shrunk to 0 (k days of nothing);
    each finer level leans on the rest of its parent (the parent's other members, shrunk to the parent's prior)."""
    top = _day_means(s.get(_key(p[:1])))
    est = sum(top) / (len(top) + k)
    prior = est
    for lvl in range(2, len(p) + 1):
        par, ch = s.get(_key(p[:lvl - 1])) or {}, s.get(_key(p[:lvl])) or {}
        rest = _day_means(par, ch)
        rest_est = (sum(rest) + k * prior) / (len(rest) + k)
        cm = _day_means(ch)
        est = (sum(cm) + k * rest_est) / (len(cm) + k)
        prior = est
    return est


def fit(rows: list, c: dict | None = None) -> dict:
    """rows: dicts with q (quality score from the days before), y (clipped option change 60 min later, %), paths.
    Backfitting: each judge on what is left after the others."""
    c = c or cfg()
    k = float(c["shrink"])
    fs = list(c["factors"])
    resid = [r["y"] - r["q"] for r in rows]
    eff = {f: [0.0] * len(rows) for f in fs}
    tables: dict = {}
    for _ in range(int(c["passes"])):
        for f in fs:
            part = [resid[i] - sum(eff[g][i] for g in fs if g != f) for i in range(len(rows))]
            ps = [r["paths"][f] for r in rows]
            tables[f] = fit_factor(ps, part, [r["day"] for r in rows])
            eff[f] = [effect(tables[f], p, k) for p in ps]
    return {"tables": tables, "rows": len(rows), "rules": c}


def score(model: dict, q: float, pth: dict, c: dict | None = None) -> tuple:
    """(decision score, parts [{"judge", "said", "worth"}] biggest first)."""
    c = c or cfg()
    k = float(c["shrink"])
    parts = []
    for f, p in pth.items():
        s = (model.get("tables") or {}).get(f)
        if s is None:
            continue
        v = effect(s, p, k)
        parts.append({"judge": f, "said": p[0], "worth": round(v, 2)})
    parts.sort(key=lambda x: -abs(x["worth"]))
    return round(float(q) + sum(x["worth"] for x in parts), 3), parts


# ------------------------------------------------------------------ the record (read-only)
def _reads(data_dir, name: str) -> dict:
    """{(day, sym): [(made, row), ...] sorted} from data/<name>_live.json."""
    try:
        days = json.loads((Path(data_dir) / f"{name}_live.json").read_text()).get("days") or []
    except Exception:
        days = []
    out: dict = {}
    for r in days:
        if r.get("made") is not None:
            out.setdefault((r.get("day"), r.get("sym")), []).append((float(r["made"]), r))
    for v in out.values():
        v.sort(key=lambda x: x[0])
    return out


def _at(reads: dict, day: str, sym: str, ts: float):
    best = None
    for made, r in reads.get((day, INDEX_OF.get(sym, "NIFTY")), []):
        if made <= ts:
            best = r
        else:
            break
    return best


def history(db_path, data_dir, before: str, source: str = "upstox", c: dict | None = None) -> list:
    """Every graded directional alert before `before`, in time order, with its judges' categories and its quality score
    from the days before its own day (walk-forward)."""
    c = c or cfg()
    qc = QL.cfg()
    clip = float(qc["clip"])
    from . import store as _store
    con = _store.db_ro(db_path)                 # 3.46: through store, read-only
    try:
        raw = con.execute(
            "SELECT o.day, o.ts, o.sym, o.kind, o.is_index, o.direction, o.o60, "
            "json_extract(a.data, '$.risk.verdict'), json_extract(a.data, '$.regime') "
            "FROM outcomes o JOIN alerts a ON a.id = o.alert_id WHERE o.source=? AND o.day < ? AND o.o60 IS NOT NULL "
            "AND o.o60 != 0 AND o.resolved_ts - o.ts >= ? AND o.direction IN ('up','down') ORDER BY o.day, o.ts",
            (source, before, int(qc["min_age_s"]))).fetchall()
    finally:
        con.close()
    dtr, dsr = _reads(data_dir, "daytype"), _reads(data_dir, "disha")
    out, sums, cur_day, pend = [], {"all": [0.0, 0, 0]}, None, []
    for day, ts, sym, kind, ix, d, o60, risk, regime in raw:
        if day != cur_day:                               # the quality model grows one day at a time
            for p in pend:
                for key in ("all", f"{p[0]}", f"{p[0]}|{QL.cls(p[1])}", f"{p[0]}|{QL.cls(p[1])}|{QL.bucket(p[2], qc)}"):
                    a = sums.setdefault(key, [0.0, 0, 0])
                    a[0] += p[3]
                    a[1] += 1
                    a[2] += p[3] > 0
            pend, cur_day = [], day
        y = max(-clip, min(clip, float(o60)))
        q, _, _ = QL.score({"sums": sums}, kind, ix, ts, qc)
        dr, sr = _at(dtr, day, sym, ts), _at(dsr, day, sym, ts)
        out.append({"day": day, "ts": ts, "kind": kind, "y": y, "q": q,
                    "paths": paths(kind, d, risk, regime, (dr or {}).get("probs"), (sr or {}).get("p_up"), c)})
        pend.append((kind, ix, ts, y))
    return out


def learn(db_path, data_dir, day: str, source: str = "upstox", c: dict | None = None) -> dict:
    c = c or cfg()
    rows = [r for r in history(db_path, data_dir, day, source, c)]
    m = fit(rows, c)
    m.update(day=day, source=source, made=dt.datetime.now(IST).isoformat(timespec="seconds"))
    return m


def walk(rows: list, test_days: list, c: dict | None = None) -> list:
    """Walk-forward check: each test day scored by a model fitted only on the days before it."""
    c = c or cfg()
    out = []
    for D in test_days:
        m = fit([r for r in rows if r["day"] < D], c)
        for r in rows:
            if r["day"] == D:
                s, _ = score(m, r["q"], r["paths"], c)
                out.append({**{k: r[k] for k in ("day", "kind", "y", "q")}, "s": s})
    return out


# ------------------------------------------------------------------ the daily check (champion: the quality score alone)
CHECK = "decision_check.json"


def check(db_path, data_dir, source: str = "upstox", test_n: int = 12, c: dict | None = None) -> dict:
    """Walk-forward over the last `test_n` days (each scored by a model fitted on the days before it): the decision
    score's top alerts against the quality score's top alerts, the same number each day (the alerts quality >= its bar).
    Also what each judge is worth on all days so far."""
    c = c or cfg()
    qbar = float(QL.cfg()["min_q"])
    today = dt.datetime.now(IST).date().isoformat()
    rows = history(db_path, data_dir, today, source, c)
    days = sorted({r["day"] for r in rows})
    test = days[-test_n:]
    res = walk(rows, test, c)
    by, tot = [], {"q": [], "s": []}
    for D in test:
        r = [x for x in res if x["day"] == D]
        n = sum(1 for x in r if x["q"] >= qbar)
        tq = [x["y"] for x in sorted(r, key=lambda x: -x["q"])[:n]]
        ts_ = [x["y"] for x in sorted(r, key=lambda x: -x["s"])[:n]]
        by.append({"day": D, "n": n, "q": _avg(tq), "s": _avg(ts_)})
        tot["q"] += tq
        tot["s"] += ts_
    m = fit(rows, c)
    k = float(c["shrink"])
    eff = {}
    for f, tab in (m.get("tables") or {}).items():
        eff[f] = sorted(({"said": key, "worth": round(effect(tab, (key,), k), 2), "alerts": sum(v[1] for v in cell.values()),
                          "days": len(cell)} for key, cell in tab.items() if "|" not in key), key=lambda x: -x["worth"])
    q_, s_ = _avg(tot["q"]), _avg(tot["s"])
    won = sum(1 for b in by if b["s"] is not None and b["q"] is not None and b["s"] > b["q"])
    return {"made": dt.datetime.now(IST).isoformat(timespec="seconds"), "source": source, "rows": len(rows),
            "test_days": test, "by_day": by, "won_days": won,
            "total": {"q": {"n": len(tot["q"]), "avg": q_, "up_pct": _up(tot["q"])},
                      "s": {"n": len(tot["s"]), "avg": s_, "up_pct": _up(tot["s"])}},
            "verdict": "wins" if (q_ is not None and s_ is not None and s_ > q_ and won * 2 > len(by)) else "loses",
            "worth": eff, "rules": c}


def _avg(xs):
    return round(sum(xs) / len(xs), 2) if xs else None


def _up(xs):
    return round(100 * sum(x > 0 for x in xs) / len(xs), 1) if xs else None


def run(data_dir, source: str = "upstox", log=None) -> dict | None:
    """After the close, once a day: the check, saved to data/decision_check.json (the Trials scoreboard reads it)."""
    try:
        r = check(Path(data_dir) / "live.db", data_dir, source)
        p = Path(data_dir) / CHECK
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(r))
        tmp.replace(p)
        if log:
            t = r["total"]
            log(f"Decision score check: {r['verdict']} against the quality score alone ({t['s']['avg']}% vs {t['q']['avg']}% "
                f"on the same number of alerts, {r['won_days']} of {len(r['by_day'])} days)")
        return r
    except Exception as e:
        if log:
            log(f"Decision score check not run: {e}")
        return None
