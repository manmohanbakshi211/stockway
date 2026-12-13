"""3.64 one yardstick for "what works" (Mandeep, 13 Dec 2026, 06:59: "Sab karo"; claude/fit_audit_1213.md item 2).

Seven pages judged alerts with six different measures (+20/-20 hit rate, the option's 60-minute change, R on the
stock, net R with a holdout, replays, rupees), so one setup could look good on one page and bad on another. This is
the one column every judging page now shows next to its own measure:

    money = the test bench's plain buy (the ATM option, 1 lot, bought at the ask, sold at the bid, every charge),
            one copy of each option a day (the first), net rupees per trade; with the Strict track's verdict
            (holdout + luck test) for that alert type in the same style.

Gun: reads bench.db read-only (through live.store) and strict.json; knows no alert type. Cached for `ttl` seconds.
Recorded days only (lab.histwin). Bullets: rules/yardstick.json.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / "rules" / "yardstick.json"
DEFAULT = {"on": True, "style": "buy", "ttl": 300, "min_n": 5, "money_demote": {"min_n": 20, "below": 0}}
_LOCK = threading.Lock()
_CACHE: dict = {}


def cfg() -> dict:
    try:
        return {**DEFAULT, **json.loads(RULES.read_text())}
    except Exception:
        return dict(DEFAULT)


def _rows(data_dir, source: str, style: str) -> list:
    from . import store as _store
    from lab import histwin as _hw
    p = Path(data_dir) / "bench.db"
    if not p.exists():
        return []
    c = _store.db_ro(p)
    try:
        return c.execute("SELECT day, ts, kind, key1, net, dte, is_index FROM bench_trades WHERE source=? AND style=? AND "
                         "exit_ts IS NOT NULL AND net IS NOT NULL AND day >= ? ORDER BY ts",
                         (source, style, _hw.since().isoformat())).fetchall()
    except Exception:
        return []
    finally:
        c.close()


def verdicts(data_dir, style: str) -> dict:
    """{kind: "pass" | "fail"} from the Strict track (a kind with a tested setup in this style)."""
    from . import strict as _st
    c = _st.load(data_dir)
    out = {}
    for sid, s in (c.get("by") or {}).items():
        try:
            kind, _var, st = sid.split("|")
        except ValueError:
            continue
        if st != style:
            continue
        if sid in (c.get("passing") or set()):
            out[kind] = "pass"
        else:
            out.setdefault(kind, "fail")
    return out


def by_kind(data_dir, source: str = "upstox", c: dict | None = None) -> dict:
    """{kind: {...}, "kind|is_index": {...}, "_all": {...}} with "n", "days", "net_avg", "net_sum", "win_pct", "verdict"."""
    c = c or cfg()
    if not c.get("on", True):
        return {}
    key = (str(data_dir), source, c["style"])
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and time.time() - hit[0] < float(c["ttl"]):
            return hit[1]
    seen, g = set(), {}
    for day, _ts, kind, key1, net, _dte, is_index in _rows(data_dir, source, c["style"]):
        if (day, key1) in seen:                            # one copy of each option a day: the first
            continue
        seen.add((day, key1))
        for k in (kind, f"{kind}|{int(is_index or 0)}", "_all"):
            a = g.setdefault(k, {"n": 0, "sum": 0.0, "wins": 0, "days": set()})
            a["n"] += 1
            a["sum"] += float(net)
            a["wins"] += float(net) > 0
            a["days"].add(day)
    ver = verdicts(data_dir, c["style"])
    out = {}
    for k, a in g.items():
        kind_ = k.split("|")[0]
        out[k] = {"n": a["n"], "days": len(a["days"]), "net_sum": round(a["sum"]), "net_avg": round(a["sum"] / a["n"]),
                  "win_pct": round(a["wins"] / a["n"] * 100, 1), "verdict": ver.get(kind_) or ("" if k == "_all" else "not tested"),
                  "enough": a["n"] >= int(c["min_n"])}
    with _LOCK:
        _CACHE[key] = (time.time(), out)
    return out


def note(c: dict | None = None) -> str:
    c = c or cfg()
    return ("Money: the test bench's plain buy of the ATM option, 1 lot, bought at the ask and sold at the bid, every "
            "charge, one copy of each option a day; net rupees per trade. Verdict: the Strict track (holdout + luck test).")
