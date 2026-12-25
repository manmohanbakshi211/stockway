"""3.96: a day recorded in several parts, because the app was started again during the session.

Mandeep, 23 Dec 2026: "dekho pehli priority humari replay ko match karna hai". Until 3.95 the tick replay took a day only
when it was recorded in ONE part from the open to the close, so one restart threw away the whole day's ticks.

Each part is replayed the way the app itself began it:
- its own recorded inputs, from its first event to its last
- the charts and the daily history up to the minute it started
- the alerts, decisions and paper trades the app had saved by then (it reads them from live.db when it starts). Nothing
  the app saved later is there: a trade still open at that minute is open again, with its best price up to that minute.
Only what happens inside a part is compared. The seconds between two parts are named, never guessed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from live import tape

TIME = {"alerts": "ts", "paper": "entry_ts", "outcomes": "ts", "strat_trades": "entry_ts", "plan_outcomes": "ts",
        "trial_alerts": "ts", "nextcandle": "made_ts", "candlecast": "made_ts", "decisions": "ts"}
WHOLE_DAY = ("line_touches", "mind_reads")          # no usable clock time in their rows: the part starts without them


def _last_scan(path) -> tuple:
    """(time of the last scan in the file, was the file cut). Walks the frame headers, unpacks only the last frames."""
    import pyarrow as pa
    frames, pos, cut = [], 0, False
    size = Path(path).stat().st_size
    with open(path, "rb") as f:
        while pos < size:
            h = f.read(tape.HEADER.size)
            if len(h) < tape.HEADER.size:
                cut = True
                break
            raw, n = tape.HEADER.unpack(h)
            if pos + tape.HEADER.size + n > size or not (0 < raw <= tape.MAX_FRAME and 0 < n <= tape.MAX_FRAME):
                cut = True
                break
            frames.append((pos + tape.HEADER.size, raw, n))
            pos += tape.HEADER.size + n
            f.seek(pos)
        for at, raw, n in reversed(frames):
            f.seek(at)
            block = pa.decompress(f.read(n), decompressed_size=raw, codec="zstd", asbytes=True)
            for line in reversed(block.splitlines()):
                if b',"scan",' in line[:64]:
                    return float(json.loads(line)[1]), cut
    return None, cut


def _first_event(path) -> float | None:
    for _, ts, _, _ in tape.records(path, cut=True):
        return float(ts)
    return None


def tape_file(part_dir, name: str) -> Path | None:
    """The part's recording as it was written (.swz) or packed (.swp, lab/tapepack.py)."""
    for f in (Path(part_dir) / f"{name}.swz", Path(part_dir) / f"{name}.swp"):
        if f.is_file() and not f.is_symlink():
            return f
    return None


def segments(folder) -> list:
    """The day's parts, oldest first: [{"dir", "start", "end", "cut", "info"}]. A part without one whole scan is left out."""
    out = []
    for p in sorted(x for x in Path(folder).iterdir() if x.is_dir() and not x.is_symlink() and x.name[:1].isdigit()):
        f = tape_file(p, "inputs")
        if f is None:
            continue
        if f.suffix == ".swp":                           # packed: its own last block says it, checked when it was made
            from lab import tapepack
            x = tapepack.facts(f)
            end, cut, start = x["last_scan"], x["cut"], x["first"]
        else:
            end, cut = _last_scan(f)
            start = _first_event(f)
        if end is None or start is None or end <= start:
            continue
        info = {}
        if (p / "manifest.json").is_file():
            info = json.loads((p / "manifest.json").read_text())
            if info.get("version") != 1 or info.get("day") != Path(folder).name:
                raise ValueError("Unknown recording")
            known = (info.get("sha256") or {}).get("inputs.swz")
            if known != (x["source_sha256"] if f.suffix == ".swp" else tape.digest(f)):
                raise ValueError("Session checksum failed")
        out.append({"dir": p, "file": f, "start": start, "end": end, "cut": cut or not info, "info": info})
    return out


def coverage(parts: list, open_ts: float, close_ts: float) -> dict:
    """How much of the session the parts hold, and the holes between them in seconds."""
    spans = [(max(open_ts, p["start"]), min(close_ts, p["end"])) for p in parts]
    spans = [(a, b) for a, b in spans if b > a]
    gaps, at = [], open_ts
    for a, b in spans:
        if a - at > 5:
            gaps.append([at, a])
        at = max(at, b)
    if close_ts - at > 5:
        gaps.append([at, close_ts])
    have = sum(b - a for a, b in spans)
    return {"spans": [list(x) for x in spans], "gaps": gaps, "pct": round(100 * have / (close_ts - open_ts), 2),
            # 3.98: what a replay needs; evidence beside the prices that was skipped changes no replay
            "drops": sum(int((p["info"] or {}).get("dropped_inputs", (p["info"] or {}).get("dropped")) or 0) for p in parts)}


