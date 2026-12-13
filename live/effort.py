"""3.60 effort vs result at a level (Mandeep, 13 Dec 2026, 04:51: "Banao" - reels 19 and 20 of claude/reels_1213.md).

At a level, one side tries very hard (a 5-minute candle's delta far beyond its recent candles), price makes no new
extreme after it, and within a few candles the other side takes over (opposite delta and a close beyond the effort
candle). Long at support (heavy selling absorbed), short at resistance (heavy buying absorbed).

Gun (this file), on the day's saved footprint (data/footprint/<day>.npz, live/footprint.py: every classified trade
per minute and price; a stock itself, an index's near-month futures):
  - 5-minute candles with delta (buy - sell) from live/footprint.py candles();
  - levels of the same instrument: yesterday's high / low / close (yesterday's footprint, or the recording for a stock),
    today's opening range (first 15 minutes) high / low, VWAP so far, the day's high / low before the candle;
  - effort: delta z-score against the previous `z_lookback` candles at least `z_min` (selling at support, buying at
    resistance), the candle within `touch_atr` x ATR(5m) of a level on that side;
  - no result: the next candles make no extreme beyond the effort candle by more than `slack_atr` x ATR;
  - takeover: within `takeover_bars` candles, a candle with the opposite delta closing beyond the effort candle's other
    end -> the signal at that candle's close; stop beyond the extreme since the effort candle.
Graded on the same instrument's 1-minute bars: +`target_r` R before -1 R within `horizon_min` minutes (else the move at
the end, in R). The same rules without the effort condition (a level touch, no new extreme, a takeover close) are
graded alongside as the yardstick: the footprint is worth something only if effort beats it.
Shadow: computes and records only (data/effort/<day>.json, data/effort.json). Bullets: rules/effort.json.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path

import numpy as np

RULES = Path(__file__).resolve().parents[1] / "rules" / "effort.json"
DIR, FILE = "effort", "effort.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = {"on": True, "tf": 5, "z_lookback": 20, "z_min_hist": 6, "z_min": 2.5, "touch_atr": 0.25, "slack_atr": 0.1,
           "takeover_bars": 3, "target_r": 1.5, "horizon_min": 60, "last_signal": "15:00", "min_r_atr": 0.2}
_LOCK = threading.Lock()


def cfg() -> dict:
    try:
        return {**DEFAULT, **json.loads(RULES.read_text())}
    except Exception:
        return dict(DEFAULT)


def _atr(h, l, c, n=14):
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    out = np.full(len(tr), np.nan)
    for i in range(len(tr)):
        if i >= 2:
            out[i] = tr[max(0, i - n + 1):i + 1].mean()
    return out


def find(cd: list, levels: dict, c: dict | None = None, effort: bool = True) -> list:
    """Signals on one instrument's 5-minute footprint candles (oldest first; each with t, o, h, l, c, delta).
    levels: {"name": price} fixed for the day; the opening range, VWAP and the day's high / low come in cd's own
    "lv" field per candle (the values known at that candle's start)."""
    c = c or cfg()
    if len(cd) < 8:
        return []
    o, h, l, cl, de = (np.array([x[k] for x in cd], float) for k in ("o", "h", "l", "c", "delta"))
    atr = _atr(h, l, cl)
    n_look, n_min, zmin = int(c["z_lookback"]), int(c["z_min_hist"]), float(c["z_min"])
    tb = int(c["takeover_bars"])
    out, used = [], -1
    for i in range(n_min, len(cd) - 1):
        if i <= used or not np.isfinite(atr[i]) or atr[i] <= 0:
            continue
        past = de[max(0, i - n_look):i]
        sd = float(past.std())
        z = (de[i] - float(past.mean())) / sd if sd > 0 else 0.0
        lv = {**levels, **(cd[i].get("lv") or {})}
        tol, slack = float(c["touch_atr"]) * atr[i], float(c["slack_atr"]) * atr[i]
        for side in (1, -1):                    # 1: long at support, -1: short at resistance
            if effort and not ((side == 1 and z <= -zmin) or (side == -1 and z >= zmin)):
                continue
            ext = l[i] if side == 1 else h[i]
            near = [(k, v) for k, v in lv.items() if v and abs(ext - v) <= tol
                    and ((side == 1 and cl[i] >= v - tol) or (side == -1 and cl[i] <= v + tol))]
            if not near:
                continue
            lvl = min(near, key=lambda kv: abs(ext - kv[1]))
            stop = ext
            for j in range(i + 1, min(len(cd), i + 1 + tb)):
                if (side == 1 and l[j] < ext - slack) or (side == -1 and h[j] > ext + slack):
                    break                                      # a new extreme: the effort got a result
                stop = min(stop, l[j]) if side == 1 else max(stop, h[j])
                if (side == 1 and de[j] > 0 and cl[j] > h[i]) or (side == -1 and de[j] < 0 and cl[j] < l[i]):
                    R = (cl[j] - stop) * side
                    if R >= float(c["min_r_atr"]) * atr[i]:
                        out.append({"i": i, "j": j, "t": int(cd[j]["t"]), "dir": side, "entry": round(float(cl[j]), 2),
                                    "stop": round(float(stop), 2), "R": round(float(R), 2), "z": round(float(z), 2),
                                    "level": lvl[0], "level_px": round(float(lvl[1]), 2), "atr": round(float(atr[i]), 2)})
                        used = j
                    break
            if used >= i:
                break
    return out


def grade(sig: dict, bm, bh, bl, bc, c: dict | None = None) -> dict:
    """+target R before -1 R within the horizon on the 1-minute bars after the signal (bm: minute starts, local epoch)."""
    c = c or cfg()
    t0, d, e, R = sig["t"], sig["dir"], sig["entry"], sig["R"]
    tgt = e + d * float(c["target_r"]) * R
    sel = np.nonzero((bm >= t0) & (bm < t0 + 60 * int(c["horizon_min"])))[0]
    for k in sel:
        if (d == 1 and bl[k] <= sig["stop"]) or (d == -1 and bh[k] >= sig["stop"]):
            return {"result": "stop", "r": -1.0}
        if (d == 1 and bh[k] >= tgt) or (d == -1 and bl[k] <= tgt):
            return {"result": "target", "r": float(c["target_r"])}
    if not len(sel):
        return {"result": "no data", "r": None}
    return {"result": "time", "r": round(float((bc[sel[-1]] - e) * d / R), 3)}


def _instrument(bk, key, c):
    """5-minute candles with delta and each candle's opening-range / VWAP / day high-low known at its start."""
    from . import footprint as FP
    M, P, B, S, BM, O, H, L, C = bk.export(key)
    if not len(BM):
        return None
    t0 = FP.session_start(bk.d0)
    cds = FP.candles(M, P, B, S, BM, O, H, L, C, t0, int(c["tf"]), n=400, c={**FP.cfg(), "candles": 400})["candles"]
    if len(cds) < 8:
        return None
    off = FP.IST_OFFSET                                 # candles' t are local-epoch; the minute bars are true epoch
    vol = B.astype(float) + S.astype(float)
    pv = (P.astype(float) / 100) * vol
    o15 = (BM >= t0) & (BM < t0 + 15 * 60)
    orh, orl = (float(H[o15].max()), float(L[o15].min())) if o15.any() else (None, None)
    for x in cds:
        start = x["t"] - off
        before = M < start
        bb = BM < start
        lv = {}
        if orh is not None and start >= t0 + 15 * 60:
            lv.update({"opening range high": orh, "opening range low": orl})
        if before.any() and vol[before].sum() > 0:
            lv["VWAP"] = float(pv[before].sum() / vol[before].sum())
        if bb.sum() >= 15:
            lv.update({"day high": float(H[bb].max()), "day low": float(L[bb].min())})
        x["lv"] = lv
        x["t"] = start
    keep = (BM >= t0) & (BM < t0 + 375 * 60)
    return cds, (BM[keep], H[keep], L[keep], C[keep])


def day_signals(data_dir, day: str, c: dict | None = None) -> list:
    from . import footprint as FP
    c = c or cfg()
    f = Path(data_dir) / FP.FOLDER / f"{day}.npz"
    if not f.exists():
        return []
    bk = FP.Book.load(f)
    from .doors import prev_session
    yb = None
    fy = Path(data_dir) / FP.FOLDER / f"{prev_session(dt.date.fromisoformat(day)).isoformat()}.npz"
    if fy.exists():
        try:
            yb = FP.Book.load(fy)
        except Exception:
            yb = None
    hh, mm = (int(x) for x in str(c.get("last_signal") or "15:00").split(":"))
    last = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hh, mm), IST).timestamp()
    out = []
    for key in sorted(bk.names):
        if key.startswith(FP.MARKET):
            continue
        sym = (bk.names.get(key) or (key,))[0]
        got = _instrument(bk, key, c)
        if not got:
            continue
        cds, (bm, bh, bl, bc) = got
        fixed = {}
        if yb is not None and key in yb.names:
            _, _, _, _, yBM, yO, yH, yL, yC = yb.export(key)
            if len(yBM):
                fixed = {"yesterday's high": float(yH.max()), "yesterday's low": float(yL.min()), "yesterday's close": float(yC[-1])}
        for eff in (True, False):
            for s in find(cds, fixed, c, effort=eff):
                if s["t"] > last:
                    continue
                g = grade(s, bm, bh, bl, bc, c)
                out.append({"sym": sym, "key": key, "setup": "effort" if eff else "touch", **s, **g,
                            "hm": dt.datetime.fromtimestamp(s["t"], IST).strftime("%H:%M")})
    return out


