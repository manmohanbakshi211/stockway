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
  6. 3.70 stacks ("kya better new idea ban sakte hai overall replay mein test karne ke liye"): each day keeps its
     trades with their facts at entry (live/exitshadow.py _facts), so any stack of gates and exits (live/stacks.py) is
     scored on every replayed day without replaying it: the written ones (rules/stacks.json) and the AI's
     (data/replay_ideas.json: each night, before the replays, the deep AI reads the replayed days only and proposes
     new stacks; one call, and only after a new day). A stack counts as a fair test only on unseen days it was not
     written after (seen / seen_through); the picker never offers a stack on a day it saw; a sign-flip luck test with a
     best-of-N correction says whether a lead could be luck.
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
DIR, OUT, IDEAS = "replay_lab", "replay_lab.json", "replay_ideas.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = {"on": True, "per_night": 2, "per_weekend_night": 6, "speed": 30, "stop_before": "08:15", "minutes_per_day": 40,
           "keep_snapshots": 40, "keep_work": False, "min_days": 3, "min_pattern_days": 2,
           "pattern_keys": ["size", "gap"], "gap_edges": [-0.6, -0.2, 0.2, 0.6], "vix_edges": [14, 17],
           "trim_tables": ["alerts", "outcomes", "paper", "strat_trades", "plan_outcomes", "trial_alerts", "nextcandle",
                           "candlecast", "line_touches", "mind_reads"],
           "snapshot": [], "ai_ideas": 5, "ai_keep": 200, "luck_min_days": 5, "luck_p": 0.05}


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
    done = {d: r for d, r in done_days(data_dir).items() if "trades" in r}   # 3.70: a day without its trades again once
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
    return _sum(XS.day_rows(work_db, data_dir, "replay", day, xc, rec_source="upstox"), xc)


def trades_of(work_db: Path, data_dir, day: str) -> tuple[list, dict]:
    """3.70: (the day's trades with their facts at entry, for the stacks; the branches as branches() gives them)."""
    from live import exitshadow as XS
    xc = XS.cfg()
    rows = XS.day_rows(work_db, data_dir, "replay", day, xc, rec_source="upstox", with_facts=True)
    trades = [{"acct": r["acct"], "sym": r["sym"], "f": r["f"]} for r in rows if not r.get("skipped") and r.get("f")]
    return trades, _sum(rows, xc)


def _sum(rows: list, xc: dict) -> dict:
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
        trades, br = trades_of(work / "data" / "live.db", data_dir, day)
    except Exception as e:
        trades, br = [], {}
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
           "branches": br, "pattern": day_pattern(data_dir, day, c=c), "trades": trades}
    (data_dir / DIR).mkdir(parents=True, exist_ok=True)
    (data_dir / DIR / f"{day}.json").write_text(json.dumps(out))
    if not c.get("keep_work"):
        shutil.rmtree(work, ignore_errors=True)
    return out


def _seen(st: dict, day: str) -> bool:
    """3.70: was this stack written after seeing `day` (its in-sample days)?"""
    if day in (st.get("seen") or ()):
        return True
    thr = st.get("seen_through")
    return bool(thr) and day <= str(thr)


def _pick(hist: list, names: list, key: str | None, c: dict, level: str = "_all") -> tuple:
    """The branch or stack that did best on earlier days (same pattern first). (name, why). hist rows carry "vals"."""
    def best(rows):
        m = {n: float(np.mean([r["vals"][n] for r in rows])) for n in names}
        return max(m, key=lambda n: (m[n], n == "actual"))
    same = [r for r in hist if key and r["pattern"].get("key") == key]
    if len(same) >= int(c["min_pattern_days"]):
        return best(same), f"best on {len(same)} earlier days with this pattern"
    if len(hist) >= int(c["min_days"]):
        return best(hist), f"best on all {len(hist)} earlier days"
    return "actual", "too few earlier days: the accounts' own exits"


def load_ideas(data_dir) -> dict:
    try:
        d = json.loads((Path(data_dir) / IDEAS).read_text())
        return {"ideas": list(d.get("ideas") or []), "asks": list(d.get("asks") or [])}
    except Exception:
        return {"ideas": [], "asks": []}


def load_stacks(data_dir, c: dict | None = None) -> list:
    """3.70: the written stacks (rules/stacks.json) and the newest `ai_keep` of the AI's, each validated again (one that
    no longer parses is listed with its reason and never scored)."""
    from live import stacks as S, exitshadow as XS
    c = c or cfg()
    acc = XS.cfg().get("accounts")
    sc = S.cfg()
    out = []
    for x in sc.get("stacks") or []:
        ok, why, clean = S.validate(x, acc)
        out.append({"id": str(x.get("id")), "name": str(x.get("name") or x.get("id")), "why": str(x.get("why") or ""),
                    "by": "written", "seen_through": sc.get("seen_through"), "spec": clean, "error": None if ok else why})
    for x in load_ideas(data_dir)["ideas"][-int(c.get("ai_keep", 200)):]:
        ok, why, clean = S.validate(x.get("spec") or {}, acc)
        out.append({"id": str(x.get("id")), "name": str(x.get("name") or x.get("id")), "why": str(x.get("why") or ""),
                    "by": "AI", "seen": list(x.get("seen") or []), "born_day": x.get("born_day"), "spec": clean,
                    "error": None if ok else why})
    return out


