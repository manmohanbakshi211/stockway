"""3.44 Rub-off facts (Mandeep, 8 Dec 2026, from his Gemini discussion: "correlation wale stocks mein achha trade ...
kam weight ya mid cap stock bade stock ke rub-off effect kaise lega? ... stockway ko challenge karo").

The 5 Dec study (README 3.31 peers) tested a leader's 2-minute move and the peer's next 1-5 minutes: nothing after
costs. This tests the slower version: a sector's big stock has already moved well today (institutions buy the liquid
name first), the smaller peer has not yet, and the peer then breaks its own day high / low. Each Fusion Lab signal on a
cluster member gets facts (direction-signed, % from yesterday's close, from the bars closed before the signal):
  rub_lead      the strongest leader's day move (a leader's own signals look at the other leaders)
  rub_lead45    that leader's move over the last lookback_min minutes (is the push fresh?)
  rub_sector    median day move of the other members
  rub_own       the signal stock's own day move
  rub_lag       rub_lead - rub_own
  rub_follower  1 for a follower, 0 for a leader
  rub_armed     1 when a follower is lagging a moved sector (lead >= lead_min, sector >= sector_min, own_lo <= own
                <= own_hi), else 0
The Fusion Lab judges these like every other fact, with every entry (the follower's own break of the day's high /
low is ["level", "day", "break", 0, 30]) and every exit, training days first. Gun: this file. Bullets:
rules/rubboff.json (clusters, thresholds). Research only; nothing here trades.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

CFG_FILE = Path(__file__).resolve().parents[1] / "rules" / "rubboff.json"


def cfg() -> dict:
    return json.loads(CFG_FILE.read_text())


def membership(c: dict) -> dict:
    """sym -> (cluster, role); a stock named twice keeps its first place."""
    out: dict = {}
    for name, cl in (c.get("clusters") or {}).items():
        for s in cl.get("leaders") or []:
            out.setdefault(str(s), (name, "leader"))
        for s in cl.get("followers") or []:
            out.setdefault(str(s), (name, "follower"))
    return out


class Day:
    """One day's bars (sym -> [[t, o, h, l, c, v], ...] by minute) and yesterday's closes; answers facts at any time."""

    def __init__(self, bars: dict, prev: dict, c: dict | None = None):
        self.c = c or cfg()
        self.mem = membership(self.c)
        self.bars = {s: np.asarray(r, float) for s, r in (bars or {}).items() if s in self.mem and len(r)}
        self.ref = {}
        for s, r in self.bars.items():
            pc = (prev or {}).get(s, {}).get("c")
            self.ref[s] = float(pc) if pc else float(r[0, 1])
        self._cache: dict = {}

    def close_at(self, sym: str, t: float) -> float:
        """The last 1-minute close finished by time t (NaN before the first bar)."""
        r = self.bars.get(sym)
        if r is None:
            return float("nan")
        j = int(np.searchsorted(r[:, 0] + 60.0, t, side="right")) - 1
        return float(r[j, 4]) if j >= 0 else float("nan")

    def move(self, sym: str, t: float) -> float:
        k = (sym, int(t // 60))
        if k not in self._cache:
            p, ref = self.close_at(sym, t), self.ref.get(sym)
            self._cache[k] = (p / ref - 1) * 100 if ref and np.isfinite(p) and ref > 0 else float("nan")
        return self._cache[k]

    def facts(self, sym: str, t: float, sgn: float) -> dict:
        m = self.mem.get(sym)
        if not m or sym not in self.bars:
            return {}
        name, role = m
        cl = self.c["clusters"][name]
        own = self.move(sym, t)
        if not np.isfinite(own):
            return {}
        leads = [(sgn * self.move(s, t), s) for s in cl.get("leaders") or [] if s != sym and s in self.bars]
        leads = [x for x in leads if np.isfinite(x[0])]
        others = [sgn * self.move(s, t) for s in list(cl.get("leaders") or []) + list(cl.get("followers") or [])
                  if s != sym and s in self.bars]
        others = [x for x in others if np.isfinite(x)]
        f = {"rub_own": sgn * own, "rub_follower": 1.0 if role == "follower" else 0.0}
        if leads:
            lead, ls = max(leads)
            f["rub_lead"] = lead
            f["rub_lag"] = lead - sgn * own
            back = t - 60.0 * float(self.c.get("lookback_min", 45))
            p0, p1 = self.close_at(ls, back), self.close_at(ls, t)
            if np.isfinite(p0) and np.isfinite(p1) and p0 > 0:
                f["rub_lead45"] = sgn * (p1 / p0 - 1) * 100
        if len(others) >= 2:
            f["rub_sector"] = float(np.median(others))
        armed = (role == "follower" and f.get("rub_lead", -1e9) >= float(self.c["lead_min"])
                 and f.get("rub_sector", -1e9) >= float(self.c["sector_min"])
                 and float(self.c["own_lo"]) <= f["rub_own"] <= float(self.c["own_hi"]))
        f["rub_armed"] = 1.0 if armed else 0.0
        return f
