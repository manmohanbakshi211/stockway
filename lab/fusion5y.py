"""3.41 Fusion 5Y (Mandeep, 6 Dec 2026: "Okay banado", after the comparison with StockMock / AlgoTest: test on years of
history, not only the 17 recorded days).

The Fusion Lab's judge on five years of 1-minute option history (the 5-year Lab's Dhan files, data/lab5y/history:
157 F&O stocks, Nifty and Bank Nifty, the nearest MONTHLY contract, strikes ATM +/- 3 for stocks, more for the indices).

  signals  rebuilt from the underlying at each 5-minute close, the same for every year: a fresh break of the day's high /
           low, of the opening range (9:15-9:30), of yesterday's high / low, a 15-minute momentum burst, and the day's
           direction at 10:00, 11:30 and 13:00 (the baseline).
  facts    from the bars only (what was known at the signal): time, days to expiry, gap, the day's move, 5 / 15 / 30-min
           returns, ATR, the day's range against yesterday's, where price sits in the range, IV and its change, the
           premium, the option's volume, OI changes on both sides, the transcript votes (v_) from the underlying's bars.
  prices   history has trades, not quotes. The option is bought at the next minute's OPEN plus a half-spread and sold at
           the minute's close minus a half-spread; the half-spread comes from the spreads MEASURED on the recorded days
           (rules/fusion5y.json "spread_model": index or stock, premium bucket, expiry day or not). No trade where the
           option did not trade in the entry minute. Fees as everywhere (dated rates).
  ways     entries x exits from lab/levelplay.py (premium exits and chart exits on the underlying).
  judge    lab/fusionlab.py run(): training days first, the top setups judged once on later days (Bonferroni), every
           day counts once. Output data/fusion5y.json; every run appended to data/fusion5y_runs.jsonl.

Gun: this file (reading, signals, facts, prices, cache). Bullets: rules/fusion5y.json. Cached per raw file
(data/lab/fusion5y/<sym>__<file>__<ver>.parquet), re-made only when the file changes. Paper research only; nothing
here trades."""
from __future__ import annotations

import datetime as dt
import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import fusionlab as FL
from . import levelplay as LP
from . import multiverse as MV

ROOT = Path(__file__).resolve().parents[1]
CFG_FILE = ROOT / "rules" / "fusion5y.json"
CACHE = Path("lab") / "fusion5y"
CACHE_V = "v2"                   # v2 (3.42): tick floor on the half-spread, minimum premium, prem_rs
OUT, RUNS = "fusion5y.json", "fusion5y_runs.jsonl"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
INDEX = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX"}
KINDS = {"brk_dayhi": "break of the day's high / low", "brk_orb": "break of the opening range",
         "brk_pdh": "break of yesterday's high / low", "mom15": "15-minute momentum burst",
         "day_trend": "with the day's move (10:00, 11:30, 13:00)"}


def cfg() -> dict:
    return json.loads(CFG_FILE.read_text())


# ------------------------------------------------------------------ the files
def sources(data_dir, c: dict) -> dict:
    """sym -> its monthly raw files since c["since"] (weekly index files, named by date, are left to the recorded days)."""
    base = Path(data_dir) / "lab5y" / "history"
    syms = c.get("symbols") or sorted(p.name for p in base.glob("*") if p.is_dir())
    out = {}
    for sym in syms:
        if sym in set(c.get("skip") or []):
            continue
        fs = [f for f in sorted((base / sym).glob("raw_*.parquet")) if len(f.stem) == 11 and f.stem[4:] >= c["since"]]
        if fs:
            out[sym] = fs
    return out


def expiry_of(stem: str) -> dt.date:
    """raw_YYYY-MM -> that month's expiry (last Thursday; last Tuesday from September 2025)."""
    y, m = int(stem[4:8]), int(stem[9:11])
    last = dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)
    wd = 1 if (y, m) >= (2025, 9) else 3
    return last - dt.timedelta(days=(last.weekday() - wd) % 7)