def summarise(days: dict, c: dict | None = None, stacks: list | None = None) -> dict:
    from live import stacks as S
    c = c or cfg()
    stacks = [st for st in stacks or [] if st.get("spec")]
    ok = [days[d] for d in sorted(days) if (days[d].get("branches") or {}).get("_all")]
    names = []
    for r in ok:
        for n in r["branches"]["_all"]:
            if n != "trades" and n not in names:
                names.append(n)
    rows, hist = [], []
    for r in ok:
        b = r["branches"]["_all"]
        nm = [n for n in names if n in b]
        vals = {n: b[n] for n in nm}
        sv = {}
        if r.get("trades") is not None:              # 3.70: every stack on the day's stored trades
            for st in stacks:
                sv[st["id"]] = S.day_value(r["trades"], st["spec"], r.get("pattern"))["_all"]
        vals.update(sv)
        cands = nm + [st["id"] for st in stacks if st["id"] in sv and not _seen(st, r["day"])]
        choice, why = _pick([h for h in hist if all(n in h["vals"] for n in cands)], cands, r["pattern"].get("key"), c)
        rows.append({"day": r["day"], "unseen": r.get("unseen"), "pattern": r["pattern"], "trades": b.get("trades"),
                     "actual": b.get("actual"), "pick": choice, "why": why, "picked": vals.get(choice),
                     "best": max(vals, key=lambda n: vals[n]), "best_value": max(vals.values()),
                     "accounts": r.get("accounts"), "alerts": r.get("alerts"), "version": r.get("version"),
                     "by_branch": {n: b[n] for n in nm}, "by_stack": sv})
        hist.append({"day": r["day"], "pattern": r["pattern"], "vals": vals})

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
        for n, v in {**x["by_branch"], **x["by_stack"]}.items():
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
    for st in stacks:
        labels[st["id"]] = ("AI: " if st["by"] == "AI" else "Stack: ") + st["name"]
    return {"made": time.time(), "days": len(rows), "unseen": score([x for x in rows if x["unseen"]]),
            "rehearsal": score([x for x in rows if not x["unseen"]]), "rows": rows[::-1][:60],
            "patterns": sorted(pats.values(), key=lambda p: -p["days"]), "names": labels,
            "pattern_keys": c.get("pattern_keys"), "waiting": [], "ideas": ideas_table(rows, names, stacks, c, labels)}


def ideas_table(rows: list, names: list, stacks: list, c: dict, labels: dict | None = None) -> list:
    """3.70: every fixed branch and stack against the own exits. Fair = unseen days (that morning's models) the stack was
    not written after; the luck test runs on the fair days' differences, corrected for how many ways are judged."""
    from live import stacks as S
    cands = [{"id": n, "by": "exit shadow", "name": (labels or {}).get(n, n), "why": "", "spec": None}
             for n in names if n != "actual"] + list(stacks)
    tests = max(1, len(cands))
    out = []
    for st in cands:
        k = st["id"]
        val = (lambda x: x["by_branch"].get(k)) if st["by"] == "exit shadow" else (lambda x: x["by_stack"].get(k))
        have = [x for x in rows if val(x) is not None]
        fair = [x for x in have if x["unseen"] and not _seen(st, x["day"])]
        ins = [x for x in have if x not in fair]
        diffs = [val(x) - x["actual"] for x in fair]
        lk = S.luck(diffs, tests) if fair else {"days": 0}
        f_v, f_o = int(sum(val(x) for x in fair)), int(sum(x["actual"] for x in fair))
        if len(fair) < int(c.get("luck_min_days", 5)):
            verdict = f"waiting: {len(fair)} of {c.get('luck_min_days', 5)} fair days"
        elif f_v <= f_o:
            verdict = "not better than the own exits"
        elif lk.get("p_adj", 1) <= float(c.get("luck_p", 0.05)):
            verdict = "beats the own exits, passes the luck test"
        else:
            verdict = "beats the own exits, could be luck"
        out.append({"id": k, "by": st["by"], "name": st.get("name"), "why": st.get("why"),
                    "words": S.words(st["spec"]) if st.get("spec") else "", "born_day": st.get("born_day"),
                    "seen_through": st.get("seen_through"), "fair_days": len(fair), "fair": f_v, "fair_own": f_o,
                    "fair_better": sum(1 for d in diffs if d > 0), "fair_worse": sum(1 for d in diffs if d < 0),
                    "insample_days": len(ins), "insample": int(sum(val(x) for x in ins)),
                    "insample_own": int(sum(x["actual"] for x in ins)), "luck": lk, "verdict": verdict})
    out.sort(key=lambda r: (-(r["fair"] - r["fair_own"]) if r["fair_days"] else 1e12, -(r["insample"] - r["insample_own"])))
    return out


