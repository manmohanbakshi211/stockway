"""3.16: fact sources for the direction forecaster (lab/disha.py) and the Day Router (live/router.py).

Mandeep, 29 Nov 2026: "apne hisab se best to best karo isme" (the data sources for the direction read). Gun: this
loader, the same for the Lab and live. Bullets: the sources, switched on / off and tuned in rules/disha.json "sources".
Every source is loaded on its own: one that fails, or has no file yet, is skipped and reported; the rest keep running.

Daily sources describe a finished session. For a trading day D only rows dated before D are used (all known before
09:15 on D), and a row older than the source's max_age_days is not used at all (stale data is unknown, not old news):
  bhav          NSE F&O bhavcopy (lab/bhav.py, data/history/eod, free, 2015 on): the near expiry's put / call open
                interest ratio (all strikes, and within ±3% of the price), its change, the options' OI change, the
                near future's premium over the index and its OI change, the max-pain strike's distance from the price.
  participants  NSE participant-wise open interest (nsearchives, free, 2021 on): the FII / client / pro share of the
                index-futures longs, the FII share's 1-day change, FII index-options call-minus-put positioning.
  global        Yahoo Finance daily closes (free, no login): S&P 500, Nasdaq, Nikkei, Hang Seng, USD/INR, Brent, dollar
                index, US VIX, US 10-year yield: the last finished session's move.
Intraday source (the same 5-minute bar as the read):
  members       the index made from its stocks (lab/idxflow.py, 3.11): breadth vs yesterday and vs the open, rupee
                volume of rising minus falling bars, value traded vs usual.

Downloads (refresh(): the nightly "disha_data" job, and a quiet morning top-up for the overnight US close) are
polite, resumable and market data only: nothing is sent anywhere except the page request. No orders, no account data.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import math
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CFG_FILE = ROOT / "rules" / "disha.json"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0 Safari/537.36")
PART_URL = "https://nsearchives.nseindia.com/content/nsccl/fao_participant_oi_{d:%d%m%Y}.csv"
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{t}?period1={a}&period2={b}&interval=1d&includePrePost=false"
PART_FILE = "participants.parquet"
PART_STATE = "participants_done.json"
GLOBAL_FILE = "global_daily.parquet"
INDEXES = ("NIFTY", "BANKNIFTY")
WHO = ("Client", "DII", "FII", "Pro")
DEFAULT_SOURCES = {
    "bhav": {"on": True, "max_age_days": 6, "band_pct": 3.0},
    "participants": {"on": True, "max_age_days": 6, "since": "2021-01-01"},
    "global": {"on": True, "max_age_days": 6, "since": "2020-06-01",
               "tickers": {"spx": "^GSPC", "ndx": "^IXIC", "nikkei": "^N225", "hsi": "^HSI", "usdinr": "INR=X",
                           "brent": "BZ=F", "dxy": "DX-Y.NYB", "usvix": "^VIX", "us10y": "^TNX"}},
    "members": {"on": True, "keys": ["ix_breadth", "ix_breadth_open", "ix_updown_cum", "ix_rvol_cum"]},
}
_C = {"m": None, "v": None}


def cfg() -> dict:
    """rules/disha.json "sources" merged over the defaults (a missing or broken file: the defaults)."""
    try:
        m = CFG_FILE.stat().st_mtime
        if _C["m"] != m:
            raw = json.loads(CFG_FILE.read_text()).get("sources") or {}
            _C.update(m=m, v={k: {**v, **(raw.get(k) or {})} for k, v in DEFAULT_SOURCES.items()})
        return _C["v"]
    except Exception:
        return {k: dict(v) for k, v in DEFAULT_SOURCES.items()}


def hist(data_dir) -> Path:
    """The folder with the daily files: this data folder's history (3.47: the 5-year Lab and its folder are cut)."""
    return Path(data_dir) / "history"


def _iso(x) -> str:
    return str(x)[:10]


