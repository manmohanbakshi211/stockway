"""3.69 Replay Lab: every recorded day replayed through the whole system, unseen, with its branches and its pattern
(Mandeep, 13 Dec 2026, 13:29: "live day replay ho or jaise pura system analysis se lekar trade tak live mein karna hai
vaise hi testing mein bhi ho ... Wo din waise hi same test ho jaise live din hota hai system ke liye un dekha ...
aane wale dino mein alag alag din dekh ke us din ya parttren ke hisab se best choose kar sakein").

Gun (knows no strategy):
  1. A recorded day (recordings with minutes, bars and chains) runs through the same engine as live - scanner,
     analysis, alerts, risk check, every paper account, test bench - in its own folder (tools/replay_check.py: a copy
     of live.db, the recordings linked, never written; no Telegram, no AI, no broker, never a real order).
  2. Unseen: the copy of live.db loses every row of that day and later, and the models / Lab rules / verdicts are the
     ones the app had that morning (live/snapshots.py, taken once a session day from 14 Dec 2026). A day without a
     snapshot runs with today's models and is marked "rehearsal": shown, never counted as a fair test.
  3. Branches ("neuralinks", one analysis, many decisions): the replayed five accounts' trades go through the exit
     shadow (live/exitshadow.py): own exit, half / all trail, doors / regime / size switch, gap wait, delta and Greek
     gates - each account and the five together.
  4. The day's pattern, from what is known by 09:45: Nifty's gap, its opening size, VIX, its opening door.
  5. The picker, walk-forward: for each day, the branch that did best on EARLIER days with the same pattern (else on all
     earlier days, else the accounts' own exits), scored on that day; next to the own exits, every fixed branch and the
     best-in-hindsight (an upper bound no one could trade). Unseen days and rehearsals are counted apart.
Results: data/replay_lab/<day>.json, data/replay_lab.json. Nightly after the Fusion Lab, a few days a night, never past
`stop_before` (the market's pause starts 15 minutes before the open). Bullets: rules/replay_lab.json. Paper only.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "rules" / "replay_lab.json"
DIR, OUT = "replay_lab", "replay_lab.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = {"on": True, "per_night": 2, "per_weekend_night": 6, "speed": 30, "stop_before": "08:15", "minutes_per_day": 40,
           "keep_snapshots": 40, "keep_work": False, "min_days": 3, "min_pattern_days": 2,
           "pattern_keys": ["size", "gap"], "gap_edges": [-0.6, -0.2, 0.2, 0.6], "vix_edges": [14, 17],
           "trim_tables": ["alerts", "outcomes", "paper", "strat_trades", "plan_outcomes", "trial_alerts", "nextcandle",
                           "candlecast", "line_touches", "mind_reads"],
           "snapshot": []}


def cfg() -> dict:
    try:
        return {**DEFAULT, **json.loads(RULES.read_text())}
    except Exception:
        return dict(DEFAULT)


def _version() -> str:
    try:
        return (ROOT / "VERSION").read_text().strip()
    except Exception:
        return "?"


def done_days(data_dir) -> dict:
    d = Path(data_dir) / DIR
    out = {}
    for f in sorted(d.glob("????-??-??.json")) if d.exists() else []:
        try:
            out[f.stem] = json.loads(f.read_text())
        except Exception:
            continue
    return out


def pending(data_dir, c: dict | None = None, today: dt.date | None = None) -> list:
    """Replayable days not done yet: the unseen ones (with a snapshot) newest first, then the rest oldest first."""
    from live import replay as RP, snapshots as SN
    today = today or dt.datetime.now(IST).date()
    done = done_days(data_dir)
    days = [d["day"] for d in RP.days(data_dir, today) if d["day"] not in done and d["day"] < today.isoformat()]
    snap = sorted([d for d in days if SN.has(data_dir, d)], reverse=True)
    rest = sorted(d for d in days if d not in snap)
    return snap + rest


def prepare(data_dir, day: str, work: Path, c: dict) -> dict:
    """The day's own folder: the replay tool's copy, then that day and later cut from the copy of live.db, then the
    morning's snapshot over today's model files."""
    from live import snapshots as SN
    import importlib.util
    spec = importlib.util.spec_from_file_location("replay_check", ROOT / "tools" / "replay_check.py")
    RC = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(RC)
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    RC._prepare(Path(data_dir), work)
    db = work / "data" / "live.db"
    con = sqlite3.connect(db)
    cut = {}
    try:
        for t in c.get("trim_tables") or []:
            try:
                cols = [r[1] for r in con.execute(f"PRAGMA table_info({t})")]
                if "day" in cols:
                    cut[t] = con.execute(f"DELETE FROM {t} WHERE day >= ?", (day,)).rowcount
            except Exception:
                continue
        con.commit()
    finally:
        con.close()
    files = SN.apply(data_dir, day, work / "data")
    if not files:                                 # a rehearsal: today's models, every one the snapshot would hold
        SN.copy_now(data_dir, work / "data", c)
    if files:                                     # nothing learned after that morning stays in the folder
        keep = set(files)
        for f in list((work / "data").glob("*.joblib")) + list((work / "data" / "lab").glob("*.json")):
            if f.relative_to(work / "data").as_posix() not in keep:
                f.unlink()
    return {"unseen": bool(files), "models": f"the snapshot of {day} morning ({len(files)} files)" if files
            else "today's models (rehearsal: not a fair test)", "cut_rows": int(sum(cut.values()))}


def _bucket(x, edges, names):
    if x is None:
        return None
    for e, n in zip(edges, names):
        if x < e:
            return n
    return names[-1]


def day_pattern(data_dir, day: str, source: str = "upstox", c: dict | None = None) -> dict:
    """What was known about the day by 09:45: Nifty's gap (09:15), its opening size (09:30), VIX (09:15), its door (09:45)."""
    from live import doors as DR, openfacts as OF
    c = c or cfg()
    oc = OF.cfg()
    try:
        x = json.loads((Path(data_dir) / OF.DIR / f"{source}_{day}.json").read_text())
    except Exception:
        try:
            x = OF.day_facts(data_dir, source, day, oc)
        except Exception:
            x = {}
    nf = (x.get("syms") or {}).get("NIFTY") or {}
    usual = OF.usual_first15(data_dir, source, day, int(oc["lookback"]), int(oc["min_days"])).get("NIFTY")
    ratio = (nf["r15"] / usual) if nf.get("r15") is not None and usual else None
    size = None if ratio is None else "big" if ratio >= float(oc["big_ratio"]) else "small" if ratio <= float(oc["small_ratio"]) else "normal"
    gap = nf.get("gap")
    try:
        door = (DR.reads_for(data_dir, source, day).get("NIFTY") or {}).get("door")
    except Exception:
        door = None
    p = {"gap": _bucket(gap, c["gap_edges"], ["down big", "down", "flat", "up", "up big"]),
         "size": size, "vix": _bucket(x.get("vix"), c["vix_edges"], ["low", "mid", "high"]), "door": door,
         "gap_pct": round(gap, 2) if gap is not None else None, "size_ratio": round(ratio, 2) if ratio else None,
         "vix_open": x.get("vix")}
    p["key"] = " · ".join(str(p.get(k) or "?") for k in c.get("pattern_keys") or [])
    return p


