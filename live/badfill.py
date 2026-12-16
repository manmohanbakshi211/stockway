"""Paper trades filled at a frozen quote are void (gun, 3.76).

16 Dec 2026: AUBANK 960 CE kept the bid / ask of 09:01 (21.05 / 21.20) all day while it traded at 16.50; at 10:57 two
accounts bought it at the frozen ask, 21.20, and showed a -22% loss the market never made. 3.76 drops such quotes as
they happen (live/state.py, rules/quotes.json); this module finds the trades a frozen quote already filled.

Once per recorded day (at every start, and after the close once the day's recording is saved; idempotent): for each
paper trade of the real market, the option's recorded minutes (data/recordings/<source>_<day>_minutes.parquet) say
whether its bid / ask had stayed the same for at least `min_frozen_min` minutes while its price moved at least
`min_moves` times, and the fill is at least `gap_pct` % away from the price then. Such an entry or exit is not a real
fill: the trade gets status "void" and a note in its reason. Nothing is deleted; void trades drop out of every money
figure, as with live/voidday.py. Practice sources are left alone. Paper only: nothing here can place an order.
Bullets: rules/quotes.json "void_fills".
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .practice import PRACTICE

NOTE = "void: filled at a frozen quote (its bid / ask had not changed for {m} min while the price moved; price then {p})"
DEFAULTS = {"min_frozen_min": 30, "min_moves": 5, "gap_pct": 10.0, "from_day": "2026-12-11"}
KV = "badfill:checked"


def cfg() -> dict:
    c = dict(DEFAULTS)
    try:
        j = json.loads((Path(__file__).resolve().parents[1] / "rules" / "quotes.json").read_text())
        c.update({k: v for k, v in (j.get("void_fills") or {}).items() if k in DEFAULTS})
    except Exception:
        pass
    return c


def _practice(source) -> bool:
    return str(source or "").split("#")[0].split("|")[0] in PRACTICE


def frozen_at(rows: list, ts: float, c: dict) -> tuple | None:
    """rows: [(ts, ltp, bid, ask)] of one option, by time. At `ts`: (minutes frozen, price then) when the bid / ask had
    stayed the same for at least min_frozen_min minutes while the price moved min_moves times; else None."""
    upto = [r for r in rows if r[0] <= ts]
    if not upto:
        return None
    t1, ltp, bid, ask = upto[-1]
    if not bid or not ask or not ltp:
        return None
    start, prices = t1, set()
    for r in reversed(upto):
        if (r[2], r[3]) != (bid, ask):
            break
        start = r[0]
        if r[1]:
            prices.add(r[1])
    mins = (t1 - start) / 60
    if mins >= float(c["min_frozen_min"]) and len(prices) >= int(c["min_moves"]):
        return round(mins), ltp
    return None


def _minutes(data_dir, source: str, day: str, keys: set) -> dict | None:
    f = Path(data_dir) / "recordings" / f"{source}_{day}_minutes.parquet"
    if not f.exists() or not keys:
        return None
    import pandas as pd
    df = pd.read_parquet(f, columns=["ts", "key", "ltp", "bid", "ask"], filters=[("key", "in", sorted(keys))])
    out: dict = {}
    for k, g in df.sort_values("ts").groupby("key"):
        out[k] = list(zip(g["ts"].astype(float), g["ltp"], g["bid"], g["ask"]))
    return out


def check_day(store, data_dir, day: str, source: str = "upstox", log=print, c: dict | None = None) -> dict | None:
    """Void the day's paper trades filled at a frozen quote. None when the day's recording is not there yet."""
    c = c or cfg()
    with store.lock:
        rows = [dict(r) for r in store.db.execute(
            "SELECT id, day, source, label, opt_key, entry_ts, entry, exit_ts, exit, status, reason FROM paper "
            "WHERE day=? AND status IN ('open', 'closed')", (day,)).fetchall()]
    rows = [r for r in rows if not _practice(r["source"]) and str(r["source"]).split("#")[0] == source and r["opt_key"]]
    mins = _minutes(data_dir, source, day, {r["opt_key"] for r in rows})
    if mins is None:
        return None if rows else {"void": 0, "trades": []}
    out = {"void": 0, "trades": []}
    for r in rows:
        xs = mins.get(r["opt_key"]) or []
        hit = None
        for ts, px in ((r["entry_ts"], r["entry"]), (r["exit_ts"], r["exit"]) if r["status"] == "closed" else (None, None)):
            if not ts or not px:
                continue
            f = frozen_at(xs, float(ts), c)
            if f and f[1] and abs(float(px) - f[1]) / f[1] * 100 >= float(c["gap_pct"]):
                hit = f
                break
        if hit:
            note = NOTE.format(m=hit[0], p=hit[1])
            store.update_trade(r["id"], status="void", reason=(f"{r['reason']} · " if r["reason"] else "") + note)
            out["void"] += 1
            out["trades"].append(f"{str(r['source']).split('#')[-1]} {r['label']}")
    if out["void"]:
        log(f"Void ({day}): {out['void']} paper trade(s) filled at a frozen quote, kept but no longer counted: "
            + ", ".join(out["trades"]))
    return out


def run(store, data_dir, log=print, source: str = "upstox") -> dict:
    """Every recorded day from from_day not checked yet (the day itself only once its recording is saved)."""
    c = cfg()
    done = set(store.get(KV) or [])
    rec = Path(data_dir) / "recordings"
    days = sorted({p.name[len(source) + 1:len(source) + 11] for p in rec.glob(f"{source}_*_minutes.parquet")}) if rec.exists() else []
    out = {"days": [], "void": 0}
    for d in days:
        if d < str(c["from_day"]) or d in done:
            continue
        r = check_day(store, data_dir, d, source, log, c)
        if r is None:
            continue
        done.add(d)
        out["days"].append(d)
        out["void"] += r["void"]
    if out["days"]:
        store.put(KV, sorted(done)[-400:])
    return out
