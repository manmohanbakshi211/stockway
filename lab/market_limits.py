"""Local market-data quotas shared by live clients, screens and history readers.

Keep only timestamps, counts and temporary broker cooldowns. A reservation is
durable before network I/O, including failed attempts. Shared on this Mac by
processes using the same data directory. Never sleep while holding a file lock.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import math
import threading
import time
from contextlib import contextmanager, ExitStack
from email.utils import parsedate_to_datetime
from pathlib import Path

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

def valid(rules=None):
    try:
        rules = RULES if rules is None else rules
        u, d = rules["upstox"], rules["dhan"]
        m = u["stream"]
        return (all(len(u[k]) == 3 and all(type(v) is int and 0 < v <= ceiling
                    for v, ceiling in zip(u[k], (50, 500, 2000))) for k in ("live", "history", "combined"))
                and all(type(v) is int for v in m.values())
                and type(d["chain_calls"]) is int and type(d["quote_batch"]) is int
                and 0 < m["option_greeks"] <= 2000 and 0 < m["ltpc"] <= 2000 and 0 < m["full"] <= 1500
                and set(m) == {"full", "ltpc", "option_greeks"}
                and 0 < d["rate"] < 5 and 0 < d["background"] < d["daily"] < 100000
                and 0 < d["quote_batch"] <= 1000 and d["quote_gap_s"] >= 1.0
                and d["chain_gap_s"] >= 14 and 0 < d["chain_calls"] <= 9 and d["chain_window_s"] >= 120
                and 120 <= rules["cooldown_s"] <= rules["cooldown_max_s"])
    except (AttributeError, TypeError, KeyError, ValueError):
        return False


try:
    RULES = json.loads((Path(__file__).resolve().parents[1] / "rules/market_limits.json").read_text())
except (OSError, ValueError):
    RULES = {}
VALID = valid()
if not VALID:
    # A missing or unsafe policy cannot take down the scanner or increase any quota.
    RULES = {
        "cooldown_s": 120, "cooldown_max_s": 900,
        "dhan": {"daily": 98000, "background": 92000, "rate": 4.6, "quote_gap_s": 1.1, "quote_batch": 1000,
                 "chain_gap_s": 14, "chain_calls": 9, "chain_window_s": 120},
        "upstox": {"live": [15, 180, 850], "history": [10, 220, 850], "combined": [25, 400, 1700],
                   "stream": {"ltpc": 1900, "option_greeks": 1900, "full": 1400}}
    }

UP_WINDOWS = tuple(zip((1, 60, 1800), RULES["upstox"]["live"]))
HISTORY_WINDOWS = tuple(zip((1, 60, 1800), RULES["upstox"]["history"]))
TOTAL_WINDOWS = tuple(zip((1, 60, 1800), RULES["upstox"]["combined"]))
MODES = RULES["upstox"]["stream"]
DHAN = RULES["dhan"]


class Paused(RuntimeError):
    """No HTTP request was sent."""


def today():
    return dt.datetime.now(IST).date().isoformat()


def retry_seconds(response, now):
    value = (getattr(response, "headers", None) or {}).get("Retry-After")
    try:
        return max(0, int(value))
    except (TypeError, ValueError, OverflowError):
        try:
            return max(0, math.ceil(parsedate_to_datetime(value).timestamp() - now))
        except (TypeError, ValueError, OverflowError, AttributeError):
            return 0


class Ledger:
    def __init__(self, path=None):
        self.lock = threading.Lock()
        self.path = Path(path) if path else None
        self.state = {}

    @contextmanager
    def edit(self):
        with self.lock, ExitStack() as stack:
            path = self.path
            if path:
                path.parent.mkdir(exist_ok=True, parents=True)
                handle = stack.enter_context(path.with_suffix(".lock").open("a"))
                fcntl.flock(handle, fcntl.LOCK_EX)
                if path.exists():
                    saved = json.loads(path.read_text())
                    if not isinstance(saved, dict):
                        raise Paused("Unreadable market-data counter")
                    self.state = saved
            original = self.state.copy()
            yield self.state
            if path and (original != self.state or not path.exists()):
                temp = path.with_suffix(".tmp")
                temp.write_text(json.dumps(self.state, separators=(",", ":"), allow_nan=False))
                temp.replace(path)

    def pause(self, group, response):
        with self.edit() as state:
            now = time.time()
            state["pauses"] = dict(state.get("pauses", {}))
            old = state["pauses"].get(group, {})
            base = RULES["cooldown_s"]
            if old and now - old.get("until", 0) < RULES["cooldown_max_s"]:
                base = min(RULES["cooldown_max_s"], max(base, 2 * old.get("base", 0)))
            until = max(old.get("until", 0), now + max(base, retry_seconds(response, now)))
            state["pauses"][group] = {"until": until, "base": base}

    def active(self):
        now = time.time()
        with self.lock:
            return {name: math.ceil(p["until"] - now) for name, p in self.state.get("pauses", {}).items()
                    if p["until"] > now}


def check_pause(state, group, now):
    until = state.get("pauses", {}).get(group, {}).get("until", 0)
    if until > now:
        raise Paused(f"{group} paused after HTTP 429 for {math.ceil(until - now)} s")


dhan = Ledger()
upstox = Ledger()


def setup(path):
    global dhan, upstox
    dhan = Ledger(path)
    upstox = Ledger(Path(path).with_name("upstox_calls.json"))


def dhan_group(path):
    if path.startswith("/marketfeed/"):
        return "quotes"
    if path.startswith("/optionchain"):
        return "chain"
    return "data"


def reserve_dhan(path, background, count=1):
    group = dhan_group(path)
    cap = DHAN["background"] if background else DHAN["daily"]
    while True:
        with dhan.edit() as state:
            now = time.time()
            day = today()
            check_pause(state, group, now)
            used = int(state.get(day, 0))
            if used < 0 or count <= 0 or used + count > cap:
                raise Paused(f"Dhan daily budget reached ({cap:,})")
            delay = state.get("last", 0) + 1 / DHAN["rate"] - now
            if group == "quotes":
                delay = max(delay, state.get("quote", 0) + DHAN["quote_gap_s"] - now)
            elif group == "chain":
                recent = [t for t in state.get("chain", []) if now - t < DHAN["chain_window_s"]]
                if recent:
                    delay = max(delay, recent[-1] + DHAN["chain_gap_s"] - now)
                if len(recent) >= DHAN["chain_calls"]:
                    delay = max(delay, recent[0] + DHAN["chain_window_s"] - now)
            if delay <= 0:
                for k in list(state):
                    if k[:1].isdigit() and k != day:
                        del state[k]
                state[day] = used + count
                state["last"] = now
                if group == "quotes":
                    state["quote"] = now
                elif group == "chain":
                    state["chain"] = recent + [now]
                return
        time.sleep(delay + 0.002)


class RateLimiter:
    """The live, history and combined ceilings apply at the same time."""
    WINDOWS = UP_WINDOWS

    def __init__(self, history=False):
        self.channel = "history" if history else "live"
        self.windows = HISTORY_WINDOWS if history else self.WINDOWS

    def wait(self):
        while True:
            with upstox.edit() as state:
                now = time.time()
                check_pause(state, "upstox", now)
                for k in ("live", "history"):
                    state[k] = [t for t in state.get(k, []) if now - t < 1800]
                own = state[self.channel]
                total = sorted(state["live"] + state["history"])
                delay = 0
                for calls, windows in ((own, self.windows), (total, TOTAL_WINDOWS)):
                    for win, cap in windows:
                        if len(calls) >= cap:
                            delay = max(delay, calls[-cap] + win - now)
                if delay <= 0:
                    own.append(now)
                    return
            time.sleep(min(delay + 0.05, 5))

    def used(self, win=1800.0):
        with upstox.lock:
            now = time.time()
            return sum(now - t < win for t in upstox.state.get(self.channel, []))


def check_subscription(subs, keys, mode):
    if mode not in MODES or len(subs[mode].union(keys)) > MODES[mode]:
        raise Paused(f"Upstox {mode} subscription limit reached")
