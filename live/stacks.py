"""3.70 Stacks: one trade, many decisions, written as data (Mandeep, 13 Dec 2026, 15:10: "Is me ai bhi Jo humne daala tha
taaki new new tarike ban sakein or kya better new idea ban sakte hai overall replay mein test karne ke liye vo hai ?").

Gun (knows no strategy, account or date): a stack is a small JSON rule over a trade's facts as known at its entry
(live/exitshadow.py _facts: entry time, the symbol's gap, the 09:45 door read, footprint delta, the last half hour's
regime, the opening size, the Greek check's fails) and its three results (own exit, all trail, half trail):

    {"skip":  [[cond, ...], ...],   any group whose conditions all hold: the trade is not taken (0)
     "trail": [[cond, ...], ...],   any group that holds: the whole trade trails like the main account
     "exit":  "own" | "trail" | "half",   every other taken trade
     "accounts": [...],             optional: only these of the five; the others keep their own exits
     "pattern": {"gap": [...], "size": [...], "vix": [...], "door": [...]}}   optional: only on such days (09:45 read)

    cond = [fact, op, value]; a fact not known at the entry (None) never makes a condition true.

validate() refuses anything outside this grammar (a stack that does not parse is never scored). Bullets: the written
stacks in rules/stacks.json and the AI's in data/replay_ideas.json (lab/replaylab.py). Scored on the Replay Lab's
stored trades, so a new stack is tested on every replayed day without replaying it. luck(): sign-flip test of the daily
differences against the own exits, with a best-of-N correction. Paper only: nothing here trades.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "rules" / "stacks.json"
HM = re.compile(r"^(0[9]|1[0-5]):[0-5]\d$")
CAT = {"door": ("trend_with", "trend_against", "range"), "regime": ("with", "against", "choppy", "dead"),
       "size": ("big", "normal", "small")}
NUM = ("gap", "gap_abs", "gap_with", "delta_with", "greek_fails")
FACTS = {"time": "entry time HH:MM (IST)", "gap": "the symbol's gap at the open, % (signed)",
         "gap_abs": "the size of that gap, %", "gap_with": "the gap signed with the trade (+ = the trade goes the gap's way), %",
         "delta_with": "the last closed 5-minute footprint candle's delta, signed with the trade",
         "greek_fails": "how many Greek checks failed at entry (0 = pass)",
         "greek": "the Greek check's fails: has / lacks expiry_day, iv_dear, iv_falling, theta_heavy",
         "door": "the opening door read at 09:45 (entries after it): trend_with, trend_against, range",
         "regime": "the last closed half hour: with / against (trending the trade's / the other way), choppy, dead",
         "size": "the opening's size against its usual (entries after the first 15 minutes): big, normal, small"}
GREEK = ("expiry_day", "iv_dear", "iv_falling", "theta_heavy")
PATTERN = {"gap": ("down big", "down", "flat", "up", "up big"), "size": ("big", "normal", "small"),
           "vix": ("low", "mid", "high"), "door": None}
EXITS = ("own", "trail", "half")
MAX_GROUPS, MAX_CONDS = 3, 3
OPS_NUM = ("<", "<=", ">", ">=")


def cfg() -> dict:
    try:
        return json.loads(RULES.read_text())
    except Exception:
        return {"stacks": []}


def _fact(f: dict, name: str):
    if name == "time":
        return f.get("hm")
    if name == "gap":
        return f.get("gap")
    if name == "gap_abs":
        return None if f.get("gap") is None else abs(float(f["gap"]))
    if name == "gap_with":
        return None if f.get("gap") is None else float(f["gap"]) * int(f.get("dir") or 1)
    if name == "delta_with":
        return f.get("delta")
    if name == "greek_fails":
        return None if f.get("greek") is None else len(f["greek"])
    return f.get(name)                                   # door, regime, size, greek


def holds(f: dict, cond) -> bool:
    """One condition on one trade's facts; unknown (None) is never true."""
    name, op, v = cond
    x = _fact(f, name)
    if x is None:
        return False
    if name == "greek":
        return (v in x) if op == "has" else (v not in x)
    if name in CAT:
        vs = v if isinstance(v, list) else [v]
        return (x in vs) if op in ("==", "in") else (x not in vs)
    if name == "time":
        x, v = str(x), str(v)
    else:
        x, v = float(x), float(v)
    return {"<": x < v, "<=": x <= v, ">": x > v, ">=": x >= v}[op]


