"""3.11: an index's volume, breadth and buyer / seller flow, made from the stocks inside it.

Mandeep (28 Nov 2026): "agar humein index ka volume nahi milta toh kyu na index me stocks hain unke volume se hum index
ka volume banaye". An index has no volume of its own; its stocks do. This module is the gun piece: one set of
functions used the same way live (Upstox 1-minute bars of the member stocks) and on earlier days (Dhan 5-minute bars of
the member stocks, the last MEMBER_DAYS days; 3.47: the 5-year archive is cut). Which stocks, with which weights, on which date, is a bullet: rules/index_members.json.

Facts for each 5-minute bar of the session (tod = minutes from 09:15 to the bar's close, as in the Lab bar table):
  ix_val          traded value of all member stocks in the bar (rupees crore): the index's own "volume"
  ix_val_cum      the same since the open
  ix_rvol         the bar's value vs the same bar's average over the previous 20 days, per stock, weighted by index weight
  ix_rvol_cum     the day's value so far vs the usual value by that time of day (same weighting)
  ix_breadth      weighted direction of the members vs yesterday's close (+1 all up, -1 all down)
  ix_breadth_open the same vs today's open
  ix_updown       rupee volume of rising bars minus falling bars, as a share of the bar's volume (-1 .. +1)
  ix_updown_cum   the same since the open
  ix_up_n, ix_n   members up vs yesterday's close, members with a price
  ix_cover        share of the index weight that has a price
Live only: buyer / seller split of the members' trades (the app's trade classifier, live/state.py), in rupees.

Market data only (Dhan Data API through lab/dhan.py, Upstox feed): no orders, no account data.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CFG_FILE = ROOT / "rules" / "index_members.json"
FOLDER = "members"                 # data/members/<SYM>.parquet: 5-minute bars of every member stock (3.47: recent days only)
SLOTS = 75                         # 5-minute bars 09:15 .. 15:25
BAR_S = 300
IST_OFFSET = 19800
OPEN_MIN = 9 * 60 + 15
MEMBER_DAYS = 120                  # 3.47: calendar days kept (the live 20-day volume profile and recent chart volume);
                                   # the 5-year member archive was cut on Mandeep's order of 11 Dec 2026
WINDOW_DAYS = 89                   # Dhan serves at most 90 days per intraday call
PROFILE_DAYS = 20
MIN_PROFILE_DAYS = 10
RV_CAP = 10.0                      # one stock's relative volume counts at most 10x (a block deal cannot swamp the index)
MIN_COVER = 0.5                    # at least half the index weight must have a price, else the fact is unknown
KEYS = ("ix_val", "ix_val_cum", "ix_rvol", "ix_rvol_cum", "ix_breadth", "ix_breadth_open", "ix_updown", "ix_updown_cum",
        "ix_up_n", "ix_n", "ix_cover")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

_lock = threading.Lock()
_FILE_CACHE: dict = {}             # (kept for the tests' cache clearing)
_MAT_CACHE: dict = {}              # (file, since) -> (mtime, matrix tuple)


# ------------------------------------------------------------------ the bullet: who is in the index, by date
_CFG = [None, None]


def cfg() -> dict:
    """rules/index_members.json, read again only when the file changes."""
    try:
        mt = CFG_FILE.stat().st_mtime
        if _CFG[0] != mt:
            _CFG[1], _CFG[0] = json.loads(CFG_FILE.read_text()), mt
        return _CFG[1] or {}
    except Exception:
        return {}


def indexes() -> list:
    return [k for k, v in cfg().items() if isinstance(v, list) and v]


def entry(index: str, day=None) -> dict:
    day = (day or dt.date.today())
    day = day.isoformat() if hasattr(day, "isoformat") else str(day)
    best = None
    for e in cfg().get(index) or []:
        if isinstance(e, dict) and str(e.get("since", "")) <= day and (best is None or str(e["since"]) > str(best["since"])):
            best = e
    return best or {}


def members(index: str, day=None) -> dict:
    """{stock: weight} on a day, scaled to add up to 1; {} when the index has no entry yet."""
    w = {str(k): float(v) for k, v in (entry(index, day).get("weights") or {}).items() if isinstance(v, (int, float)) and v > 0}
    tot = sum(w.values())
    return {k: v / tot for k, v in w.items()} if tot > 0 else {}


def all_members(index: str | None = None) -> list:
    """Every stock that was in the index (or in any index) on any date: the download fetches them all."""
    out = {}
    for ix in ([index] if index else indexes()):
        for e in cfg().get(ix) or []:
            for s, v in (e.get("weights") or {}).items():
                out[s] = max(out.get(s, 0.0), float(v or 0))
    return sorted(out, key=lambda s: -out[s])


def session_start(day: dt.date) -> float:
    return dt.datetime.combine(day, dt.time(9, 15), IST).timestamp()


# ------------------------------------------------------------------ the gun: facts from member bars
def slots(rows, t0: float) -> np.ndarray:
    """[ts, o, h, l, c, v] rows (1- or 5-minute bars, ts = bar start, epoch seconds) -> (SLOTS, 5) o, h, l, c, v per
    5-minute bar of the session starting at t0 (NaN where no trade)."""
    out = np.full((SLOTS, 5), np.nan)
    for r in rows or ():
        k = int((float(r[0]) - t0) // BAR_S)
        if k < 0 or k >= SLOTS or r[4] is None or not np.isfinite(float(r[4])):
            continue
        o, h, l, c, v = (float(x) if x is not None else np.nan for x in r[1:6])
        b = out[k]
        if np.isnan(b[3]):
            b[:] = (o, h, l, c, v if np.isfinite(v) else 0.0)
        else:
            b[1], b[2], b[3] = max(b[1], h), min(b[2], l), c
            b[4] += v if np.isfinite(v) else 0.0
    return out


def _ffill(x: np.ndarray) -> np.ndarray:
    """Forward-fill NaN along the last axis."""
    m = np.isfinite(x)
    idx = np.where(m, np.arange(x.shape[-1]), 0)
    np.maximum.accumulate(idx, axis=-1, out=idx)
    out = np.take_along_axis(x, idx, axis=-1)
    out[~np.maximum.accumulate(m, axis=-1)] = np.nan
    return out


def bar_value(a: np.ndarray) -> np.ndarray:
    """Rupees traded per bar of one stock's (.., SLOTS, 5) bars (close x volume; 0 where no trade)."""
    c = _ffill(a[..., 3])
    return np.nan_to_num(c * np.nan_to_num(a[..., 4]))