# ------------------------------------------------------------------ bhav (NSE F&O end-of-day, prior session)
def max_pain(strikes: np.ndarray, ce_oi: np.ndarray, pe_oi: np.ndarray) -> float | None:
    """The strike at which option holders' total payoff is smallest (calls and puts of one expiry)."""
    k = np.asarray(strikes, float)
    if len(k) == 0 or (np.nansum(ce_oi) + np.nansum(pe_oi)) <= 0:
        return None
    s = k[:, None]
    pain = (np.asarray(ce_oi, float)[None, :] * np.maximum(0, s - k[None, :])).sum(1) \
        + (np.asarray(pe_oi, float)[None, :] * np.maximum(0, k[None, :] - s)).sum(1)
    return float(k[int(np.argmin(pain))])


def bhav_day(g: pd.DataFrame, day: dt.date, spot: float | None, band_pct: float) -> dict:
    """The facts of one index's end-of-day file for one session."""
    out = {}
    exp = pd.to_datetime(g["expiry"]).dt.date
    fut = g[(g["kind"] == "FUT") & (exp >= day)]
    u = spot
    if fut is not None and len(fut):
        f0 = fut.iloc[int(np.argmin(pd.to_datetime(fut["expiry"]).values))]     # the near-month future
        if not u or not math.isfinite(u):
            uu = pd.to_numeric(g["underlying"], errors="coerce")
            uu = uu[uu > 0]
            u = float(uu.median()) if len(uu) else None
        if u and float(f0["close"]) > 0:
            out["bh_basis"] = (float(f0["close"]) / u - 1) * 100
        base = float(f0["oi"]) - float(f0["chg_oi"])
        if base > 0:
            out["bh_fut_oi_chg"] = float(f0["chg_oi"]) / base * 100
    opt = g[(g["kind"] == "OPT") & (exp > day)]               # the nearest contract still alive tomorrow
    if len(opt) and u:
        e0 = pd.to_datetime(opt["expiry"]).min()
        o = opt[pd.to_datetime(opt["expiry"]) == e0]
        ce, pe = o[o["side"] == "CE"], o[o["side"] == "PE"]
        if ce["oi"].sum() > 0:
            out["bh_pcr"] = float(pe["oi"].sum()) / float(ce["oi"].sum())
            near = lambda x: x[(x["strike"] / u - 1).abs() * 100 <= band_pct]
            cn, pn = near(ce), near(pe)
            if cn["oi"].sum() > 0:
                out["bh_pcr_atm"] = float(pn["oi"].sum()) / float(cn["oi"].sum())
        base = float(o["oi"].sum()) - float(o["chg_oi"].sum())
        if base > 0:
            out["bh_opt_oi_chg"] = float(o["chg_oi"].sum()) / base * 100
        ks = np.array(sorted(set(o["strike"].astype(float))))
        if len(ks):
            co = ce.groupby("strike")["oi"].sum().reindex(ks).fillna(0).to_numpy()
            po = pe.groupby("strike")["oi"].sum().reindex(ks).fillna(0).to_numpy()
            mp = max_pain(ks, co, po)
            if mp:
                out["bh_maxpain_dist"] = (mp / u - 1) * 100
    return out


def bhav_daily(data_dir, syms=INDEXES, since: dt.date | None = None, c: dict | None = None) -> pd.DataFrame:
    """One row per (session date, index): the bhav facts, plus the put / call ratio's change since the session before."""
    c = c or cfg()["bhav"]
    eod = hist(data_dir) / "eod"
    rows = []
    for f in sorted(eod.glob("fo_*.parquet")):
        try:
            y = int(f.stem[3:])
        except ValueError:
            continue
        if since and y < since.year - (1 if since.month == 1 else 0):
            continue
        d = pd.read_parquet(f, columns=["date", "sym", "kind", "expiry", "strike", "side", "close", "oi", "chg_oi", "underlying"],
                            filters=[("sym", "in", list(syms))])
        if not len(d):
            continue
        d["date"] = pd.to_datetime(d["date"]).dt.date
        if since:
            d = d[d["date"] >= since - dt.timedelta(days=14)]
        for sym in syms:
            sp = _spot(eod, sym)
            for day, g in d[d["sym"] == sym].groupby("date"):
                try:
                    r = bhav_day(g, day, sp.get(day), float(c.get("band_pct", 3.0)))
                except Exception:
                    r = {}
                if r:
                    rows.append({"date": day.isoformat(), "sym": sym, **r})
    t = pd.DataFrame(rows)
    if not len(t):
        return t
    t = t.sort_values(["sym", "date"]).reset_index(drop=True)
    if "bh_pcr" in t:
        t["bh_pcr_chg"] = t.groupby("sym")["bh_pcr"].diff()
    return t


