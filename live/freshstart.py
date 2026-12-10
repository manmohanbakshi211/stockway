"""3.47 fresh start: every setup is tested again in fresh paper accounts; the old trades leave the app, nothing is deleted.

Mandeep, 11 Dec 2026: "jo bhi abhi tak trainings or set-ups hai vo ab saare fresh paper account mein test honge.
pichli saare trades clear. just jo learnings hain or jo system hai vo same rahega." (and the same message: the 5-year
code is cut; research runs on the live recorded days.)

Once, on the first start of 3.47, before the app opens any database (webapp/server.py startup), each trade database
that holds trades is MOVED (os.replace inside the data folder, never deleted) into data/archive/before_3.47/:
  - live.db    the paper accounts and alerts       (moved only if it has paper / strategy trades)
  - bench.db   the test bench: one trade per signal (moved only if it has bench trades)
  - paths.db   the trade journeys made from them   (moved only if it has journeys)
with their -wal and -shm files, and what is left of the 5-year code's data (data/lab5y, data/fusion5y.json, its runs
and cache). The app then makes empty files: fresh paper accounts, an empty test bench.

What stays: the system (code, rules, the accounts and their settings, user_settings.json), the learnings (README, the
rules files, the Lab's results in data/lab, research notes) and the live recorded days (data/recordings, data/depth),
which every analysis now runs on. A marker (data/fresh_start.json, with what moved) makes it run once. The archive is
a plain folder: a research tool reads a copy of it, never a live file. Market data only: nothing here trades.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

FRESH_ID = "3.47"
MARKER = "fresh_start.json"
ARCHIVE = Path("archive") / "before_3.47"
TRADE_TABLES = {"live.db": ("paper", "strat_trades"), "bench.db": ("bench_trades",), "paths.db": ("trade_paths", "path_days")}
FIVE_YEAR_LEFTOVERS = ("lab5y", "fusion5y.json", "fusion5y_runs.jsonl", "lab/fusion5y")


def _rows(f: Path, tables) -> int | None:
    """Trades in the file's trade tables; None when the file cannot be read (then it is left where it is). Read-only
    (live/store.py db_ro): it never writes to the file, so its -wal / -shm move together with it, untouched."""
    from .store import db_ro
    try:
        con = db_ro(f)
        try:
            have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return sum(int(con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in tables if t in have)
        finally:
            con.close()
    except Exception:
        return None


def _free_name(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while (p.parent / f"{p.name}.{i}").exists():
        i += 1
    return p.parent / f"{p.name}.{i}"


def _move(src: Path, dst_dir: Path) -> str:
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = _free_name(dst_dir / src.name)
    os.replace(src, dst)
    return str(dst)


def done(data_dir) -> bool:
    try:
        return json.loads((Path(data_dir) / MARKER).read_text()).get("id") == FRESH_ID
    except Exception:
        return False


def run(data_dir, log=print, now: dt.datetime | None = None) -> dict:
    """Move the old trades and the 5-year leftovers into the archive, once. Returns what moved."""
    d = Path(data_dir)
    if done(d):
        return {"skipped": "already done"}
    if not d.exists():
        return {"skipped": "no data folder"}
    arch = d / ARCHIVE
    moved, kept, problems = [], [], []
    for name, tables in TRADE_TABLES.items():
        f = d / name
        if not f.exists():
            continue
        n = _rows(f, tables)
        if n is None:
            problems.append(f"{name}: could not be read, left in place")
            continue
        if n == 0:
            kept.append(f"{name}: no trades, kept")
            continue
        try:
            for side in (f.with_name(name + "-wal"), f.with_name(name + "-shm")):
                if side.exists():
                    moved.append(_move(side, arch))
            moved.append(_move(f, arch))
            log(f"{name}: {n:,} old trades moved to {ARCHIVE}/ (fresh {name} from now)")
        except Exception as e:
            problems.append(f"{name}: not moved ({e})")
    for rel in FIVE_YEAR_LEFTOVERS:
        p = d / rel
        if not p.exists():
            continue
        try:
            moved.append(_move(p, arch / "five_year" / Path(rel).parent))
            log(f"{rel}: 5-year data moved to {ARCHIVE}/five_year/ (the 5-year code is cut)")
        except Exception as e:
            problems.append(f"{rel}: not moved ({e})")
    rep = {"id": FRESH_ID, "at": (now or dt.datetime.now()).isoformat(timespec="seconds"), "moved": moved, "kept": kept,
           "problems": problems, "archive": str(ARCHIVE)}
    if not problems:                          # a file that could not be moved is tried again on the next start
        tmp = d / (MARKER + ".tmp")
        tmp.write_text(json.dumps(rep, indent=1))
        tmp.replace(d / MARKER)
    return rep
