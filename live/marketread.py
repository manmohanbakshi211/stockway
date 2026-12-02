"""3.23 Market read: every direction read the app has for a symbol, side by side, with how far each can be trusted.

Mandeep, 2 Dec 2026 (plan step 5): the day type, Disha, MindGame, Trend Rider, the market regime and the option build-up
each sit in their own panel and sometimes say opposite things. This puts them in one list: what each says (up / down /
no view), how strongly, for what horizon, and its measured record (or "not graded"), then a count ("3 say up, 1 says
down, 2 no view") and whether they fight. It decides nothing and changes no alert or trade: it only reads.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .clock import IST

INDEXES = ("NIFTY", "BANKNIFTY")


def _j(p: Path) -> dict:
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}


def _one(id_, name, horizon, says, strength=None, detail="", record="not graded", trusted=None, of=None):
    return {"id": id_, "name": name, "horizon": horizon, "says": says, "strength": None if strength is None else int(round(strength)),
            "detail": detail, "record": record, "trusted": trusted, "of": of}


def disha(data_dir, sym, day) -> dict:
    ix = sym if sym in INDEXES else "NIFTY"
    try:
        from lab import disha as DS
        r = DS.now_read(ix, day)
    except Exception:
        r = None
    cps = _j(Path(data_dir) / "disha.json").get("checkpoints") or {}
    if not r or r.get("p_up") is None:
        best = max((cp.get("champion") or {} for cp in cps.values()), key=lambda c: c.get("acc") or 0, default={})
        rec = f"best checkpoint right {best.get('acc')}% vs {best.get('acc_base')}% base on days it never saw" if best else "not graded yet"
        return _one("disha", "Disha (rest of the day)", "rest of day", "none", detail="no read yet (first at 10:15)", record=rec, of=ix)
    p = float(r["p_up"])
    cp = cps.get(str(int(_at_min(r.get("at"))))) or {}
    ch = cp.get("champion") or {}
    rec = f"right {ch.get('acc', '–')}% vs {ch.get('acc_base', '–')}% base on days it never saw" if ch else "not graded yet"
    says = "up" if p > 52 else "down" if p < 48 else "none"
    return _one("disha", "Disha (rest of the day)", "rest of day", says, abs(p - 50) * 2,
                f"{p:.0f}% chance up from {r.get('at')}", rec, bool(r.get("trusted")), ix)


def _at_min(hhmm) -> int:
    try:
        h, m = str(hhmm).split(":")
        return (int(h) * 60 + int(m)) - (9 * 60 + 15)
    except Exception:
        return -1


def daytype(data_dir, sym, day) -> dict:
    ix = sym if sym in INDEXES else "NIFTY"
    try:
        from lab import daytype as DT
        r = DT.NOW.get(ix)
        r = r if r and r.get("day") == day else None
    except Exception:
        r = None
    info = _j(Path(data_dir) / "daytype.json")
    hint = info.get("trend_dir_hint")
    rec = (f"trend days: direction right {hint}% of the time" if hint is not None else "not graded") \
        + ("; trusted" if info.get("trusted") else "")
    if not r:
        return _one("daytype", "Day type", "rest of day", "none", detail="no read yet (first at 9:45)", record=rec, of=ix)
    pr = r.get("probs") or {}
    call = max(pr, key=lambda k: pr[k] or 0) if pr else "?"
    if r.get("trend") and r.get("dir"):
        return _one("daytype", "Day type", "rest of day", "up" if r["dir"] > 0 else "down", pr.get("trend"),
                    f"trend day ({pr.get('trend', 0):.0f}%) from {r.get('at')}", rec, bool(info.get("trusted")), ix)
    return _one("daytype", "Day type", "rest of day", "none", None,
                f"{call} day so far ({', '.join(f'{k} {v:.0f}%' for k, v in pr.items() if v is not None)}): no direction",
                rec, bool(info.get("trusted")), ix)


def regime(e, sym) -> dict:
    g = (getattr(e, "regimes", {}) or {}).get(sym) or {}
    lab = str(g.get("label") or "")
    if not lab:
        return _one("regime", "Market right now", "now", "none", detail="no read (scanner off)")
    says = "up" if lab.startswith("Trend up") else "down" if lab.startswith("Trend down") else "none"
    return _one("regime", "Market right now", "now", says, None, lab,
                "describes now, not a forecast; alerts that chase a running trend did worst (3.22)")


def mind(mg, sym) -> list:
    """MindGame's lean without its AI message: small timeframes (1-5 min) and the bigger picture (15 min to 1 week)."""
    if mg is None:
        return []
    try:
        from .mindgame import combine
        import time as _t
        small, _ = mg.small(sym, ("1m", "3m", "5m"))
        b = mg.big.get(sym) or {}
        big = {tf: r for tf, r in (b.get("reads") or {}).items() if tf not in small} if _t.time() - b.get("at", 0) < 600 else {}
    except Exception:
        return []
    out = []
    for id_, name, hz, reads in (("mind_small", "Buyers / sellers, 1-5 min (MindGame)", "next minutes", small),
                                 ("mind_big", "Bigger picture, 15 min to 1 week (MindGame)", "hours to days", big)):
        if not reads:
            out.append(_one(id_, name, hz, "none", detail="no read" + (" (open the timeframe charts once)" if id_ == "mind_big" else "")))
            continue
        c = combine(reads)
        says = "up" if c["lean"] == "buyers" else "down" if c["lean"] == "sellers" else "none"
        tfs = (", ".join(c.get("up_tfs") or []) or "–", ", ".join(c.get("down_tfs") or []) or "–")
        out.append(_one(id_, name, hz, says, abs(c["bias"]), f"lean {c['bias']:+d}; buyers on {tfs[0]}, sellers on {tfs[1]}",
                        "on trial: each behaviour graded (Results); no verdict yet"))
    return out


