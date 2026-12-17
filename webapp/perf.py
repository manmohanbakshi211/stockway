"""How quickly the app answers (gun, 2.38).

Every /api call is timed in the web server's middleware. The slow screen calls (GET over SLOW_MS) are kept, newest
first, and every kind of call keeps a small tally (count, average, slowest), so the System page shows which screen is
slow and since when, instead of guessing. Kept in memory only (reset on restart); costs microseconds a call.
"""
from __future__ import annotations

import collections
import itertools
import json
import os
import sys
import threading
import time
from pathlib import Path

SLOW_MS = 1500
_lock = threading.Lock()
_slow: collections.deque = collections.deque(maxlen=60)
_stats: dict = {}
_parts: dict = {}                 # 2.94: the pieces of a slow call (e.g. "system: checks"), so the fix goes to the right one
_recent: collections.deque = collections.deque(maxlen=3000)   # 3.13: every screen call (time, ms, kind) for the speed guard
START = time.time()
STARTUP_S = 120                   # 2.94: a slow call in the first 2 minutes after the start is marked "just after start"
# 3.82: a screen call still running after after_ms gets a look at what every thread of the app is doing at that moment
# (rules/speed.json "slow_look"): the slow calls of 14-17 Dec (1.9-2.6 s; the same calls take 3-150 ms alone) were
# saved without the reason. Function names and line numbers only, never a value. Costs nothing while every call is quick.
_inflight: dict = {}
_ids = itertools.count(1)
_watch: dict = {"thread": None}
_SPEED_FILE = Path(__file__).resolve().parents[1] / "rules" / "speed.json"
_LC: dict = {}
LOOK_DEFAULTS = {"on": True, "after_ms": 1000, "every_ms": 500, "max_looks": 3, "threads": 8}


def look_cfg() -> dict:
    try:
        m = _SPEED_FILE.stat().st_mtime
        if _LC.get("m") != m:
            _LC.update(m=m, v=(json.loads(_SPEED_FILE.read_text()).get("slow_look") or {}))
        return {**LOOK_DEFAULTS, **_LC["v"]}
    except Exception:
        return dict(LOOK_DEFAULTS)


def begin(method: str, path: str):
    """3.82: a screen call starts (the middleware). Returns a token for end(), or None for calls not watched."""
    if method != "GET" or not path.startswith("/api/"):
        return None
    c = look_cfg()
    if not c.get("on"):
        return None
    tok = next(_ids)
    with _lock:
        _inflight[tok] = {"t0": time.time(), "looks": [], "with": len(_inflight)}
    if _watch["thread"] is None or not _watch["thread"].is_alive():
        t = threading.Thread(target=_watcher, daemon=True, name="perf-look")
        _watch["thread"] = t
        t.start()
    return tok


def end(tok) -> dict | None:
    if tok is None:
        return None
    with _lock:
        return _inflight.pop(tok, None)


def look_once(c: dict | None = None) -> int:
    """One look for every running call past after_ms that is due one; returns how many calls got it."""
    c = c or look_cfg()
    now = time.time()
    with _lock:
        due = [r for r in _inflight.values() if (now - r["t0"]) * 1000 >= float(c["after_ms"])
               and len(r["looks"]) < int(c["max_looks"])
               and (not r["looks"] or (now - r.get("last", 0)) * 1000 >= float(c["every_ms"]))]
        n_in = len(_inflight)
    if not due:
        return 0
    from webapp import sampler as _sm
    me = threading.get_ident()
    names = {t.ident: t.name for t in threading.enumerate()}
    busy = []
    for tid, f in sys._current_frames().items():
        if tid == me or _sm._waiting(f):
            continue
        own = _sm._own(f)
        code = " ← ".join(own[:2]) if own else f"{os.path.basename(f.f_code.co_filename)}:{f.f_code.co_name}:{f.f_lineno}"
        busy.append(f"{names.get(tid, 'thread')}: {code}")
    busy.sort()
    with _lock:
        for r in due:
            r["looks"].append({"at_ms": round((now - r["t0"]) * 1000), "busy": len(busy), "calls": n_in,
                               "threads": busy[:int(c["threads"])]})
            r["last"] = now
    return len(due)


