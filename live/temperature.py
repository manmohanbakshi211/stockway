"""Market temperature (3.32): one reading of which side has the heat right now, and how hot the market is.

Mandeep, 5 Dec 2026: "kya kuch connection change ya ek saath karne se humein ye pata chal sake ki market mein red down
side heat hai the cool green up side temprature ... itna sab kuch hai ye toh pata chale". The app already had every
piece (breadth, VWAP, sectors, buildups, VIX, the stocks' own minute bars) in separate panels; this puts them in one
number with the parts shown.

temp (-100 red .. +100 green) = weighted mean of: share of F&O stocks up on the day, share above VWAP, share up over the
last 30 minutes, Nifty and Bank Nifty vs VWAP, India VIX (rising = red), stocks at the day's high vs low. A description,
not a forecast (checked: it does not tell the next hour's direction). heat (0-100) = how far the stocks have been moving
in the last 30 minutes vs their own typical day, ranked against the history: this one does tell the next hour's size.
Bullets in rules/temperature.json. Information only.
"""
from __future__ import annotations

import json
import math
import statistics
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CFG_FILE = ROOT / "rules" / "temperature.json"


def cfg() -> dict:
    try:
        return json.loads(CFG_FILE.read_text())
    except Exception:
        return {"weights": {}, "scale": {}, "words": {}, "act_cuts": [0.17, 0.24, 0.32, 0.46]}


def _share(k: int, n: int) -> float | None:
    return (2 * k / n - 1) if n else None


def heat_of(act: float | None, cuts: list) -> int | None:
    """0-100 from the market's activity vs the historical fifths (cut points between them)."""
    if act is None or not math.isfinite(act):
        return None
    edges = [0.0] + list(cuts) + [cuts[-1] * 1.8]
    for i in range(len(edges) - 1):
        if act < edges[i + 1]:
            return int(round(20 * i + 20 * (act - edges[i]) / (edges[i + 1] - edges[i])))
    return 100


def words(temp: float | None, heat: int | None, c: dict) -> dict:
    w = c.get("words") or {}
    side = None if temp is None else ("green" if temp >= w.get("green_from", 35) else "red" if temp <= w.get("red_below", -35) else "mixed")
    hw = None if heat is None else ("hot" if heat >= w.get("hot_from", 75) else "warm" if heat >= w.get("warm_from", 55) else
                                    "cold" if heat < w.get("cold_below", 15) else "cool" if heat < w.get("cool_below", 35) else "normal")
    text = {("red", "hot"): "Red and hot: sellers in charge and moving fast",
            ("red", "warm"): "Red and warm: the down side has the heat",
            ("green", "hot"): "Green and hot: buyers in charge and moving fast",
            ("green", "warm"): "Green and warm: the up side has the heat",
            ("mixed", "cold"): "Mixed and cold: chop, little to gain from buying options",
            ("mixed", "cool"): "Mixed and cool: no side in charge, moves are small"}.get((side, hw))
    if not text and side and hw:
        text = f"{side.capitalize()} and {hw}" + (": slow drift" if hw in ("cool", "cold") else "")
    if not text and side:                                  # before 30 minutes of bars there is no heat yet
        text = {"green": "Green: buyers in charge", "red": "Red: sellers in charge", "mixed": "Mixed: no side in charge"}[side]
    tip = None
    if hw in ("cold", "cool"):
        tip = "Option buyers: premiums decay when nothing moves; the next hour is usually small at this heat."
    elif hw in ("hot", "warm"):
        tip = "Option buyers: big moves are likely in the next hour, but which way is not known from this."
    return {"side": side, "heat_word": hw, "text": text, "tip": tip}


def compute(metrics: dict, market: dict, bars: dict, daily: dict, vix_chg: float | None, sector_of=None, c: dict | None = None) -> dict | None:
    """metrics: sym -> app metrics (chg_pct, vs_vwap_pct, is_index ...); market: the app's breadth block; bars: sym ->
    Bars (1-minute); daily: sym -> {"d_ohlc": [...]}."""
    c = c or cfg()
    st = [m for m in (metrics or {}).values() if not m.get("is_index") and m.get("chg_pct") is not None]
    if len(st) < 20:
        return None
    b = (market or {}).get("breadth") or {}
    parts = {}
    up = sum(1 for m in st if m["chg_pct"] > 0)
    parts["breadth"] = _share(up, len(st))
    parts["vwap"] = _share(sum(1 for m in st if (m.get("vs_vwap_pct") or 0) > 0), len(st))
    r30, acts, sec = [], [], {}
    for m in st:
        s = m.get("sym")
        bb = bars.get(s) if bars else None
        cl = bb.closes(31) if bb else []
        if len(cl) >= 31 and cl[0]:
            x = cl[-1] / cl[0] - 1
            r30.append(x)
            rows = [r for r in ((daily or {}).get(s) or {}).get("d_ohlc") or [] if r and r[1]]
            if len(rows) >= 10:
                md = statistics.median([(float(r[2]) - float(r[3])) / float(r[1]) for r in rows[-21:-1]])
                if md > 0:
                    acts.append((max(cl) - min(cl)) / cl[-1] / md)
        if sector_of:
            k = sector_of(s)
            if k:
                sec.setdefault(k, []).append(m)
    parts["last30"] = _share(sum(1 for x in r30 if x > 0), len(r30)) if len(r30) >= 20 else None
    sc = c.get("scale") or {}
    for key, sym, sk in (("nifty_vwap", "NIFTY", "nifty_vwap_pct"), ("bank_vwap", "BANKNIFTY", "bank_vwap_pct")):
        v = ((metrics or {}).get(sym) or {}).get("vs_vwap_pct")
        parts[key] = math.tanh(float(v) / float(sc.get(sk, 0.3))) if v is not None else None
    parts["vix"] = -math.tanh(float(vix_chg) / float(sc.get("vix_chg_pct", 5))) if vix_chg is not None else None
    hi, lo = b.get("at_high") or 0, b.get("at_low") or 0
    parts["highs_lows"] = (hi - lo) / (hi + lo) if hi + lo >= 5 else None
    w = c.get("weights") or {}
    num = sum(float(w.get(k, 1)) * v for k, v in parts.items() if v is not None)
    den = sum(float(w.get(k, 1)) for k, v in parts.items() if v is not None)
    temp = round(100 * num / den) if den else None
    act = statistics.median(acts) if len(acts) >= 20 else None
    heat = heat_of(act, c.get("act_cuts") or [0.17, 0.24, 0.32, 0.46])
    sectors = []
    for k, ms in sec.items():
        if len(ms) < 3:
            continue
        sh = _share(sum(1 for m in ms if m["chg_pct"] > 0), len(ms))
        vw = _share(sum(1 for m in ms if (m.get("vs_vwap_pct") or 0) > 0), len(ms))
        sectors.append({"sector": k, "temp": round(50 * (sh + vw)), "chg": round(statistics.mean(m["chg_pct"] for m in ms), 2),
                        "n": len(ms)})
    sectors.sort(key=lambda x: -x["temp"])
    return {"temp": temp, "heat": heat, "act": round(act, 3) if act is not None else None, **words(temp, heat, c),
            "parts": {k: (round(100 * v) if v is not None else None) for k, v in parts.items()},
            "stocks": len(st), "sectors": sectors, "at": time.time()}
