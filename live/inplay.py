"""In play today (3.27, gun): the F&O stocks most likely to make the day's big moves, picked at 09:20.

Mandeep, 3 Dec 2026: "itne saare fno stocks or index hain, roz kisi mein breakout upar ya neeche jaata hai ... 9 baje
pata chal sakte hain usi time best index or stock ki opportunity par nazar rakhni hai ... achhe moves nahi chodne".

Checked before building (11 recorded days with every stock's minute bars, 2,398 stock-days): ranking the stocks at
09:20 by how far they have moved today, their volume pace and their last 5 minutes (each as a rank among all F&O stocks,
added) put 24% of the day's 10 biggest movers (their best move after 09:20) in the top 20, against ~9% for a random 20;
the option's implied volatility did about the same (25%). The direction at 09:20 matched the big move only 53% of the
time: it says WHICH stocks will move, not which way. The first momentum alert after 09:20 on a top-10 stock reached +20%
on its option within the hour 28% of the time (others 20%), and fell 20% first 17% (others 12%): bigger moves both ways.
The system already alerted every one of those top movers in the move's direction (median 10 minutes after 09:20), but
the paper accounts traded only 31% of them (those made +Rs2.98L).

Pure ranking from the engine's per-symbol facts (no data calls); the list is saved once a day (data/inplay/<day>.json)
and kept with the alerts of those stocks (data.inplay = its rank). Bullets: rules/inplay.json.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / "rules" / "inplay.json"
DEFAULTS = {"at": "09:20", "top_n": 10}
_CACHE: dict = {}


def cfg() -> dict:
    try:
        c = json.loads(RULES.read_text())
    except Exception:
        c = {}
    return {**DEFAULTS, **{k: v for k, v in c.items() if k in DEFAULTS}}


def _pct_rank(vals: dict) -> dict:
    """value -> its rank among all as a fraction (ties share the lower rank); missing values rank lowest."""
    xs = sorted((v, k) for k, v in vals.items() if v is not None)
    n = len(xs)
    return {k: (i + 1) / n for i, (v, k) in enumerate(xs)} if n else {}


def rank(metrics: dict, top_n: int | None = None) -> list:
    """[{"sym", "rank", "chg_pct", "rel_vol", "ret_5m", "score", "why"}], biggest first; F&O stocks only."""
    top_n = int(top_n or cfg()["top_n"])
    st = {s: m for s, m in (metrics or {}).items() if m and not m.get("is_index") and m.get("chg_pct") is not None}
    if not st:
        return []
    a = _pct_rank({s: abs(m.get("chg_pct") or 0) for s, m in st.items()})
    b = _pct_rank({s: (m.get("rel_vol") or 0) for s, m in st.items()})
    c = _pct_rank({s: abs(m.get("ret_5m") or 0) for s, m in st.items()})
    sc = {s: a.get(s, 0) + b.get(s, 0) + c.get(s, 0) for s in st}
    out = []
    for i, s in enumerate(sorted(sc, key=lambda x: -sc[x])[:top_n], 1):
        m = st[s]
        out.append({"sym": s, "rank": i, "chg_pct": round(float(m.get("chg_pct") or 0), 2),
                    "rel_vol": round(float(m.get("rel_vol") or 0), 2), "ret_5m": round(float(m.get("ret_5m") or 0), 2),
                    "score": round(sc[s], 3),
                    "why": f"today {float(m.get('chg_pct') or 0):+.2f}%, volume pace {float(m.get('rel_vol') or 0):.1f}x, "
                           f"last 5 min {float(m.get('ret_5m') or 0):+.2f}%"})
    return out


def _path(data_dir, day: str) -> Path:
    return Path(data_dir) / "inplay" / f"{day}.json"


def save(data_dir, day: str, rows: list, made_at: str) -> dict:
    p = _path(data_dir, day)
    p.parent.mkdir(parents=True, exist_ok=True)
    out = {"day": day, "made": time.time(), "at": made_at, "rows": rows}
    p.write_text(json.dumps(out))
    _CACHE[str(p)] = out
    return out


def load(data_dir, day: str) -> dict | None:
    p = _path(data_dir, day)
    if str(p) in _CACHE:
        return _CACHE[str(p)]
    try:
        x = json.loads(p.read_text())
    except Exception:
        return None
    _CACHE[str(p)] = x
    return x


def ranks(data_dir, day: str) -> dict:
    """sym -> rank on today's list ({} before 09:20 or without a list)."""
    x = load(data_dir, day) or {}
    return {r["sym"]: r["rank"] for r in x.get("rows") or []}