_SPOT: dict = {}


def _spot(eod: Path, sym: str) -> dict:
    f = eod / f"spot_{sym}.parquet"
    try:
        mt = f.stat().st_mtime
    except OSError:
        return {}
    hit = _SPOT.get(str(f))
    if hit and hit[0] == mt:
        return hit[1]
    s = pd.read_parquet(f)
    m = dict(zip(pd.to_datetime(s["date"]).dt.date, s["close"].astype(float)))
    _SPOT[str(f)] = (mt, m)
    return m


# ------------------------------------------------------------------ NSE participant-wise open interest
def parse_participants(text: str) -> dict | None:
    """{who: {column: contracts}} from NSE's participant-wise OI CSV (None if it is not one)."""
    import csv
    lines = [l for l in (text or "").splitlines() if l.strip()]
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith("Client Type"))
    except StopIteration:
        return None
    out = {}
    for row in csv.DictReader(io.StringIO("\n".join(lines[start:]))):
        row = {(k or "").strip(): (v or "").strip() for k, v in row.items() if k}
        who = row.get("Client Type")
        if not who:
            continue
        vals = {}
        for k, v in row.items():
            if k == "Client Type" or not v:
                continue
            try:
                vals[k] = float(v.replace(",", ""))
            except ValueError:
                pass
        out[who] = vals
    return out if out.get("FII") else None


def _get(url: str, timeout: int = 20):
    """NSE archives: a browser-like request (as lab/bhav.py)."""
    import requests
    return requests.get(url, headers={"User-Agent": UA, "Referer": "https://www.nseindia.com/", "Accept": "*/*"}, timeout=timeout)


def _get_yahoo(url: str, timeout: int = 20):
    """Yahoo's chart API refuses a full browser signature (429) but serves a plain one."""
    import requests
    return requests.get(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, timeout=timeout)


def download_participants(data_dir, log=print, should_stop=lambda: False, today: dt.date | None = None,
                          get=None, max_days: int = 2000, pause_s: float = 0.35, workers: int = 3) -> dict:
    """Resumable: every weekday from the source's start that is neither saved nor known missing (holidays 404)."""
    c = cfg()["participants"]
    get = get or _get
    h = hist(data_dir)
    h.mkdir(parents=True, exist_ok=True)
    f, sf = h / PART_FILE, h / PART_STATE
    st = json.loads(sf.read_text()) if sf.exists() else {"missing": []}
    old = pd.read_parquet(f) if f.exists() else pd.DataFrame()
    have = set(old["date"].astype(str)) if len(old) else set()
    miss = set(st.get("missing") or [])
    today = today or dt.date.today()
    from . import histwin as _hw                     # 3.57: from the history window (was the source's start, 2021)
    start = max(dt.date.fromisoformat(str(c.get("since") or "2021-01-01")), _hw.since())
    days = [start + dt.timedelta(days=i) for i in range((today - start).days + 1)]
    recent = {(today - dt.timedelta(days=i)).isoformat() for i in range(4)}    # a recent "missing" may just be late
    todo = [d for d in days if d.weekday() < 5 and d.isoformat() not in have
            and (d.isoformat() not in miss or d.isoformat() in recent)][-max_days:]
    rows, n_new, n_miss = [], 0, 0

    def one(d):
        try:
            r = get(PART_URL.format(d=d))
            code = getattr(r, "status_code", 0)
            return d, code, (parse_participants(r.text) if code == 200 else None)
        except Exception:
            return d, 0, None
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max(1, int(workers))) as ex:
        for i in range(0, len(todo), 30):                     # batches, so a stop request is honoured quickly
            if should_stop():
                break
            for d, code, p in ex.map(one, todo[i:i + 30]):
                if p:
                    for who in WHO:
                        if who in p:
                            rows.append({"date": d.isoformat(), "who": who, **p[who]})
                    n_new += 1
                    miss.discard(d.isoformat())
                elif code == 404 or (code == 200 and p is None):
                    if d < today:
                        miss.add(d.isoformat())
                        n_miss += 1
            time.sleep(pause_s)
    if rows:
        new = pd.DataFrame(rows)
        new.columns = [str(x).strip() for x in new.columns]
        allp = pd.concat([old, new], ignore_index=True) if len(old) else new
        allp = allp.drop_duplicates(["date", "who"], keep="last").sort_values(["date", "who"])
        tmp = f.with_suffix(".tmp")
        allp.to_parquet(tmp, index=False)
        tmp.replace(f)
    sf.write_text(json.dumps({"missing": sorted(miss), "updated": time.time()}))
    n = len(have) + n_new
    log(f"NSE participant OI: {n_new} new day(s), {n_miss} holiday(s); {n} days saved")
    return {"new": n_new, "missing": n_miss, "days": n}


