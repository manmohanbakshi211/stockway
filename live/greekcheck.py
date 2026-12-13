"""3.63 Greek check before an option buy, in shadow (Mandeep, 13 Dec 2026, 06:23: "apne abhi ke last results ke
suggestions banao"; claude/reels_1213_batch4.md).

What the study found (14,940 test-bench ATM buys on 17 recorded days, one copy of each option a day, % of premium
before charges): expiry-day buys -6.2% a trade vs -0.4%; IV dear (IV / HV above 1.1) -1.5% vs -0.6%; IV falling at
entry -2.3% vs -0.5%. Not proven yet: the whole gap sat in the newer half of the days. And the alert grade "+20%
before -20% within 60 minutes" flatters expiry-day options (they hit +20% first 32% of the time, but -20% first 63%).

Gun (this file):
  - facts at the moment of a buy: days to expiry, IV / HV, the IV change over 15 minutes, theta's share of the premium
    per day; and the verdict (pass, or which checks fail). Recorded with every alert's option idea from 3.63
    (engine _suggest: option["greek"]); for earlier alerts and five-account trades without it, rebuilt from the day's
    recording (metrics: iv_hv, iv_chg_15m; Black-Scholes theta from the option's IV).
  - every graded alert with an option (outcomes table: hit / miss / flat) by days to expiry - worked, failed and
    neither next to the money (+20 / -20 / the 60-minute change) - all alerts and the model's 50+ ones; and by the
    Greek check's verdict and each check, older and newer half of the days apart.
  - the exit shadow's "Greek check" challenger (rules/exit_shadow.json greek_gate): a five-account trade that fails
    the check is not taken.
Nothing here alerts, trades or blocks: the check is a recorded reading until it holds on data it never saw.
Bullets: rules/greek_check.json.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import threading
import time
from pathlib import Path

import numpy as np

RULES = Path(__file__).resolve().parents[1] / "rules" / "greek_check.json"
DIR, FILE = "greek_check", "greek_check.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = {"on": True, "expiry_day": True, "iv_hv_max": 1.1, "iv_chg_min": -0.5, "theta_max_pct": None,
           "near_days": 7, "model_p_min": 50}
NAMES = {"expiry_day": "expiry day", "iv_dear": "IV dear (IV / HV)", "iv_falling": "IV falling",
         "theta_heavy": "theta heavy"}
_LOCK = threading.Lock()


def cfg() -> dict:
    try:
        return {**DEFAULT, **json.loads(RULES.read_text())}
    except Exception:
        return dict(DEFAULT)


def _num(v):
    try:
        v = float(v)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def bucket(dte, c: dict | None = None) -> str:
    c = c or cfg()
    if dte is None:
        return "unknown"
    return "expiry day" if dte <= 0 else f"1-{int(c['near_days'])} days" if dte <= int(c["near_days"]) \
        else f"{int(c['near_days']) + 1}+ days"


def theta_pct_bs(spot, strike, expiry: str, ts: float, iv_pct, side: str, premium=None) -> float | None:
    """Theta's share of the premium per day (%), Black-Scholes from the option's IV; time to 15:30 of the expiry day."""
    from .sim import bs
    spot, strike, iv = _num(spot), _num(strike), _num(iv_pct)
    if not spot or not strike or not iv or not expiry:
        return None
    from .session import bounds                # 3.66: the expiry day's close from the calendar
    end = bounds(str(expiry)[:10])[1]
    T = max(end - ts, 3600.0) / (365 * 86400)
    px, _d, _g, th, _v = bs(spot, strike, T, (iv / 100 if iv >= 3 else iv), "CE" if side == "CE" else "PE")
    prem = _num(premium) or px
    return round(min(abs(th) / prem * 100, 100.0), 2) if prem else None


def verdict(f: dict, c: dict | None = None) -> dict:
    c = c or cfg()
    fails = []
    if c.get("expiry_day", True) and f.get("dte") is not None and f["dte"] <= 0:
        fails.append("expiry_day")
    if c.get("iv_hv_max") is not None and f.get("iv_hv") is not None and f["iv_hv"] > float(c["iv_hv_max"]):
        fails.append("iv_dear")
    if c.get("iv_chg_min") is not None and f.get("iv_chg") is not None and f["iv_chg"] < float(c["iv_chg_min"]):
        fails.append("iv_falling")
    if c.get("theta_max_pct") is not None and f.get("theta_pct") is not None and f["theta_pct"] > float(c["theta_max_pct"]):
        fails.append("theta_heavy")
    return {"pass": not fails, "fails": fails}


def facts(dte, iv_hv, iv_chg, theta_pct, c: dict | None = None) -> dict:
    f = {"dte": int(dte) if dte is not None else None, "iv_hv": _num(iv_hv), "iv_chg": _num(iv_chg),
         "theta_pct": _num(theta_pct)}
    f = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in f.items()}
    return {**f, **verdict(f, c)}


def live(m: dict, opt: dict, inst, now: dt.datetime) -> dict | None:
    """At an alert: the facts from the live metrics and the option's feed (theta per day, else Black-Scholes)."""
    if not opt or not opt.get("expiry"):
        return None
    dte = (dt.date.fromisoformat(str(opt["expiry"])[:10]) - now.date()).days
    vol = m.get("vol") if isinstance(m.get("vol"), dict) else {}
    o = m.get("opt") if isinstance(m.get("opt"), dict) else {}
    ltp = _num(getattr(inst, "ltp", None)) or _num(opt.get("ltp"))
    th = _num(getattr(inst, "theta", None))
    tp = round(min(abs(th) / ltp * 100, 100.0), 2) if th is not None and ltp else \
        theta_pct_bs(m.get("spot"), opt.get("strike"), opt["expiry"], now.timestamp(), opt.get("iv"), opt.get("side"), ltp)
    return facts(dte, vol.get("iv_hv"), o.get("iv_chg_15m"), tp)