def candle_deltas(data_dir, day: str, c: dict | None = None) -> dict:
    """3.61: {symbol: [(start epoch, delta), ...]} of the day's 5-minute footprint candles (a stock itself, an index's
    near-month futures), for the exit shadow's delta gate."""
    from . import footprint as FP
    c = c or cfg()
    f = Path(data_dir) / FP.FOLDER / f"{day}.npz"
    if not f.exists():
        return {}
    bk = FP.Book.load(f)
    out = {}
    for key in sorted(bk.names):
        if key.startswith(FP.MARKET):
            continue
        sym = (bk.names.get(key) or (key,))[0]
        got = _instrument(bk, key, c)
        if got:
            out[sym] = [(float(x["t"]), float(x.get("delta") or 0)) for x in got[0]]
    return out


def summarise(rows: list) -> dict:
    def st(xs):
        xs = [x for x in xs if x.get("r") is not None]
        if not xs:
            return {"n": 0}
        r = np.array([x["r"] for x in xs], float)
        return {"n": len(xs), "target_pct": round(100 * sum(1 for x in xs if x["result"] == "target") / len(xs), 1),
                "stop_pct": round(100 * sum(1 for x in xs if x["result"] == "stop") / len(xs), 1),
                "avg_r": round(float(r.mean()), 3), "days": len({x["day"] for x in xs})}
    eff = [x for x in rows if x["setup"] == "effort"]          # not an alert kind: shadow rows only
    return {"effort": st(eff), "touch": st([x for x in rows if x["setup"] == "touch"]),
            "effort_long": st([x for x in eff if x["dir"] == 1]), "effort_short": st([x for x in eff if x["dir"] == -1]),
            "days": len({x["day"] for x in rows})}