def participants_daily(data_dir, c: dict | None = None) -> pd.DataFrame:
    """One row per session date (both indexes): who holds the index-futures longs, and FII options positioning."""
    f = hist(data_dir) / PART_FILE
    if not f.exists():
        return pd.DataFrame()
    p = pd.read_parquet(f)
    p.columns = [str(x).strip() for x in p.columns]
    out = []
    for day, g in p.groupby("date"):
        g = g.set_index("who")
        r = {"date": _iso(day)}

        def share(who):
            if who not in g.index:
                return np.nan
            lo, sh = float(g.at[who, "Future Index Long"]), float(g.at[who, "Future Index Short"])
            return lo / (lo + sh) * 100 if lo + sh > 0 else np.nan
        r["pt_fii_fut_long"], r["pt_cli_fut_long"], r["pt_pro_fut_long"] = share("FII"), share("Client"), share("Pro")
        if "FII" in g.index:
            x = g.loc["FII"]
            tot = float(g["Option Index Call Long"].sum() + g["Option Index Put Long"].sum()) / 2 or np.nan
            r["pt_fii_opt"] = ((x["Option Index Call Long"] - x["Option Index Call Short"])
                               - (x["Option Index Put Long"] - x["Option Index Put Short"])) / tot * 100
        out.append(r)
    t = pd.DataFrame(out).sort_values("date").reset_index(drop=True)
    for k in ("pt_fii_fut_long", "pt_fii_opt"):
        if k in t:
            t[k + "_chg"] = t[k].diff()
    return t


# ------------------------------------------------------------------ global markets (Yahoo daily closes)
def parse_yahoo(js: dict) -> pd.DataFrame:
    """date (the exchange's own calendar day) and close from Yahoo's chart JSON."""
    r = ((js or {}).get("chart") or {}).get("result") or []
    if not r:
        return pd.DataFrame(columns=["date", "close"])
    r = r[0]
    ts = r.get("timestamp") or []
    q = (((r.get("indicators") or {}).get("quote") or [{}])[0].get("close")) or []
    off = int((r.get("meta") or {}).get("gmtoffset") or 0)
    rows = [(dt.datetime.fromtimestamp(int(t) + off, dt.timezone.utc).date().isoformat(), float(v))
            for t, v in zip(ts, q) if v is not None and math.isfinite(float(v))]
    return pd.DataFrame(rows, columns=["date", "close"]).drop_duplicates("date", keep="last")


