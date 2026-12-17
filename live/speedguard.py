"""3.13: speed guard: every part of the live path against its time budget.

Mandeep (29 Nov 2026): "kahi bhi kuch slow na chale live mein. na live elements na hi scaner, chart or na hi paper trade
stock ya index sab fast as a strong setup needs".

Gun (this file): while the market is open, every check_every_s seconds it reads what the app already measures (feed
delay, each batch of prices, paper exit checks, analysis passes, the 5-minute scan and the alerts it raises, the time
from a bar's close to its last paper trade, page refresh, screen calls, index volume, footprint save), compares each
with its budget (rules/speed.json, the bullet) and keeps the day's numbers. A part over budget for sustain_checks
checks in a row is "slow": shown on System & logins, logged, sent to Telegram at most every notify_every_min minutes per
part, with a message when it is quick again. Days are saved to data/speed/<day>.json (real market only). It only
measures: no alert, trade or rule changes because of it.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CFG_FILE = ROOT / "rules" / "speed.json"
FOLDER = "speed"
_CFG = [None, None]


def cfg() -> dict:
    try:
        mt = CFG_FILE.stat().st_mtime
        if _CFG[0] != mt:
            _CFG[1], _CFG[0] = json.loads(CFG_FILE.read_text()), mt
        return _CFG[1]
    except Exception:
        return {"check_every_s": 30, "sustain_checks": 3, "notify_every_min": 30, "budgets": []}


def _p95(xs) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    return xs[int(0.95 * (len(xs) - 1))] if xs else None


def readings(e, now_wall: float | None = None) -> dict:
    """{budget id: (milliseconds or None, detail)} from what the engine already measures. None = nothing to judge now."""
    now_wall = now_wall or time.time()
    st = getattr(e, "status", None) or {}
    out = {}
    feed = getattr(e, "feed", None)
    lag = getattr(feed, "lag_ms", None) if feed is not None else None
    out["feed_lag"] = (float(lag) if lag is not None else None, "")
    ap = e.__dict__.get("_apply_win")
    if ap and ap[1]:
        out["feed_apply"] = (ap[0] * 1000, f"{ap[1]:,} batches, {ap[2] * 1000 / ap[1]:.2f} ms each on average")
        e.__dict__["_apply_win"] = [0.0, 0, 0.0]
    else:
        out["feed_apply"] = (None, "")
    pw = st.get("paper_watch_ms")
    out["paper_watch"] = (float(pw) if pw is not None else None, "")
    hist = list(getattr(e, "_loop_hist", None) or [])[-300:]
    sp = st.get("slow_parts") or {}
    out["loop"] = ((_p95(hist) * 1000) if hist else None,
                   ("slowest: " + ", ".join(f"{n} {v / 1000:.1f} s" for n, v in sp.get("parts") or [])
                    if sp.get("parts") and now_wall - sp.get("at", 0) < 600 else ""))
    sc = st.get("scan_parts") or {}
    fresh = lambda x, s=360: x and now_wall - float(x.get("at") or 0) < s
    out["scan"] = (float(st["scan_ms"]) if st.get("scan_ms") is not None and fresh(sc) else None,
                   ", ".join(f"{n} {v / 1000:.1f} s" for n, v in (sc.get("parts") or [])[:3]) if sc else "")
    bt = st.get("bar_to_trade") or {}
    out["bar_to_trade"] = (float(bt["ms"]) if fresh(bt) else None, f"{bt.get('n', 0)} alerts" if bt else "")
    dr = st.get("alert_drain") or {}
    out["alert_drain"] = (float(dr["ms"]) if fresh(dr) else None,
                          (f"{dr.get('n')} alerts; slowest: " + ", ".join(f"{p[0]} {p[1] / 1000:.1f} s" for p in (dr.get("parts") or [])[:3]))
                          if dr else "")
    out["page"] = (float(st["snapshot_ms"]) if st.get("snapshot_ms") is not None else None, "")
    try:
        from webapp import perf
        r = perf.recent(300)
        out["screens"] = (r["max_ms"] if r["n"] else None, f"{r['n']} calls; slowest {r['slowest']}" if r["n"] else "")
    except Exception:
        out["screens"] = (None, "")
    ix = st.get("ixflow_ms")
    out["ixflow"] = (float(ix) if ix is not None else None, "")
    fs = st.get("fp_save_ms")
    out["footprint_save"] = (float(fs) if fs is not None else None, "")
    return out


class Guard:
    def __init__(self, engine):
        self.e = engine
        self.lock = threading.Lock()
        self.day = None
        self.rows: dict = {}             # id -> {"now", "detail", "slow_n", "slow", "since", "notified", "max", "vals", "slow_checks", "checks"}
        self.last_check = None
        self.saved_at = None

    def _new_day(self, day: str):
        self.day = day
        self.rows = {}

    def check(self, now: dt.datetime | None = None, notify=None) -> dict:
        """One look at every budget (the engine calls this every check_every_s seconds while the market is open)."""
        c = cfg()
        now = now or dt.datetime.now()
        day = now.date().isoformat()
        with self.lock:
            if day != self.day:
                self._new_day(day)
            vals = readings(self.e)
            sustain = int(c.get("sustain_checks") or 3)
            every = float(c.get("notify_every_min") or 30) * 60
            out = []
            for b in c.get("budgets") or []:
                v, detail = vals.get(b["id"], (None, ""))
                r = self.rows.setdefault(b["id"], {"slow_n": 0, "slow": False, "since": None, "notified": 0.0, "max": None,
                                                   "vals": [], "checks": 0, "slow_checks": 0})
                r["now"], r["detail"] = (round(v, 1) if v is not None else None), detail
                if v is None:
                    continue
                r["checks"] += 1
                r["vals"].append(round(v, 1))
                if len(r["vals"]) > 1000:
                    r["vals"] = r["vals"][-1000:]
                r["max"] = round(v, 1) if r["max"] is None else max(r["max"], round(v, 1))
                over = v > float(b["budget_ms"])
                r["slow_checks"] += 1 if over else 0
                r["slow_n"] = r["slow_n"] + 1 if over else 0
                was = r["slow"]
                if r["slow_n"] >= sustain and not was:
                    r["slow"], r["since"] = True, time.time()
                    out.append(("slow", b, v, detail))
                elif not over and was:
                    r["slow"], r["since"] = False, None
                    out.append(("ok", b, v, detail))
                elif over and was and time.time() - r["notified"] >= every:
                    out.append(("still", b, v, detail))
            self.last_check = time.time()
        for kind, b, v, detail in out:
            r = self.rows[b["id"]]
            if kind in ("slow", "still"):
                if time.time() - r["notified"] < every and kind == "slow" and r["notified"]:
                    continue
                r["notified"] = time.time()
                msg = (f"⚠️ Stockway slow: {b['name']} {fmt(v)} (budget {fmt(b['budget_ms'])})"
                       + (f"; {detail}" if detail else "") + ". Details: System & logins → Speed budgets.")
            else:
                if not r["notified"]:
                    continue
                r["notified"] = 0.0
                msg = f"✅ Stockway speed back to normal: {b['name']} {fmt(v)} (budget {fmt(b['budget_ms'])})."
            if notify is None:                           # (the health monitor logs what it sends)
                try:
                    self.e.log("Speed guard: " + msg)
                except Exception:
                    pass
            else:
                try:
                    notify(f"speed:{b['id']}", msg)
                except Exception:
                    pass
        return self.view()

    def view(self) -> dict:
        c = cfg()
        rows = []
        for b in c.get("budgets") or []:
            r = self.rows.get(b["id"]) or {}
            vals = r.get("vals") or []
            rows.append({"id": b["id"], "name": b["name"], "what": b.get("what", ""), "budget_ms": b["budget_ms"],
                         "now": r.get("now"), "p95": _p95(vals), "max": r.get("max"), "checks": r.get("checks", 0),
                         "slow_checks": r.get("slow_checks", 0), "slow": bool(r.get("slow")), "detail": r.get("detail", "")})
        st = getattr(self.e, "status", None) or {}
        return {"day": self.day, "last_check": self.last_check, "rows": rows, "sustain": c.get("sustain_checks"),
                "every_s": c.get("check_every_s"), "slow_now": [x["name"] for x in rows if x["slow"]],
                "scan_parts": st.get("scan_parts"), "alert_drain": st.get("alert_drain"), "bar_to_trade": st.get("bar_to_trade"),
                "slow_calls": self._slow_calls()}

    def _slow_calls(self) -> list:
        """3.82: today's slow screen calls with the look at every thread taken while each ran (webapp/perf.py), so the
        day's file says why, not only which call (kept in memory, newest 60; saved with the day)."""
        if not self.day:
            return []
        try:
            from webapp import perf
            from .clock import IST
            since = dt.datetime.fromisoformat(self.day).replace(tzinfo=IST).timestamp()
            return [x for x in perf.slow_calls(since) if not x.get("startup")]
        except Exception:
            return []

    def summary_line(self) -> str:
        """One line for the day's Telegram summary."""
        v = self.view()
        bad = [x for x in v["rows"] if x["slow_checks"]]
        if not any(x["checks"] for x in v["rows"]):
            return ""
        if not bad:
            return "Speed: every part within its budget today."
        bad.sort(key=lambda x: -x["slow_checks"])
        return "Speed: over budget " + "; ".join(f"{x['name']} {x['slow_checks']}x (max {fmt(x['max'])}, budget {fmt(x['budget_ms'])})"
                                               for x in bad[:3]) + "."

    def save(self, data_dir) -> Path | None:
        if not self.day or not self.rows:
            return None
        d = Path(data_dir) / FOLDER
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{self.day}.json"
        tmp = d / f".{self.day}.tmp"
        tmp.write_text(json.dumps({**self.view(), "saved": time.time()}, indent=1, default=str))
        tmp.replace(f)
        self.saved_at = time.time()
        return f


def fmt(ms) -> str:
    if ms is None:
        return "–"
    ms = float(ms)
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.1f} s"