def inside(ts, spans) -> bool:
    return ts is not None and any(a <= float(ts) <= b for a, b in spans)


def _best_price(data_dir, day: str, key: str, since: float, until: float):
    """The option's highest recorded price between two times (the day's minute recording), for a trade open at a restart."""
    try:
        import pandas as pd
        m = pd.read_parquet(Path(data_dir) / "recordings" / f"upstox_{day}_minutes.parquet", columns=["ts", "key", "ltp"],
                            filters=[("key", "==", key), ("ts", ">=", int(since)), ("ts", "<", int(until))])
        return float(m["ltp"].max()) if len(m) else None
    except Exception:
        return None


SEEDED = "replay:seeded"                             # kv: the day whose earlier rows are already under the replay's name


def as_replay(con, day: str) -> int:
    """The live record before `day`, under the replay's name, in the replay's own copy of live.db. The app reads its own
    record all day: a type's hit rate (which demotes it), an account's earlier trades, two losses in a row. A replay
    looked for that record under its own name, found nothing, and so decided differently from the live day."""
    n = 0
    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        if {"source", "day"} <= {r[1] for r in con.execute(f"PRAGMA table_info({t})")}:
            con.execute(f"DELETE FROM {t} WHERE source='replay' OR source LIKE 'replay#%'")
            n += con.execute(f"UPDATE {t} SET source='replay' || substr(source, 7) WHERE source='upstox' OR source LIKE 'upstox#%'"
                             ).rowcount
    con.execute("INSERT OR REPLACE INTO kv(k, v) SELECT 'openvol:replay', v FROM kv WHERE k='openvol:upstox'")   # 3.99: every
    #                                                  entry has its time; the replay's account reads only what is not later
    con.execute("INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)", (SEEDED, json.dumps(day)))
    con.commit()
    return n


def models_as_replay(folder) -> int:
    """The conviction model's files are named after the source: without this a replay had no conviction and no chance."""
    import shutil
    n = 0
    for f in list(Path(folder).glob("ranker*_upstox.joblib")):
        shutil.copy2(f, f.with_name(f.name.replace("_upstox", "_replay")))
        n += 1
    return n


SOLD = ("exit", "exit_ts", "reason", "gross", "costs", "net", "und_exit", "status")


def rows_then(folder, ids: set, before: float) -> dict:
    """{trade id: its row as the app had saved it at `before`}, from the recording's own bookings of the earlier parts:
    the trade as it was opened, then every change to it. A trailing stop follows the best price so far, and live.db only
    has the best price of the whole day."""
    from lab import tapepack
    out = {}
    folder = Path(folder)
    for p in sorted(x for x in folder.iterdir() if x.is_dir() and x.name[:1].isdigit()) if ids and folder.is_dir() else []:
        f = tape_file(p, "audit")
        if f is None or int(p.name.split("-")[0]) / 1e9 >= before:
            continue
        for line in tapepack.lines(f) if f.suffix == ".swp" else tapepack.raw_lines(f, cut=True):
            head = line[:64]
            if b',"trade",' in head or b',"change",' in head:
                _, ts, kind, obj = json.loads(line)
                if ts >= before:
                    break
                if kind == "trade" and obj.get("id") in ids:
                    out[obj["id"]] = dict(obj)
                elif kind == "change" and obj[0] in out:
                    out[obj[0]].update(obj[1])
    return out


def _best_move(data_dir, day: str, t: dict, plan: dict, until: float):
    """The stock's best move for the trade between its entry and `until`, from the day's 1-minute candles."""
    try:
        import pandas as pd
        b = pd.read_parquet(Path(data_dir) / "recordings" / f"upstox_{day}_bars.parquet",
                            filters=[("sym", "==", t["sym"]), ("t", ">", t["entry_ts"] - 60), ("t", "<", until)])
        if not len(b):
            return 0.0
        return max(0.0, float(b["h"].max() - plan["s0"] if plan["d"] > 0 else plan["s0"] - b["l"].min()))
    except Exception:
        return 0.0


def _whole(trades: list, con) -> list:
    """3.99: a part sold after `start` was still in its trade at `start` (live/openvol.py saves a part as a row of its own):
    the part's row goes and its lots are back in the trade."""
    rows = {t["id"]: t for t in trades}
    for t in trades:
        try:
            of = (json.loads(t.get("plan") or "null") or {}).get("of")
        except (ValueError, AttributeError):
            of = None
        if of is None:
            continue
        con.execute("DELETE FROM paper WHERE id=?", (rows.pop(t["id"])["id"],))
        if of in rows:
            p = rows[of]
            p["lots"] += t["lots"]
            con.execute("UPDATE paper SET lots=?, qty=?, capital=? WHERE id=?",
                        (p["lots"], p["lots"] * p["lot"], round(p["entry"] * p["lots"] * p["lot"], 2), of))
    return list(rows.values())