def _deadline(now: dt.datetime, c: dict) -> dt.datetime:
    hh, mm = map(int, str(c.get("stop_before") or "08:15").split(":"))
    d = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return d if d > now else d + dt.timedelta(days=1)


def branches(work_db: Path, data_dir, day: str) -> dict:
    """The replayed five accounts' trades through the exit shadow: {"acct": {branch: rupees}}, "_all" for the five."""
    from live import exitshadow as XS
    xc = XS.cfg()
    rows = XS.day_rows(work_db, data_dir, "replay", day, xc, rec_source="upstox")
    names = ["actual", *list((xc.get("challengers") or {}).keys())]
    out = {}
    for r in rows:
        if r.get("skipped"):
            continue
        for k in (r["acct"], "_all"):
            a = out.setdefault(k, {n: 0.0 for n in names} | {"trades": 0})
            a["trades"] += 1
            for n in names:
                v = r.get(n)
                a[n] += float(v if v is not None else r.get("actual") or 0)
    return {k: {n: (round(v) if n != "trades" else v) for n, v in a.items()} for k, a in out.items()}


def run_day(data_dir, day: str, c: dict, log=print, should_stop=lambda: False, deadline: dt.datetime | None = None) -> dict | None:
    data_dir = Path(data_dir)
    work_root = data_dir / DIR / "work"
    work = work_root / day
    t0 = time.time()
    prep = prepare(data_dir, day, work, c)
    cmd = [sys.executable, str(ROOT / "tools" / "replay_check.py"), "--one", day, "--out", str(work_root),
           "--speed", str(int(c.get("speed", 30)))]
    with open(work / "replay.log", "w") as lg:
        p = subprocess.Popen(cmd, stdout=lg, stderr=subprocess.STDOUT, cwd=str(ROOT))
        while p.poll() is None:
            time.sleep(5)
            late = deadline is not None and dt.datetime.now(IST) >= deadline
            if should_stop() or late:
                p.terminate()
                try:
                    p.wait(30)
                except Exception:
                    p.kill()
                log(f"Replay Lab: {day} stopped ({'the morning is near' if late else 'asked to stop'}); it runs again later")
                return None
    res_f = work / f"{day}.json"
    if not res_f.exists():
        log(f"Replay Lab: {day} failed (see {work / 'replay.log'})")
        return None
    rr = json.loads(res_f.read_text())
    try:
        br = branches(work / "data" / "live.db", data_dir, day)
    except Exception as e:
        br = {}
        log(f"Replay Lab: {day} branches not read: {e}")
    acc = {}
    for t in rr.get("paper") or []:
        if t.get("status") == "void":
            continue
        src = t["source"].split("#", 1)[1] if "#" in t["source"] else "main"
        a = acc.setdefault(src, {"trades": 0, "net": 0.0})
        a["trades"] += 1
        a["net"] += float(t.get("net") or 0)
    alerts = 0
    try:
        con = sqlite3.connect(work / "data" / "live.db")
        alerts = con.execute("SELECT COUNT(*) FROM alerts WHERE source='replay' AND day=?", (day,)).fetchone()[0]
        con.close()
    except Exception:
        pass
    out = {"day": day, "version": _version(), "at": time.time(), "seconds": int(time.time() - t0), "status": rr.get("status"),
           **prep, "alerts": int(alerts), "accounts": {k: {"trades": v["trades"], "net": round(v["net"])} for k, v in acc.items()},
           "branches": br, "pattern": day_pattern(data_dir, day, c=c)}
    (data_dir / DIR).mkdir(parents=True, exist_ok=True)
    (data_dir / DIR / f"{day}.json").write_text(json.dumps(out))
    if not c.get("keep_work"):
        shutil.rmtree(work, ignore_errors=True)
    return out


