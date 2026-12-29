"""3.96: the day's recorded ticks played back through the whole app, and compared with what the app did live.

Mandeep, 23 Dec 2026: "dekho pehli priority humari replay ko match karna hai."

The older nightly replay rebuilds prices from 1-minute candles, so it can never take the same trades to the second (18 Dec:
51%). Here every price batch, option chain, order book and headline goes in exactly as it came, and the scanner looks at
the same moments as live. A day recorded in several parts (the app was started again) is played part by part
(lab/tapeparts.py), each with the app's own saved record up to its first minute.

What is compared, inside the recorded parts only:
- alerts: same stock, type and direction within `alert_s` seconds, both ways (live ones the replay gave, and replay ones
  live gave), and how many suggest the same option
- the accounts' answers to those alerts (taken, or the same reason for not taking it)
- trades: same account, stock, side and direction within 2 minutes (lab/replaylab.py fidelity)
The first `settle_s` seconds after a restart are counted apart: the app itself is still filling its charts then.
PASS needs all of it (rules/tick_replay.json). Shadow: nothing trades on it, nothing is chosen by it.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "rules" / "tick_replay.json"
OUT = "replay_lab/tick"


def cfg() -> dict:
    return json.loads(RULES.read_text())


def _rows(con, day: str, source: str, a: float, b: float) -> dict:
    """Alerts, the accounts' answers and the trades between two times, from live.db or a worker's copy."""
    alerts = {}
    for i, ts, sym, kind, d, opt in con.execute(
            "SELECT id, ts, sym, kind, direction, option FROM alerts WHERE day=? AND source=? AND ts>=? AND ts<=? ORDER BY ts, id",
            (day, source, a, b)):
        try:
            key = (json.loads(opt or "null") or {}).get("key")
        except (ValueError, AttributeError):
            key = None
        alerts[i] = {"id": i, "ts": float(ts), "sym": sym, "kind": kind, "dir": d, "key": key}
    why = {}
    try:
        for i, book, w in con.execute("SELECT alert_id, book, why FROM decisions WHERE day=? AND source=? ORDER BY id", (day, source)):
            if i in alerts:
                why[i, book] = str(w)[:160]
    except sqlite3.OperationalError:                   # a record from before the decision log
        pass
    cols = "source, sym, side, dir, kind, opt_key, label, lot, lots, entry_ts, entry, exit_ts, exit, net, reason, status, alert_id"
    paper = [dict(zip(cols.split(", "), r)) for r in con.execute(
        f"SELECT {cols} FROM paper WHERE day=? AND source LIKE ? AND entry_ts>=? AND entry_ts<=? ORDER BY entry_ts",
        (day, source + "#%", a, b))]
    held = [dict(zip(cols.split(", "), r)) for r in con.execute(
        f"SELECT {cols} FROM paper WHERE day=? AND source LIKE ? AND entry_ts<? AND exit_ts>=? AND exit_ts<=? ORDER BY entry_ts",
        (day, source + "#%", a, a, b))]                 # bought before this part, sold inside it
    return {"alerts": list(alerts.values()), "why": why, "paper": paper, "held": held}


def match_alerts(live: list, replay: list, within: float) -> list:
    """Pairs of the same alert: same stock, type and direction, nearest in time first come first served."""
    by = defaultdict(list)
    for r in replay:
        by[r["sym"], r["kind"], r["dir"]].append(r)
    used, pairs = set(), []
    for x in live:
        near = [r for r in by[x["sym"], x["kind"], x["dir"]] if r["id"] not in used and abs(r["ts"] - x["ts"]) <= within]
        if near:
            r = min(near, key=lambda r: abs(r["ts"] - x["ts"]))
            used.add(r["id"])
            pairs.append((x, r))
    return pairs


def _pct(a, b):
    return round(100 * a / b, 1) if b else None


def score_alerts(live: list, replay: list, within: float) -> dict:
    pairs = match_alerts(live, replay, within)
    opt = [(x, r) for x, r in pairs if x["key"] or r["key"]]
    left = Counter(x["kind"] for x in live) - Counter(x["kind"] for x, _ in pairs)
    extra = Counter(x["kind"] for x in replay) - Counter(r["kind"] for _, r in pairs)
    return {"live": len(live), "replay": len(replay), "same": len(pairs), "live_pct": _pct(len(pairs), len(live)),
            "replay_pct": _pct(len(pairs), len(replay)), "same_second": sum(1 for x, r in pairs if abs(x["ts"] - r["ts"]) < 1),
            "same_option": sum(1 for x, r in opt if x["key"] == r["key"]), "with_option": len(opt),
            "only_live": dict(left.most_common(8)), "only_replay": dict(extra.most_common(8))}


def score_answers(pairs: list, live_why: dict, replay_why: dict) -> dict:
    """The accounts' answers to the alerts both sides had. The number inside a reason ("score 61 below 65") may differ."""
    import re
    plain = lambda s: re.sub(r"[-−]?\d[\d.,]*", "#", s)
    n = same = taken = both = 0
    diff = Counter()
    for x, r in pairs:
        books = {b for i, b in live_why if i == x["id"]} | {b for i, b in replay_why if i == r["id"]}
        for b in books:
            p, q = live_why.get((x["id"], b)), replay_why.get((r["id"], b))
            n += 1
            taken += p == "taken" or q == "taken"
            both += p == "taken" and q == "taken"
            if p is not None and q is not None and plain(p) == plain(q):
                same += 1
            else:
                diff[f"{b}: live {p or 'no answer'} / replay {q or 'no answer'}"[:150]] += 1
    return {"answers": n, "same": same, "pct": _pct(same, n), "taken": taken, "taken_both": both,
            "differ": [[k, v] for k, v in diff.most_common(6)]}