def build_summary(data_dir, c: dict | None = None) -> dict:
    c = c or cfg()
    try:
        stacks = load_stacks(data_dir, c)
    except Exception:
        stacks = []
    out = summarise(done_days(data_dir), c, stacks)
    out["stack_errors"] = [{"id": st["id"], "by": st["by"], "why": st["error"]} for st in stacks if st.get("error")]
    out["ai"] = {"asks": load_ideas(data_dir)["asks"][-5:][::-1], "ideas": sum(1 for st in stacks if st["by"] == "AI")}
    try:
        out["waiting"] = pending(data_dir, c)
    except Exception:
        out["waiting"] = []
    (Path(data_dir) / OUT).write_text(json.dumps(out))
    return out


def _fact_table(trades: list) -> list:
    """3.70: the replayed trades by each fact's bucket: n, own exits, all trail, half trail (for the AI's prompt)."""
    def tb(f):
        h = f.get("hm") or ""
        return None if not h else "09:15-09:44" if h < "09:45" else "09:45-10:59" if h < "11:00" else \
            "11:00-12:59" if h < "13:00" else "13:00 on"
    dims = {"time": tb,
            "gap_with": lambda f: None if f.get("gap") is None else _bucket(
                float(f["gap"]) * int(f.get("dir") or 1), [-0.6, -0.2, 0.2, 0.6],
                ["<= -0.6", "-0.6..-0.2", "-0.2..0.2", "0.2..0.6", ">= 0.6"]),
            "door": lambda f: f.get("door"), "regime": lambda f: f.get("regime"), "size": lambda f: f.get("size"),
            "delta_with": lambda f: None if f.get("delta") is None else "against (< 0)" if f["delta"] < 0 else "with (>= 0)",
            "greek_fails": lambda f: None if f.get("greek") is None else "0 (pass)" if not f["greek"] else
            "1+ (" + ", ".join(sorted(f["greek"])) + ")"}
    out = []
    for dim, fn in dims.items():
        acc = {}
        for t in trades:
            f = t["f"]
            try:
                k = fn(f)
            except Exception:
                k = None
            a = acc.setdefault(k if k is not None else "unknown", [0, 0.0, 0.0, 0.0])
            a[0] += 1
            a[1] += float(f.get("own") or 0)
            a[2] += float(f.get("trail") or 0)
            a[3] += float(f.get("half") or 0)
        for k, a in sorted(acc.items(), key=lambda kv: str(kv[0])):
            out.append(f"{dim} {k}: {a[0]} trade{'' if a[0] == 1 else 's'}, own {a[1]:+,.0f}, trail {a[2]:+,.0f}, half {a[3]:+,.0f}")
    acc = {}
    for t in trades:
        a = acc.setdefault(t.get("acct"), [0, 0.0, 0.0, 0.0])
        a[0] += 1
        for i, key in ((1, "own"), (2, "trail"), (3, "half")):
            a[i] += float(t["f"].get(key) or 0)
    out += [f"account {k}: {a[0]} trade{'' if a[0] == 1 else 's'}, own {a[1]:+,.0f}, trail {a[2]:+,.0f}, half {a[3]:+,.0f}"
            for k, a in sorted(acc.items())]
    return out


