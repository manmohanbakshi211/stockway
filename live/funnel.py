"""3.56 Technical funnel (gun): a professional trader's checklist, from chart facts only.

Mandeep, 11 Dec 2026: "alerts ko better karna chahiye ek professional trader ki tarah ... funnel better karni hai. Aisa
na ho ki kuch bhi baised ho technical analysis ke ilawa." Every directional alert is graded from its own chart facts:
the evidence the scanner wrote on it (live/record.py evidence: VWAP side, last 15 minutes, opening range, order flow,
volume, market) and its chart levels (data.levels.rr, the reward to the next level over the risk to the chart stop).
No model, news, global cue or AI enters the grade.

Which checks count, which must pass and the grade bars are bullets (rules/funnel.json). A: every scored check passes;
B: the bar for B; C: anything less, or a must-pass check failing. A check the alert carries no fact for counts as not
passed (the scanner writes the opening-range fact only outside the range and the volume fact only at 1.5x+).
Reads the alert only: nothing here trades, sends or changes an alert."""
from __future__ import annotations

import json
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / "rules" / "funnel.json"
_C: dict = {}


def cfg() -> dict:
    try:
        m = RULES.stat().st_mtime
        if _C.get("m") != m:
            _C.update(m=m, c=json.loads(RULES.read_text()))
        return _C["c"]
    except Exception:
        return {"checks": [], "info": [], "grades": {"A": 99, "B": 99}}


def _evidence(d: dict) -> list:
    return [(str(e.get("label") or "").lower(), bool(e.get("agree"))) for e in (d.get("evidence") or []) if isinstance(e, dict)]


def _match(ev: list, pats: list):
    """True / False from the first evidence line containing one of the patterns; None when the alert has none."""
    for lb, ag in ev:
        if any(p in lb for p in pats):
            return ag
    return None


def grade(a: dict) -> dict | None:
    """{"grade": "A" | "B" | "C", "score": passed, "of": scored, "must_ok": bool, "checks": [...], "info": [...]}.
    None for an alert with no direction."""
    if (a or {}).get("direction") not in ("up", "down"):
        return None
    c = cfg()
    d = a.get("data") or {}
    ev = _evidence(d)
    rr = (d.get("levels") or {}).get("rr")
    checks, passed, must_ok = [], 0, True
    for ck in c.get("checks") or []:
        if ck.get("rr_min") is not None:
            ok = None if rr is None else float(rr) >= float(ck["rr_min"])
        else:
            ok = _match(ev, [p.lower() for p in ck.get("match") or []])
        good = ok is True
        passed += good
        if ck.get("must") and not good:
            must_ok = False
        checks.append({"id": ck["id"], "label": ck.get("label") or ck["id"], "ok": ok, "must": bool(ck.get("must"))})
    info = []
    up = a["direction"] == "up"
    for ck in c.get("info") or []:
        if ck["id"] == "daily":
            tr = ((d.get("bigger") or {}).get("daily") or {}).get("trend")
            ok = None if tr is None else ((tr >= 0) if up else (tr <= 0))
        else:
            ok = _match(ev, [p.lower() for p in ck.get("match") or []])
        info.append({"id": ck["id"], "label": ck.get("label") or ck["id"], "ok": ok})
    g = c.get("grades") or {}
    n = len(checks)
    gr = "C"
    if must_ok and passed >= int(g.get("A", n)):
        gr = "A"
    elif must_ok and passed >= int(g.get("B", n)):
        gr = "B"
    return {"grade": gr, "score": passed, "of": n, "must_ok": must_ok, "checks": checks, "info": info}


def at_least(grade_now: str | None, need: str) -> bool:
    """Is grade_now at least `need` ("A" > "B" > "C")? A missing grade never is."""
    order = ("A", "B", "C")
    if grade_now not in order or need not in order:
        return False
    return order.index(grade_now) <= order.index(need)