# ------------------------------------------------------------------ the half-spread (measured on recorded days)
def half_spread(model: dict, is_index: bool, prem: float, expiry_day: bool, tick: float = 0.05) -> float:
    """3.42: never under half a tick (Rs 0.05): a Rs 0.10 option cannot trade tighter than one tick wide."""
    hs = _half_spread(model, is_index, prem, expiry_day)
    return max(hs, (tick / 2) / prem) if prem > 0 else hs


def _half_spread(model: dict, is_index: bool, prem: float, expiry_day: bool) -> float:
    """Fraction of the price (e.g. 0.006 = 0.6%) half the bid-ask spread was on the recorded days for an at-the-money
    option of that kind, premium and expiry day; the coarser cell when the fine one had few quotes."""
    edges = [e for e in model["edges"] if e is not None]
    pb = int(np.searchsorted(edges, prem, side="right") - 1)
    pb = max(0, min(pb, len(edges) - 1))
    cells, need = model["cells"], int(model.get("min_n", 30))
    ix = int(bool(is_index))
    for key in (f"{ix}|{pb}|{int(expiry_day)}", f"{ix}|{pb}|*"):
        cl = cells.get(key)
        if cl and cl["n"] >= need:
            return float(cl["half_spread_pct"]) / 100.0
    near = [(abs(int(k.split("|")[1]) - pb), v) for k, v in cells.items()
            if k.startswith(f"{ix}|") and k.endswith("|*") and v["n"] >= need]
    if near:
        return float(min(near, key=lambda x: x[0])[1]["half_spread_pct"]) / 100.0
    return float(model.get("default_pct", 1.0)) / 100.0


# ------------------------------------------------------------------ one day of one symbol
def _day_arrays(g: pd.DataFrame):
    m = g["m"].to_numpy()
    spot = np.full(375, np.nan)
    sp = g.groupby("m")["spot"].median()
    spot[sp.index.to_numpy()] = sp.to_numpy()
    spot = pd.Series(spot).ffill().bfill().to_numpy()
    side, off = g["side"].to_numpy(), g["off"].to_numpy()
    key = pd.Series(side).str.cat(pd.Series(g["strike"].to_numpy()).astype(str), sep="|").to_numpy()
    codes, uniq = pd.factorize(key)
    n = len(uniq)
    O, C, V, OI = (np.full((n, 375), np.nan) for _ in range(4))
    O[codes, m] = g["open"].to_numpy()
    C[codes, m] = g["close"].to_numpy()
    V[codes, m] = g["volume"].to_numpy()
    if "oi" in g:
        OI[codes, m] = g["oi"].to_numpy()
    atm = {}
    for s in ("CE", "PE"):
        k = np.full(375, -1)
        sel = (off == 0) & (side == s)
        k[m[sel]] = codes[sel]
        atm[s] = pd.Series(np.where(k >= 0, k, np.nan)).ffill().fillna(-1).astype(int).to_numpy()
    iv = np.full(375, np.nan)
    if "iv" in g:
        a0 = off == 0
        ivs = pd.DataFrame({"m": m[a0], "iv": g["iv"].to_numpy()[a0]}).groupby("m")["iv"].mean()
        iv[ivs.index.to_numpy()] = ivs.to_numpy()
        iv = pd.Series(iv).ffill().to_numpy()
    strike = np.array([float(u.split("|")[1]) for u in uniq])
    sides = np.array([u.split("|")[0] for u in uniq])
    return spot, O, C, V, OI, atm, iv, strike, sides


