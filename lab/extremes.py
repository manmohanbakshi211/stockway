"""3.14 the 11:00 check (gun): has today's low (or high) already been made? Information for stops and targets only.

Mandeep, 29 Nov 2026, a reel: "11:00 baje hi Sharma ji ko pata chal jata hai aaj Nifty ka low ban chuka hai ya nahi".
move = (price at the checkpoint - the day's open) / open. Tested on our own 1-minute history before building (Jan 2022 -
Nov 2026, 1,208 days): at 11:00, +0.5% or more -> the day's low was already in on 85% of such days (all days 48%),
-0.5% or less -> the high was already in on 80%; but the close was above the 11:00 price on only 55-57% of the up days.
So the read says where the day's extreme probably is (a stop beyond it, a target beyond it is unlikely), not which way
the price goes next. It never sends an alert, changes a score or trades.

  study(data_dir)  every day of data/history/<sym>/minutes.parquet, at every checkpoint (rules/extremes.json): the move
                   so far, whether the morning's low / high held to the close, whether the close was beyond the
                   checkpoint price, and a with-the-move trade (in at the checkpoint, stop just beyond the morning's
                   extreme, out at 15:15) in R. Saved to data/lab/extremes.json with both halves of the days apart (if
                   the odds only hold in one half, the page says so). Nightly with the Lab, and once at start-up when
                   the file is missing.
  read(...)        live: the last checkpoint passed today -> the odds for that move, from the saved study.
  morning(...)     any symbol: the move at the last checkpoint vs alert_k_sigma x the day's priced move -> with the
                   alert, against it, or a quiet morning. Recorded with every directional alert (data.morning, weight 0).

Bullets (checkpoints, thresholds, minimum days, the alert threshold) live in rules/extremes.json.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import time
from pathlib import Path

import numpy as np

RULES = Path(__file__).resolve().parents[1] / "rules" / "extremes.json"
OUT = "extremes.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = {"syms": ["NIFTY", "BANKNIFTY"], "checkpoints": {"10:00": 600, "11:00": 660, "12:00": 720},
           "thresholds": [0.3, 0.5, 0.7, 1.0], "min_n": 30, "alert_k_sigma": 0.55, "stop_buffer_pct": 0.02, "exit_min": 915}
_C: dict = {"m": None, "v": None}
_S: dict = {}


def cfg() -> dict:
    """rules/extremes.json over the defaults (re-read when the file changes; a broken file falls back to the defaults)."""
    try:
        m = RULES.stat().st_mtime
        if _C["m"] != m:
            v = json.loads(RULES.read_text())
            _C.update(m=m, v={**DEFAULT, **{k: v[k] for k in DEFAULT if k in v}})
        return _C["v"]
    except Exception:
        return dict(DEFAULT)


def out_path(data_dir) -> Path:
    d = Path(data_dir) / "lab"
    d.mkdir(parents=True, exist_ok=True)
    return d / OUT


def load(data_dir) -> dict | None:
    """The saved study (cached until the file changes)."""
    f = Path(data_dir) / "lab" / OUT
    try:
        m = f.stat().st_mtime
    except OSError:
        return None
    c = _S.get(str(f))
    if c and c[0] == m:
        return c[1]
    try:
        v = json.loads(f.read_text())
    except Exception:
        return None
    _S[str(f)] = (m, v)
    return v


# ---------------------------------------------------------------- one day
def day_facts(mins, o, h, l, c, cut: int, exit_min: int, buf_pct: float) -> dict | None:
    """One day's 1-minute bars (mins = minutes after midnight IST of each bar's start; 09:15 bar first). The price at
    the checkpoint is the close of the bar that ends at `cut`. None when the morning or the afternoon is missing."""
    mins = np.asarray(mins)
    before, after = mins < cut, mins >= cut
    if not before.any() or not after.any() or mins[0] != 555:
        return None
    o0 = float(o[0])
    p = float(np.asarray(c)[before][-1])
    lo_b, hi_b = float(np.min(np.asarray(l)[before])), float(np.max(np.asarray(h)[before]))
    la, ha = np.asarray(l)[after], np.asarray(h)[after]
    close = float(c[-1])
    ex = mins <= exit_min
    exitp = float(np.asarray(c)[ex][-1])
    win = after & ex
    out = {"move": (p / o0 - 1) * 100, "p": p, "lo": lo_b, "hi": hi_b,
           "low_in": bool(la.min() >= lo_b), "high_in": bool(ha.max() <= hi_b), "close_above": close > p}
    for side in (1, -1):                         # in at the checkpoint the move's way, stop beyond the morning extreme
        stop = lo_b * (1 - buf_pct / 100) if side > 0 else hi_b * (1 + buf_pct / 100)
        risk = side * (p - stop)
        hit = bool((np.asarray(l)[win] <= stop).any()) if side > 0 else bool((np.asarray(h)[win] >= stop).any())
        out[f"r{side:+d}"] = -1.0 if hit else (side * (exitp - p) / risk if risk > 0 else 0.0)
        out[f"risk{side:+d}"] = risk / p * 100
    return out


def _summ(rows: list, side: int) -> dict:
    """Odds for a set of days whose move was `side`'s way (side 0: quiet mornings)."""
    n = len(rows)
    if not n:
        return {"n": 0}
    pct = lambda xs: round(100.0 * sum(xs) / len(xs), 1)
    out = {"n": n, "low_in": pct([r["low_in"] for r in rows]), "high_in": pct([r["high_in"] for r in rows]),
           "close_above": pct([r["close_above"] for r in rows])}
    if side:
        k = "+1" if side > 0 else "-1"
        rs = [r["r" + k] for r in rows]
        out.update(trade_r=round(float(np.mean(rs)), 3), trade_win=pct([x > 0 for x in rs]),
                   trade_stopped=pct([x == -1.0 for x in rs]), risk_pct=round(float(np.mean([r["risk" + k] for r in rows])), 2))
    return out