def build(data_dir, source: str = "upstox", log=print, today: str | None = None) -> dict:
    from . import footprint as FP
    c = cfg()
    if not c.get("on", True):
        return {}
    data_dir = Path(data_dir)
    with _LOCK:
        d = data_dir / DIR
        d.mkdir(parents=True, exist_ok=True)
        rows, made = [], 0
        for day in FP.saved_days(data_dir):
            f = d / f"{day}.json"
            if f.exists() and day != today:
                try:
                    rows += json.loads(f.read_text())
                    continue
                except Exception:
                    pass
            try:
                rr = [{**r, "day": day} for r in day_signals(data_dir, day, c)]
            except Exception as e:
                log(f"Effort vs result: {day} skipped: {e}")
                continue
            f.write_text(json.dumps(rr))
            made += 1
            rows += rr
        out = {"made": time.time(), **summarise(rows), "rules": {k: c[k] for k in ("z_min", "target_r", "horizon_min", "tf")}}
        (data_dir / FILE).write_text(json.dumps(out))
    if made:
        e, t = out["effort"], out["touch"]
        log(f"Effort vs result: {made} day(s); effort {e.get('n', 0)} signals avg {e.get('avg_r', 0)}R, "
            f"plain level touch {t.get('n', 0)} avg {t.get('avg_r', 0)}R")
    return out


def summary(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / FILE).read_text())
    except Exception:
        return {}