def _watcher():
    while True:
        c = look_cfg()
        try:
            if c.get("on") and _inflight:
                look_once(c)
        except Exception:
            pass
        time.sleep(max(0.05, min(float(c.get("every_ms") or 500), float(c.get("after_ms") or 1000)) / 4000))


def group(path: str) -> str:
    """/api/live/candles/NIFTY -> /api/live/candles (one line per kind of call, not per symbol)."""
    parts = path.split("/")
    return "/".join(parts[:4]) if len(parts) > 4 else path


def record(method: str, path: str, query: str, ms: float, status: int, look: dict | None = None):
    """look (3.82): what end() returned for this call (the looks taken while it ran, how many calls were running)."""
    if not path.startswith("/api/"):
        return
    g = f"{method} {group(path)}"
    now = time.time()
    with _lock:
        s = _stats.setdefault(g, [0, 0.0, 0.0, 0.0])
        s[0] += 1
        s[1] += ms
        s[2] = max(s[2], ms)
        s[3] = now
        if method == "GET":
            _recent.append((now, ms, g))
        if method == "GET" and ms >= SLOW_MS:
            _slow.appendleft({"path": path + ("?" + query if query else ""), "ms": round(ms), "at": now, "status": status,
                              "startup": now - START < STARTUP_S,
                              **({"with": look.get("with"), "looks": look.get("looks") or []} if look else {})})


def slow_calls(since: float = 0.0) -> list:
    """3.82: the kept slow screen calls (newest first) from `since` (epoch), with their looks, for the day's speed file."""
    with _lock:
        return [dict(x) for x in _slow if x["at"] >= since]


def recent(secs: float = 300) -> dict:
    """3.13: the screen calls of the last `secs` seconds (not the first STARTUP_S after a start): count, slowest, p95."""
    now = time.time()
    with _lock:
        xs = [(ms, g) for t, ms, g in _recent if now - t <= secs and t - START >= STARTUP_S]
    if not xs:
        return {"n": 0, "max_ms": None, "p95_ms": None, "slowest": None}
    xs.sort()
    return {"n": len(xs), "max_ms": round(xs[-1][0]), "p95_ms": round(xs[int(0.95 * (len(xs) - 1))][0]), "slowest": xs[-1][1]}


def record_part(name: str, ms: float):
    with _lock:
        s = _parts.setdefault(name, [0, 0.0, 0.0])
        s[0] += 1
        s[1] += ms
        s[2] = max(s[2], ms)


class Marks:
    """Times the pieces of one call: m = Marks("system"); ...; m("services"); ...; m("checks")."""

    def __init__(self, prefix: str):
        self.prefix, self.t = prefix, time.perf_counter()

    def __call__(self, name: str):
        now = time.perf_counter()
        record_part(f"{self.prefix}: {name}", (now - self.t) * 1000)
        self.t = now


def view(top: int = 12) -> dict:
    with _lock:
        stats = [{"call": g, "n": s[0], "avg_ms": round(s[1] / s[0]), "max_ms": round(s[2]), "last": s[3]}
                 for g, s in _stats.items() if s[0]]
        slow = list(_slow)[:20]
        parts = sorted(({"part": k, "n": v[0], "avg_ms": round(v[1] / v[0]), "max_ms": round(v[2])} for k, v in _parts.items()
                        if v[0]), key=lambda x: -x["avg_ms"])[:10]
    stats.sort(key=lambda x: -x["avg_ms"])
    recent = [x for x in slow if time.time() - x["at"] < 3600]
    return {"slow_ms": SLOW_MS, "since": START, "slow": slow, "slow_last_hour": len(recent), "slowest": stats[:top],
            "calls": sum(x["n"] for x in stats), "parts": parts,
            "slow_last_hour_running": sum(1 for x in recent if not x.get("startup"))}