def _pick(hist: list, names: list, key: str | None, c: dict, level: str = "_all") -> tuple:
    """The branch that did best on earlier days (same pattern first). (name, why)."""
    def best(rows):
        m = {n: float(np.mean([r["branches"][level][n] for r in rows])) for n in names}
        return max(m, key=lambda n: (m[n], n == "actual"))
    same = [r for r in hist if key and r["pattern"].get("key") == key]
    if len(same) >= int(c["min_pattern_days"]):
        return best(same), f"best on {len(same)} earlier days with this pattern"
    if len(hist) >= int(c["min_days"]):
        return best(hist), f"best on all {len(hist)} earlier days"
    return "actual", "too few earlier days: the accounts' own exits"


def summarise(days: dict, c: dict | None = None) -> dict:
    c = c or cfg()
    ok = [days[d] for d in sorted(days) if (days[d].get("branches") or {}).get("_all")]
    names = []
    for r in ok:
        for n in r["branches"]["_all"]:
            if n != "trades" and n not in names:
                names.append(n)
    rows, hist = [], []
    for r in ok:
        nm = [n for n in names if n in r["branches"]["_all"]]
        choice, why = _pick([h for h in hist if all(n in h["branches"]["_all"] for n in nm)], nm, r["pattern"].get("key"), c)
        b = r["branches"]["_all"]
        rows.append({"day": r["day"], "unseen": r.get("unseen"), "pattern": r["pattern"], "trades": b.get("trades"),
                     "actual": b.get("actual"), "pick": choice, "why": why, "picked": b.get(choice),
                     "best": max(nm, key=lambda n: b[n]), "best_value": max(b[n] for n in nm),
                     "accounts": r.get("accounts"), "alerts": r.get("alerts"), "version": r.get("version"),
                     "by_branch": {n: b[n] for n in nm}})
        hist.append(r)

    def score(rs):
        if not rs:
            return {"days": 0}
        fixed = {n: int(sum(x["by_branch"].get(n, x["actual"]) for x in rs)) for n in names}
        return {"days": len(rs), "actual": int(sum(x["actual"] for x in rs)), "picker": int(sum(x["picked"] for x in rs)),
                "hindsight": int(sum(x["best_value"] for x in rs)), "fixed": fixed,
                "picker_beat_actual": sum(1 for x in rs if x["picked"] > x["actual"]),
                "picker_lost_to_actual": sum(1 for x in rs if x["picked"] < x["actual"])}
    pats = {}
    for x in rows:
        k = x["pattern"].get("key") or "?"
        p = pats.setdefault(k, {"pattern": k, "days": 0, "actual": 0, "by": {}})
        p["days"] += 1
        p["actual"] += x["actual"]
        for n, v in x["by_branch"].items():
            p["by"][n] = p["by"].get(n, 0) + v
    for p in pats.values():
        p["best"] = max(p["by"], key=p["by"].get) if p["by"] else None
        p["best_value"] = int(p["by"][p["best"]]) if p["best"] else None
        p.pop("by", None)
    try:
        from live import exitshadow as XS
        labels = {k: (v or {}).get("name") or k for k, v in (XS.cfg().get("challengers") or {}).items()}
    except Exception:
        labels = {}
    labels["actual"] = "Own exits (as traded)"
    return {"made": time.time(), "days": len(rows), "unseen": score([x for x in rows if x["unseen"]]),
            "rehearsal": score([x for x in rows if not x["unseen"]]), "rows": rows[::-1][:60],
            "patterns": sorted(pats.values(), key=lambda p: -p["days"]), "names": labels,
            "pattern_keys": c.get("pattern_keys"), "waiting": []}