def prompt(summary: dict, days: dict, stacks: list, n: int, accounts: list) -> str:
    """3.70: what the AI reads: the replayed days only (pattern, own / trail / half, the best fixed branch), every trade
    fact's bucket, the stacks already tested with their results so far, and the grammar. Only the app's own numbers."""
    from live import stacks as S
    lines = []
    by_day = {r["day"]: r for r in summary.get("rows") or []}
    for d in sorted(days):
        r, x = days[d], by_day.get(d) or {}
        p, b = r.get("pattern") or {}, (r.get("branches") or {}).get("_all") or {}
        lines.append(f"{d} ({'unseen' if r.get('unseen') else 'rehearsal'}): Nifty gap {p.get('gap')} ({p.get('gap_pct')}%), "
                     f"opening size {p.get('size')}, VIX {p.get('vix')}, door {p.get('door')}; {b.get('trades', 0)} trades; own "
                     f"{b.get('actual', 0):+,}, all trail {b.get('all_trail', 0):+,}, half trail {b.get('half_trail', 0):+,}; "
                     f"best way that day {summary.get('names', {}).get(x.get('best'), x.get('best'))} {x.get('best_value', 0):+,}")
    trades = [t for d in sorted(days) for t in days[d].get("trades") or []]
    tested = [f"- {st['name']} ({st['by']}): {st['words']} | all days so far {st['fair'] + st['insample']:+,} vs own "
              f"{st['fair_own'] + st['insample_own']:+,}" for st in summary.get("ideas") or [] if st.get("words")]
    return ("You design paper-trading rules for an Indian F&O option-BUYING research tool (Nifty, Bank Nifty and stock "
            "options; paper only, never real orders). Five paper accounts (" + ", ".join(accounts) + ") buy options on the "
            "app's alerts. Each recorded day is replayed through the whole system; every trade is kept with the facts known "
            "at its entry and three results in rupees after costs: its own exit, trailing the whole trade like the main "
            "account (trail), and half of each (half).\n\nTHE REPLAYED DAYS (the only days you see):\n" + "\n".join(lines) +
            "\n\nTHE TRADES BY FACT (all replayed days):\n" + "\n".join(_fact_table(trades)) +
            "\n\nSTACKS ALREADY TESTED (do not repeat them):\n" + ("\n".join(tested[:40]) or "none") +
            "\n\nTHE GRAMMAR:\n" + S.grammar_text() +
            f"\n\nPropose {n} NEW stacks that should make more money than the own exits on days you have not seen, each "
            "with a one-line market reason. Prefer simple, general rules over ones fitted to a single day; a stack may use "
            "the day's pattern when the reason is about that kind of day. Answer only JSON: {\"stacks\": [{\"name\": .., "
            "\"why\": .., \"skip\": .., \"trail\": .., \"exit\": .., \"accounts\": .., \"pattern\": ..}]}")


def ask_ideas(data_dir, ai, n: int | None = None, log=print, today: str | None = None) -> dict:
    """3.70: the deep AI proposes new stacks from the replayed days only. One call, and only when a day was replayed since
    the last ideas; the valid new ones join data/replay_ideas.json with the days they saw (never their fair test)."""
    from live import stacks as S, exitshadow as XS
    c = cfg()
    n = int(n if n is not None else c.get("ai_ideas") or 0)
    if n <= 0:
        return {"queued": 0, "why": "switched off (rules/replay_lab.json ai_ideas)"}
    all_days = done_days(data_dir)
    days = {d: r for d, r in all_days.items() if r.get("trades")}
    if not days:
        return {"queued": 0, "why": "no replayed day with trades yet"}
    store = load_ideas(data_dir)
    if store["asks"] and sorted(store["asks"][-1].get("days") or []) == sorted(days):
        return {"queued": 0, "why": "no new replayed day since the last ideas"}
    stacks = load_stacks(data_dir, c)
    accounts = list(XS.cfg().get("accounts") or [])
    summary = summarise(all_days, c, stacks)
    txt = ai.ask(prompt(summary, days, stacks, n, accounts), 2400, task="replay_ideas")
    if not txt:
        return {"queued": 0, "why": "no answer from the AI"}
    today = today or dt.datetime.now(IST).date().isoformat()
    ask = {"at": time.time(), "day": today, "days": sorted(days), "queued": 0, "rejected": []}
    try:
        j = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
        got = j.get("stacks") or j.get("ideas") or []
    except Exception as e:
        got, ask["error"] = [], f"not JSON ({str(e)[:60]})"
    sigs = {S.signature(st["spec"]) for st in stacks if st.get("spec")}
    k = max([int(str(x.get("id", ""))[3:]) for x in store["ideas"] if str(x.get("id", ""))[3:].isdigit()] or [0])
    added = []
    for x in got[:n]:
        nm = str((x or {}).get("name") or "")[:70] if isinstance(x, dict) else ""
        ok, why, clean = S.validate(x, accounts)
        if ok and S.signature(clean) in sigs:
            ok, why = False, "the same rules as a stack already tested"
        if not ok:
            ask["rejected"].append({"name": nm, "why": why})
            continue
        sigs.add(S.signature(clean))
        k += 1
        added.append({"id": f"ai_{k:04d}", "name": nm or f"AI stack {k}", "why": str(x.get("why") or "")[:240],
                      "spec": clean, "by": "AI", "born": time.time(), "born_day": today, "seen": sorted(days)})
    ask["queued"] = len(added)
    store["ideas"] += added                          # every idea is kept; only the newest ai_keep are scored
    store["asks"] = (store["asks"] + [ask])[-60:]
    (Path(data_dir) / IDEAS).write_text(json.dumps(store))
    log(f"Replay Lab: the AI proposed {len(added)} new stack(s)" + (f", {len(ask['rejected'])} refused" if ask["rejected"] else ""))
    return {"queued": len(added), "rejected": len(ask["rejected"])}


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
