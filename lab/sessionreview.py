"""Four-session paper review. Reuse finished trials, keep evidence by day, verify before local rotation."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
from collections import Counter
from pathlib import Path

from lab import histwin
from live import tape, session, session_detail

LEARNING = "session_reviews"


def manifest(folder):
    parts = sorted(p for p in folder.iterdir() if p.is_dir() and p.name[:1].isdigit())
    if len(parts) != 1 or parts[0].is_symlink() or not (parts[0] / "manifest.json").is_file():
        raise ValueError("Restarted or unfinished session")
    part = parts[0]
    info = json.loads((part / "manifest.json").read_text())
    files = {"inputs.swz", "audit.swz"}
    if info.get("detailed"):
        files.add("pulse.json")
    if (info["day"] != folder.name or not info["usable"] or info["version"] != 1 or
            set(info["sha256"]) != files):
        raise ValueError("Incomplete recording")
    return part, info


def verify(folder):
    if dt.date.fromisoformat(folder.name) < histwin.since():
        raise ValueError("Outside history window")
    part, info = manifest(folder)
    for name, expected in info["sha256"].items():
        path = part / name
        if path.is_symlink() or tape.digest(path) != expected:
            raise ValueError("Session checksum failed")
    return part, info


def stage(source, work, day):
    # Only the input file, never the answers. A same-volume hardlink costs no extra disk.
    part, info = verify(Path(source) / tape.ACTIVE / day)
    dest = work / "data" / tape.ACTIVE / day / "worker"
    dest.mkdir(parents=True, exist_ok=True)
    os.link(part / "inputs.swz", dest / "inputs.swz")
    if info.get("detailed"):
        times = json.loads((part / "pulse.json").read_text())
        if not isinstance(times, list) or any(type(t) not in (float, int) for t in times) or len(times) > info["scans"]:
            raise ValueError("Invalid pulse schedule")
        tape.write_json(dest / "pulse.json", times)


def compare_analysis(root, day, checks, details=None):
    part, info = manifest(Path(root) / tape.ACTIVE / day)
    full, received = Counter(), Counter()
    expected = Counter()
    rejected = Counter()
    # Consume the audit once, only after the independent worker has returned its answers.
    shadow = None
    try:
        from lab.afshadow import Review
        shadow = Review(day)
    except Exception as exc:
        shadow_error = type(exc).__name__
    for _, ts, kind, obj in tape.records(part / "audit.swz"):
        if shadow is not None and shadow.enabled:
            shadow.feed(ts, kind, obj)
        if kind == "analysis":
            expected[ts, tape.signature(ts, obj)[1]] += 1
        if kind == "detail":
            full[ts, session_detail.check(ts, obj)[1]] += 1
        if kind in ("http", "wire"):
            session_detail.decode(obj)
            received[obj["source"] + ":" + obj["state"]] += obj.get("packets", 1)
        if kind == "decision":
            for book, why in obj[1]:
                if why != "taken":
                    rejected[book, why] += 1
    if received != Counter(info.get("responses", {})):
        raise ValueError("Response count mismatch")
    out = _matches(expected, checks)
    if shadow is None:
        out["af_shadow"] = dict(held=shadow_error, promotion=False)
    elif shadow.enabled:
        try:
            out["af_shadow"] = shadow.report()
        except Exception as exc:
            out["af_shadow"] = dict(held=type(exc).__name__, promotion=False)
    out.update(skips=[[k[0], k[1], count] for k, count in rejected.most_common(30)], responses=dict(received))
    if info.get("detailed"):
        if sum(full.values()) != info["scans"]:
            raise ValueError("Missing scanner detail")
        out["full"] = _matches(full, details or [])
    return out


def _matches(expected, checks):
    observed = Counter((ts, sig) for ts, sig in checks)
    mismatch = (expected - observed) + (observed - expected)
    return dict(live=sum(expected.values()), replay=len(checks),
                exact=sum((expected & observed).values()),
                first_difference=min((ts for ts, _ in mismatch), default=None))


def compare_alerts(live, replay):
    def signals(ev):
        counts = Counter()
        decisions = Counter()
        lookup = {}
        for key, ids in ev["buckets"].items():
            for aid in ids:
                ts, option, _ = ev["alerts"][aid]
                lookup[aid] = (*key, ts, option)
                counts[lookup[aid]] += 1
        for (aid, account), reason in ev["reasons"].items():
            decisions[lookup[aid], account, reason] += 1
        return counts, decisions

    def compare(a, b):
        return dict(live=sum(a.values()), replay=sum(b.values()), exact=sum((a & b).values()))
    left, ld = signals(live)
    right, rd = signals(replay)
    return dict(directional_alerts=compare(left, right), decisions=compare(ld, rd))


def compare_fills(live, replay):
    """Count exact contract, size, price, exit and net agreement including exact entry times."""
    def keys(rows):
        return Counter((r["source"].split("#", 1)[1], r.get("sym"), r.get("kind"), r.get("dir"),
                        r.get("opt_key"), r.get("side"), r.get("lot"), r.get("lots"),
                        r.get("entry_ts"), r.get("entry"), r.get("exit_ts"), r.get("exit"),
                        r.get("status"), r.get("reason"), r.get("net"))
                       for r in rows if "#" in r.get("source", ""))
    left, right = keys(live), keys(replay)
    return dict(live=sum(left.values()), replay=sum(right.values()), exact=sum((left & right).values()))


def summarize(rows):
    """Keep account/setup attribution. Repeated replays of the same day never add observations."""
    out = {}
    for row in rows:
        if row.get("status") == "void" or row.get("net") is None or "#" not in row.get("source", ""):
            continue
        k = row["source"].split("#", 1)[1] + "/" + str(row.get("kind"))
        group = out.setdefault(k, {"trades": 0, "wins": 0, "losses": 0, "net": 0., "worst": None, "exits": {}})
        value = float(row["net"])
        group["trades"] += 1
        group["wins"] += int(value > 0)
        group["losses"] += int(value < 0)
        group["net"] = round(group["net"] + value, 2)
        group["worst"] = value if group["worst"] is None else min(group["worst"], value)
        reason = str(row.get("reason") or "unknown")
        group["exits"][reason] = group["exits"].get(reason, 0) + 1
    return out


def fingerprint():
    h = hashlib.sha256()
    for pat in ("rules/*.json", "live/*.py", "lab/*.py", "tools/replay_check.py", "config.yaml"):
        for p in sorted(tape.ROOT.glob(pat)):
            h.update(p.name.encode())
            h.update(tape.digest(p).encode())
    return h.hexdigest()


def package(root, day, report, stop):
    daydir = root / tape.ACTIVE / day
    _, info = verify(daydir)
    if report["sha256"] != info["sha256"] or not report["complete"] or stop():
        raise ValueError("Recording changed after test")
    dest = root / tape.READY / day
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise FileExistsError("An archive already exists for this day")
    # Copy only public recording parts and the existing allow-listed morning model snapshot.
    # No database, auth configuration, user settings, logs or contact details.
    paths = [*sorted((root / "recordings").glob(f"upstox_{day}_*.parquet")),
             root / "depth" / (day+".parquet"), root / "inplay" / (day+".json"),
             root / "book" / (day+".parquet"), root / "instruments" / f"NSE_{day}.json.gz",
             root / "dhan_technical" / (day+".jsonl"), root / "open_facts" / f"upstox_{day}.json"]
    previous = session.prev_session(dt.date.fromisoformat(day))
    if previous >= histwin.since():
        paths.append(root / "recordings" / f"upstox_{previous}_minutes.parquet")
    morning = root / "model_snapshots" / day
    for pattern in ("*.joblib", "daytype.json", "situation.json", "strict.json", "multiverse.json",
                    "multiverse_ideas.json", "lab/*.json", "snapshot.json"):
        paths.extend(morning.glob(pattern))
    for p in paths:
        if stop():
            raise InterruptedError("Review paused")
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root.resolve()):
            continue
        if any(word in p.name.lower() for word in ("secret", "token", "settings", "dhan_", "login")):
            continue
        if shutil.disk_usage(root).free - p.stat().st_size < tape.cfg()["reserve_gib"] * 2**30:
            raise OSError("Disk reserve")
        target = daydir / "support" / p.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, target)
        if tape.digest(p) != tape.digest(target):
            raise ValueError("Archive copy differs")
    tape.write_json(daydir / "review.json", report)
    sums = {str(p.relative_to(daydir)): tape.digest(p) for p in daydir.rglob("*")
            if p.is_file() and p.name != "checksums.json" and not p.is_symlink()}
    tape.write_json(daydir / "checksums.json", sums)
    if stop():
        raise InterruptedError("Review paused")
    verify_export(daydir)
    daydir.rename(dest)  # Atomic same-volume move. No automatic removal, upload or overwrite.


def verify_export(folder):
    """Also usable on a user-copied archive. Validate both file set and every byte."""
    folder = Path(folder)
    if dt.date.fromisoformat(folder.name) < histwin.since():
        raise ValueError("Outside history window")
    sums = json.loads((folder / "checksums.json").read_text())
    paths = list(folder.rglob("*"))
    files = {str(p.relative_to(folder)): p for p in paths if p.is_file() and p != folder / "checksums.json"}
    if (any(p.is_symlink() for p in paths) or set(files) != set(sums)
            or "review.json" not in files or not any(p.name == "inputs.swz" for p in paths)):
        raise ValueError("Archive file set differs")
    if any(tape.digest(files[name]) != expected for name, expected in sums.items()):
        raise ValueError("Archive restore check failed")
    return len(files)


def rolling(window, reports):
    """One observation per trading day. Never optimize settings from replay profits."""
    totals = {}
    for day in window:
        report = reports.get(day)
        if not report:
            continue
        for key, row in report["live"].items():
            r = totals.setdefault(key, dict(days=0, trades=0, wins=0, net=0, worst=0, losses=0, exits={}))
            r["days"] += 1
            for stat in ("trades", "wins", "net"):
                r[stat] += row[stat]
            r["net"] = round(r["net"], 2)
            r["worst"] = min(r["worst"], row["worst"])
            r["losses"] += row["losses"]
            r["exits"] = dict(Counter(r["exits"]) + Counter(row["exits"]))
            r["avg_net"] = round(r["net"] / r["trades"], 2)
    return dict(live_setups=totals, replay_passed=[d for d in window if reports.get(d, {}).get("fidelity", {}).get("pass")],
                replay_unverified=[d for d in window if not reports.get(d, {}).get("fidelity", {}).get("pass")])


def run(root, now, deadline, stop, log):
    from lab import replaylab as lab
    root = Path(root)
    active = root / tape.ACTIVE
    if not active.is_dir():
        return
    c = tape.cfg()
    if not c["on"]:
        return
    lab_cfg = dict(lab.cfg(), scan_replay=True, session_worker=True, keep_work=False)
    first = max(histwin.since().isoformat(), c["valid_from"])
    if c["keep_sessions"] < 3:
        raise ValueError("Session retention below three days")
    today = now.date().isoformat()
    # 3.96: a day whose unpacked files are gone (lab/cloudcopy.py) had its review before; lab/tickreplay.py can still play it.
    days = sorted(p.name for p in active.iterdir() if p.is_dir() and not p.is_symlink() and (any(p.glob("[0-9]*/*.swz")) or not any(p.glob("[0-9]*/*.swp")))
                  and first <= p.name <= today and len(p.name) == 10
                  and (p.name < today or lab._ready_today(root, now, lab_cfg)))
    if not days:
        return
    key = fingerprint()
    def late():
        return stop() or dt.datetime.now(histwin.IST) >= deadline

    reports, errors = {}, {}
    for day in reversed(days):
        if late():
            break
        try:
            folder = active / day
            _, info = manifest(folder)
            path = root / LEARNING / key / (day+".json")
            row = json.loads(path.read_text()) if path.is_file() else {}
            if not row.get("complete") or row.get("sha256") != info["sha256"]:
                if (deadline - dt.datetime.now(histwin.IST)).total_seconds() < 60 * lab_cfg["minutes_per_day"]:
                    break
                if (root / "recordings" / f"upstox_{day}.sqlite").exists():
                    raise ValueError("Day still being written")
                log(f"Session review {day} from recorded tick batches")
                result = lab.run_day(root, day, lab_cfg, log, stop, deadline)
                if not result:
                    break
                f = result["fidelity"]
                if (f.get("error") or f.get("policy_mismatch") or f.get("coverage", {}).get("error")
                        or f.get("coverage", {}).get("missing") or not result.get("unseen")
                        or result.get("scan_steps") != info["scans"]
                        or not f.get("directional_alerts")):
                    raise ValueError("Session, model snapshot or scoring incomplete")
                row = dict(day=day, complete=True, sha256=info["sha256"], code=key, fidelity=f,
                           live=summarize(result["live_paper"]), replay=result["session_setups"],
                           promotion=False, scans=result["scan_steps"])
                tape.write_json(path, row)
            reports[day] = row
        except Exception as exc:
            errors[day] = str(exc)[:140]
            why = errors[day] if isinstance(exc, ValueError) else type(exc).__name__      # 4.08: in words, not "ValueError"
            log(f"Session review left out for {day}: {why[:1].lower() + why[1:]}. The recording is kept.")
    keep = c["keep_sessions"]
    window = days[-(keep+1):]
    summary = dict(window=window, reviewed=sorted(reports), errors=errors, code=key, promotion=False,
                   **rolling(window, reports))
    if window and all(day in reports for day in window):
        complete = root / LEARNING / "windows" / key / (window[-1]+".json")
        previous = json.loads(complete.read_text()) if complete.exists() else {}
        if len(window) < len(previous.get("window", [])) and previous["window"][-len(window):] == window:
            # A second nightly pass after rotation still reports the full tested window.
            summary = dict(previous, errors=errors)
        for d in window:
            audit = reports[d]["fidelity"].get("analysis", {})
            summary.setdefault("capture", {})[d] = dict(responses=audit.get("responses", {}),
                                                         full_scan_match=audit.get("full"))
        tape.write_json(complete, summary)
    # An older incomplete day is held independently. Count trading sessions, never calendar days.
    for pos, day in enumerate(days[:-keep]):
        group = days[pos:pos+keep+1]
        if not all(d in reports for d in group) or late():
            continue
        try:
            package(root, day, reports[day], late)
            log(f"Verified local archive ready for {day}")
        except Exception as exc:
            errors[day] = type(exc).__name__
            log(f"Archive held for {day} ({type(exc).__name__})")
    try:
        from lab.afshadow import forward
        history = dict(reports)
        for path in (root / LEARNING / key).glob("????-??-??.json"):
            if histwin.since().isoformat() <= path.stem < today and path.stem not in days:
                saved = json.loads(path.read_text())
                if saved.get("code") == key and saved.get("day") == path.stem:
                    history[path.stem] = saved
        summary["af_shadow"] = forward(history)
    except Exception as exc:
        log(f"A/F shadow held ({type(exc).__name__})")
    tape.write_json(root / LEARNING / "latest.json", summary)