# ------------------------------------------------------------------ after the close, from the recording
def metrics_at(data_dir, source: str, day: str, syms: list) -> dict:
    """{sym: (ts array, [data dicts])} from the day's recorded metrics, for the symbols asked."""
    import pyarrow.parquet as pq
    f = Path(data_dir) / "recordings" / f"{source}_{day}_metrics.parquet"
    if not f.exists() or not syms:
        return {}
    t = pq.read_table(f, columns=["ts", "sym", "data"], filters=[("sym", "in", sorted(set(syms)))]).to_pandas()
    out = {}
    for s, g in t.sort_values("ts").groupby("sym"):
        ds = []
        for x in g.data:
            try:
                d = json.loads(x or "{}")
            except Exception:
                d = {}
            ds.append({"iv_hv": d.get("iv_hv"), "iv_chg_15m": d.get("iv_chg_15m"), "spot": d.get("spot")})
        out[s] = (g.ts.to_numpy(float), ds)
    return out


def facts_offline(M: dict, sym: str, ts: float, opt: dict, premium=None, c: dict | None = None) -> dict | None:
    if not opt or not opt.get("expiry"):
        return None
    day = dt.datetime.fromtimestamp(ts, IST).date()
    dte = (dt.date.fromisoformat(str(opt["expiry"])[:10]) - day).days
    ivhv = ivc = spot = None
    if sym in M:
        T, ds = M[sym]
        i = int(np.searchsorted(T, ts, side="right")) - 1
        if i >= 0:
            ivhv, ivc, spot = ds[i].get("iv_hv"), ds[i].get("iv_chg_15m"), ds[i].get("spot")
    tp = theta_pct_bs(spot or opt.get("spot"), opt.get("strike"), opt["expiry"], ts, opt.get("iv"), opt.get("side"),
                      premium or opt.get("ltp"))
    return facts(dte, ivhv, ivc, tp, c)


def alert_rows(db_path, data_dir, source: str, day: str, c: dict | None = None) -> list:
    """Every graded alert of `day` that had an option: its result, money and Greek facts."""
    from . import store as _store
    from .record import OPT_STOP, OPT_TARGET
    c = c or cfg()
    con = _store.db_ro(db_path)
    try:
        rows = con.execute("SELECT o.alert_id, o.ts, o.sym, o.kind, o.result, o.o60, o.o0, a.data, a.option, a.price "
                           "FROM outcomes o JOIN alerts a ON a.id = o.alert_id WHERE o.source=? AND o.day=? AND "
                           "o.result IS NOT NULL AND o.opt_key IS NOT NULL AND o.o0 > 0", (source, day)).fetchall()
    except Exception:
        rows = []
    finally:
        con.close()
    if not rows:
        return []
    recs = []
    for r in rows:
        try:
            opt = json.loads(r[8] or "{}") or {}
        except Exception:
            opt = {}
        try:
            d = json.loads(r[7] or "{}") or {}
        except Exception:
            d = {}
        recs.append((r, opt, d))
    need = [r[2] for r, opt, _ in recs if not opt.get("greek")]
    M = metrics_at(data_dir, source, day, need) if need else {}
    out = []
    for r, opt, d in recs:
        res = r[4]
        ret = OPT_TARGET if res == "hit" else -OPT_STOP if res == "miss" else (_num(r[5]) or 0.0)
        f = opt.get("greek")
        src = "at the alert"
        if f:
            f = {**f, **verdict(f, c)}                   # today's rules on the facts recorded then
        else:
            f = facts_offline(M, r[2], float(r[1]), {**opt, "spot": r[9]}, r[6], c)
            src = "rebuilt from the recording"
        if not f:
            continue
        out.append({"id": r[0], "ts": r[1], "sym": r[2], "kind": r[3], "result": res, "ret": round(float(ret), 2),
                    "model_p": _num(d.get("model_p")), "bucket": bucket(f.get("dte"), c), "facts_from": src, **f})
    return out