def table(days: list, thresholds) -> dict:
    """days: day_facts dicts of one checkpoint. Cumulative buckets: up_0.5 = move >= +0.5%, dn_0.5 = move <= -0.5%,
    quiet = |move| below the smallest threshold, all = every day."""
    t = {"all": _summ(days, 0)}
    lo = min(thresholds)
    t["quiet"] = _summ([d for d in days if abs(d["move"]) < lo], 0)
    for th in thresholds:
        t[f"up_{th}"] = _summ([d for d in days if d["move"] >= th], 1)
        t[f"dn_{th}"] = _summ([d for d in days if d["move"] <= -th], -1)
    return t


def study(data_dir, log=print, syms=None) -> dict:
    import pandas as pd
    c = cfg()
    out = {"version": 1, "built": dt.datetime.now(IST).isoformat(timespec="seconds"), "rules": c, "syms": {}}
    for sym in syms or c["syms"]:
        f = Path(data_dir) / "history" / sym / "minutes.parquet"
        if not f.exists():
            log(f"{sym}: no 1-minute history")
            continue
        from . import histwin as _hw                 # 3.57: recorded days only
        m = _hw.minutes(f, columns=["ts", "open", "high", "low", "close"])
        t = pd.to_datetime(m["ts"], unit="s", utc=True).dt.tz_convert("Asia/Kolkata")
        m["day"], m["mn"] = t.dt.date, t.dt.hour * 60 + t.dt.minute
        m = m[(m["mn"] >= 555) & (m["mn"] <= 929)]
        per = {k: [] for k in c["checkpoints"]}
        names = []
        for day, g in m.groupby("day"):
            if len(g) < 300:
                continue
            arr = [g[k].to_numpy(float) for k in ("open", "high", "low", "close")]
            mn = g["mn"].to_numpy()
            ok = False
            for name, cut in c["checkpoints"].items():
                x = day_facts(mn, *arr, int(cut), int(c["exit_min"]), float(c["stop_buffer_pct"]))
                if x:
                    x["day"] = str(day)
                    per[name].append(x)
                    ok = True
            if ok:
                names.append(str(day))
        if not names:
            continue
        mid = names[len(names) // 2]
        s = {"from": names[0], "to": names[-1], "days": len(names), "split": mid, "checkpoints": {}}
        for name, days in per.items():
            s["checkpoints"][name] = {"all": table(days, c["thresholds"]),
                                      "first_half": table([d for d in days if d["day"] < mid], c["thresholds"]),
                                      "second_half": table([d for d in days if d["day"] >= mid], c["thresholds"])}
        x = s["checkpoints"].get("11:00", {}).get("all", {})
        log(f"{sym}: {len(names)} days {names[0]}..{names[-1]}; 11:00 +0.5%: low already in "
            f"{(x.get('up_0.5') or {}).get('low_in')}% of {(x.get('up_0.5') or {}).get('n')}, all days {(x.get('all') or {}).get('low_in')}%")
        out["syms"][sym] = s
    p = out_path(data_dir)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, default=str))
    tmp.replace(p)
    return {"syms": list(out["syms"]), "file": str(p)}


# ---------------------------------------------------------------- live
def _last_checkpoint(now: dt.datetime, c: dict):
    m = now.hour * 60 + now.minute
    best = None
    for name, cut in sorted(c["checkpoints"].items(), key=lambda kv: kv[1]):
        if m >= int(cut):
            best = (name, int(cut))
    return best