def score_held(live: list, replay: list, within: float) -> dict:
    """Trades that were open when the app was started again: did the replay sell them at the same moment and price?"""
    key = lambda t: (t["source"].split("#", 1)[1], t["opt_key"], t["entry_ts"])
    n = same = price = 0
    for a, b in zip(live, replay):
        rows = {}
        for t in b.get("held") or []:
            rows.setdefault(key(t), []).append(t)
        for t in a.get("held") or []:
            if str(t.get("reason") or "").startswith("closed by you"):     # 4.03: his own click, no replay knows it
                continue
            same_buy = rows.get(key(t)) or []              # 3.99: a trade sold in parts has several rows of one buy
            r = min(same_buy, key=lambda x: abs(x["exit_ts"] - t["exit_ts"]), default=None)
            if r:
                same_buy.remove(r)
            n += 1
            if r and abs(r["exit_ts"] - t["exit_ts"]) <= within:
                same += 1
                price += r["exit"] == t["exit"]
    return {"live": n, "same_time": same, "same_price": price}


def compare(live: list, replay: list, parts: list, c: dict, rc: dict) -> dict:
    """live / replay: one _rows() per part, in the parts' order."""
    from lab import replaylab as RL
    s = float(c["settle_s"])
    AL = [x for p in live for x in p["alerts"]]
    out = {"alerts": None, "settled": None, "first_minutes": None}
    pairs, sl, sr, fl, fr = [], [], [], [], []
    lw, rw = {}, {}
    everything = [[], []]
    for k, (a, b, p) in enumerate(zip(live, replay, parts)):
        # ids are only unique inside one database: keep the parts apart
        tag = lambda rows: [dict(r, id=(k, r["id"])) for r in rows]
        la, ra = tag(a["alerts"]), tag(b["alerts"])
        cut = p["start"] + s if not p["first"] else 0
        pairs += match_alerts(la, ra, float(c["alert_s"]))
        lw.update({((k, i), bk): w for (i, bk), w in a["why"].items()})
        rw.update({((k, i), bk): w for (i, bk), w in b["why"].items()})
        everything[0] += la
        everything[1] += ra
        for rows, late, early in ((la, sl, fl), (ra, sr, fr)):
            for r in rows:
                (late if r["ts"] >= cut else early).append(r)
    within = float(c["alert_s"])
    out["alerts"] = score_alerts(*everything, within)
    out["settled"] = score_alerts(sl, sr, within)
    out["first_minutes"] = score_alerts(fl, fr, within)
    out["answers"] = score_answers(pairs, lw, rw)
    trades = []
    for side in (live, replay):
        rows = []
        for p, x in zip(parts, side):
            for t in x["paper"]:
                closed = t["exit_ts"] is not None and t["exit_ts"] <= p["end"]
                rows.append(dict(t, net=t["net"] if closed else None))
        trades.append(rows)
    f = RL.fidelity(*trades, dict(rc, scan_replay=False))
    out["trades"] = {k: f[k] for k in ("live_trades", "replay_trades", "matched", "live_reproduced_pct", "replay_were_live_pct",
                                       "both_ways_pct", "five_accounts_live_net", "five_accounts_replay_net", "pnl_gap",
                                       "pnl_gap_pct", "per_account", "contract_changes", "by_hand")}
    out["held"] = score_held(live, replay, float(rc.get("fidelity_match_s", RL.MATCH_S)))
    need = float(c["min_match_pct"])
    al, tr = out["settled"], out["trades"]
    why = []
    if not al["live"] and not al["replay"]:
        why.append("no alerts to compare")
    elif min(al["live_pct"] or 0, al["replay_pct"] or 0) < need:
        why.append(f"alerts {al['live_pct'] or 0:g}% / {al['replay_pct'] or 0:g}% (needs {need:g}%)")
    if tr["live_trades"] or tr["replay_trades"]:
        if (tr["both_ways_pct"] or 0) < need:
            why.append(f"trades {tr['both_ways_pct']}% (needs {need:g}%)")
        if tr["pnl_gap_pct"] > float(c["max_pnl_gap_pct"]):
            why.append(f"P&L gap {tr['pnl_gap_pct']}% (at most {c['max_pnl_gap_pct']:g}%)")
    if out["held"]["live"] and 100 * out["held"]["same_time"] < need * out["held"]["live"]:
        why.append(f"exits of open trades {out['held']['same_time']} of {out['held']['live']} at the same time")
    out["why_not"] = why
    return out


