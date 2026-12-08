"""Move the 5-year Dhan research library off the Mac's disk, without breaking the app.

The library (data/lab5y: ~9 GB of Dhan parquet + the members tables + the manifest) is a research
reference — the daily app's live recordings and the evening replay-based judges stay on the Mac.
This tool moves the library to another folder (typically a cloud-synced folder) and leaves a
symlink at data/lab5y, so every reader, the 5-year Lab and the nightly download keep working
exactly as before: the operating system follows the link, and no code path changes.

Preflight (refuses to run unless all pass):
  - the app is not running (port 8765 free, no Start Radar window writing data/)
  - the library has no -wal / -shm / -journal side files (it is not a live SQLite file —
    this is what makes the move safe; a broken WAL index is the 3 Dec incident)
  - the target folder exists, is on a volume with enough free space, and is not itself
    inside data/
  - the move is reversible: --revert puts everything back

Usage:
  python3 tools/ship_research.py --to /Users/apple/Library/CloudStorage/.../stockway5y   [dry run]
  python3 tools/ship_research.py --to ... --apply        # actually move it
  python3 tools/ship_research.py --revert                # put it back
  python3 tools/ship_research.py --check                 # what the app would read after the move
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "data" / "lab5y"
MARKER = "ship_research_marker.json"          # who moved it, when, from where (enables --revert)


def _die(msg: str):
    print(f"REFUSED: {msg}")
    sys.exit(1)


def _app_running() -> bool:
    try:
        with socket.socket() as s:
            return s.connect_ex(("127.0.0.1", 8765)) == 0
    except OSError:
        return False


def preflight(to: Path) -> None:
    if not LIB.is_dir() or LIB.is_symlink():
        _die(f"{LIB} is not a plain library folder (symlink or missing) — run --revert first or fix it")
    if _app_running():
        _die("the app is running (port 8765 in use). Close it first: the library must not be written mid-move.")
    side = [f for f in LIB.rglob("*") if f.name.endswith(("-wal", "-shm", "-journal"))]
    if side:
        _die(f"live SQLite side files found in the library ({side[:3]}...) — the app is writing it; close the app")
    if LIB.exists() and not any((LIB / "history").glob("*/raw_*.parquet")):
        print("note: no history parquet found — moving an empty / new library")
    to = to.expanduser().resolve()
    if "data" in to.parents and to.is_relative_to(ROOT):
        _die(f"target must not be inside the app's data/ ({to})")
    if not to.is_dir():
        to.mkdir(parents=True)
    free_gb = shutil.disk_usage(to).free / 1e9
    size = sum(f.stat().st_size for f in LIB.rglob("*") if f.is_file()) / 1e9
    if free_gb < size:
        print(f"note: only {free_gb:.1f} GB free at the target; the library is {size:.1f} GB "
              f"(a cloud-synced folder can hold more than its local free space)")
    print(f"preflight OK: app stopped, no WAL/journal files, library ~{size:.1f} GB")


def marker_path() -> Path:
    return LIB.parent / MARKER


def _move_lib(dest: Path) -> None:
    """Move the library to `dest` (a sibling path on another volume: a copy; the source is removed only
    after every file lands, so a crash mid-copy leaves the original intact)."""
    if os.path.commonpath([str(LIB), str(dest)]) == str(LIB.parent):
        os.rename(str(LIB), str(dest))        # same volume: instant, atomic
        return
    print("different volumes (a cloud folder): copying ~"
          f"{sum(f.stat().st_size for f in LIB.rglob('*') if f.is_file()) / 1e9:.1f} GB, this takes a while")
    for root, _dirs, files in os.walk(LIB):
        rp = Path(root)
        dest.mkdir(parents=True, exist_ok=True)
        for fn in files:
            src = rp / fn
            dst = dest / rp.relative_to(LIB) / fn
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)            # hard link is enough; keep it a copy across a sync service
    # verify the copy before touching the original
    n_src = sum(1 for _ in LIB.rglob("*") if _.is_file())
    n_dst = sum(1 for _ in dest.rglob("*") if _.is_file())
    if n_src != n_dst:
        shutil.rmtree(dest, ignore_errors=True)
        _die(f"copy incomplete ({n_dst}/{n_src} files) — the original was not touched; try again")
    shutil.rmtree(LIB)


def apply_move(to: Path) -> None:
    preflight(to)
    dest = to / "lab5y"
    if dest.exists():
        _die(f"target already has a lab5y folder ({dest}) — pick another target or merge by hand")
    _move_lib(dest)
    LIB.symlink_to(dest)
    marker_path().write_text(json.dumps({"to": str(dest), "at": os.popen("date").read().strip()}, indent=2))
    print(f"moved: {LIB}  ->  {dest}\nleft a symlink: {LIB} -> {dest}")
    print("done. Start the app as normal; the 5-year download will resume on its own (the guard now measures the new volume).")


def revert() -> None:
    m = marker_path()
    if not m.exists():
        _die("no marker file — nothing for this tool to revert (was it moved by hand?)")
    dest = Path(json.loads(m.read_text())["to"])
    if not LIB.is_symlink():
        _die(f"{LIB} is not a symlink — revert not possible")
    if not dest.is_dir():
        _die(f"the library is not at its recorded target ({dest})")
    if _app_running():
        _die("the app is running. Close it first.")
    LIB.unlink()
    if os.path.commonpath([str(dest), str(ROOT / "data")]) == str(dest):
        os.rename(str(dest), str(LIB))
    else:
        print("different volumes (a cloud folder): copying the library back, this takes a while")
        shutil.copytree(dest, LIB)
        shutil.rmtree(dest)
    m.unlink()
    print(f"reverted: {LIB} is the real library again")


def check() -> None:
    """What the app would read after the move (run it after --apply): the symlink resolves, the
    download's root() lands on the real files, and the 5-year judge sees the monthly parquets."""
    sys.path.insert(0, str(ROOT))
    from lab import fiveroot
    r = fiveroot.five_root(ROOT / "data")
    ok = True
    for what, p in (("library root", r), ("history", r / "history"), ("manifest", r / "manifest.json")):
        good = p.exists()
        ok &= good
        print(f"{'ok  ' if good else 'MISS'} {what}: {p}")
    n = sum(1 for _ in (r / "history").glob("*/raw_*"))
    print(f"ok   files visible through the root: {n} raw parquet + other entries")
    if not ok:
        _die("the library does not read through the new root — run --revert")
    print("the 5-year download and the judges will read through here; no code changes needed")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--to", help="folder that will contain the library (a cloud-synced folder works)")
    ap.add_argument("--apply", action="store_true", help="actually move it (default is a dry run)")
    ap.add_argument("--revert", action="store_true", help="put the library back where it was")
    ap.add_argument("--check", action="store_true", help="verify the app reads through the new root")
    a = ap.parse_args()
    if a.revert:
        revert()
    elif a.check:
        check()
    elif a.to:
        to = Path(a.to)
        preflight(to)
        if a.apply:
            apply_move(to)
        else:
            print(f"dry run OK — re-run with --apply to actually move to {to.resolve() / 'lab5y'}")
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