def _cond_ok(c) -> str | None:
    if not isinstance(c, (list, tuple)) or len(c) != 3:
        return "a condition is [fact, op, value]"
    name, op, v = c
    if name not in FACTS:
        return f"unknown fact {name!r}"
    if name == "time":
        return None if op in OPS_NUM and isinstance(v, str) and HM.match(v) and "09:15" <= v <= "15:30" \
            else f"time needs <, <=, >, >= and HH:MM between 09:15 and 15:30 (got {op} {v!r})"
    if name == "greek":
        return None if op in ("has", "lacks") and v in GREEK else f"greek needs has / lacks one of {', '.join(GREEK)}"
    if name in CAT:
        vs = v if isinstance(v, list) else [v]
        if op not in ("==", "!=", "in", "not in") or not vs or any(x not in CAT[name] for x in vs):
            return f"{name} needs ==, !=, in, not in and values from {', '.join(CAT[name])}"
        return None
    if op not in OPS_NUM:
        return f"{name} needs <, <=, >, >="
    try:
        fv = float(v)
    except Exception:
        return f"{name} needs a number"
    if not math.isfinite(fv) or (name != "delta_with" and abs(fv) > 50):
        return f"{name}: {v!r} is out of range"
    return None


def _groups_ok(gs, what: str) -> str | None:
    if gs in (None, []):
        return None
    if not isinstance(gs, list) or len(gs) > MAX_GROUPS:
        return f"{what}: at most {MAX_GROUPS} groups"
    for g in gs:
        if not isinstance(g, list) or not 1 <= len(g) <= MAX_CONDS:
            return f"{what}: each group has 1 to {MAX_CONDS} conditions"
        for c in g:
            w = _cond_ok(c)
            if w:
                return f"{what}: {w}"
    return None


def validate(spec: dict, accounts: list | None = None) -> tuple[bool, str, dict | None]:
    """(ok, why, the clean stack). Only the grammar's keys are kept; a stack that changes nothing is refused."""
    if not isinstance(spec, dict):
        return False, "not an object", None
    ex = spec.get("exit") or "own"
    if ex not in EXITS:
        return False, f"exit must be one of {', '.join(EXITS)}", None
    for k in ("skip", "trail"):
        w = _groups_ok(spec.get(k), k)
        if w:
            return False, w, None
    acc = spec.get("accounts") or []
    if not isinstance(acc, list) or (accounts is not None and any(a not in accounts for a in acc)):
        return False, "accounts must be some of the five accounts", None
    pat = spec.get("pattern") or {}
    if not isinstance(pat, dict):
        return False, "pattern must be an object", None
    for k, vs in pat.items():
        if k not in PATTERN or not isinstance(vs, list) or not vs or (PATTERN[k] and any(v not in PATTERN[k] for v in vs)):
            return False, f"pattern {k!r}: keys {', '.join(PATTERN)} with lists of their values", None
    if not (spec.get("skip") or spec.get("trail")) and ex == "own":
        return False, "changes nothing (no skip, no trail, own exit)", None
    clean = {"skip": [[list(c) for c in g] for g in spec.get("skip") or []], "exit": ex,
             "trail": [[list(c) for c in g] for g in spec.get("trail") or []],
             "accounts": sorted(acc), "pattern": {k: sorted(v) for k, v in sorted(pat.items())}}
    return True, "", clean


def signature(spec: dict) -> str:
    """Two stacks with the same rules are one, whatever their names."""
    return json.dumps({k: spec.get(k) for k in ("skip", "exit", "trail", "accounts", "pattern")}, sort_keys=True)


def pattern_ok(spec: dict, day_pattern: dict | None) -> bool:
    for k, vs in (spec.get("pattern") or {}).items():
        if (day_pattern or {}).get(k) not in vs:
            return False
    return True


def value(f: dict, acct: str, spec: dict, day_pattern: dict | None = None) -> float:
    """One trade's rupees under the stack."""
    own = float(f.get("own") or 0)
    if spec.get("accounts") and acct not in spec["accounts"]:
        return own
    if not pattern_ok(spec, day_pattern):
        return own
    for g in spec.get("skip") or []:
        if all(holds(f, c) for c in g):
            return 0.0
    for g in spec.get("trail") or []:
        if all(holds(f, c) for c in g):
            return float(f.get("trail") or 0)
    return float(f.get(spec.get("exit") or "own") or 0)