def _worker(work: Path, day: str, c: dict, should_stop, deadline, log) -> dict | None:
    cmd = [sys.executable, str(ROOT / "tools" / "replay_check.py"), "--one", day, "--out", str(work.parent), "--speed", "30",
           "--dated-accounts", "--scan-replay", "--session-worker"]
    with open(work / "replay.log", "w") as lg:
        p = subprocess.Popen(cmd, stdout=lg, stderr=subprocess.STDOUT, cwd=str(ROOT), env=dict(os.environ, PYTHONHASHSEED="0"))
        try:
            while p.poll() is None:
                time.sleep(2)
                if should_stop() or (deadline and time.time() >= deadline):
                    log(f"Tick replay {day}: stopped, it starts this part again next time")
                    return None
        finally:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(30)
                except subprocess.TimeoutExpired:
                    p.kill()
    f = work / f"{day}.json"
    if not f.exists():
        raise RuntimeError("the replay of a part failed: " + " | ".join((work / "replay.log").read_text().splitlines()[-3:])[:300])
    r = json.loads(f.read_text())
    if r.get("status") not in ("closed", "done") or not r.get("recorded_inputs"):
        raise RuntimeError(f"the replay of a part ended early ({r.get('status')})")
    return r


def run_day(data_dir, day: str, log=print, should_stop=lambda: False, deadline: float | None = None, keep_work=False) -> dict | None:
    """Play one recorded day, part by part, and save data/replay_lab/tick/<day>.json. None when it was stopped."""
    from lab import histwin, replaylab as RL, tapeparts as TP
    from live import session, tape
    data_dir = Path(data_dir).resolve()          # the worker runs in the app's folder
    if dt.date.fromisoformat(day) < histwin.since():
        raise ValueError("Outside history window")
    c, rc = cfg(), RL.cfg()
    open_ts, close_ts = map(float, session.bounds(day))
    parts = TP.segments(data_dir / tape.ACTIVE / day)
    if not parts:
        raise ValueError("No recorded ticks for this day")
    cover = TP.coverage(parts, open_ts, close_ts)
    short = [p for p in parts if p["end"] - max(p["start"], open_ts) < float(c["min_part_s"])]
    parts = [p for p in parts if p not in short]
    root = data_dir / OUT
    t0 = time.monotonic()
    live, replay, facts = [], [], []
    for k, p in enumerate(parts):
        p.update(first=k == 0 and p["start"] <= open_ts, last=k == len(parts) - 1 and not p["cut"] and p["end"] >= close_ts)
        a, b = max(p["start"], open_ts), p["end"]
        work = root / "work" / f"{day}_{k + 1}" / day
        try:
            prep = RL.prepare(data_dir, day, work, dict(rc, trim_tables=[], own_record=False))
            db = work / "data" / "live.db"
            con = sqlite3.connect(db)
            try:
                live.append(_rows(con, day, "upstox", a, b))
                seeded = TP.seed(con, day, p["start"], data_dir)
                TP.morning_facts(con, p["dir"])
            finally:
                con.close()
            TP.stage(p, work, day, p["first"], p["last"])
            log(f"Tick replay {day}: part {k + 1} of {len(parts)} ({_hm(a)}-{_hm(b)}), {len(live[-1]['alerts'])} live alerts")
            r = _worker(work, day, c, should_stop, deadline, log)
            if r is None:
                return None
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                replay.append(_rows(con, day, "replay", a, b))
            finally:
                con.close()
        finally:
            if not keep_work:
                shutil.rmtree(work.parent, ignore_errors=True)
        facts.append({"from": a, "to": b, "cut": bool(p["cut"]), "seconds": r["seconds"], "scans": r.get("scan_steps"),
                      "alerts": len(live[-1]["alerts"]), "replay_alerts": len(replay[-1]["alerts"]),
                      "earlier_trades_open": seeded.get("reopened"), "unseen": prep["unseen"], "models": prep["models"]})
    out = {"day": day, "version": RL._version(), "at": time.time(), "seconds": round(time.monotonic() - t0), "coverage": cover,
           "too_short": [[p["start"], p["end"]] for p in short], "parts": facts,
           **compare(live, replay, parts, c, rc)}
    if cover["pct"] < float(c["min_coverage_pct"]):
        out["why_not"].append(f"ticks recorded for {cover['pct']}% of the session (needs {c['min_coverage_pct']:g}%)")
    if cover["drops"]:
        out["why_not"].append(f"{cover['drops']} batches were not recorded")
    if not all(f["unseen"] for f in facts):
        out["why_not"].append("no model snapshot of that morning")
    out["pass"] = not out["why_not"]
    tape.write_json(root / f"{day}.json", out)
    al, tr = out["settled"], out["trades"]
    log(f"Tick replay {day}: {al['same']} of {al['live']} live alerts again ({al['live_pct'] or 0:g}%), {al['same_option']} of "
        f"{al['with_option']} with the same option; trades {tr['matched']} of {tr['live_trades']}; "
        + ("PASS" if out["pass"] else "not yet: " + "; ".join(out["why_not"])))
    return out