def rider(e, sym) -> dict:
    r = (getattr(getattr(e, "rider", None), "read", {}) or {}).get(sym)
    rd = (r or {}).get("readings") or {}
    try:
        up, dn = int(rd["up"]["agree"]["families"]), int(rd["down"]["agree"]["families"])
    except Exception:
        return _one("rider", "Trend Rider agreement", "next hour", "none", detail="no read (needs closed 5-min bars today)")
    says = "up" if up > dn else "down" if dn > up else "none"
    return _one("rider", "Trend Rider agreement", "next hour", says, abs(up - dn) / max(1, up + dn) * 100,
                f"{up} indicator families agree up, {dn} down", "on trial: its own paper account (Trend Rider)")


def options(e, sym) -> dict:
    m = (getattr(e, "metrics", {}) or {}).get(sym) or {}
    s, lab, pcr = m.get("buildup_sign"), m.get("buildup"), m.get("pcr")
    if not s and not lab:
        return _one("options", "Futures OI build-up", "now", "none", detail="no read (scanner off)")
    says = "up" if (s or 0) > 0 else "down" if (s or 0) < 0 else "none"
    return _one("options", "Futures OI build-up", "now", says, None,
                f"{lab or '–'}" + (f"; put-call ratio {pcr:.2f}" if isinstance(pcr, (int, float)) else ""), "not graded")


def opening_drive(e, sym) -> dict:
    """3.25 Gap and go (rules/opening_drive.json): a gap of gap_min % and, from 9:30, a move of drive_min % from today's
    open the same way; read until `until` (noon), with its 5-year record."""
    ix = sym if sym in INDEXES else "NIFTY"
    try:
        c = json.loads((Path(__file__).resolve().parents[1] / "rules" / "opening_drive.json").read_text())
    except Exception:
        c = {"gap_min": 0.25, "drive_min": 0.3, "from": "09:30", "until": "12:00", "record": "not graded"}
    name, rec = "Opening drive (gap and go)", c.get("record") or "not graded"
    now = e.clock.now()
    hm = now.strftime("%H:%M")
    m = (getattr(e, "metrics", {}) or {}).get(ix) or {}
    spot, ch = m.get("spot"), m.get("chg_pct")
    try:
        bars = e.charts.today_bars(ix) if getattr(e, "charts", None) else []
    except Exception:
        bars = []
    if not spot or ch is None or not bars:
        return _one("odrive", name, "until noon", "none", detail="no read (needs today's prices)", record=rec, of=ix)
    if hm < str(c.get("from", "09:30")):
        return _one("odrive", name, "until noon", "none", detail=f"forming: read from {c.get('from')}", record=rec, of=ix)
    if hm > str(c.get("until", "12:00")):
        return _one("odrive", name, "until noon", "none", detail=f"over for today (it reads until {c.get('until')})", record=rec, of=ix)
    pc = float(spot) / (1 + float(ch) / 100)
    o = float(bars[0][1])
    gap, drive = (o / pc - 1) * 100, (float(spot) / o - 1) * 100
    g, dmin = float(c.get("gap_min", 0.25)), float(c.get("drive_min", 0.3))
    says = "down" if (gap <= -g and drive <= -dmin) else "up" if (gap >= g and drive >= dmin) else "none"
    det = f"gap {gap:+.2f}%, since the open {drive:+.2f}%" + ("" if says != "none" else
                                                                f" (needs a {g}% gap and a {dmin}% move the same way)")
    return _one("odrive", name, "until noon", says, min(100, abs(drive) * 100) if says != "none" else None, det, rec, None, ix)


def read(e, sym: str, mg=None) -> dict:
    sym = sym.upper()
    day = e.clock.now().date().isoformat()
    rows = [opening_drive(e, sym), disha(e.data_dir, sym, day), daytype(e.data_dir, sym, day), *mind(mg, sym), rider(e, sym),
            regime(e, sym), options(e, sym)]
    n = {k: sum(1 for r in rows if r["says"] == k) for k in ("up", "down", "none")}
    rec_rows = [r for r in rows if r["id"] in ("disha", "daytype") and r["says"] != "none"]
    if n["up"] and n["down"]:
        sm = f"Mixed: {n['up']} say up, {n['down']} say down, {n['none']} no view"
    elif n["up"] or n["down"]:
        k = "up" if n["up"] else "down"
        sm = f"{n[k]} say {k}, none say {'down' if k == 'up' else 'up'}, {n['none']} no view"
    else:
        sm = "No read has a direction right now"
    return {"sym": sym, "day": day, "at": dt.datetime.now(IST).strftime("%H:%M"), "reads": rows, "count": n,
            "conflict": bool(n["up"] and n["down"]), "summary": sm,
            "measured": [f"{r['name']}: {r['says']}" for r in rec_rows],
            "note": "Information only: no alert or trade uses this list. Disha, the day type and the opening drive have a "
                    "record measured on days they never saw; the rest are on trial or descriptive."}
