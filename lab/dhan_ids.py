"""Dhan's list of instruments (the scrip master): every NSE stock's Dhan id and every stock option's lot.

3.47: kept from the 5-year download module (removed with the 5-year Lab on Mandeep's order of
11 Dec 2026) because the live parts use it: the order-book depth (live/dhandepth.py), Dhan's news and movers
(live/dhanintel.py), the multi-timeframe read (live/mtf.py) and the index-from-its-stocks volume (lab/idxflow.py).
Same functions, same answers, same cache file (<cache_dir>/dhan_scrips_<YYYYMMDD>.csv).

Market data only: no orders, no account data.
"""
from __future__ import annotations

from live import session_detail as detail

import csv
import datetime as dt
import threading
from pathlib import Path

SCRIP_MASTER = "https://images.dhan.co/api-data/api-scrip-master.csv"


def _scrips(cache_dir, fetch=True) -> Path | None:
    f = Path(cache_dir) / f"dhan_scrips_{dt.date.today():%Y%m%d}.csv"
    if not f.exists():
        old = sorted(Path(cache_dir).glob("dhan_scrips_*.csv"))
        if not fetch:
            return old[-1] if old else None
        import requests
        try:
            r = requests.get(SCRIP_MASTER, timeout=120)
            detail.response("master.dhan", r)
            r.raise_for_status()
        except Exception:
            return old[-1] if old else None
        f.write_bytes(r.content)
        for o in old:
            o.unlink(missing_ok=True)
    return f


_SCRIP_MAPS: dict = {}
_SCRIP_LOCK = threading.Lock()


def _scrip_maps(f) -> tuple[dict, dict]:
    """2.99: the scrip master (30 MB, ~237,000 rows) read once per file version: every NSE stock's id and every stock
    option's lot. It was read in full for every stock chart (0.6 s each; the 220-symbol chart warm-up after a start took
    309 s at ~90% of a core, and every screen waited)."""
    f = Path(f)
    try:
        st = f.stat()
        key = (str(f), st.st_mtime, st.st_size)
    except OSError:
        key = (str(f), None, None)
    with _SCRIP_LOCK:
        hit = _SCRIP_MAPS.get("v")
        if hit and hit[0] == key:
            return hit[1], hit[2]
        ids, lots = {}, {}
        with open(f, newline="", encoding="utf-8", errors="ignore") as fh:
            for row in csv.DictReader(fh):
                ex = row.get("SEM_EXM_EXCH_ID")
                inst = row.get("SEM_INSTRUMENT_NAME")
                sym = row.get("SEM_TRADING_SYMBOL", "")
                if ex == "NSE" and inst == "EQUITY" and row.get("SEM_SERIES", "EQ") in ("EQ", ""):
                    ids[sym] = int(float(row["SEM_SMST_SECURITY_ID"]))
                elif ex == "NSE" and inst == "OPTSTK":
                    und = sym.split("-")[0]
                    if und not in lots:
                        try:
                            lots[und] = int(float(row.get("SEM_LOT_UNITS") or 0))
                        except ValueError:
                            lots[und] = 0
        _SCRIP_MAPS["v"] = (key, ids, lots)
        return ids, lots


def stock_ids(cache_dir, syms: list, fetch=True) -> dict:
    """symbol -> {"id": Dhan security id of the stock, "lot": option lot}. With syms=None: every NSE stock with options.
    2.99: the same answer from the scrip master read once (see _scrip_maps)."""
    f = _scrips(cache_dir, fetch)
    if not f:
        return {}
    ids, lots = _scrip_maps(f)
    keys = syms if syms is not None else sorted(lots)
    return {s: {"id": ids[s], "lot": lots.get(s) or 1} for s in keys if s in ids and (syms is not None or s in lots)}


_OPT_MAPS: dict = {}


def option_ids(cache_dir, fetch=True) -> dict:
    """3.83: every NSE option's Dhan security id: (underlying, expiry ISO date, strike rounded to 2, "CE"|"PE") -> id,
    from the same scrip master file (read once per file version, like _scrip_maps). For the Dhan options feed shadow
    (live/dhanfeed.py). Market data only."""
    f = _scrips(cache_dir, fetch)
    if not f:
        return {}
    f = Path(f)
    try:
        st = f.stat()
        key = (str(f), st.st_mtime, st.st_size)
    except OSError:
        key = (str(f), None, None)
    with _SCRIP_LOCK:
        hit = _OPT_MAPS.get("v")
        if hit and hit[0] == key:
            return hit[1]
        out = {}
        with open(f, newline="", encoding="utf-8", errors="ignore") as fh:
            for row in csv.DictReader(fh):
                if row.get("SEM_EXM_EXCH_ID") != "NSE" or row.get("SEM_INSTRUMENT_NAME") not in ("OPTSTK", "OPTIDX"):
                    continue
                side = row.get("SEM_OPTION_TYPE")
                if side not in ("CE", "PE"):
                    continue
                try:
                    k = (str(row.get("SEM_TRADING_SYMBOL") or "").split("-")[0], str(row.get("SEM_EXPIRY_DATE") or "")[:10],
                         round(float(row.get("SEM_STRIKE_PRICE") or 0), 2), side)
                    out[k] = int(float(row["SEM_SMST_SECURITY_ID"]))
                except (ValueError, KeyError):
                    continue
        _OPT_MAPS["v"] = (key, out)
        return out
