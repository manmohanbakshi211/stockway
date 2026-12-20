"""Read-only views for the existing Paper trades and Watchlist pages."""
from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path

from lab import histwin
from live import books, buyer_trial, nazar, session
from live.practice import is_practice
from webapp import memo


def policy(e):
    source = e.source if e.paper else e.cfg()["live"]["source"]
    if is_practice(source):
        return {"source": source, "entry_only": None}
    group = getattr(e, "books", None)
    selected = getattr(group, "entry_only", None) or books.cfg().get("entry_only")
    book = group.books.get(selected) if group else None
    return {"source": source, "entry_only": selected, "running": bool(e.running),
            "ready": bool(book and book.allow_entries and book.cfg.get("auto")),
            "trial": bool(getattr(e, "_trial_grades", ()))}


def results(data_dir, source):
    """Only a live engine's own daily files. Never merge retrospective runs with forward days."""
    c = buyer_trial.config()
    root = Path(data_dir)/"buyer_trial"/c["version"]
    first = max(histwin.since().isoformat(), c["fresh_from"])
    if is_practice(source) or not source or not source.isalnum():
        return {}
    paths = sorted(root.glob(f"{source}_*.json")) + sorted((root/"diagnostics").glob(f"{source}_*.json"))
    def read():
        rows, errors = [], 0
        for f in paths:
            try:
                r = json.loads(f.read_text())
                day = dt.date.fromisoformat(r["day"]).isoformat()
                if day < first or f.name != f"{source}_{day}.json" or r["version"] != c["version"] or r["source"] != source:
                    continue
                if f.parent != root or day < c["valid_from"]:
                    r["mode"] = "diagnostic"
                if r["mode"] not in ("forward", "incomplete", "diagnostic"):
                    raise ValueError("unknown trial mode")
                if not isinstance(r["trades"], list) or not all(isinstance(t, dict) and {"sym","qty","entry_ts","exit_ts","net"} <= t.keys() for t in r["trades"]):
                    raise ValueError("bad trades")
                if r["mode"] == "forward" and (r.get("errors") or r.get("unresolved") or r.get("context_missing")
                        or r.get("quote_halt") or r.get("missing_minutes") or r.get("net") is None):
                    r["mode"] = "incomplete"
                r["failures"] = len(r.pop("errors", []))
                rows.append(r)
            except (ValueError, OSError, KeyError, TypeError):
                errors += 1
        return {"days": sorted(rows, key=lambda r: r["day"], reverse=True), "errors": errors,
                "objective": c["minimum_net"], "version": c["version"], "valid_from": c["valid_from"]}
    return memo.memo("paper-trial-"+source, [first, c["valid_from"], c["minimum_net"], memo.stamp(*paths)], read)


def audit(data_dir, source, day, feed):
    """Compare the event as saved with completed exchange minutes. Read finalized parquet only."""
    if is_practice(source) or not day or not source or not source.isalnum():
        return None
    day = dt.date.fromisoformat(day).isoformat()
    c = buyer_trial.config()
    if day < max(histwin.since().isoformat(), c["fresh_from"]):
        return None
    file = Path(data_dir)/"recordings"/f"{source}_{day}_bars.parquet"
    start, end = session.bounds(day)
    minutes = int(nazar.cfg()["triggers"]["orb_break"]["orb_min"])
    events = [(r["ts"], r["sym"], r["side"], r["words"]) for r in feed
              if r.get("what") == "orb_break" and start <= r["ts"] < end]
    out = {"day": day, "minutes": minutes, "pending": True, "rows": []}
    if not events or not file.is_file():
        return out
    def check():
        import pandas as pd
        frame = pd.read_parquet(file, columns=["sym", "t", "o", "h", "l", "c"],
                                filters=[("sym", "in", sorted({r[1] for r in events}))]).sort_values("t")
        bars = {s: list(g[["t","o","h","l","c"]].itertuples(index=False, name=None)) for s, g in frame.groupby("sym")}
        result = []
        for ts, sym, side, words in events:
            rows = [b for b in bars.get(sym, ()) if b[0]+60 <= ts]
            bounds = nazar.opening_range(rows, start, minutes)
            try:
                saved = float(words.split()[-1].replace(",", ""))
                if not math.isfinite(saved):
                    saved = None
            except (ValueError, IndexError):
                saved = None
            up = side == "up"
            level = bounds[0 if up else 1] if bounds else None
            close = rows[-1][4] if rows and rows[-1][0] == int(ts//60)*60-60 else None
            confirmed = None if level is None or not close else (close > level if up else close < level)
            result.append(dict(ts=ts, sym=sym, side=side, saved=saved, level=level, confirmed=confirmed,
                               match=None if level is None or saved is None else abs(saved-level)<0.005))
        return {**out, "pending": False, "rows": result}
    return memo.memo("nazar-range-"+source, [memo.stamp(file), minutes, events], check)