def reopen(con, day: str, start: float, data_dir=None) -> int:
    """Trades sold after `start` are open again, as they stood at that minute. Before as_replay (same ids, live names)."""
    cur = con.execute("SELECT * FROM paper WHERE day=? AND source LIKE 'upstox%' AND entry_ts < ? AND (exit_ts IS NULL OR exit_ts >= ?)",
                      (day, start, start))
    cols = [c[0] for c in cur.description]
    trades = _whole([dict(zip(cols, r)) for r in cur.fetchall()], con)
    try:
        then = rows_then(Path(data_dir) / tape.ACTIVE / day, {t["id"] for t in trades}, start) if data_dir is not None else {}
    except (OSError, ValueError):
        then = {}
    for t in trades:
        was = then.get(t["id"])
        if was:
            new = {c: was[c] for c in cols if c in was and c not in ("id", *SOLD)}
        else:                                        # not in the recording: from the day's minutes. The minutes also hold
            #                                          what the app missed while it was closed, so never above its own best
            best = _best_price(data_dir, day, t["opt_key"], t["entry_ts"], start) if data_dir is not None else None
            peak = max(t["entry"], best or t["entry"])
            new = {"peak": min(peak, t["peak"]) if t["peak"] else peak, "last": best or t["entry"]}
            try:
                plan = json.loads(t["plan"] or "null")
            except ValueError:
                plan = None
            if isinstance(plan, dict) and "best" in plan and {"s0", "d"} <= set(plan):
                new["plan"] = json.dumps(dict(plan, best=min(plan["best"] or 0.0, _best_move(data_dir, day, t, plan, start))
                                              if data_dir is not None else 0.0))
        new.update({c: None for c in SOLD if c in cols}, status="open")
        con.execute(f"UPDATE paper SET {', '.join(k + '=?' for k in new)} WHERE id=?", [*new.values(), t["id"]])
    return len(trades)


def seed(con, day: str, start: float, data_dir=None) -> dict:
    """The rows the app had saved when it started this part, under the replay's name (as_replay). Later rows go; nothing
    of the part's own answers stays."""
    n = {}
    for t, col in TIME.items():
        try:
            con.execute(f"DELETE FROM {t} WHERE day > ? OR (day = ? AND {col} >= ?)", (day, day, start))
            n[t] = con.execute(f"SELECT COUNT(*) FROM {t} WHERE day=? AND source LIKE 'upstox%'", (day,)).fetchone()[0]
        except Exception:                            # a table this copy does not have
            continue
    for t in WHOLE_DAY:
        try:
            con.execute(f"DELETE FROM {t} WHERE day >= ?", (day,))
        except Exception:
            continue
    try:                                             # a grade that came after this minute is an answer too
        con.execute("UPDATE outcomes SET result=NULL, resolved_ts=NULL WHERE day=? AND resolved_ts >= ?", (day, start))
        for h in (5, 15, 60):
            con.execute(f"UPDATE outcomes SET r{h}=NULL, o{h}=NULL WHERE day=? AND ts + {h * 60} >= ?", (day, start))
    except Exception:                                # a copy without grades
        pass
    n["reopened"] = reopen(con, day, start, data_dir)
    n["renamed"] = as_replay(con, day)
    con.commit()
    return n


def morning_facts(con, part_dir) -> bool:
    """The watch list (Nazar) the app started this part with, from the recording's first lines. live.db only has the newest."""
    f = tape_file(part_dir, "audit")
    if f is None:
        return False
    for n, (_, _, kind, obj) in enumerate(tape.records(f, cut=True)):
        if kind == "nazar":
            con.execute("INSERT OR REPLACE INTO kv(k, v) VALUES ('nazar:state', ?)", (json.dumps(obj),))
            con.commit()
            return True
        if n > 200:
            break
    return False


def stage(part: dict, work: Path, day: str, first: bool, last: bool):
    """Only the part's inputs go to the worker, never its answers. A hard link costs no disk."""
    dest = Path(work) / "data" / tape.ACTIVE / day / "worker"
    dest.mkdir(parents=True, exist_ok=True)
    for f in ("inputs.swz", "inputs.swp", "pulse.json", "part.json"):
        (dest / f).unlink(missing_ok=True)
    try:
        os.link(part["file"], dest / part["file"].name)
    except OSError:                                  # another disk
        import shutil
        shutil.copyfile(part["file"], dest / part["file"].name)
    times = part["dir"] / "pulse.json"
    if times.is_file():
        tape.write_json(dest / "pulse.json", json.loads(times.read_text()))
    tape.write_json(dest / "part.json", {"start": part["start"], "end": part["end"], "cut": bool(part["cut"]),
                                         "first": bool(first), "last": bool(last)})