def download_global(data_dir, log=print, should_stop=lambda: False, get=None, today: dt.date | None = None,
                    full: bool = False, pause_s: float = 0.3) -> dict:
    """Every ticker's daily closes since the source's start (first time) or the last 20 days (top-up)."""
    c = cfg()["global"]
    get = get or _get_yahoo
    h = hist(data_dir)
    h.mkdir(parents=True, exist_ok=True)
    f = h / GLOBAL_FILE
    old = pd.read_parquet(f) if f.exists() else pd.DataFrame(columns=["date", "name", "close"])
    today = today or dt.date.today()
    b = int(dt.datetime.combine(today + dt.timedelta(days=1), dt.time()).replace(tzinfo=dt.timezone.utc).timestamp())
    parts, done, failed = [], [], []
    for name, tick in (c.get("tickers") or {}).items():
        if should_stop():
            break
        mine = old[old["name"] == name] if len(old) else old
        from . import histwin as _hw                 # 3.57: from the history window (was the source's start, 2020)
        start = max(dt.date.fromisoformat(str(c.get("since") or "2020-06-01")), _hw.since()) if full or not len(mine) \
            else dt.date.fromisoformat(str(mine["date"].max())) - dt.timedelta(days=20)
        a = int(dt.datetime.combine(start, dt.time()).replace(tzinfo=dt.timezone.utc).timestamp())
        try:
            from urllib.parse import quote
            r = get(YAHOO_URL.format(t=quote(tick, safe=""), a=a, b=b))
            d = parse_yahoo(r.json()) if getattr(r, "status_code", 0) == 200 else pd.DataFrame()
        except Exception:
            d = pd.DataFrame()
        if len(d):
            parts.append(d.assign(name=name))
            done.append(name)
        else:
            failed.append(name)
        time.sleep(pause_s)
    if parts:
        new = pd.concat(parts, ignore_index=True)
        allg = pd.concat([old, new], ignore_index=True) if len(old) else new
        allg = allg.drop_duplicates(["date", "name"], keep="last").sort_values(["name", "date"])[["date", "name", "close"]]
        tmp = f.with_suffix(".tmp")
        allg.to_parquet(tmp, index=False)
        tmp.replace(f)
    log(f"Global markets: {len(done)} series updated" + (f", {len(failed)} failed ({', '.join(failed)})" if failed else ""))
    return {"updated": done, "failed": failed}


def global_frames(data_dir, c: dict | None = None) -> list:
    """One frame per series: date and the session's move in % (for the US VIX and the 10-year yield: the change in points)."""
    c = c or cfg()["global"]
    f = hist(data_dir) / GLOBAL_FILE
    if not f.exists():
        return []
    g = pd.read_parquet(f)
    out = []
    for name in (c.get("tickers") or {}):
        s = g[g["name"] == name].sort_values("date")
        if len(s) < 3:
            continue
        v = s["close"].astype(float)
        mv = v.diff() if name in ("usvix", "us10y") else v.pct_change() * 100
        out.append(pd.DataFrame({"date": s["date"].astype(str).str[:10].to_numpy(), f"g_{name}": mv.to_numpy()}))
    return out


# ------------------------------------------------------------------ joining (the same for the Lab and live)
def asof_join(t: pd.DataFrame, fr: pd.DataFrame, max_age: int) -> pd.DataFrame:
    """For each row of t (date, sym), fr's last row dated BEFORE that date (by index when fr has one), and no older
    than max_age calendar days; columns of fr added (NaN where none)."""
    cols = [k for k in fr.columns if k not in ("date", "sym")]
    if not len(fr) or not cols:
        return t
    left = t.assign(_d=pd.to_datetime(t["date"].astype(str).str[:10]), _i=np.arange(len(t)))
    src = pd.to_datetime(fr["date"].astype(str).str[:10])
    right = fr.drop(columns=["date"]).assign(_d=src, _src=src)
    by = "sym" if "sym" in fr.columns else None
    m = pd.merge_asof(left.sort_values("_d"), right.sort_values("_d"), on="_d", by=by, allow_exact_matches=False,
                      direction="backward")
    old = (m["_d"] - m["_src"]).dt.days > max_age
    m.loc[old | m["_src"].isna(), cols] = np.nan
    m = m.sort_values("_i").drop(columns=["_d", "_i", "_src"])
    m.index = t.index
    return m


_FRAMES: dict = {}


def _stamp(data_dir) -> tuple:
    h = hist(data_dir)
    fs = [h / PART_FILE, h / GLOBAL_FILE] + sorted((h / "eod").glob("fo_*.parquet")) + [CFG_FILE]
    return tuple(round(p.stat().st_mtime) if p.exists() else 0 for p in fs)


