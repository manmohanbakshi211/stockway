"""3.92: the day's error journal - an error is shown, never hidden (gun piece).

Mandeep, 18 Dec 2026 13:53: "if there will be any error again ensure the app should show that not hide it".
Before, each Dhan piece kept only its current error and dropped it at the next good answer (the option chains' HTTP
429s of the morning were gone from the page minutes later), and 3.90 even showed a chain error for 10 minutes only.

note(source, msg, log) keeps every error of the day: what, how many times, first and last time. The System page shows
them all ("Errors today" on the Dhan card and in Problems), and the app log gets a line the first time and then at
most every LOG_EVERY_S per kind (an error that repeats every few seconds does not flood the log, its count still
grows). In memory: a restart starts the journal again, the app log keeps the lines. Thread-safe; a broken note never
raises into the caller."""
from __future__ import annotations

import datetime as dt
import re
import threading
import time

LOG_EVERY_S = 600
MAX_KINDS = 200

_L = threading.Lock()
_J: dict = {}
_DAY = {"d": None}


def _key(source: str, text: str) -> str:
    return source + "|" + re.sub(r"\d+", "#", text)[:90]


def note(source: str, msg, log=None, now: float | None = None, detail: str | None = None) -> None:
    """Record one error of `source` (e.g. "Dhan option chains"). `detail` (a symbol) is shown but does not make a new
    kind: one stock after another refused is one error kind with its count. Never raises."""
    try:
        base = " ".join(str(msg).split())[:220] or "error"
        text = f"{base} (last: {detail})" if detail else base
        now = time.time() if now is None else float(now)
        day = dt.datetime.fromtimestamp(now).date().isoformat()
        say = False
        with _L:
            if _DAY["d"] != day:
                _J.clear()
                _DAY["d"] = day
            k = _key(source, base)
            r = _J.get(k)
            if r is None:
                if len(_J) >= MAX_KINDS:                      # a runaway source cannot grow the journal forever
                    _J.pop(min(_J, key=lambda x: _J[x]["last"]))
                r = _J[k] = {"source": source, "text": text, "first": now, "last": now, "n": 0, "logged": 0.0}
            r["n"] += 1
            r["last"], r["text"] = now, text
            if log is not None and now - r["logged"] >= LOG_EVERY_S:
                r["logged"], say, n = now, True, r["n"]
        if say:
            log(f"{source} error ({n}x today): {text}")
    except Exception:
        pass


def today(prefix: str | None = None, now: float | None = None) -> list:
    """Every error kind of the day (newest first): source, text, n, first / last ("HH:MM:SS"), age_s."""
    now = time.time() if now is None else float(now)
    day = dt.datetime.fromtimestamp(now).date().isoformat()
    with _L:
        if _DAY["d"] != day:
            return []
        rows = [dict(r) for r in _J.values() if not prefix or r["source"].startswith(prefix)]
    rows.sort(key=lambda r: r["last"], reverse=True)
    for r in rows:
        r.pop("logged", None)
        r["age_s"] = round(now - r["last"])
        r["first"] = dt.datetime.fromtimestamp(r["first"]).strftime("%H:%M:%S")
        r["last_at"] = r["last"]
        r["last"] = dt.datetime.fromtimestamp(r["last"]).strftime("%H:%M:%S")
    return rows


def reset() -> None:
    with _L:
        _J.clear()
        _DAY["d"] = None