def _events(spot: np.ndarray, prev: dict | None, c: dict) -> list:
    """(minute of the 5-minute close, direction +1 / -1, kind): fresh breaks, the momentum burst, the day's direction."""
    out, seen = [], {}
    o = spot[0]
    orb_h, orb_l = spot[:15].max(), spot[:15].min()
    pdh, pdl = (prev or {}).get("h"), (prev or {}).get("l")
    cap = int(c.get("max_breaks_day", 2))
    closes = np.arange(4, 375, 5)
    tr = np.abs(np.diff(spot[closes]))
    for i, m in enumerate(closes):
        if m < int(c["first_min"]) or m > int(c["last_min"]):
            continue
        c5, cp = spot[m], spot[m - 5]
        hi_b, lo_b = spot[: m - 4].max(), spot[: m - 4].min()
        atr = float(np.mean(tr[max(0, i - 14): i])) if i >= 3 else np.nan
        for d in (1, -1):
            def add(kind, once=True):
                n = seen.get((kind, d), 0)
                if (once and n) or n >= cap:
                    return
                seen[(kind, d)] = n + 1
                out.append((int(m), d, kind))
            if d * (c5 - (hi_b if d > 0 else lo_b)) > 0 and d * (cp - (hi_b if d > 0 else lo_b)) <= 0:
                add("brk_dayhi", once=False)
            edge = orb_h if d > 0 else orb_l
            if m >= 19 and d * (c5 - edge) > 0 and d * (cp - edge) <= 0:
                add("brk_orb")
            pd_ = pdh if d > 0 else pdl
            if pd_ and d * (c5 - pd_) > 0 and d * (cp - pd_) <= 0:
                add("brk_pdh")
            if m >= 19 and math.isfinite(atr) and atr > 0 and d * (c5 - spot[m - 15]) > float(c.get("mom_atr", 2.5)) * atr:
                add("mom15")
        if m in tuple(c.get("trend_at", [44, 134, 224])) and c5 != o:
            out.append((int(m), 1 if c5 > o else -1, "day_trend"))
    return out


def _facts(sym, day, m, d, spot, iv, O, C, V, OI, atm, strike, sides, prev, dte, kprem):
    s = float(d)
    o = spot[0]
    hi, lo = spot[: m + 1].max(), spot[: m + 1].min()
    closes = np.arange(4, m + 1, 5)
    tr = np.abs(np.diff(spot[closes])) if len(closes) > 1 else np.array([])
    atr = float(np.mean(tr[-14:])) if len(tr) else np.nan
    f = {"dir": s, "min": float(m), "dte": float(dte), "exp_day": float(dte < 1), "is_index": float(sym in INDEX),
         "wd": float(dt.date.fromisoformat(day).weekday()),
         "daymove_al": s * (spot[m] / o - 1) * 100, "r5_al": s * (spot[m] / spot[max(0, m - 5)] - 1) * 100,
         "r15_al": s * (spot[m] / spot[max(0, m - 15)] - 1) * 100, "r30_al": s * (spot[m] / spot[max(0, m - 30)] - 1) * 100,
         "atr_pct": atr / spot[m] * 100 if math.isfinite(atr) else np.nan,
         "pos_al": ((spot[m] - lo) / (hi - lo) if s > 0 else (hi - spot[m]) / (hi - lo)) if hi > lo else 0.5,
         "iv": iv[m], "iv_chg30": iv[m] - iv[max(0, m - 30)], "prem_pct": kprem / spot[m] * 100}
    if prev and prev.get("c"):
        f["gap_al"] = s * (o / prev["c"] - 1) * 100
        pr = prev["h"] - prev["l"]
        f["rng_x"] = (hi - lo) / pr if pr > 0 else np.nan
    side, opp = ("CE", "PE") if s > 0 else ("PE", "CE")
    k, ko = atm[side][m], atm[opp][m]
    if k >= 0:
        vv = V[k, max(0, m - 30): m]
        med = np.nanmedian(vv[vv > 0]) if np.any(vv > 0) else np.nan
        f["vol_rel"] = float(V[k, m] / med) if med and math.isfinite(med) and math.isfinite(V[k, m]) else np.nan
        a, b = OI[k, m], OI[k, max(0, m - 30)]
        f["oi_chg30"] = float(a / b - 1) * 100 if a > 0 and b > 0 else np.nan
    if ko >= 0:
        a, b = OI[ko, m], OI[ko, max(0, m - 30)]
        f["opp_oi_chg30"] = float(a / b - 1) * 100 if a > 0 and b > 0 else np.nan
        if k >= 0 and OI[k, m] > 0 and OI[ko, m] > 0:          # writers below a call buyer = puts written: support
            f["oi_ratio_al"] = float(OI[ko, m] / OI[k, m])
    return {k_: (float(v) if v is not None and np.isfinite(v) else np.nan) for k_, v in f.items()}