def daily_frames(data_dir, syms=INDEXES, since: dt.date | None = None) -> dict:
    """{source: (frames, max_age)} of the daily sources that are on; a failing source: {source: error str}.
    Kept in memory until a file changes (the Lab reads them once for every checkpoint)."""
    key = (str(hist(data_dir)), tuple(syms), since.isoformat() if since else None)
    st = _stamp(data_dir)
    hit = _FRAMES.get(key)
    if hit and hit[0] == st:
        return hit[1]
    out = _daily_frames(data_dir, syms, since)
    if len(_FRAMES) > 6:
        _FRAMES.clear()
    _FRAMES[key] = (st, out)
    return out


def _daily_frames(data_dir, syms=INDEXES, since: dt.date | None = None) -> dict:
    c = cfg()
    out = {}
    for name, fn in (("bhav", lambda: [bhav_daily(data_dir, syms, since, c["bhav"])]),
                     ("participants", lambda: [participants_daily(data_dir, c["participants"])]),
                     ("global", lambda: global_frames(data_dir, c["global"]))):
        if not c[name].get("on", True):
            continue
        try:
            from . import histwin as _hw         # 3.57: Disha's daily sources from the recorded days only
            frs = [_hw.frame(fr, "date") for fr in fn() if fr is not None and len(fr)]
            frs = [fr for fr in frs if fr is not None and len(fr)]
            out[name] = (frs, int(c[name].get("max_age_days", 6))) if frs else "no data yet"
        except Exception as e:
            out[name] = f"failed: {str(e)[:120]}"
    return out


def members_frame(data_dir, at: int, syms=INDEXES) -> pd.DataFrame:
    """The index-from-its-stocks facts at bar `at` (minutes after the open), where at least half the weight priced."""
    from . import idxflow
    keys = list(cfg()["members"].get("keys") or [])
    parts = []
    for s in syms:
        d = idxflow.lab_table(data_dir, s, log=lambda m: None)        # data/members (3.47: recent days only)
        if d is None or not len(d):
            continue
        d = d[d["tod"] == at]
        if "ix_cover" in d.columns:
            d = d[d["ix_cover"] >= idxflow.MIN_COVER]
        parts.append(pd.DataFrame({"date": d["date"].astype(str).str[:10], "sym": s,
                                   **{k: d[k].astype(float).to_numpy() for k in keys if k in d.columns}}))
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def attach(t: pd.DataFrame, data_dir, at: int) -> tuple[pd.DataFrame, list, dict]:
    """The Lab: t (one row per date x index at the read's bar) with every source's facts added.
    Returns (table, added fact columns, {source: "ok: n facts" | why not})."""
    added, rep = [], {}
    syms = tuple(sorted(set(t["sym"]))) or INDEXES
    for name, v in daily_frames(data_dir, syms).items():
        if isinstance(v, str):
            rep[name] = v
            continue
        frs, age = v
        n0 = len(added)
        for fr in frs:
            try:
                t = asof_join(t, fr, age)
                added += [k for k in fr.columns if k not in ("date", "sym") and k not in added]
            except Exception as e:
                rep[name] = f"failed: {str(e)[:120]}"
        rep.setdefault(name, f"ok: {len(added) - n0} facts")
    if cfg()["members"].get("on", True):
        try:
            mf = members_frame(data_dir, at, syms)
            if len(mf):
                t = t.merge(mf, on=["date", "sym"], how="left") if "date" in t else t
                ks = [k for k in mf.columns if k not in ("date", "sym")]
                added += [k for k in ks if k not in added]
                rep["members"] = f"ok: {len(ks)} facts, {mf['date'].nunique()} days"
            else:
                rep["members"] = "no member-stock days yet"
        except Exception as e:
            rep["members"] = f"failed: {str(e)[:120]}"
    return t, added, rep


# ------------------------------------------------------------------ live
_LIVE: dict = {}
_LOCK = threading.Lock()