def build_summary(data_dir, c: dict | None = None) -> dict:
    c = c or cfg()
    out = summarise(done_days(data_dir), c)
    try:
        out["waiting"] = pending(data_dir, c)
    except Exception:
        out["waiting"] = []
    (Path(data_dir) / OUT).write_text(json.dumps(out))
    return out


def run(data_dir, log=print, should_stop=lambda: False, days: list | None = None, now: dt.datetime | None = None) -> dict:
    """Tonight's share of the waiting days, then data/replay_lab.json."""
    c = cfg()
    if not c.get("on", True):
        return {"ok": False, "why": "switched off (rules/replay_lab.json)"}
    now = now or dt.datetime.now(IST)
    deadline = _deadline(now, c)
    todo = list(days) if days else pending(data_dir, c, now.date())
    weekend = now.weekday() >= 4                     # Friday to Sunday nights: the next session is days away
    quota = int(c["per_weekend_night" if weekend else "per_night"])
    done = 0
    for i, day in enumerate(todo[:quota]):
        left = (deadline - dt.datetime.now(IST)).total_seconds() / 60
        if left < float(c["minutes_per_day"]):
            log(f"Replay Lab: {len(todo) - i} day(s) wait for tomorrow night ({left:.0f} min left before {c['stop_before']})")
            break
        if should_stop():
            break
        log(f"Replay Lab: replaying {day} ({i + 1} of {min(quota, len(todo))})")
        r = run_day(data_dir, day, c, log, should_stop, deadline)
        if r:
            done += 1
            a = (r.get("branches") or {}).get("_all") or {}
            log(f"Replay Lab: {day} done in {r['seconds'] // 60} min, {r['alerts']} alerts, five accounts own exits "
                f"Rs{a.get('actual', 0):,} ({'unseen' if r['unseen'] else 'rehearsal'})")
    s = build_summary(data_dir, c)
    return {"ok": True, "done": done, "days": s["days"], "waiting": len(s.get("waiting") or [])}


def view(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / OUT).read_text())
    except Exception:
        return {"days": 0, "rows": [], "waiting": []}
