"""Where the 5-year Dhan library lives.

By default this is exactly where it has always been: <data_dir>/lab5y. Nothing about the app's
behaviour changes unless you point it somewhere else.

Why it exists (3 Dec 2026): the 5-year library (data/lab5y, ~9 GB of parquet + small JSON) is a
research reference, not something the daily app writes much of. It can live in a cloud-synced
folder to keep it off the Mac's disk. The daily live recordings (data/recordings) always stay on
the Mac, and the evening research (the Fusion judge and the replay-based models) runs on those
local recorded days. This resolver is the single place that says "the 5-year library is here".

To move it:
  - set the environment variable STOCKWAY_FIVE_YEAR_ROOT to the folder that CONTAINS the library
    leaf, or
  - put {"five_year_root": "/path/to/folder"} in data/paths.json
In both cases the library leaf keeps the name "lab5y" (the tool tools/ship_research.py arranges
that), so the app's "is this the 5-year Lab?" checks — which look at the folder's name — keep
working unchanged.

The read-only 10 GB disk guard can be overridden with STOCKWAY_FIVE_MIN_FREE_GB (GB). On a
cloud-synced folder the guard measures the volume that folder sits on; leave it at 10 unless you
know the library is on a volume where that number is wrong.

Default (no override) returns <data_dir>/lab5y — identical to every version before 3.46.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

_FALLBACK = "STOCKWAY_FIVE_YEAR_ROOT"


def _from_paths_json(data_dir) -> str | None:
    """data/paths.json is the app's own (gitignored) machine settings; a missing / broken file is ignored."""
    try:
        f = Path(data_dir) / "paths.json"
        if f.exists():
            val = json.loads(f.read_text()).get("five_year_root")
            if val:
                return str(val)
    except Exception:
        pass
    return None


def five_root(data_dir) -> Path:
    """The 5-year library's root: the folder named 'lab5y' that the Lab and the 5-year download use.

    `data_dir` may be the data dir (<data>/, which contains lab5y) or an already-resolved
    5-year lab dir (<data>/lab5y) — callers pass either. Default (no override): return the
    library right where it has always been, unchanged from every earlier version:
      - data_dir named 'lab5y'  -> data_dir itself
      - otherwise               -> data_dir/'lab5y'

    Override (data/paths.json["five_year_root"] or the env var STOCKWAY_FIVE_YEAR_ROOT) names
    the folder that CONTAINS the library; the leaf keeps the name 'lab5y', so the app's
    name-based 5-year checks keep working.
    """
    d = Path(data_dir)
    override = os.environ.get(_FALLBACK) or _from_paths_json(d)
    if override:
        return Path(override).expanduser() / "lab5y"
    if d.name == "lab5y":
        return d
    return d / "lab5y"


def five_min_free_gb() -> float:
    """The read-only guard's free-space floor, in GB. Default 10.0, as it has always been;
    override only matters when the library is on a volume where 10 GB is the wrong number."""
    try:
        return float(os.environ.get("STOCKWAY_FIVE_MIN_FREE_GB", "10.0"))
    except Exception:
        return 10.0