def live_daily(data_dir, sym: str, day: dt.date) -> tuple[dict, dict]:
    """Today's daily-source facts for one index (yesterday's numbers), built once per day and file change."""
    h = hist(data_dir)
    stamp = tuple(round(p.stat().st_mtime) if p.exists() else 0
                  for p in [h / PART_FILE, h / GLOBAL_FILE] + sorted((h / "eod").glob("fo_*.parquet"))[-2:])
    key = (str(data_dir), day.isoformat())
    with _LOCK:
        hit = _LIVE.get(key)
        if hit and hit[0] == stamp:
            return hit[1].get(sym, {}), hit[2]
    t = pd.DataFrame({"date": [day.isoformat()] * len(INDEXES), "sym": list(INDEXES)})
    rep = {}
    for name, v in daily_frames(data_dir, INDEXES, since=day - dt.timedelta(days=30)).items():
        if isinstance(v, str):
            rep[name] = v
            continue
        frs, age = v
        for fr in frs:
            t = asof_join(t, fr, age)
        rep[name] = "ok"
    by = {r["sym"]: {k: float(x) for k, x in r.items() if k not in ("date", "sym") and x is not None
                     and isinstance(x, (int, float, np.floating)) and math.isfinite(float(x))}
          for r in t.to_dict("records")}
    with _LOCK:
        _LIVE.clear()
        _LIVE[key] = (stamp, by, rep)
    return by.get(sym, {}), rep


LIVE_KEYS = {"ix_cover": "cover", "ix_breadth": "breadth", "ix_breadth_open": "breadth_open", "ix_updown_cum": "updown_day",
             "ix_rvol_cum": "rvol_day"}     # lab/idxflow.Live.compute's names for the Lab table's facts


def live_members(ixflow: dict | None) -> dict:
    """The live index-from-its-stocks facts (engine.ixflow[sym], lab/idxflow.Live), where enough weight is priced."""
    from . import idxflow
    x = ixflow or {}
    get = lambda k: x.get(k) if k in x else x.get(LIVE_KEYS.get(k, k))
    if (get("ix_cover") or 0) < idxflow.MIN_COVER:
        return {}
    out = {}
    for k in cfg()["members"].get("keys") or []:
        v = get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
            out[k] = float(v)
    return out


def refresh(data_dir, log=print, should_stop=lambda: False, bhav: bool = True) -> dict:
    """The nightly / morning top-up of the downloaded sources (each on its own)."""
    out = {}
    c = cfg()
    if c["participants"].get("on", True):
        try:
            out["participants"] = download_participants(data_dir, log=log, should_stop=should_stop)
        except Exception as e:
            out["participants"] = {"error": str(e)[:160]}
    if c["global"].get("on", True):
        try:
            out["global"] = download_global(data_dir, log=log, should_stop=should_stop)
        except Exception as e:
            out["global"] = {"error": str(e)[:160]}
    if bhav and c["bhav"].get("on", True):
        try:
            from .bhav import Bhavcopy
            b = Bhavcopy(data_dir, log)
            last = b.status().get("last")
            if last:                                          # only ever a top-up here (the full download is the Lab's button)
                b.download(dt.date.fromisoformat(last) + dt.timedelta(days=1), should_stop=should_stop)
                out["bhav"] = b.status()
            else:
                out["bhav"] = {"note": "no end-of-day history yet (Strategy Lab: download it once)"}
        except Exception as e:
            out["bhav"] = {"error": str(e)[:160]}
    return out


def status(data_dir) -> dict:
    """What each source has (System page and the router panel)."""
    h = hist(data_dir)
    out = {}
    try:
        p = pd.read_parquet(h / PART_FILE, columns=["date"]) if (h / PART_FILE).exists() else None
        out["participants"] = {"days": int(p["date"].nunique()), "first": str(p["date"].min()), "last": str(p["date"].max())} \
            if p is not None and len(p) else {"days": 0}
    except Exception as e:
        out["participants"] = {"error": str(e)[:80]}
    try:
        g = pd.read_parquet(h / GLOBAL_FILE) if (h / GLOBAL_FILE).exists() else None
        out["global"] = {"series": int(g["name"].nunique()), "last": str(g["date"].max())} if g is not None and len(g) else {"series": 0}
    except Exception as e:
        out["global"] = {"error": str(e)[:80]}
    try:
        st = json.loads((h / "eod" / "_done.json").read_text())
        ok = sorted(st.get("ok") or [])
        out["bhav"] = {"days": len(ok), "last": ok[-1] if ok else None}
    except Exception:
        out["bhav"] = {"days": 0}
    out["on"] = {k: bool(v.get("on", True)) for k, v in cfg().items()}
    return out