def _grade(g: list) -> dict:
    n = len(g)
    if not n:
        return {"n": 0}
    return {"n": n, "worked": round(sum(r["result"] == "hit" for r in g) / n * 100, 1),
            "failed": round(sum(r["result"] == "miss" for r in g) / n * 100, 1),
            "neither": round(sum(r["result"] not in ("hit", "miss") for r in g) / n * 100, 1),
            "ret": round(float(np.mean([r["ret"] for r in g])), 2)}


def summarise(rows: list, c: dict | None = None) -> dict:
    c = c or cfg()
    if not rows:
        return {"n": 0}
    days = sorted({r["day"] for r in rows})
    old = set(days[:len(days) // 2])
    order = ["expiry day", f"1-{int(c['near_days'])} days", f"{int(c['near_days']) + 1}+ days", "unknown"]
    mp = [r for r in rows if r.get("model_p") is not None and r["model_p"] >= float(c["model_p_min"])]
    by_dte = [{"bucket": b, **_grade([r for r in rows if r["bucket"] == b]),
               "model": _grade([r for r in mp if r["bucket"] == b])} for b in order if any(r["bucket"] == b for r in rows)]

    def split(g):
        return {**_grade(g), "old": _grade([r for r in g if r["day"] in old]).get("ret"),
                "new": _grade([r for r in g if r["day"] not in old]).get("ret")}
    ps, fl = [r for r in rows if r["pass"]], [r for r in rows if not r["pass"]]
    beat = 0
    for d in days:
        a, b = [r["ret"] for r in ps if r["day"] == d], [r["ret"] for r in fl if r["day"] == d]
        beat += bool(a and b and np.mean(a) > np.mean(b))
    both = sum(1 for d in days if any(r["day"] == d for r in ps) and any(r["day"] == d for r in fl))
    checks = [{"check": k, "name": NAMES[k], **split([r for r in rows if k in r["fails"]])}
              for k in NAMES if any(k in r["fails"] for r in rows)]
    th = [r for r in rows if r.get("theta_pct") is not None]
    theta = []
    if len(th) >= 30:
        qs = np.quantile([r["theta_pct"] for r in th], [1 / 3, 2 / 3])
        for lab, lo, hi in (("low", -1, qs[0]), ("middle", qs[0], qs[1]), ("high", qs[1], 1e9)):
            g = [r for r in th if lo < r["theta_pct"] <= hi]
            theta.append({"band": lab, "upto": round(float(min(hi, 100)), 2), **_grade(g)})
    return {"n": len(rows), "days": len(days), "from": days[0], "to": days[-1], "all": _grade(rows),
            "model_all": _grade(mp), "model_p_min": c["model_p_min"], "by_dte": by_dte,
            "pass": split(ps), "fail": split(fl), "pass_beat_days": beat, "both_days": both, "checks": checks,
            "theta": theta, "rebuilt": sum(r["facts_from"] != "at the alert" for r in rows),
            "rules": {k: c.get(k) for k in ("expiry_day", "iv_hv_max", "iv_chg_min", "theta_max_pct")}}


def _days(db_path, source: str) -> list:
    from . import store as _store
    from lab import histwin as _hw
    con = _store.db_ro(db_path)
    try:
        return [d for (d,) in con.execute("SELECT DISTINCT day FROM outcomes WHERE source=? AND day >= ? AND "
                                          "opt_key IS NOT NULL ORDER BY day", (source, _hw.since().isoformat()))]
    except Exception:
        return []
    finally:
        con.close()


def build(data_dir, source: str = "upstox", log=print, today: str | None = None) -> dict:
    c = cfg()
    data_dir = Path(data_dir)
    db = data_dir / "live.db"
    if not c.get("on", True) or not db.exists():
        return {}
    with _LOCK:
        d = data_dir / DIR
        d.mkdir(parents=True, exist_ok=True)
        rows, made = [], 0
        for day in _days(db, source):
            f = d / f"{source}_{day}.json"
            if f.exists() and day != today:
                try:
                    rows += json.loads(f.read_text())
                    continue
                except Exception:
                    pass
            try:
                rr = [{**r, "day": day} for r in alert_rows(db, data_dir, source, day, c)]
            except Exception as e:
                log(f"Greek check: {day} skipped: {e}")
                continue
            if rr:
                f.write_text(json.dumps(rr))
                made += 1
            rows += rr
        for r in rows:                                   # today's rules on every saved row (facts are kept as they were)
            r.update(verdict(r, c))
        out = {"made": time.time(), "source": source, **summarise(rows, c)}
        (data_dir / FILE).write_text(json.dumps(out))
    if made:
        log(f"Greek check: {made} day(s); {out.get('n', 0)} graded alerts with an option")
    return out


def summary(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / FILE).read_text())
    except Exception:
        return {}