def facts(day: dict, w: dict, prev: dict, prof: dict | None = None, k_last: int | None = None,
          frac_last: float | None = None) -> dict:
    """Index facts for every 5-minute bar of one session. day: {stock: (SLOTS, 5) bars}; w: {stock: weight};
    prev: {stock: yesterday's close}; prof: {stock: (usual value per bar, usual value since the open)} over the
    previous days (profile()). Live, the bar in progress is k_last, frac_last of it done: its usual value is scaled
    down to match, so the relative volume of a bar half way through is fair."""
    nan = np.full(SLOTS, np.nan)
    syms = [s for s in w if s in day]
    if not syms:
        return {k: nan.copy() for k in KEYS}
    W = np.array([w[s] for s in syms], float)
    Wtot = float(sum(w.values()))
    A = np.stack([np.asarray(day[s], float) for s in syms])
    o, c = A[..., 0], A[..., 3]
    cf = _ffill(c)
    val = bar_value(A)
    cum = np.cumsum(val, axis=1)
    has = np.isfinite(cf)
    out = {"ix_val": val.sum(0) / 1e7, "ix_val_cum": cum.sum(0) / 1e7}
    out["ix_cover"] = (W[:, None] * has).sum(0) / Wtot

    def wmean(x, ok):
        wt = (W[:, None] * ok).sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            r = (W[:, None] * np.where(ok, x, 0.0)).sum(0) / wt
        return np.where(wt >= MIN_COVER * Wtot, r, np.nan)

    pc = np.array([float(prev.get(s) or np.nan) for s in syms])
    ok_pc = has & np.isfinite(pc)[:, None] & (pc[:, None] > 0)
    with np.errstate(invalid="ignore"):
        out["ix_breadth"] = wmean(np.sign(cf - pc[:, None]), ok_pc)
        first = np.take_along_axis(_ffill(o[:, ::-1])[:, ::-1], np.zeros((len(syms), 1), int), axis=1)[:, 0]   # first open
        ok_o = has & np.isfinite(first)[:, None]
        out["ix_breadth_open"] = wmean(np.sign(cf - first[:, None]), ok_o)
        out["ix_up_n"] = (ok_pc & (cf > pc[:, None])).sum(0).astype(float)
        out["ix_n"] = ok_pc.sum(0).astype(float)
        sb = np.nan_to_num(np.sign(c - o))
        tv, tc = val.sum(0), cum.sum(0)
        out["ix_updown"] = np.where(tv > 0, (val * sb).sum(0) / np.where(tv > 0, tv, 1), np.nan)
        out["ix_updown_cum"] = np.where(tc > 0, np.cumsum(val * sb, axis=1).sum(0) / np.where(tc > 0, tc, 1), np.nan)
    if prof:
        P = np.stack([np.asarray((prof.get(s) or (nan, nan))[0], float) for s in syms])
        PC = np.stack([np.asarray((prof.get(s) or (nan, nan))[1], float) for s in syms])
        if k_last is not None and frac_last is not None and 0 <= k_last < SLOTS:
            f = min(1.0, max(0.05, float(frac_last)))
            prior = PC[:, k_last - 1] if k_last > 0 else 0.0
            PC = PC.copy()
            P = P.copy()
            PC[:, k_last] = prior + P[:, k_last] * f
            P[:, k_last] = P[:, k_last] * f
        with np.errstate(invalid="ignore", divide="ignore"):
            rv = np.where(P > 0, np.minimum(val / np.where(P > 0, P, 1), RV_CAP), np.nan)
            rvc = np.where(PC > 0, np.minimum(cum / np.where(PC > 0, PC, 1), RV_CAP), np.nan)
        out["ix_rvol"] = wmean(rv, has & np.isfinite(rv))
        out["ix_rvol_cum"] = wmean(rvc, has & np.isfinite(rvc))
    else:
        out["ix_rvol"], out["ix_rvol_cum"] = nan.copy(), nan.copy()
    return out


