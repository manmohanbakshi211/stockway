"""Opening gap estimate (3.28, gun): before 9:15, where Nifty will open, in points, and what such a gap usually does next.

Mandeep, 3 Dec 2026: "gift nifty or jo bhi reason ho sakte hain. market same level, gap up ya gap down or kitne expected
points ho sakte hai research karke ye banao".

What the checks said before building:
  - GIFT Nifty (the Nifty future on NSE IX, trading through the night) is the read: its move SINCE Nifty's previous
    close (GIFT now / GIFT at about 15:15-15:30 yesterday) gave the open gap with correlation 0.96-0.97 and an average
    miss of 0.21-0.25% (~55-64 points) on 7 recorded mornings; read at 09:00-09:04 the miss was 41-140 points (average
    ~76, 3.29.2: the band is now 0.30%), because GIFT's premium over Nifty moves from day to day (42 points at the
    close of 2 Dec, ~117 on the morning of 3 Dec). 3 Dec: GIFT at 09:02 said 25,855, the pre-open 25,780, the open was
    25,769.7. GIFT's own "change" on NSE IX (against its own previous
    settlement, which the 2.40 indication tile used) had correlation 0.14 on the same mornings: useless for the gap.
  - Nifty's own value in the pre-open (09:00-09:08 call auction) gets closer as it goes: at ~09:10 an average miss of
    0.14% (~36 points).
  - Global markets alone (the US close, Nasdaq, US VIX, Brent, dollar, the previous Nifty day; fitted 2021-24, judged on
    2025-26, 475 days): direction right 61-62%, size no better than saying "flat" (R2 0.01). They are shown, not used.
  - After the open (Nifty 1-minute, 2021-26, 1,214 days): small gaps fill, big ones don't (under 0.2%: filled by 10:00
    on 77%, by the close 89%; 0.35-0.6%: 25% / 53%; 0.6-1%: 5% / 23%; 1%+: 0% / 9%), and the day closed beyond its open
    in the gap's direction about half the time (45-54%): the gap does not tell the day's direction.

Pure functions plus a small daily record (store key opengap:record). The engine keeps GIFT's value at Nifty's close
(store key gift:close:<day>; else the day's recorded market snapshots). Information only: no alert or trade uses it.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / "rules" / "opengap.json"
DEFAULTS = {"slope": 1.0, "miss_pct": 0.30, "preopen_miss_pct": 0.14, "gap_pct": 0.35, "show_from": "00:00",
            "show_until": "10:30", "ref_from": "15:15", "buckets": [0.2, 0.35, 0.6, 1.0]}
STATS = "gapstats.json"
_C: dict = {}


def cfg() -> dict:
    try:
        c = json.loads(RULES.read_text())
    except Exception:
        c = {}
    return {**DEFAULTS, **{k: v for k, v in c.items() if k in DEFAULTS}}


def gift_ref_from_recording(data_dir, source: str, day: str, ref_from: str = "15:15") -> float | None:
    """GIFT Nifty's last value at or after ref_from on `day`, from that day's recorded market snapshots."""
    f = Path(data_dir) / "recordings" / f"{source}_{day}_context.parquet"
    if not f.exists():
        return None
    try:
        import pandas as pd
        from .clock import IST
        x = pd.read_parquet(f, columns=["ts", "data"]).sort_values("ts")
        best = None
        for ts, data in zip(x.ts, x.data):
            g = (json.loads(data or "{}").get("gift") or {})
            if not g.get("spot"):
                continue
            hm = dt.datetime.fromtimestamp(float(ts), IST).strftime("%H:%M")
            if hm >= ref_from:
                best = float(g["spot"])
        return best
    except Exception:
        return None


def estimate(gift_now: float | None, gift_ref: float | None, prev_close: float | None, preopen: float | None = None,
             c: dict | None = None) -> dict | None:
    """{"gap_pct", "pts", "open", "band_pts", "word", "from", ...}: from the pre-open Nifty value when given (closer),
    else from GIFT's move since Nifty's previous close."""
    c = c or cfg()
    if not prev_close:
        return None
    prev_close = float(prev_close)
    out = {"prev": round(prev_close, 2)}
    gift_gap = None
    if gift_now and gift_ref:
        gift_gap = (float(gift_now) / float(gift_ref) - 1) * 100 * float(c["slope"])
        out.update(gift_now=round(float(gift_now), 2), gift_ref=round(float(gift_ref), 2), gift_gap_pct=round(gift_gap, 2))
    if preopen:
        gap, miss, src = (float(preopen) / prev_close - 1) * 100, float(c["preopen_miss_pct"]), "pre-open"
    elif gift_gap is not None:
        gap, miss, src = gift_gap, float(c["miss_pct"]), "GIFT Nifty"
    else:
        return None
    g = float(c["gap_pct"])
    word = "Gap up" if gap >= g else "Gap down" if gap <= -g else ("Small gap up" if gap >= g / 2 else
                                                                    "Small gap down" if gap <= -g / 2 else "Flat")
    out.update(gap_pct=round(gap, 2), pts=round(prev_close * gap / 100), open=round(prev_close * (1 + gap / 100)),
               band_pts=round(prev_close * miss / 100), word=word, src=src)
    return out


def bucket(gap_pct: float, c: dict | None = None) -> str:
    c = c or cfg()
    b = [float(x) for x in c["buckets"]]
    a = abs(gap_pct)
    for i, x in enumerate(b):
        if a < x:
            return f"<{b[0]}%" if i == 0 else f"{b[i - 1]}-{x}%"
    return f"{b[-1]}%+"


def build_stats(minutes_path, c: dict | None = None) -> dict:
    """What a gap of each size did after the open, from Nifty's 1-minute history: filled by 10:00 / 12:00 / the close,
    closed beyond the open the gap's way, average open-to-close move the gap's way."""
    import numpy as np
    import pandas as pd
    c = c or cfg()
    from lab import histwin as _hw                   # 3.57: recorded days only
    m = _hw.minutes(minutes_path, columns=["ts", "open", "high", "low", "close"])
    d = pd.to_datetime(m.ts, unit="s", utc=True).dt.tz_convert("Asia/Kolkata")
    m = m.assign(day=d.dt.date, hm=d.dt.strftime("%H:%M"))
    rows = {}
    prev = None
    for day, x in m.groupby("day", sort=True):
        o, cl = float(x.open.iloc[0]), float(x.close.iloc[-1])
        if prev:
            gap = (o / prev - 1) * 100
            if abs(gap) > 0.02:
                up = gap > 0

                def filled(upto):
                    y = x[x.hm <= upto]
                    return bool((y.low.min() <= prev) if up else (y.high.max() >= prev)) if len(y) else False
                k = bucket(gap, c)
                r = rows.setdefault(k, {"days": 0, "fill10": 0, "fill12": 0, "fillc": 0, "cont": 0, "mv": 0.0})
                r["days"] += 1
                r["fill10"] += filled("10:00")
                r["fill12"] += filled("12:00")
                r["fillc"] += filled("15:30")
                r["cont"] += bool(np.sign(cl - o) == np.sign(gap))
                r["mv"] += (cl - o) / o * 100 * (1 if up else -1)
        prev = cl
    out = {}
    for k, r in rows.items():
        n = r["days"]
        out[k] = {"days": n, "fill_by_10": round(r["fill10"] / n * 100), "fill_by_12": round(r["fill12"] / n * 100),
                  "fill_by_close": round(r["fillc"] / n * 100), "closed_gap_way": round(r["cont"] / n * 100),
                  "avg_open_to_close_gap_way": round(r["mv"] / n, 2)}
    return {"made": time.time(), "from": str(min(m.day)), "to": str(max(m.day)), "buckets": out}


def stats(data_dir, rebuild_days: int = 7) -> dict:
    """data/lab/gapstats.json, rebuilt from data/history/NIFTY/minutes.parquet when older than a week (a few seconds)."""
    p = Path(data_dir) / "lab" / STATS
    try:
        x = json.loads(p.read_text())
        if time.time() - float(x.get("made") or 0) < rebuild_days * 86400:
            return x
    except Exception:
        pass
    src = Path(data_dir) / "history" / "NIFTY" / "minutes.parquet"
    if not src.exists():
        return {}
    x = build_stats(src)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(x))
    return x


def grade(store, day: str, est: dict | None, nifty_open: float | None, gift_est: dict | None = None) -> dict | None:
    """After 9:15: the morning's last estimate (the pre-open from 09:05) and the last GIFT-only one before 09:05 against
    the real open; kept in store key opengap:record (last 250). miss = estimate - open."""
    if not est or not nifty_open or not est.get("prev"):
        return None
    gap = (float(nifty_open) / float(est["prev"]) - 1) * 100
    res = {"day": day, "est_gap_pct": est.get("gap_pct"), "est_open": est.get("open"), "src": est.get("src"), "at": est.get("at"),
           "open": round(float(nifty_open), 2), "gap_pct": round(gap, 2), "miss_pts": round(float(est["open"]) - float(nifty_open)),
           "sign_right": (gap > 0) == (float(est.get("gap_pct") or 0) > 0) if abs(gap) >= 0.05 else None}
    if gift_est and gift_est.get("open"):
        res.update(gift_open=gift_est["open"], gift_at=gift_est.get("at"), gift_miss_pts=round(float(gift_est["open"]) - float(nifty_open)),
                   gift_sign_right=(gap > 0) == (float(gift_est.get("gap_pct") or 0) > 0) if abs(gap) >= 0.05 else None)
    rec = store.get("opengap:record") or {"days": []}
    rec["days"] = [x for x in rec.get("days", []) if x.get("day") != day] + [res]
    rec["days"] = rec["days"][-250:]
    store.put("opengap:record", rec)
    return res


def record(store) -> dict:
    days = ((store.get("opengap:record") or {}).get("days") or []) if store is not None else []
    miss = [abs(x["miss_pts"]) for x in days if x.get("miss_pts") is not None]
    sg = [x["sign_right"] for x in days if x.get("sign_right") is not None]
    gm = [abs(x["gift_miss_pts"]) for x in days if x.get("gift_miss_pts") is not None]
    gs = [x["gift_sign_right"] for x in days if x.get("gift_sign_right") is not None]
    return {"days": len(days), "avg_miss_pts": round(sum(miss) / len(miss)) if miss else None,
            "sign_right": sum(sg), "sign_n": len(sg), "gift_days": len(gm),
            "gift_avg_miss_pts": round(sum(gm) / len(gm)) if gm else None, "gift_sign_right": sum(gs), "gift_sign_n": len(gs),
            "last": days[-5:]}
