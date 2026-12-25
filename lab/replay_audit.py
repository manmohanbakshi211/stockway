"""Post-replay diagnostics. The comparison never feeds the scanner or the strategy picker."""
from __future__ import annotations

import datetime as dt
import json
from collections import Counter, defaultdict

from lab import histwin


def evidence(con, day, source):
    """Read only the day's alerts and compact account answers inside the disposable replay copy."""
    if dt.date.fromisoformat(day) < histwin.since():
        return {"error": "outside the research window"}
    try:
        alerts = {}
        buckets = defaultdict(list)
        for aid, ts, sym, kind, direction, option in con.execute(
                "SELECT id,ts,sym,kind,direction,option FROM alerts WHERE day=? AND source=? ORDER BY ts,id",
                (day, source)):
            if direction not in ("up", "down"):
                continue
            try:
                key = (json.loads(option or "null") or {}).get("key")
            except (ValueError, TypeError, AttributeError):
                key = None
            alerts[aid] = (float(ts), key, direction)
            buckets[sym, kind, direction].append(aid)
        reasons = {}
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='decisions'").fetchone():
            for aid, book, why in con.execute(
                    "SELECT alert_id,book,why FROM decisions WHERE day=? AND source=? ORDER BY id", (day, source)):
                if aid in alerts and why:
                    reasons[aid, book] = str(why)[:160]
        return {"alerts": alerts, "buckets": buckets, "reasons": reasons}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def account_match(day, policy, report, live, replay, live_rows, replay_rows, silent=()):
    """Require both recorded decision logs, even for an account with zero fills. silent (3.99): accounts that trade no
    alerts, so they answer none (V · Opening Volume)."""
    expected = set(policy)
    meta = report.get("account_policy") or {}
    if not expected or meta.get("day") != day or not meta.get("ranked") or meta.get("main") is not False:
        return False
    if set(meta.get("books") or []) != expected:
        return False
    for ev, rows, source in ((live, live_rows, "upstox"), (replay, replay_rows, "replay")):
        if ev.get("error") or {bid for _, bid in ev.get("reasons", {})} != expected - set(silent):
            return False
        if any(t.get("source") not in {source+"#"+bid for bid in expected} for t in rows):
            return False
    return True


def coverage(data_dir, day):
    """A missing minute means no recorded snapshot at all, not a diagnosis of a broker outage."""
    from live.session import bounds
    import pyarrow.parquet as pq
    if dt.date.fromisoformat(day) < histwin.since():
        return {"error": "outside the research window"}
    path = data_dir / "recordings" / f"upstox_{day}_minutes.parquet"
    start, end = map(int, bounds(day))
    observed = pq.read_table(path, columns=["ts"])["ts"].unique().to_pylist()
    missing = sorted(set(range(start, end, 60)) - {int(t // 60) * 60 for t in observed if t is not None})
    return {"missing": len(missing), "first": [_time(t)[:5] for t in missing[:10]]}


def _time(ts):
    return dt.datetime.fromtimestamp(ts, histwin.IST).strftime("%H:%M:%S")


def diagnose(unpaired, live, replay, window, limit):
    """Explain unmatched entries without reassigning a trade or changing its score.

    Alert IDs are local to one database. On the other side look for the same event type at the signal
    time. Never infer a rejection from a different option, an ambiguous signal, or a missing decision.
    """
    errors = [f"{side}: {ev['error']}" for side, ev in (("Live", live), ("Replay", replay)) if ev.get("error")]
    counts = Counter()
    first = []
    for side, book, trade in sorted(unpaired, key=lambda x: x[2]["entry_ts"]):
        here, other = (live, replay) if side == "live" else (replay, live)
        item = {"side": side, "book": book, "time": _time(trade["entry_ts"]), "symbol": trade["sym"],
                "kind": trade.get("kind"), "option": trade.get("label") or trade.get("side")}
        own = here.get("alerts", {}).get(trade.get("alert_id"))
        if not own or other.get("error") or not trade.get("kind"):
            why = "Alert evidence unavailable"
        else:
            ts, key, direction = own
            key = trade.get("opt_key") or key
            ids = other["buckets"].get((trade["sym"], trade["kind"], direction), ())
            near = [i for i in ids if abs(other["alerts"][i][0] - ts) <= window]
            same = [i for i in near if key and other["alerts"][i][1] == key]
            if not near:
                why = "No corresponding alert"
            elif not key or not any(other["alerts"][i][1] for i in near):
                why = "Option unavailable"
            elif not same:
                why = "Different option"
            elif len(same) > 1:
                why = "Multiple possible alerts"
            else:
                i = same[0]
                item["other_time"] = _time(other["alerts"][i][0])
                reason = other["reasons"].get((i, book))
                if not reason:
                    why = "Decision unavailable"
                elif reason == "taken":
                    why = "Accepted but no matching fill"
                else:
                    why = "Other side declined"
                    item["reason"] = reason
        counts[why] += 1
        if len(first) < limit:
            first.append(dict(item, category=why))
    return {"counts": dict(counts), "examples": first, "errors": errors,
            "live_decisions": len(live.get("reasons", {})), "replay_decisions": len(replay.get("reasons", {}))}