def profile_from(vals: np.ndarray, n_days: int = PROFILE_DAYS, min_days: int = MIN_PROFILE_DAYS):
    """(D, SLOTS) value per bar of one stock, oldest first -> (usual value per bar, usual value since the open) for each
    day from the previous n_days (NaN with fewer than min_days)."""
    D = len(vals)
    P = np.full((D, SLOTS), np.nan)
    PC = np.full((D, SLOTS), np.nan)
    if not D:
        return P, PC
    cs = np.vstack([np.zeros((1, SLOTS)), np.cumsum(vals, axis=0)])
    cc = np.cumsum(vals, axis=1)
    csc = np.vstack([np.zeros((1, SLOTS)), np.cumsum(cc, axis=0)])
    for i in range(D):
        a = max(0, i - n_days)
        n = i - a
        if n >= min_days:
            P[i] = (cs[i] - cs[a]) / n
            PC[i] = (csc[i] - csc[a]) / n
    return P, PC


# ------------------------------------------------------------------ member files (data/members)
def members_dir(data_dir) -> Path:
    d = Path(data_dir) / FOLDER
    d.mkdir(parents=True, exist_ok=True)
    return d


def _fname(sym: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in sym)


def member_file(data_dir, sym: str) -> Path:
    return members_dir(data_dir) / f"{_fname(sym)}.parquet"


def load(data_dir, sym: str, since: dt.date | None = None) -> pd.DataFrame | None:
    """One stock's saved 5-minute bars (from `since` on, if given); None without a file. Not cached: matrix() is."""
    f = member_file(data_dir, sym)
    if not f.exists():
        return None
    try:
        if since:
            return pd.read_parquet(f, filters=[("ts", ">=", int(session_start(since)) - 86400)])
        return pd.read_parquet(f)
    except Exception:
        return None


def _month_floor(d: dt.date) -> dt.date:
    return d.replace(day=1)


