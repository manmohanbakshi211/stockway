"""One counter and one speed limit for every Dhan Data API call the app makes (index-member refresh, depth, news, movers, tests).

The background ceiling leaves room for live reads. All actual attempts also pass through
lab.market_limits, including profile retries, quotes and chains.
"""
from __future__ import annotations

import threading
import time
from . import market_limits as limits

RATE = limits.DHAN["rate"]
DAY_LIMIT = limits.DHAN["daily"]
DOWNLOAD_CAP = limits.DHAN["background"]

_lock = threading.Lock()
_last = 0.0


def setup(path):
    """Open the shared counters before starting the app's workers."""
    limits.setup(path)
    # Read the previous release's counter even before the first request.
    for ledger in (limits.dhan, limits.upstox):
        try:
            with ledger.edit():
                pass
        except (OSError, ValueError, limits.Paused):
            # The next attempted reservation will fail closed without stopping the scanner.
            continue


PRIO_HOLD = 2.0                # background calls wait this long after a screen / news / movers call (2.38)
_prio_waiting = 0
_prio_last = 0.0
_bg_waits = 0                  # times the background download gave way (System page)


def wait(min_gap: float = 0.0, priority: bool = True):
    """Block until another call is allowed (shared speed limit). Each caller books the next free slot and sleeps
    outside the lock (2.38), so callers queue in order instead of whoever grabs the lock. priority=False (a background
    download) gives way: it waits while a priority call (a chart, news, movers) is waiting or ran in the last
    PRIO_HOLD seconds, so a screen's few calls never queue behind thousands of download calls."""
    global _last, _prio_waiting, _prio_last, _bg_waits
    if priority:
        with _lock:
            _prio_waiting += 1
    try:
        gave_way = False
        while True:
            with _lock:
                now = time.time()
                nxt = _last + max(1.0 / RATE, min_gap)
                if not priority and (_prio_waiting > 0 or now - _prio_last < PRIO_HOLD):
                    slot = None
                    if not gave_way:
                        gave_way = True
                        _bg_waits += 1
                elif not priority and nxt > now + 0.05:
                    slot = None                         # background never books slots ahead: a screen's call gets the next one
                else:
                    slot = max(_last + max(1.0 / RATE, min_gap), now)
                    _last = slot
            if slot is not None:
                break
            time.sleep(0.05)
        d = slot - time.time()
        if d > 0:
            time.sleep(d)
    finally:
        if priority:
            with _lock:
                _prio_waiting -= 1
                _prio_last = time.time()


def gave_way() -> int:
    return _bg_waits


def spend(n: int = 1, *, path="", background=False):
    limits.reserve_dhan(path, background, n)


def used() -> int:
    with limits.dhan.lock:
        return int(limits.dhan.state.get(limits.today(), 0))


def flush():
    """Kept for callers from earlier versions. Reservations are already on disk."""
