"""3.19 Alert quality score (gun): how good an alert of this kind has been, from its own graded record.

Mandeep, 2 Dec 2026 (after "alerts ki quality kaisi hai?"): Telegram's "strength 3" alerts did no better than the
rest (the option was up 60 minutes later on 48% of them), so a score from data: for every graded alert of the past
(outcomes table: the alert's own option 60 minutes later), grouped by alert type, index or stock, and the time of day.
Small groups lean on their bigger group (type for type + index/stock, all alerts for a type): a shrunk average, so a
group with 12 alerts cannot claim the top by luck.

  q   expected change of the alert's option 60 minutes later, % (each alert's change clipped to +/-clip so one
      spike cannot carry a group), learned only from days before today (no look-ahead)
  n   graded alerts of that type behind it

Bullets (rules/alert_quality.json, dated): the clip, the shrink weight, the time buckets, the bar to take / send.
Shadow first: the score is saved with every alert; Telegram is unchanged (its old rule: strength 3+). The "Quality
pick" paper account takes alerts above the bar. Results tab -> Alert quality compares the two lists day by day.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
from pathlib import Path

from .clock import IST

RULES = Path(__file__).resolve().parents[1] / "rules" / "alert_quality.json"
DEFAULTS = {"clip": 40.0, "shrink": 40.0, "buckets": [45, 165, 285], "min_age_s": 300, "min_type_n": 100,
            "min_q": 1.0, "learn_days": 0, "vwap_wrong_side": {"st": -0.15, "ix": -0.1}, "model_min_p": 35.0}
FILE = "alert_quality.json"
_LOCK = threading.Lock()
_CACHE: dict = {}


def cfg() -> dict:
    try:
        c = json.loads(RULES.read_text())
    except Exception:
        c = {}
    return {**DEFAULTS, **{k: v for k, v in c.items() if k in DEFAULTS}}


def minute(ts: float) -> float:
    """Minutes since 09:15 IST of a timestamp."""
    t = dt.datetime.fromtimestamp(float(ts), IST)
    return (t.hour * 60 + t.minute + t.second / 60) - (9 * 60 + 15)


def bucket(ts: float, c: dict | None = None) -> int:
    m = minute(ts)
    return sum(m >= b for b in (c or cfg())["buckets"])


def cls(is_index) -> str:
    return "ix" if is_index else "st"


def fit(rows, c: dict | None = None) -> dict:
    """rows: (kind, is_index, ts, o60). Sums and counts per level: all, type, type+class, type+class+time bucket."""
    c = c or cfg()
    clip = float(c["clip"])
    s = {"all": [0.0, 0, 0]}                                # [sum of clipped o60, n, n up]
    for kind, ix, ts, o60 in rows:
        if o60 is None or o60 == 0 or kind is None:
            continue
        v = max(-clip, min(clip, float(o60)))
        for key in ("all", f"{kind}", f"{kind}|{cls(ix)}", f"{kind}|{cls(ix)}|{bucket(ts, c)}"):
            a = s.setdefault(key, [0.0, 0, 0])
            a[0] += v
            a[1] += 1
            a[2] += v > 0
    return s


def _chain(s: dict, kind: str, cl: str, b: int | None, k: float, j: int) -> float:
    """Shrunk estimate of field j (0 = clipped o60 sum, 2 = ups) per alert, down the chain all -> type -> type + class
    -> type + class + time bucket. Each level leans on the level above it WITHOUT its own alerts (the rest of the type,
    the type's other classes, the class's other time buckets), so no alert is counted twice."""
    z = [0.0, 0, 0]
    a0, t, tc = s.get("all") or z, s.get(kind) or z, s.get(f"{kind}|{cl}") or z
    rest = a0[1] - t[1]
    p = (a0[j] - t[j]) / rest if rest > 0 else (a0[j] / a0[1] if a0[1] else (0.0 if j == 0 else 0.5))
    if b is None and not tc[1]:
        return (t[j] + k * p) / (t[1] + k)
    p2 = (t[j] - tc[j] + k * p) / (t[1] - tc[1] + k)                      # the type's other classes
    if b is None:
        return (tc[j] + k * p2) / (tc[1] + k)
    tcb = s.get(f"{kind}|{cl}|{b}") or z
    p3 = (tc[j] - tcb[j] + k * p2) / (tc[1] - tcb[1] + k)                  # the class's other time buckets
    return (tcb[j] + k * p3) / (tcb[1] + k)


def score(model: dict, kind: str, is_index, ts: float, c: dict | None = None) -> tuple:
    """(q, n of the type, up share %) for an alert at its type + index / stock + time of day."""
    c = c or cfg()
    k = float(c["shrink"])
    s = model.get("sums") or model
    b = bucket(ts, c)
    q = _chain(s, kind, cls(is_index), b, k, 0)
    u = _chain(s, kind, cls(is_index), b, k, 2)
    n_type = (s.get(f"{kind}") or [0, 0, 0])[1]
    return round(q, 3), int(n_type), round(u * 100, 1)


def learn(db_path, day: str, source: str = "upstox", c: dict | None = None) -> dict:
    """The model for `day`: every graded alert of the days before it (read-only)."""
    c = c or cfg()
    from . import store as _store
    con = _store.db_ro(db_path)                 # 3.46: through store, read-only
    try:
        q = ("SELECT kind, is_index, ts, o60 FROM outcomes WHERE source=? AND day < ? AND o60 IS NOT NULL "
             "AND resolved_ts - ts >= ?")
        args = [source, day, int(c["min_age_s"])]
        if int(c.get("learn_days") or 0) > 0:
            q += " AND day >= ?"
            args.append((dt.date.fromisoformat(day) - dt.timedelta(days=int(c["learn_days"]))).isoformat())
        rows = con.execute(q, args).fetchall()
    finally:
        con.close()
    sums = fit(rows, c)
    return {"day": day, "source": source, "made": dt.datetime.now(IST).isoformat(timespec="seconds"),
            "rows": sums["all"][1], "sums": sums, "rules": c}


def _save(data_dir, m: dict):
    p = Path(data_dir) / FILE
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(m))
    tmp.replace(p)


def _refresh(data_dir, day: str, source: str, log=None):
    try:
        m = learn(Path(data_dir) / "live.db", day, source)
        _save(data_dir, m)
        with _LOCK:
            _CACHE.update(model=m, key=(str(data_dir), day, source))
        if log:
            log(f"Alert quality: learned from {m['rows']} graded alerts before {day}")
    except Exception as e:
        if log:
            log(f"Alert quality not learned: {e}")
    finally:
        with _LOCK:
            _CACHE.pop("busy", None)


def model(data_dir, source: str = "upstox", log=None) -> dict | None:
    """Today's model; learned once a day in the background (the alert never waits for it). Until today's is ready the
    last saved one is used (it only lacks yesterday's alerts)."""
    day = dt.datetime.now(IST).date().isoformat()
    key = (str(data_dir), day, source)
    with _LOCK:
        if _CACHE.get("key") == key:
            return _CACHE.get("model")
        cur = _CACHE.get("model")
        if cur is None:
            try:
                cur = json.loads((Path(data_dir) / FILE).read_text())
                if cur.get("source") != source:
                    cur = None
                _CACHE["model"] = cur
            except Exception:
                cur = None
        if cur is not None and cur.get("day") == day:
            _CACHE["key"] = key
            return cur
        if not _CACHE.get("busy"):
            _CACHE["busy"] = True
            threading.Thread(target=_refresh, args=(data_dir, day, source, log), daemon=True,
                             name="alert-quality").start()
        return cur


def vwap_wrong(direction, vs_vwap_pct, is_index, c: dict | None = None):
    """3.24: True when the price is on the wrong side of VWAP for the alert (an up alert below VWAP, a down alert above
    it) by more than the bar (rules/alert_quality.json vwap_wrong_side, % of price); None when VWAP is unknown."""
    if vs_vwap_pct is None or direction not in ("up", "down"):
        return None
    c = c or cfg()
    al = float(vs_vwap_pct) * (1 if direction == "up" else -1)
    return al < float((c.get("vwap_wrong_side") or {}).get(cls(is_index), -0.15))


def against_index(direction, is_index, nifty: dict | None) -> bool | None:
    """3.25: a stock alert against the Nifty: the Nifty on the other side of its VWAP AND moving the other way on the
    day (an up alert with the Nifty below VWAP and down). None for index alerts or without the Nifty's prices."""
    if is_index or direction not in ("up", "down") or not nifty:
        return None
    v, ch = nifty.get("vs_vwap_pct"), nifty.get("chg_pct")
    if v is None or ch is None:
        return None
    s = 1 if direction == "up" else -1
    return float(v) * s < 0 and float(ch) * s < 0


def verdict(a: dict, data_dir, source: str = "upstox", log=None, vs_vwap_pct=None, nifty: dict | None = None) -> dict | None:
    """{"q", "n", "up", "take", "send", "vwap_wrong", "send_vwap", "day"} for a directional alert with an option idea;
    None when there is no model. take: the Quality pick account may buy it. send: it would go to Telegram under the
    quality rule (shadow). send_vwap (3.24, shadow): the same, except when the price is on the wrong side of VWAP.
    send_gate (3.25, shadow): send_vwap, except stock alerts against the Nifty (nifty: its vs_vwap_pct and chg_pct)."""
    if a.get("direction") not in ("up", "down") or not a.get("kind"):
        return None
    m = model(data_dir, source, log)
    if not m or not (m.get("sums") or {}).get("all"):
        return None
    c = cfg()
    q, n, up = score(m, a["kind"], a.get("is_index"), float(a.get("ts") or 0), c)
    good = n >= int(c["min_type_n"]) and q >= float(c["min_q"])
    vw = vwap_wrong(a.get("direction"), vs_vwap_pct, a.get("is_index"), c)
    ag = against_index(a.get("direction"), a.get("is_index"), nifty)
    return {"q": q, "n": n, "up": up, "take": bool(good and a.get("option")), "send": bool(good),
            "vwap_wrong": vw, "send_vwap": bool(good and vw is False), "against_index": ag,
            "send_gate": bool(good and vw is False and not ag), "day": m.get("day")}


LISTS = ("old", "new", "both", "vwap", "gate", "model")   # 3.26: + the conviction model's list (model_p >= model_min_p)


def compare(db_path, since: str, source: str = "upstox", c: dict | None = None) -> dict:
    """Shadow check, day by day since `since`: the alerts Telegram sent (strength 3+) vs the ones the quality rule
    would send, each graded by its option 60 minutes later (clipped as in the score)."""
    c = c or cfg()
    clip = float(c["clip"])
    from . import store as _store
    con = _store.db_ro(db_path)                 # 3.46: through store, read-only
    try:
        rows = con.execute(
            "SELECT a.day, a.severity, a.data, o.o60, o.resolved_ts - o.ts FROM alerts a LEFT JOIN outcomes o "
            "ON o.alert_id = a.id WHERE a.source=? AND a.day >= ? AND a.direction IN ('up','down') "
            "AND a.data LIKE '%\"quality\"%'", (source, since)).fetchall()
    finally:
        con.close()
    days: dict = {}
    for day, sev, data, o60, age in rows:
        try:
            dj = json.loads(data or "{}")
            qv = dj.get("quality") or {}
        except Exception:
            continue
        mp = dj.get("model_p")
        d = days.setdefault(day, {k: {"n": 0, "graded": 0, "sum": 0.0, "up": 0} for k in LISTS})
        ok = o60 is not None and o60 != 0 and (age or 0) >= int(c["min_age_s"])
        v = max(-clip, min(clip, float(o60))) if ok else None
        for key, on in (("old", (sev or 0) >= 3), ("new", bool(qv.get("send"))),
                        ("both", (sev or 0) >= 3 and bool(qv.get("send"))), ("vwap", bool(qv.get("send_vwap"))),
                        ("gate", bool(qv.get("send_gate"))),
                        ("model", mp is not None and float(mp) >= float(c.get("model_min_p", 35)))):   # 3.26
            if not on:
                continue
            g = d[key]
            g["n"] += 1
            if v is not None:
                g["graded"] += 1
                g["sum"] += v
                g["up"] += v > 0
    out, tot = [], {k: {"n": 0, "graded": 0, "sum": 0.0, "up": 0} for k in LISTS}
    for day in sorted(days):
        row = {"day": day}
        for k, g in days[day].items():
            row[k] = _summ(g)
            for f in ("n", "graded", "sum", "up"):
                tot[k][f] += g[f]
        out.append(row)
    return {"since": since, "days": out, "total": {k: _summ(g) for k, g in tot.items()}}


def _summ(g: dict) -> dict:
    n = g["graded"]
    return {"n": g["n"], "graded": n, "avg": round(g["sum"] / n, 2) if n else None,
            "up_pct": round(g["up"] / n * 100, 1) if n else None}


def table(m: dict, c: dict | None = None) -> list:
    """Every alert type on indices / stocks with its score (type + class level) and by time of day, best first."""
    c = c or cfg()
    k = float(c["shrink"])
    s = (m or {}).get("sums") or {}
    out = []
    for key, (sm, n, up) in s.items():
        if key.count("|") != 1:
            continue
        kind, cl = key.split("|")
        q = _chain(s, kind, cl, None, k, 0)
        bq = [round(_chain(s, kind, cl, b, k, 0), 2) if (s.get(f"{key}|{b}") or [0, 0, 0])[1] else None
              for b in range(len(c["buckets"]) + 1)]
        tn = (s.get(kind) or [0, 0, 0])[1]
        out.append({"kind": kind, "cls": cl, "n": n, "type_n": tn, "q": round(q, 2),
                    "up_pct": round(up / n * 100, 1) if n else None, "by_time": bq,
                    "bar": tn >= int(c["min_type_n"]) and max([x for x in bq if x is not None] or [q]) >= float(c["min_q"])})
    return sorted(out, key=lambda r: -r["q"])