def matrix(data_dir, sym: str, since: dt.date | None = None):
    """One stock's history as (days, (D, SLOTS, 5) bars, (D, SLOTS) value, usual value P, usual value so far PC,
    yesterday's close for each day), float32, cached until its file changes. `since`: only days from then (the live
    app needs weeks, not five years). None without a file."""
    f = member_file(data_dir, sym)
    if not f.exists():
        return None
    mt = f.stat().st_mtime
    key = (str(f), since)
    hit = _MAT_CACHE.get(key)
    if hit and hit[0] == mt:
        return hit[1]
    df = load(data_dir, sym, since)
    if df is None or not len(df):
        return None
    loc = df["ts"].to_numpy(np.int64) + IST_OFFSET
    dnum = loc // 86400
    k = ((loc % 86400) // 60 - OPEN_MIN) // 5
    keep = (k >= 0) & (k < SLOTS)
    dnum, k = dnum[keep], k[keep]
    vals = df[["o", "h", "l", "c", "v"]].to_numpy(np.float64)[keep]
    days_n, inv = np.unique(dnum, return_inverse=True)
    A = np.full((len(days_n), SLOTS, 5), np.nan)
    A[inv, k] = vals
    A = A.astype(np.float32).astype(np.float64)        # stored as float32: yesterday's close is rounded the same way,
    V = bar_value(A)                                   # so an unchanged stock still counts as unchanged
    P, PC = profile_from(V)
    last_c = _ffill(A[..., 3])[:, -1]
    prev = np.concatenate([[np.nan], last_c[:-1]])
    days = [dt.date(1970, 1, 1) + dt.timedelta(days=int(x)) for x in days_n]
    out = (days, A.astype(np.float32), V.astype(np.float32), P.astype(np.float32), PC.astype(np.float32), prev)
    with _lock:
        for kk in [kk for kk in _MAT_CACHE if kk[0] == key[0] and kk != key and _MAT_CACHE[kk][0] != mt]:
            _MAT_CACHE.pop(kk, None)                     # an older copy of a changed file
        if len(_MAT_CACHE) > 400:
            _MAT_CACHE.pop(next(iter(_MAT_CACHE)), None)
        _MAT_CACHE[key] = (mt, out)
    return out


def profile(data_dir, index: str, day: dt.date) -> dict:
    """{stock: (usual value per bar, usual value since the open)} for `day` from the previous 20 days on file."""
    import bisect
    out = {}
    since = _month_floor(day - dt.timedelta(days=3 * PROFILE_DAYS))
    for s in members(index, day):
        m = matrix(data_dir, s, since)
        if not m:
            continue
        days, A, V, P, PC, prev = m
        i = bisect.bisect_left(days, day)               # rows before `day` only
        if i < MIN_PROFILE_DAYS:
            continue
        a = max(0, i - PROFILE_DAYS)
        v = V[a:i].astype(np.float64)
        out[s] = (v.mean(0), np.cumsum(v, axis=1).mean(0))
    return out


def prev_closes(data_dir, index: str, day: dt.date) -> dict:
    """{stock: its last close before `day`} from the member files (the Lab; live uses the feed's own close)."""
    import bisect
    out = {}
    since = _month_floor(day - dt.timedelta(days=30))
    for s in members(index, day):
        m = matrix(data_dir, s, since)
        if not m:
            continue
        days, A = m[0], m[1]
        i = bisect.bisect_left(days, day)
        if i > 0:
            c = _ffill(A[i - 1, :, 3])[-1]
            if np.isfinite(c):
                out[s] = float(c)
    return out


def status(data_dir) -> dict:
    """What is on disk: per stock first / last day, for the System page and the self-check."""
    d = members_dir(data_dir)
    man = _read_json(d / "manifest.json", {})
    syms = all_members()
    have = {s: (man.get("syms") or {}).get(s) or {} for s in syms if member_file(data_dir, s).exists()}
    lasts = sorted(v.get("last") for v in have.values() if v.get("last"))
    firsts = sorted(v.get("first") for v in have.values() if v.get("first"))
    return {"stocks": len(syms), "on_disk": len(have), "first": firsts[0] if firsts else None,
            "last": lasts[-1] if lasts else None, "oldest_last": lasts[0] if lasts else None,
            "missing": [s for s in syms if s not in have][:12], "updated": man.get("updated"),
            "not_at_dhan": man.get("not_at_dhan") or []}


def _read_json(f: Path, default):
    try:
        return json.loads(Path(f).read_text())
    except Exception:
        return default


def _write_json(f: Path, obj):
    tmp = Path(str(f) + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str))
    tmp.replace(f)