def morning_point(bars, day_open, now: dt.datetime, c: dict | None = None):
    """From today's 1-minute bars ([minute_epoch, o, h, l, c, ...]): (checkpoint name, price at it, morning low, morning
    high, move %), or None before the first checkpoint or when the morning's bars are missing."""
    c = c or cfg()
    now = now.replace(tzinfo=IST) if now.tzinfo is None else now.astimezone(IST)
    cp = _last_checkpoint(now, c)
    if not cp or not bars:
        return None
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    cut_ts = day0.timestamp() + cp[1] * 60
    open_ts = day0.timestamp() + 555 * 60
    rows = [r for r in bars if open_ts <= r[0] < cut_ts]
    if not rows or rows[0][0] > open_ts + 60:             # the 09:15 bar (or 09:16) must be there
        return None
    o0 = float(day_open or rows[0][1])
    if not o0:
        return None
    p = float(rows[-1][4])
    return cp[0], p, float(min(r[3] for r in rows)), float(max(r[2] for r in rows)), (p / o0 - 1) * 100


def read(data_dir, sym: str, bars, day_open, now: dt.datetime) -> dict | None:
    """The index's read for today's last checkpoint passed: the odds that today's low / high is already in, from the
    saved study. None when there is no study, no checkpoint yet or no morning bars."""
    c = cfg()
    st = ((load(data_dir) or {}).get("syms") or {}).get(sym)
    pt = morning_point(bars, day_open, now, c)
    if not st or not pt:
        return None
    name, p, lo, hi, mv = pt
    tb = ((st.get("checkpoints") or {}).get(name) or {})
    allt = tb.get("all") or {}
    side = 1 if mv > 0 else -1
    pick, th_used = None, None
    for th in sorted(c["thresholds"]):
        if abs(mv) >= th:
            x = allt.get(f"{'up' if side > 0 else 'dn'}_{th}") or {}
            if (x.get("n") or 0) >= int(c["min_n"]):
                pick, th_used = x, th
    base = allt.get("all") or {}
    out = {"at": name, "move": round(mv, 2), "price": round(p, 2), "low": round(lo, 2), "high": round(hi, 2),
           "days": st.get("days"), "from": st.get("from"), "to": st.get("to"), "base_low_in": base.get("low_in"),
           "base_high_in": base.get("high_in")}
    if pick is None:
        q = allt.get("quiet") or {}
        out.update(kind="quiet", n=q.get("n"), low_in=q.get("low_in"), high_in=q.get("high_in"),
                   words=f"{name} check: {mv:+.2f}% from the open: no read (a quiet morning). On such days the low was "
                         f"already in by {name} on {q.get('low_in')}%, the high on {q.get('high_in')}% ({q.get('n')} days).")
        return out
    halves = [((tb.get(h) or {}).get(f"{'up' if side > 0 else 'dn'}_{th_used}") or {}) for h in ("first_half", "second_half")]
    key, lvl = ("low_in", lo) if side > 0 else ("high_in", hi)
    beyond = pick.get("close_above") if side > 0 else (None if pick.get("close_above") is None else round(100 - pick["close_above"], 1))
    both = [hh.get(key) for hh in halves if hh.get("n")]
    out.update(kind="low_in" if side > 0 else "high_in", threshold=th_used, n=pick.get("n"), odds=pick.get(key),
               level=round(lvl, 2), close_beyond=beyond, halves=both, trade_r=pick.get("trade_r"),
               words=(f"{name} check: {mv:+.2f}% from the open (≥ {'+' if side > 0 else '−'}{th_used}%): today's "
                      f"{'low' if side > 0 else 'high'} ({lvl:,.0f}) was already in on {pick.get(key)}% of such days "
                      f"({pick.get('n')} days; all days {base.get(key)}%). It closed {'above' if side > 0 else 'below'} the "
                      f"{name} price on {beyond}%: the extreme, not the direction."))
    return out


def morning(bars, day_open, now: dt.datetime, iv_pct, direction: str) -> dict | None:
    """Any symbol: the move at the last checkpoint vs alert_k_sigma x the day's priced move -> the alert is with the
    morning move, against it, or the morning was quiet. For the alert record only (weight 0)."""
    c = cfg()
    pt = morning_point(bars, day_open, now, c)
    if not pt or direction not in ("up", "down"):
        return None
    name, p, lo, hi, mv = pt
    try:
        k = float(c["alert_k_sigma"]) * float(iv_pct) / math.sqrt(252)
    except (TypeError, ValueError):
        return None
    if not k or not math.isfinite(k) or k <= 0:
        return None
    d = 1 if direction == "up" else -1
    side = 1 if mv >= k else (-1 if mv <= -k else 0)
    rel = "quiet" if side == 0 else ("with" if side == d else "against")
    return {"at": name, "move": round(mv, 2), "k": round(k, 2), "rel": rel, "low": round(lo, 2), "high": round(hi, 2)}


def status(data_dir) -> dict:
    s = load(data_dir) or {}
    return {"built": s.get("built"), "syms": {k: {"days": v.get("days"), "from": v.get("from"), "to": v.get("to")}
                                             for k, v in (s.get("syms") or {}).items()}}