def day_value(trades: list, spec: dict, day_pattern: dict | None = None) -> dict:
    """{"_all": rupees, account: rupees} for one day's stored trades ({"acct", "f"})."""
    out = {"_all": 0.0}
    for t in trades:
        if not t.get("f"):
            continue
        v = value(t["f"], t.get("acct"), spec, day_pattern)
        out["_all"] += v
        out[t.get("acct")] = out.get(t.get("acct"), 0.0) + v
    return {k: round(v) for k, v in out.items()}


def luck(diffs: list, tests: int = 1, flips: int = 20000) -> dict:
    """Sign-flip test of the daily differences (stack minus own exits): how often random signs give a mean at least this
    good. Exact for up to 16 days, else `flips` random draws (fixed seed: the same answer every time). p_adj: times the
    number of stacks and branches judged (best-of-N), capped at 1."""
    import numpy as np
    d = np.asarray([float(x) for x in diffs], float)
    n = len(d)
    if not n:
        return {"days": 0}
    m = float(d.mean())
    if n <= 16:                                           # every sign pattern once
        bits = (np.arange(1 << n)[:, None] >> np.arange(n)[None, :]) & 1
        means = ((1 - 2 * bits) * d[None, :]).mean(axis=1)
        p = float((means >= m - 1e-9).mean())
    else:
        signs = np.where(np.random.default_rng(7).random((flips, n)) < 0.5, 1.0, -1.0)
        p = float((1 + ((signs * d[None, :]).mean(axis=1) >= m - 1e-9).sum()) / (flips + 1))
    return {"days": n, "mean": round(m), "p": round(p, 4), "p_adj": round(min(1.0, p * max(1, int(tests))), 4)}


def _cw(c) -> str:
    name, op, v = c
    if name == "greek":
        return f"Greek check {'fails' if op == 'has' else 'does not fail'} on {v.replace('_', ' ')}"
    if isinstance(v, list):
        v = " / ".join(v)
    label = {"time": "entry", "gap": "gap %", "gap_abs": "gap size %", "gap_with": "gap with the trade %",
             "delta_with": "delta with the trade", "greek_fails": "Greek fails", "door": "door", "regime": "regime",
             "size": "opening size"}.get(name, name)
    return f"{label} {op} {str(v).replace('_', ' ')}"


def words(spec: dict, names: dict | None = None) -> str:
    """The stack in one line of plain words."""
    g = lambda gs: " or ".join("(" + " and ".join(_cw(c) for c in grp) + ")" for grp in gs)
    parts = []
    if spec.get("skip"):
        parts.append("skip when " + g(spec["skip"]))
    if spec.get("trail"):
        parts.append("trail the whole trade when " + g(spec["trail"]))
    parts.append({"own": "otherwise its own exit", "trail": "otherwise trail every lot",
                  "half": "otherwise half own exit, half trail"}[spec.get("exit") or "own"])
    if spec.get("accounts"):
        parts.append("only " + ", ".join((names or {}).get(a, a) for a in spec["accounts"]))
    if spec.get("pattern"):
        parts.append("only on days with " + "; ".join(f"{k} {' / '.join(v)}" for k, v in spec["pattern"].items()))
    return "; ".join(parts)


def grammar_text() -> str:
    """The grammar as the AI is told it."""
    return ("A stack is JSON: {\"name\": short, \"why\": one line, \"skip\": [[cond, ...], ...], \"trail\": [[cond, ...], ...], "
            "\"exit\": \"own\" | \"trail\" | \"half\", \"accounts\": [optional, some of the five], \"pattern\": {optional: "
            "\"gap\": [down big, down, flat, up, up big], \"size\": [big, normal, small], \"vix\": [low, mid, high]}}. "
            f"Up to {MAX_GROUPS} groups, each 1 to {MAX_CONDS} conditions; a group holds when all its conditions hold. "
            "A trade is skipped (0) when any skip group holds, else trailed whole (like the main account) when any trail "
            "group holds, else it gets the exit. cond = [fact, op, value]; a fact unknown at the entry is never true. "
            "Facts: " + "; ".join(f"{k}: {v}" for k, v in FACTS.items()) +
            ". Ops: numbers and time <, <=, >, >=; door / regime / size ==, !=, in, not in; greek has / lacks.")
