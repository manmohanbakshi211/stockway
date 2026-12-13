"""3.69 model snapshots: what the system knew on the morning of each session (Mandeep, 13 Dec 2026: "Wo din waise hi
same test ho jaise live din hota hai system ke liye un dekha").

A replay of day D is a fair, unseen test only with the models, Lab rules and verdicts the app had that morning, before
D's own close trained anything. Once a session day (from the first engine loop of the day, before the close), the
files listed in rules/replay_lab.json "snapshot" are copied to data/model_snapshots/<D>/; the Replay Lab
(lab/replaylab.py) puts them into the replayed day's own folder. Older snapshots than `keep_snapshots` are removed.
Never copies tokens or settings.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

DIR = "model_snapshots"
SECRET = ("upstox_token", "dhan_", "kite_token", "user_settings")


def _cfg() -> dict:
    from lab import replaylab as RL
    return RL.cfg()


def path(data_dir, day: str) -> Path:
    return Path(data_dir) / DIR / str(day)[:10]


def has(data_dir, day: str) -> bool:
    p = path(data_dir, day)
    return (p / "snapshot.json").exists()


def copy_now(data_dir, out, c: dict | None = None) -> list:
    """Copy the files matching the snapshot patterns as they are now into `out` (no secrets). The relative names."""
    c = c or _cfg()
    data_dir, out = Path(data_dir), Path(out)
    files = []
    for pat in c.get("snapshot") or []:                 # names or patterns under data/ ("*.joblib", "lab/*.json")
        for src in sorted(data_dir.glob(pat)):
            rel = src.relative_to(data_dir).as_posix()
            if not src.is_file() or any(s in rel for s in SECRET) or rel in files:
                continue
            dst = out / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            files.append(rel)
    return files


def take(data_dir, day: str, c: dict | None = None) -> int:
    """Copy the listed model / verdict files as they are now into data/model_snapshots/<day>/ (once per day)."""
    c = c or _cfg()
    data_dir = Path(data_dir)
    out = path(data_dir, day)
    if (out / "snapshot.json").exists():
        return 0
    out.mkdir(parents=True, exist_ok=True)
    files = copy_now(data_dir, out, c)
    n = len(files)
    import time
    (out / "snapshot.json").write_text(json.dumps({"day": day, "at": time.time(), "files": files}))
    prune(data_dir, int(c.get("keep_snapshots", 40)))
    return n


def prune(data_dir, keep: int) -> int:
    d = Path(data_dir) / DIR
    if not d.exists():
        return 0
    days = sorted(p for p in d.iterdir() if p.is_dir())
    gone = 0
    for p in days[:-keep] if keep > 0 else []:
        shutil.rmtree(p, ignore_errors=True)
        gone += 1
    return gone


def apply(data_dir, day: str, target: Path) -> list:
    """Put day's snapshot files into a replay folder (over the copies of today's files). [] when there is none."""
    src = path(data_dir, day)
    if not (src / "snapshot.json").exists():
        return []
    files = json.loads((src / "snapshot.json").read_text()).get("files") or []
    for rel in files:
        dst = Path(target) / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, dst)
    return files
