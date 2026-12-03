"""Zones (3.29, gun): the first-hour range (no-trade zone inside it after 10:15) and the last hour's box, with targets and
their odds, from today's 1-minute bars. Drawn on the chart and used by two follower accounts on trial.

Mandeep, 3 Dec 2026: traders feel confident from their chart markings (consolidation ranges, no-trade zones, retests,
how far price can go) -> "bana bhai bana".

What the checks said before building:
  - Our paper trades (20 recorded days, 11 with every symbol's minute bars, 1 lot each): entries after 10:15 while the
    price was inside the first-hour range averaged -Rs470 (167 trades) vs -Rs252 outside (217). Entries after a calm
    last hour (its range at most ~1% of the price) -Rs8.0K on 260 trades vs -Rs1.2L on 260 after a wilder hour; but
    measured against each symbol's own usual hourly range the pattern was not clean, so it mostly says "don't chase a
    symbol in a wild hour".
  - 5 years of Nifty / Bank Nifty 1-minute bars (2022-26): the first-hour range was broken later in the day on 96% /
    95% of days, on both sides 23% / 21%; after the first break price went 0.5x the range further on 54% / 51%, 1x on
    25% / 24%; the day closed back inside it 36% / 42%. A tight last-hour box (Nifty <= 0.19%, Bank Nifty <= 0.25% of
    the price) broke within the next hour 90% / 88% of the time, but after the break went back to the box's middle
    before reaching 1x the box's height 61% of the time (1x first 35%): most tight-box breakouts are traps. A wide box:
    broke 74% / 71%, 1x first 25%, back to the middle first 45% / 44%.
  - The Lab (5 years, real option prices): consolidation-box and squeeze breakouts lose for option buyers on their own.
So these are markings with their record, not signals. The odds are dated data in rules/zones.json.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .clock import IST

RULES = Path(__file__).resolve().parents[1] / "rules" / "zones.json"
DEFAULTS = {"ib_end": "10:15", "box_min": 60, "calm_pct": 1.0, "record": {}}


def cfg() -> dict:
    try:
        c = json.loads(RULES.read_text())
    except Exception:
        c = {}
    return {**DEFAULTS, **{k: v for k, v in c.items() if k in DEFAULTS}}


def _hm(ts: float) -> str:
    return dt.datetime.fromtimestamp(float(ts), IST).strftime("%H:%M")


def compute(rows: list, sym: str | None = None, c: dict | None = None) -> dict | None:
    """rows: today's 1-minute bars [ts, o, h, l, c, (v)] (one session). {"ib", "box", "inside_ib", "calm", ...}."""
    c = c or cfg()
    rows = [r for r in (rows or []) if r and len(r) >= 5]
    if len(rows) < 5:
        return None
    rows = sorted(rows, key=lambda r: r[0])
    day = dt.datetime.fromtimestamp(float(rows[-1][0]), IST).date()
    rows = [r for r in rows if dt.datetime.fromtimestamp(float(r[0]), IST).date() == day]
    if not rows:
        return None
    end = str(c["ib_end"])
    first = [r for r in rows if "09:15" <= _hm(r[0]) < end]
    last_px = float(rows[-1][4])
    done = _hm(rows[-1][0]) >= end
    out = {"day": day.isoformat(), "px": last_px}
    if first:
        H, L = max(float(r[2]) for r in first), min(float(r[3]) for r in first)
        h = H - L
        ib = {"h": round(H, 2), "l": round(L, 2), "pct": round(h / last_px * 100, 2) if last_px else None, "done": done}
        if done and h > 0:
            ib.update(up_half=round(H + 0.5 * h, 2), up_1x=round(H + h, 2), dn_half=round(L - 0.5 * h, 2), dn_1x=round(L - h, 2))
        out["ib"] = ib
        out["inside_ib"] = bool(L <= last_px <= H) if done else None
    n = int(c["box_min"])
    if len(rows) >= max(20, n // 2):
        w = rows[-n:]
        bh, bl = max(float(r[2]) for r in w), min(float(r[3]) for r in w)
        pct = (bh - bl) / last_px * 100 if last_px else None
        rec = ((c.get("record") or {}).get("box") or {}).get(sym if sym in ("NIFTY", "BANKNIFTY") else "", {})
        kind = None
        if pct is not None and rec.get("tight_cut_pct") is not None:
            kind = "tight" if pct <= float(rec["tight_cut_pct"]) else "wide" if pct >= float(rec["wide_cut_pct"]) else "normal"
        out["box"] = {"h": round(bh, 2), "l": round(bl, 2), "pct": round(pct, 2) if pct is not None else None, "minutes": len(w),
                      "up_1x": round(bh + (bh - bl), 2), "dn_1x": round(bl - (bh - bl), 2), "kind": kind}
        out["calm"] = bool(pct is not None and pct <= float(c["calm_pct"]))
    return out


def levels(z: dict | None) -> list:
    """Chart lines (group "zones") for live/chartdata.py: [(name, price, color, style)]."""
    if not z:
        return []
    out = []
    ib = z.get("ib") or {}
    if ib.get("h"):
        tag = "1st hr" if ib.get("done") else "1st hr so far"
        out += [(f"{tag} high", ib["h"], "#6B5B95", 0), (f"{tag} low", ib["l"], "#6B5B95", 0)]
        if ib.get("done") and ib.get("up_half"):
            out += [("1st hr +0.5x", ib["up_half"], "#6B5B95", 3), ("1st hr -0.5x", ib["dn_half"], "#6B5B95", 3)]
    bx = z.get("box") or {}
    if bx.get("h"):
        out += [(f"Last hr high ({bx['pct']}%)", bx["h"], "#2E7D7A", 2), ("Last hr low", bx["l"], "#2E7D7A", 2)]
    return out


def card(z: dict | None, sym: str, c: dict | None = None) -> dict | None:
    """The side card's facts: the zone now and the record that goes with it."""
    if not z:
        return None
    c = c or cfg()
    rec = c.get("record") or {}
    key = sym if sym in ("NIFTY", "BANKNIFTY") else None
    ibr = (rec.get("ib") or {}).get(key) if key else None
    bxr = (rec.get("box") or {}).get(key) if key else None
    bx = z.get("box") or {}
    return {"ib": z.get("ib"), "inside_ib": z.get("inside_ib"), "box": bx, "calm": z.get("calm"),
            "ib_record": ibr, "box_record": (bxr or {}).get(bx.get("kind")) if bxr and bx.get("kind") else None,
            "box_cuts": {k: bxr.get(k) for k in ("tight_cut_pct", "wide_cut_pct")} if bxr else None,
            "live": rec.get("live"), "span": rec.get("span")}