def day_rows(sym: str, day: str, g: pd.DataFrame, prev: dict | None, exp: dt.date, c: dict, model: dict, ways: list):
    """Every signal of one symbol on one day: facts, the event kind, and its net % under every way (X) and whether
    that way traded (V); plus the day's average 60-minute drag (move, spread, fees)."""
    spot, O, C, V, OI, atm, iv, strike, sides = _day_arrays(g)
    if not np.isfinite(spot).all() or spot[0] <= 0:
        return None
    t_open = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(9, 15), IST).timestamp()
    rows1 = np.array([[t_open + 60 * i, x, x, x, x, 0.0] for i, x in enumerate(spot)])
    dte = (exp - dt.date.fromisoformat(day)).days
    if dte < 0:                                                   # a day after this contract's expiry: not its data
        return None
    evs = _events(spot, prev, c)
    W = MV.M + LP.max_wait(c)
    keep, facts, kinds, Bs, As, ent, t0, jend = [], [], [], [], [], [], [], []
    buy_value = float(c.get("buy_value", 15000))
    for m, d, kind in evs:
        e = m + 1
        if e >= 360:
            continue
        side = "CE" if d > 0 else "PE"
        k = atm[side][m]
        if k < 0:
            continue
        op = O[k, e]
        if not (np.isfinite(op) and op > 0 and np.isfinite(V[k, e]) and V[k, e] > 0):
            continue                                              # the option did not trade in the entry minute
        if op < float(c.get("min_premium", 1.0)):
            continue                                              # 3.42: a near-worthless option is not a trade
        hs = half_spread(model, sym in INDEX, float(op), dte < 1, float(c.get("tick", 0.05)))
        path = np.full(W, np.nan)
        seg = C[k, e: min(375, e + W)]
        path[: len(seg)] = seg
        path = pd.Series(path).ffill().to_numpy(copy=True)
        head = path[: len(seg)]
        head[~np.isfinite(head)] = op                       # minutes before the first trade: the entry price
        B = path * (1 - hs)
        A = path * (1 + hs)
        A[0] = op * (1 + hs)
        f = _facts(sym, day, m, d, spot, iv, O, C, V, OI, atm, strike, sides, prev, dte, float(op))
        f["hs_pct"] = hs * 100
        f["prem_rs"] = float(op)
        try:
            f.update(FL.vote_facts(rows1[: e], "up" if d > 0 else "down", t_open + 60 * e, prev))
        except Exception:
            pass
        facts.append(f)
        kinds.append([kind])
        Bs.append(B)
        As.append(A)
        ent.append(op * (1 + hs))
        t0.append(t_open + 60 * e)
        jend.append(360 - e)
    if not facts:
        return None
    n = len(facts)
    D = {"n": n, "t0": np.array(t0), "sym": np.array([sym] * n), "facts": facts, "kinds": kinds,
         "j_end": np.array(jend), "strikes": {"atm": {"bid": np.array(Bs, np.float32), "ask": np.array(As, np.float32),
                                                       "entry": np.array(ent, np.float32)[:, None],
                                                       "lot_value": np.full(n, buy_value, np.float32)}}}
    U = LP.prepare(D, {sym: rows1}, {sym: prev} if prev else {}, W)
    rates = FL._rates(day)
    X, Vv = LP.ways_matrix(D, ways, U, rates)
    drag = LP.drag(D, rates)
    head = pd.DataFrame({"day": [day] * n, "sym": [sym] * n, "kind": [k_[0] for k_ in kinds]})
    cols = [head, pd.DataFrame(facts)]
    xv = {}
    for j in range(X.shape[1]):
        xv[f"X{j}"] = X[:, j]
        xv[f"V{j}"] = Vv[:, j]
    if drag:
        xv.update({f"dg_{k_}": np.full(n, drag[k_]) for k_ in ("mid", "bidask", "net")} | {"dg_n": np.full(n, drag["n"])})
    cols.append(pd.DataFrame(xv))
    return pd.concat(cols, axis=1)


