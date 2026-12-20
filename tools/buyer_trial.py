"""Diagnose recorded sessions on a disposable, local archive copy. Never opens the live store."""
import argparse
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from live import buyer_trial as trial
from lab import histwin


def run(copy, days, data, policy):
    archive = (data/"archive").resolve()
    if not copy.resolve().is_relative_to(archive) or copy.is_symlink() or copy.stat().st_nlink != 1:
        raise ValueError("Use a separate copy of live.db and its WAL under data/archive")
    with sqlite3.connect(copy.resolve().as_uri()+"?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        for day in sorted(set(days)):
            if dt.date.fromisoformat(day) < histwin.since() or day < policy["fresh_from"]:
                raise ValueError("outside fresh recorded window")
            trades = [dict(r) for r in db.execute(
                "SELECT * FROM paper WHERE source='upstox#five_conviction' AND day=?", (day,))]
            caps = {r["acct_capital"] for r in trades if r["status"]=="closed"}
            if len(caps) != 1:
                raise ValueError("need one verified historical paper capital for "+day)
            alerts = []
            for row in db.execute("SELECT * FROM alerts WHERE source='upstox' AND day=? ORDER BY id DESC", (day,)):
                a = dict(row)
                a["data"] = json.loads(a["data"] or "{}")
                a["option"] = json.loads(a["option"] or "null")
                alerts.append(a)
            result = trial.analyse(data,"upstox",day,alerts,trades,caps.pop(),policy)
            result["mode"] = "diagnostic"
            yield result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("copy", type=Path)
    p.add_argument("days", nargs="+")
    args = p.parse_args()
    for r in run(args.copy, args.days, ROOT/"data", trial.config()):
        print(json.dumps(r, allow_nan=False), flush=True)
