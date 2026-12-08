"""Excursion book (3.26, gun): what every closed paper trade could have made, and how much of it was kept.

Mandeep, 3 Dec 2026: "konsi trade lete hi achhe profits par gyi ... max profit touch kiya fir reverse ke baad loss mein gyi"
and "highest of the day profit of trade par profit book karte toh kitna ... nikal sakte the". The research that followed
(claude/profit_loss_research.md) asked for one measurement kept every day instead of one-off scripts.

For each closed paper trade (every account) it reads the day's recorded minute prices of its option
(data/recordings/<source>_<day>_minutes.parquet) between entry and exit and keeps:
  peak    the best price it could have been sold at (the best bid; for a sale, the best ask) -> rupees after its costs
  worst   the worst one (how far it went against the trade)
  t_peak  minutes from entry to that best price
Per account: capture % = net / the sum of the positive peaks; "gave back" = losers that had been up at least give_min
rupees (after costs) before they closed in loss. And the system with one trade per option per day (the first account
that took it, per lot): what all the accounts together really traded, without the same trade counted 8 times.

Read-only on live.db; one cache file per day (data/excursion/<day>.json), so each day is read once. It decides nothing:
the Trials scoreboard shows it. Peaks are hindsight: no exit can sell every top; the number says how much was there.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
import time
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / "rules" / "excursion.json"
DEFAULTS = {"give_min": 1000.0, "after": "15:35"}
FILE, DIR = "excursion.json", "excursion"
_LOCK = threading.Lock()


def cfg() -> dict:
    try:
        c = json.loads(RULES.read_text())
    except Exception:
        c = {}
    return {**DEFAULTS, **{k: v for k, v in c.items() if k in DEFAULTS}}


def _acct(source: str, base: str) -> str:
    return source.split("#", 1)[1] if "#" in source else "main"


def day_rows(db_path, data_dir, source: str, day: str) -> list:
    """Every closed paper trade of `day` (all accounts of `source`) with its peak / worst / time to peak."""
    from . import store as _store
    con = _store.db_ro(db_path)                 # 3.46: through store, read-only
    try:
        cols = ["id", "source", "sym", "opt_key", "label", "lot", "lots", "qty", "entry", "exit", "net", "costs",
                "entry_ts", "exit_ts", "dir", "reason", "alert_id", "manual", "mode"]
        rows = [dict(zip(cols, r)) for r in con.execute(
            f"SELECT {','.join(cols)} FROM paper WHERE status='closed' AND day=? AND (source=? OR source LIKE ?) "
            "AND entry_ts IS NOT NULL AND exit_ts IS NOT NULL", (day, source, source + "#%"))]
    finally:
        con.close()
    if not rows:
        return []
    f = Path(data_dir) / "recordings" / f"{source}_{day}_minutes.parquet"
    if not f.exists():
        return []
    import pyarrow.parquet as pq
    keys = sorted({r["opt_key"] for r in rows if r.get("opt_key")})
    tb = pq.read_table(f, columns=["ts", "key", "ltp", "bid", "ask"], filters=[("key", "in", keys)]).to_pandas()
    by = {k: g.sort_values("ts") for k, g in tb.groupby("key")}
    out = []
    for r in rows:
        g = by.get(r["opt_key"])
        if g is None:
            continue
        w = g[(g.ts >= float(r["entry_ts"]) - 60) & (g.ts <= float(r["exit_ts"]))]
        d = int(r.get("dir") or 1)
        side = w[(w.bid > 0) & (w.ask > 0)] if len(w) else w
        if not len(side):
            side = w.assign(bid=w.ltp, ask=w.ltp)
        if not len(side):
            continue
        px = side.bid if d > 0 else side.ask
        ib, iw = (px.idxmax(), px.idxmin()) if d > 0 else (px.idxmin(), px.idxmax())
        qty = int(r.get("qty") or 0) or int(r.get("lot") or 0) * int(r.get("lots") or 1)
        best, worst, entry = float(px[ib]), float(px[iw]), float(r["entry"])
        costs = float(r.get("costs") or 0)
        out.append({"id": r["id"], "acct": _acct(r["source"], source), "sym": r["sym"], "opt_key": r["opt_key"],
                    "label": r["label"], "lots": int(r.get("lots") or 1), "entry_ts": float(r["entry_ts"]),
                    "net": round(float(r.get("net") or 0), 2), "reason": r.get("reason"),
                    "peak": round((best - entry) * d * qty - costs, 2), "worst": round((worst - entry) * d * qty - costs, 2),
                    "peak_pct": round((best / entry - 1) * 100 * d, 2) if entry else None,
                    "t_peak": round((float(side.ts[ib]) - float(r["entry_ts"])) / 60, 1)})
    return out


def _days(db_path, source: str) -> list:
    from . import store as _store
    con = _store.db_ro(db_path)                 # 3.46: through store, read-only
    try:
        return [d for (d,) in con.execute("SELECT DISTINCT day FROM paper WHERE status='closed' AND (source=? OR source LIKE ?) "
                                          "ORDER BY day", (source, source + "#%"))]
    finally:
        con.close()


def aggregate(rows: list, give_min: float) -> dict:
    """Per account and for the system (one trade per option per day, per lot)."""
    acc: dict = {}
    for r in rows:
        a = acc.setdefault(r["acct"], {"acct": r["acct"], "n": 0, "net": 0.0, "peak": 0.0, "gave_n": 0, "gave": 0.0,
                                       "days": set()})
        a["n"] += 1
        a["net"] += r["net"]
        a["peak"] += max(0.0, r["peak"])
        a["days"].add(r["day"])
        if r["net"] < 0 and r["peak"] >= give_min:
            a["gave_n"] += 1
            a["gave"] += r["peak"] - r["net"]
    accounts = []
    for a in acc.values():
        accounts.append({"acct": a["acct"], "n": a["n"], "days": len(a["days"]), "net": round(a["net"]),
                         "peak": round(a["peak"]), "capture_pct": round(a["net"] / a["peak"] * 100, 1) if a["peak"] > 0 else None,
                         "gave_n": a["gave_n"], "gave": round(a["gave"])})
    first: dict = {}
    for r in sorted(rows, key=lambda r: r["entry_ts"]):
        first.setdefault((r["day"], r["opt_key"]), r)
    sysd: dict = {}
    for (day, _), r in first.items():
        s = sysd.setdefault(day, {"day": day, "n": 0, "net": 0.0, "peak": 0.0})
        s["n"] += 1
        s["net"] += r["net"] / max(1, r["lots"])
        s["peak"] += max(0.0, r["peak"]) / max(1, r["lots"])
    all_n = {}
    for r in rows:
        all_n[r["day"]] = all_n.get(r["day"], 0) + 1
    sdays = []
    for day in sorted(sysd):
        s = sysd[day]
        sdays.append({"day": day, "n": s["n"], "all_n": all_n.get(day, 0), "net": round(s["net"]), "peak": round(s["peak"])})
    tot = {"n": sum(x["n"] for x in sdays), "all_n": sum(x["all_n"] for x in sdays), "net": sum(x["net"] for x in sdays),
           "peak": sum(x["peak"] for x in sdays), "green": sum(x["net"] > 0 for x in sdays), "days": len(sdays)}
    return {"accounts": sorted(accounts, key=lambda x: -(x["capture_pct"] if x["capture_pct"] is not None else -1e9)),
            "system": {"days": sdays, "total": tot}}


def build(data_dir, source: str = "upstox", log=print, today: str | None = None) -> dict:
    """Read every day not cached yet (today's always, once the session is over), then save data/excursion.json."""
    data_dir = Path(data_dir)
    db = data_dir / "live.db"
    if not db.exists():
        return {}
    c = cfg()
    with _LOCK:
        cache = data_dir / DIR
        cache.mkdir(parents=True, exist_ok=True)
        rows, made = [], 0
        for day in _days(db, source):
            fp = cache / f"{source}_{day}.json"
            if fp.exists() and day != today:
                try:
                    rows += json.loads(fp.read_text())
                    continue
                except Exception:
                    pass
            try:
                rr = [{**r, "day": day} for r in day_rows(db, data_dir, source, day)]
            except Exception as e:
                log(f"Excursion book: {day} skipped: {e}")
                continue
            fp.write_text(json.dumps(rr))
            rows += rr
            made += 1
        out = {"made": time.time(), "source": source, "give_min": c["give_min"], "trades": len(rows), **aggregate(rows, float(c["give_min"]))}
        (data_dir / FILE).write_text(json.dumps(out))
    if made:
        log(f"Excursion book: {made} day(s) read, {len(rows)} closed paper trades with their peak")
    return out


def summary(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / FILE).read_text())
    except Exception:
        return {}


def due(now: dt.datetime, done: set, c: dict | None = None) -> bool:
    c = c or cfg()
    return now.weekday() < 5 and now.strftime("%H:%M") >= str(c["after"]) and ("excursion", now.date().isoformat()) not in done