# ------------------------------------------------------------------ download (3.47: the daily member refresh, webapp/server.py)
def _rows(res) -> list:
    d = res.get("data", res) if isinstance(res, dict) else {}
    ts = d.get("timestamp") or []
    o, h, l, c = (d.get(k) or [] for k in ("open", "high", "low", "close"))
    v = d.get("volume") or [0] * len(ts)
    out = []
    for i in range(min(len(ts), len(o), len(h), len(l), len(c))):
        if not (o[i] and c[i]):
            continue
        t = int(float(ts[i]))
        m = ((t + IST_OFFSET) % 86400) // 60
        if OPEN_MIN <= m < OPEN_MIN + SLOTS * 5:
            out.append((t, float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(v[i] or 0)))
    return out


def download(dhan, data_dir, log=print, should_stop=lambda: False, today: dt.date | None = None) -> dict:
    """5-minute bars of every member stock (every index, every dated entry), the last MEMBER_DAYS days, once a day: the
    live index volume's 20-day profile and the index charts' volume on earlier days. Resumable: each stock's file is
    saved as soon as it is fetched; the last saved day is fetched again (it may have been cut short); rows older than
    MEMBER_DAYS are dropped. About two Dhan calls a stock the first time, then one a stock a day. Every call goes
    through lab/dhan.py (the app's shared Dhan speed limit and daily count)."""
    from . import dhan_budget as B
    from .dhan import DhanError
    from .dhan_ids import stock_ids
    today = today or dt.date.today()
    d = members_dir(data_dir)
    mf = d / "manifest.json"
    man = _read_json(mf, {})
    man.setdefault("syms", {})
    syms = all_members()
    ids = stock_ids(Path(data_dir), syms)
    man["not_at_dhan"] = [s for s in syms if s not in ids]
    if man["not_at_dhan"]:
        log(f"Index members not in Dhan's scrip master (skipped): {', '.join(man['not_at_dhan'])}")
    oldest = today - dt.timedelta(days=MEMBER_DAYS)
    keep_ts = int(session_start(oldest)) - 86400
    calls, fetched, result = 0, 0, "done"
    for s in syms:
        if s not in ids:
            continue
        rec = man["syms"].get(s) or {}
        if rec.get("checked") == today.isoformat():
            continue
        if should_stop():
            result = "stopped"
            break
        if B.used() >= B.DOWNLOAD_CAP:
            result = "budget"
            break
        f = member_file(data_dir, s)
        old = None
        if f.exists():
            try:
                old = pd.read_parquet(f)
            except Exception:
                old = None
        if old is not None and len(old):
            last = dt.datetime.fromtimestamp(int(old["ts"].max()) + IST_OFFSET, dt.timezone.utc).date()
            a = max(oldest, last)
        else:
            a = oldest
        end = today + dt.timedelta(days=1)
        rows, ok = [], True
        while a < end:
            if should_stop():
                ok, result = False, "stopped"
                break
            b = min(end, a + dt.timedelta(days=WINDOW_DAYS))
            try:
                res = dhan.post("/charts/intraday", {"securityId": str(ids[s]["id"]), "exchangeSegment": "NSE_EQ",
                                                     "instrument": "EQUITY", "interval": "5", "oi": False,
                                                     "fromDate": a.isoformat(), "toDate": b.isoformat()})
                rows += _rows(res)
            except PermissionError:
                raise
            except DhanError as e:
                if "Network error" in str(e) or getattr(e, "status", None) in (429, 500, 502, 503, 504):
                    ok, result = False, "network"
                    log(f"Index members: Dhan or the network is busy ({str(e)[:80]}); the rest next run")
                    break
                # Dhan answered "no data" for this window (before the stock listed, a holiday stretch): go on
            calls += 1
            a = b
        if not ok and not rows:
            break
        if rows:
            new = pd.DataFrame(rows, columns=["ts", "o", "h", "l", "c", "v"])
            df = new if old is None or not len(old) else pd.concat([old, new], ignore_index=True)
            df = df.drop_duplicates("ts", keep="last").sort_values("ts").reset_index(drop=True)
            df["ts"] = df["ts"].astype(np.int64)
            df = df[df["ts"] >= keep_ts].reset_index(drop=True)      # 3.47: recent days only
        if rows and len(df):
            tmp = f.with_suffix(".tmp")
            df.to_parquet(tmp, index=False)
            tmp.replace(f)
            fetched += 1
            loc = df["ts"].to_numpy(np.int64) + IST_OFFSET
            rec = {"id": ids[s]["id"], "rows": int(len(df)),
                   "first": str(dt.date(1970, 1, 1) + dt.timedelta(days=int(loc.min() // 86400))),
                   "last": str(dt.date(1970, 1, 1) + dt.timedelta(days=int(loc.max() // 86400)))}
        if ok:
            rec["checked"] = today.isoformat()
        man["syms"][s] = rec
        man["updated"] = dt.datetime.now().isoformat(timespec="seconds")
        _write_json(mf, man)
        if not ok:
            break
    if fetched:
        log(f"Index members: {fetched} stock(s) updated with 5-minute bars ({calls} Dhan calls)")
    return {"result": result, "calls": calls, "fetched": fetched}


# ------------------------------------------------------------------ the Lab: one row per day x 5-minute bar
def table_path(data_dir, index: str) -> Path:
    return members_dir(data_dir) / f"ix_{index}.parquet"


def lab_table(data_dir, index: str, log=print, rebuild: bool = False) -> pd.DataFrame:
    """The index facts for every saved day and 5-minute bar (columns: sym, date, tod and KEYS), cached next to the
    member files until one of them (or the members file) changes."""
    out_f = table_path(data_dir, index)
    srcs = [member_file(data_dir, s) for s in all_members(index)]
    srcs = [f for f in srcs if f.exists()]
    if not srcs:
        return pd.DataFrame(columns=["sym", "date", "tod", *KEYS])
    newest = max([f.stat().st_mtime for f in srcs] + [CFG_FILE.stat().st_mtime])
    if out_f.exists() and not rebuild and out_f.stat().st_mtime >= newest:
        try:
            return pd.read_parquet(out_f)
        except Exception:
            pass
    mats = {}
    for s in all_members(index):
        m = matrix(data_dir, s)
        if m:
            mats[s] = (m, {d_: i for i, d_ in enumerate(m[0])})
    days = sorted({d_ for m, _ in mats.values() for d_ in m[0]})
    tod = (np.arange(SLOTS) + 1) * 5.0
    parts = []
    for day in days:
        w = members(index, day)
        bars, prev, prof = {}, {}, {}
        for s in w:
            if s not in mats:
                continue
            (dd, A, V, P, PC, pv), ix = mats[s]
            i = ix.get(day)
            if i is None:
                continue
            bars[s] = A[i].astype(np.float64)
            if np.isfinite(pv[i]):
                prev[s] = float(pv[i])
            if np.isfinite(P[i]).any():
                prof[s] = (P[i].astype(np.float64), PC[i].astype(np.float64))
        if not bars:
            continue
        f = facts(bars, w, prev, prof)
        parts.append(pd.DataFrame({"sym": index, "date": day, "tod": tod, **{k: f[k].astype(np.float32) for k in KEYS}}))
    df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["sym", "date", "tod", *KEYS])
    try:
        tmp = out_f.with_suffix(".tmp")
        df.to_parquet(tmp, index=False)
        tmp.replace(out_f)
    except Exception as e:
        log(f"Index facts for {index} not cached: {e}")
    log(f"Index facts from member stocks: {index}, {len(days)} days")
    return df


# ------------------------------------------------------------------ live
def flow_value(inst, closes: dict, since_min: int) -> tuple:
    """(buy rupees, sell rupees) of one stock's classified trades from minute `since_min` on (live/state.py flow:
    [minute, buy qty, sell qty, n], the last 30 minutes only), priced at that minute's close (else the last price)."""
    b = s = 0.0
    for _m, x, y in flow_minutes(inst, closes, since_min):
        b += x
        s += y
    return b, s


def flow_minutes(inst, closes: dict, since_min: int) -> list:
    """[(minute, buy rupees, sell rupees)] of one stock from minute `since_min` on (within the feed's 30-minute window)."""
    if inst is None:
        return []
    out = []
    for m, bq, sq, _n in list(getattr(inst, "flow", None) or ()):
        if m < since_min:
            continue
        px = closes.get(int(m)) or inst.ltp or 0.0
        out.append((int(m), bq * px, sq * px))
    return out


class Live:
    """The live facts of each index, made once a minute from the member stocks' 1-minute bars and trade flow."""

    def __init__(self, data_dir, background: bool = True):
        self.data_dir = Path(data_dir)
        self.background = background
        self._prof: dict = {}
        self._busy = False
        self.last: dict = {}
        self._flows: dict = {}            # (index, day) -> {(stock, minute): (buy rupees, sell rupees)}: the whole day

    def prof(self, index: str, day: dt.date) -> dict:
        """The usual volume per bar for today (previous 20 days on file), built once a day in a background thread:
        until it is ready the live facts come without relative volume."""
        k = (index, day)
        hit = self._prof.get(k)
        if hit is not None:
            return hit

        def work():
            try:
                p = profile(self.data_dir, index, day)
            except Exception:
                p = {}
            self._prof = {**{kk: vv for kk, vv in self._prof.items() if kk[1] == day}, k: p}
            self._busy = False
        if not self.background:
            work()
            return self._prof[k]
        if not self._busy:
            self._busy = True
            threading.Thread(target=work, daemon=True, name=f"ixflow-profile-{index}").start()
        return {}

    def compute(self, state, index: str, day: dt.date, now_ts: float, keys: dict, prev: dict | None = None) -> dict | None:
        """keys: {stock: its feed key}; prev: {stock: yesterday's close} (default: the feed's own close)."""
        w = members(index, day)
        if not w:
            return None
        t0 = session_start(day)
        bars, closes, insts = {}, {}, {}
        prev = dict(prev or {})
        with state.lock:
            for s in w:
                b = state.bars.get(s)
                rows = [r for r in tuple(b.bars) if t0 <= r[0] < t0 + SLOTS * BAR_S] if b else []
                if rows:
                    bars[s] = slots(rows, t0)
                    closes[s] = {int(r[0]): float(r[4]) for r in rows}
                insts[s] = state.get(keys.get(s)) if keys.get(s) else None
                if s not in prev and insts[s] is not None and getattr(insts[s], "cp", None):
                    prev[s] = float(insts[s].cp)
        if not bars:
            return None
        k = int(min(SLOTS - 1, max(0, (now_ts - t0) // BAR_S)))
        frac = ((now_ts - t0) % BAR_S) / BAR_S if now_ts < t0 + SLOTS * BAR_S else 1.0
        pr = self.prof(index, day)
        f = facts(bars, w, prev, pr, k_last=k, frac_last=frac)
        now_min = int(now_ts // 60) * 60
        b5 = s5 = 0.0
        fk = (index, day)                         # 3.12 fix: the feed keeps 30 minutes of flow; the day's total is
        if fk not in self._flows:                 # kept here, minute by minute (from when the app started)
            self._flows = {k: v for k, v in self._flows.items() if k[1] == day}
            self._flows[fk] = {}
        dayf = self._flows[fk]
        for s, i in insts.items():
            for m, x, y in flow_minutes(i, closes.get(s) or {}, int(t0)):
                dayf[(s, m)] = (x, y)
                if m >= now_min - 300:
                    b5, s5 = b5 + x, s5 + y
        bd = sum(v[0] for v in dayf.values())
        sd = sum(v[1] for v in dayf.values())
        kc = k - 1 if frac < 1.0 and k > 0 else k            # the last finished bar

        def r(x, n=2):
            x = float(x)
            return round(x, n) if math.isfinite(x) else None
        out = {"index": index, "as_of": int(now_ts), "tod": int((k + 1) * 5), "members": len(w), "with_price": int(f["ix_n"][k]),
               "up_n": int(f["ix_up_n"][k]), "cover": r(f["ix_cover"][k]), "val_bar_cr": r(f["ix_val"][kc], 1),
               "val_day_cr": r(f["ix_val_cum"][k], 0), "rvol_bar": r(f["ix_rvol"][kc]), "rvol_day": r(f["ix_rvol_cum"][k]),
               "breadth": r(f["ix_breadth"][k]), "breadth_open": r(f["ix_breadth_open"][k]),
               "updown_day": r(f["ix_updown_cum"][k]), "prof_stocks": len(pr),
               "delta_5m": r(100 * (b5 - s5) / (b5 + s5), 0) if b5 + s5 > 0 else None,
               "buy_share_day": r(100 * bd / (bd + sd), 0) if bd + sd > 0 else None,
               "cvd_cr": r((bd - sd) / 1e7, 1) if bd + sd > 0 else None}
        out["words"] = words(out)
        self.last[index] = out
        return out


def words(x: dict) -> str:
    parts = []
    if x.get("rvol_day") is not None:
        rv = x["rvol_day"]
        parts.append(f"volume {rv:.1f}x usual so far" + (" (busy)" if rv >= 1.3 else " (thin)" if rv <= 0.8 else ""))
    elif x.get("val_day_cr") is not None:
        parts.append(f"₹{x['val_day_cr']:,.0f} cr traded so far")
    if x.get("with_price"):
        parts.append(f"{x['up_n']} of {x['with_price']} stocks up")
    if x.get("breadth") is not None:
        parts.append(f"weight {round(50 * (x['breadth'] + 1))}% up")
    if x.get("buy_share_day") is not None:
        parts.append(f"buyers {x['buy_share_day']:.0f}% today")
    return " · ".join(parts)


def slim(x: dict | None) -> dict | None:
    """What an alert keeps of the live facts."""
    if not x:
        return None
    keep = ("tod", "rvol_bar", "rvol_day", "breadth", "breadth_open", "up_n", "with_price", "updown_day", "delta_5m",
            "buy_share_day", "cvd_cr", "val_day_cr", "cover")
    return {k: x.get(k) for k in keep}


# ------------------------------------------------------------------ the chart: the index's volume histogram
def chart_volume(data_dir, index: str, t_bars, tf: int, today_rows: dict, today: dt.date | None = None) -> np.ndarray | None:
    """Traded value (rupees crore) of the member stocks in each chart bar. t_bars: bar starts (epoch seconds); tf: bar
    length in minutes (375 = a whole session); today_rows: {stock: today's 1-minute rows} (the feed). Earlier days come
    from the 5-minute member files (only for bars made of whole 5-minute bars). None when nothing is known."""
    t_bars = np.asarray(t_bars, float)
    if not len(t_bars):
        return None
    tday = today or dt.datetime.now(IST).date()
    days = sorted({dt.datetime.fromtimestamp(float(t), IST).date() for t in t_bars})
    ts_all, val_all = [], []
    if tday in days and today_rows:
        for s in members(index, tday):
            for r in today_rows.get(s) or ():
                if r[4] and r[5]:
                    ts_all.append(np.array([float(r[0])]))
                    val_all.append(np.array([float(r[4]) * float(r[5])]))
    fdays = [d_ for d_ in days if not (d_ == tday and today_rows)] if tf % 5 == 0 else []
    if fdays:
        grid = np.array([session_start(d_) for d_ in fdays])[:, None] + np.arange(SLOTS)[None, :] * BAR_S
        mem = [members(index, d_) for d_ in fdays]
        since = _month_floor(fdays[0])
        for s in all_members(index):
            m = matrix(data_dir, s, since)
            if not m:
                continue
            J, I = [], []
            for j, d_ in enumerate(fdays):
                if s in mem[j]:
                    i = _day_index(m[0], d_)
                    if i is not None:
                        J.append(j)
                        I.append(i)
            if J:
                ts_all.append(grid[J].ravel())
                val_all.append(m[2][I].astype(np.float64).ravel())
    if not ts_all:
        return None
    ts_all, val_all = np.concatenate(ts_all), np.concatenate(val_all)
    o = np.argsort(ts_all, kind="stable")
    ts_all, cs = ts_all[o], np.concatenate([[0.0], np.cumsum(val_all[o])])
    lo = np.searchsorted(ts_all, t_bars, side="left")
    hi = np.searchsorted(ts_all, t_bars + tf * 60, side="left")
    out = (cs[hi] - cs[lo]) / 1e7
    return out if np.nansum(out) > 0 else None


def _day_index(days: list, day: dt.date):
    import bisect
    i = bisect.bisect_left(days, day)
    return i if i < len(days) and days[i] == day else None