def _prev_of(g: pd.DataFrame) -> dict:
    sp = g.sort_values("ts")["spot"].to_numpy()
    sp = sp[np.isfinite(sp)]
    return {"h": float(sp.max()), "l": float(sp.min()), "c": float(sp[-1])} if len(sp) else {}


def _read(path: Path) -> pd.DataFrame:
    cols = ["ts", "off", "side", "open", "close", "volume", "oi", "strike", "spot", "iv"]
    d = pd.read_parquet(path)
    d = d[[k for k in cols if k in d.columns]]
    d["dt"] = pd.to_datetime(d["ts"], unit="s") + pd.Timedelta(hours=5, minutes=30)
    d["day"] = d["dt"].dt.date.astype(str)
    t0 = pd.to_datetime(d["day"]) + pd.Timedelta(hours=9, minutes=15)
    d["m"] = ((d["dt"] - t0).dt.total_seconds() // 60).astype(int)
    return d[(d["m"] >= 0) & (d["m"] < 375)].drop_duplicates(["ts", "off", "side"])


def extract_file(path: Path, sym: str, c: dict, model: dict, ways: list, prev: dict | None) -> tuple:
    """(rows, last day's high / low / close) for one raw file."""
    d = _read(path)
    exp = expiry_of(path.stem)
    parts, errors = [], []
    for day, g in d.groupby("day", sort=True):
        if len(g) < int(c.get("min_rows_day", 1500)):
            prev = _prev_of(g) or prev
            continue
        try:
            r = day_rows(sym, day, g, prev, exp, c, model, ways)
        except Exception as e:
            errors.append(f"{day}: {str(e)[:80]}")
            r = None
        if r is not None:
            parts.append(r)
        prev = _prev_of(g) or prev
    if errors and not parts:
        raise RuntimeError(f"no day read ({errors[0]})")
    return (pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()), prev


def _cache_name(sym: str, f: Path) -> str:
    return f"{sym}__{f.stem}__{CACHE_V}.parquet"


def ways_key(c: dict) -> str:
    """3.44: a short fingerprint of the ways (entries x exits) a cache file was made with: new ways (the exit ladders)
    need the history read again, because the cache keeps results, not paths."""
    import hashlib
    w = [[x["entry"], x["exit"]] for x in LP.ways(c)]
    return hashlib.sha1(json.dumps(w, sort_keys=True).encode()).hexdigest()[:12]


def _side_ways(cf: Path) -> str | None:
    try:
        return json.loads(cf.with_suffix(".json").read_text()).get("ways")
    except Exception:
        return None


def needs_reading(data_dir, c: dict | None = None, sample: int | None = None) -> bool:
    """True when cache files were made with other ways than today's: read the history again (a stopped read goes on
    the next night)."""
    c = c or cfg()
    key = ways_key(c)
    files = sorted((Path(data_dir) / CACHE).glob(f"*__{CACHE_V}.parquet"))[:sample]
    return bool(files) and any(_side_ways(f) != key for f in files)


def extract(data_dir, c: dict | None = None, log=print, should_stop=lambda: False, budget_s: float | None = None,
            only: list | None = None) -> dict:
    """Make the cache for every raw file that is new or changed (oldest first per symbol, so yesterday is known).
    budget_s: stop after that many seconds (the rest next time). Returns counts."""
    c = c or cfg()
    model = c["spread_model"]
    ways = LP.ways(c)
    wkey = ways_key(c)
    cache = Path(data_dir) / CACHE
    cache.mkdir(parents=True, exist_ok=True)
    for old in cache.glob("*__v*.*"):                      # the cache of an older code version is of no use any more
        if not old.stem.endswith(f"__{CACHE_V}"):
            try:
                old.unlink()
            except OSError:
                pass
    t0, made, kept, failed = time.time(), 0, 0, 0
    src = sources(data_dir, c)
    if only:
        src = {k: v for k, v in src.items() if k in set(only)}
    for i, (sym, files) in enumerate(src.items()):
        if should_stop() or (budget_s and time.time() - t0 > budget_s):
            break
        prev = None
        for f in files:
            cf = cache / _cache_name(sym, f)
            side = cf.with_suffix(".json")
            try:
                fresh = cf.exists() and side.exists() and cf.stat().st_mtime >= f.stat().st_mtime
            except OSError:
                continue
            if fresh and _side_ways(cf) != wkey:           # 3.44: made with other ways: read again
                fresh = False
            if fresh:
                try:
                    prev = json.loads(side.read_text()).get("last") or prev
                    kept += 1
                    continue
                except Exception:
                    pass
            if budget_s and time.time() - t0 > budget_s:
                break
            try:
                df, last = extract_file(f, sym, c, model, ways, prev)
                for k in df.columns:
                    if df[k].dtype == np.float64:
                        df[k] = df[k].astype(np.float32)
                df.to_parquet(cf, index=False)
                side.write_text(json.dumps({"last": last, "rows": len(df), "made": time.time(), "ways": wkey}))
                prev = last or prev
                made += 1
            except Exception as e:
                failed += 1
                log(f"fusion 5y: {sym} {f.name} skipped ({str(e)[:80]})")
        if i % 10 == 0:
            log(f"fusion 5y: reading {i + 1} / {len(src)} symbols ({made} files made, {kept} kept)")
    total = sum(len(v) for v in src.values())
    return {"made": made, "kept": kept, "failed": failed, "files": total, "done": made + kept + failed >= total,
            "secs": round(time.time() - t0)}


# ------------------------------------------------------------------ the judge
def load_all(data_dir, c: dict) -> pd.DataFrame:
    cache = Path(data_dir) / CACHE
    src = sources(data_dir, c)
    if src:
        key = ways_key(c)                                  # 3.44: only files made with today's ways
        names = [cf for cf in (cache / _cache_name(sym, f) for sym, files in src.items() for f in files)
                 if _side_ways(cf) == key]
    else:                                                  # the cache moved without the history (e.g. joined parts)
        names = sorted(cache.glob(f"*__{CACHE_V}.parquet"))
    parts = []
    for cf in names:
        if cf.exists():
            try:
                parts.append(pd.read_parquet(cf))
            except Exception:
                pass
    parts = [p for p in parts if len(p)]
    if not parts:
        return pd.DataFrame()
    d = pd.concat(parts, ignore_index=True)
    return d.drop_duplicates(["sym", "day", "kind", "min", "dir"], keep="first").sort_values(["day", "sym", "min"]).reset_index(drop=True)


def run(data_dir, log=print, should_stop=lambda: False, c: dict | None = None, extract_first: bool = True) -> dict:
    """Extract what is new, then judge every combo x way on the five years (training first, unseen later)."""
    c = c or cfg()
    if extract_first:
        ex = extract(data_dir, c, log=log, should_stop=should_stop)
        if not ex.get("done"):                             # 3.44: judge only a complete read (the last result stays)
            log(f"fusion 5y: history read stopped at {ex.get('made', 0) + ex.get('kept', 0)} / {ex.get('files')} files; "
                "judged when complete")
            return {"ok": False, "why": "history read not complete", "extract": ex}
    d = load_all(data_dir, c)
    if not len(d):
        return FL._save(data_dir, {"ok": False, "why": "no 5-year history read yet", "as_of": time.time()}, out=OUT)
    ways = LP.ways(c)
    E = len(ways)
    xcols, vcols = [f"X{j}" for j in range(E)], [f"V{j}" for j in range(E)]
    if not set(xcols) <= set(d.columns):
        return FL._save(data_dir, {"ok": False, "why": "the cache was made with other ways: read again", "as_of": time.time()}, out=OUT)
    meta = {"day", "sym", "kind", "dg_mid", "dg_bidask", "dg_net", "dg_n"} | set(xcols) | set(vcols)
    fcols = [k for k in d.columns if k not in meta]
    days = sorted(d["day"].unique())
    groups = d.groupby("day", sort=True).indices
    X_all = d[xcols].to_numpy(np.float32)
    V_all = d[vcols].to_numpy(bool)
    F_all = d[fcols].astype(np.float32)
    kinds_all = d["kind"].to_numpy()

    def loader(day):
        ix = groups.get(day)
        if ix is None or not len(ix):
            return None
        sub = d.iloc[ix]
        dg = None
        if "dg_net" in sub:
            per = sub.drop_duplicates("sym")[["dg_mid", "dg_bidask", "dg_net", "dg_n"]].dropna()
            if len(per):
                w = per["dg_n"].to_numpy(float)
                dg = {k: float(np.average(per[f"dg_{k}"], weights=w)) for k in ("mid", "bidask", "net")} | {"n": int(w.sum()), "lot_value": float(c.get("buy_value", 15000))}
        return {"n": len(ix), "facts": F_all.iloc[ix].reset_index(drop=True), "kinds": [[k] for k in kinds_all[ix]],
                "X": X_all[ix], "V": V_all[ix], "drag": dg}
    jc = dict(c)
    jc.update({"seeds": [], "live_picks": 0, "max_day_spread": None})
    res = FL.run(data_dir, log=log, should_stop=should_stop, days=days, c=jc, ideas=[], loader=loader, out=OUT, runs=RUNS)
    if res.get("ok"):
        res["universe"] = {"symbols": int(d["sym"].nunique()), "first": days[0], "last": days[-1],
                           "kinds": {k: int(v) for k, v in d["kind"].value_counts().items()}}
        res["spread_model"] = {"measured_on": c["spread_model"].get("measured_on"), "days": c["spread_model"].get("days")}
        res["by_year"] = by_year(d, res, ways, xcols, vcols)
        FL._save(data_dir, res, out=OUT)
    return res


def by_year(d: pd.DataFrame, res: dict, ways: list, xcols: list, vcols: list) -> dict:
    """Every signal under the best few ways, year by year (each day counts once): does a way hold across the years?"""
    out = {}
    wt = (res.get("ways_table") or {}).get("every signal") or []
    best = sorted(range(len(wt)), key=lambda j: -(wt[j].get("train") if wt[j].get("train") is not None else -1e9))[:5]
    yr = d["day"].str[:4]
    for j in best:
        x, v = d[xcols[j]].to_numpy(float), d[vcols[j]].to_numpy(bool)
        tmp = pd.DataFrame({"y": yr[v], "day": d["day"][v], "x": x[v]})
        per = tmp.groupby(["y", "day"])["x"].mean().groupby("y").agg(["mean", "count"])
        out[str(j)] = {"words": ways[j]["words"], "years": {y: {"avg": round(float(r["mean"]), 2), "days": int(r["count"])}
                                                            for y, r in per.iterrows()}}
    return out


def view(data_dir) -> dict:
    return FL.view(data_dir, out=OUT)