def _hm(ts: float) -> str:
    from lab import histwin
    return dt.datetime.fromtimestamp(ts, histwin.IST).strftime("%H:%M")


def results(data_dir) -> list:
    """Every played day, newest first (the Replay Lab page)."""
    out = []
    for f in sorted((Path(data_dir) / OUT).glob("????-??-??.json"), reverse=True):
        try:
            out.append(json.loads(f.read_text()))
        except (OSError, ValueError):
            continue
    return out


def pending(data_dir, now: dt.datetime) -> list:
    """Finished days with recorded ticks and no result of this version's method yet, newest first."""
    from lab import histwin, replaylab as RL
    from live import tape
    c = cfg()
    root = Path(data_dir) / tape.ACTIVE
    if not c["on"] or not root.is_dir():
        return []
    done = {r["day"] for r in results(data_dir) if RL._vparts(r.get("version")) >= RL._vparts(c["redo_before_version"])}
    since, today = max(histwin.since().isoformat(), c["valid_from"]), now.date().isoformat()
    days = [p.name for p in root.iterdir() if p.is_dir() and not p.is_symlink() and len(p.name) == 10]
    return sorted((d for d in days if since <= d <= today and d not in done
                   and (d < today or RL._ready_today(data_dir, now, RL.cfg()))), reverse=True)


def run(data_dir, now: dt.datetime, deadline: float, should_stop, log) -> dict:
    """The nightly step: the newest finished days first, `per_night` of them."""
    out = {}
    for day in pending(data_dir, now)[:int(cfg()["per_night"])]:
        if should_stop() or time.time() >= deadline:
            break
        try:
            r = run_day(data_dir, day, log, should_stop, deadline)
            if r is None:
                break
            out[day] = {"pass": r["pass"], "alerts": r["settled"]["live_pct"], "trades": r["trades"]["both_ways_pct"]}
        except Exception as exc:
            log(f"Tick replay {day} failed: {type(exc).__name__}: {exc}")
            out[day] = {"error": str(exc)[:200]}
    return out


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    run_day(sys.argv[1], sys.argv[2], keep_work="--keep" in sys.argv)
