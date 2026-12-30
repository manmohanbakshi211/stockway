"""4.07 Swing: daily candles of every NSE share, what each share's chart says, and which shares look best (gun).

Mandeep, 30 Dec 2026, 16:15: "for equity and cash it will only give the analysis sab data, chart, ko dekh ke sector dekh ke
index dekh ke global factor ... ek page par har stock ka analysis ... is se kuch trade nahi lena abhi. but swing fno ka system
banao aur pura funnel analysis se lekar trade tak".

  update   NSE's own end-of-day files (public, no login): every share with its delivered quantity, every index, and from the
           first swing trade on the stock options' closing prices. One small file a day, kept by month in data/swing/.
  candles  adjusted for splits and bonuses: a jump at the open that no share can make in a day is one
  facts    one row a share, all known at that day's close (or, at the 15:18 look, with today's candle so far)
  setups   rules/swing.json: conditions on the facts, written as [fact, op, fact or number, times]; a new one needs no code
  score    how a share stands against the others in the facts that held on five years (rules/swing.json "score")
  lists    the best names of each evening, frozen, and graded 5 / 10 / 20 sessions later against the average share

Nothing here trades, and no broker is asked. Runs in its own process (lab/proc.py job "swing").
"""
from __future__ import annotations

import datetime as dt
import io
import json
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

RULES = Path(__file__).resolve().parents[1] / "rules" / "swing.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
SITE = "https://nsearchives.nseindia.com"
OPS = {">": np.greater, ">=": np.greater_equal, "<": np.less, "<=": np.less_equal}
# what a split, bonus or face-value change does to a price
STEPS = np.array(sorted({a / b for a, b in ((1, 2), (1, 3), (1, 4), (1, 5), (1, 6), (1, 7), (1, 8), (1, 9), (1, 10), (1, 12), (1, 15), (1, 20), (1, 25),
                                          (1, 30), (1, 40), (1, 50), (1, 60), (1, 100), (2, 3), (2, 5), (2, 7), (3, 4), (3, 5), (3, 8), (3, 10), (5, 7),
                                          (5, 8), (5, 9))}))
_C: dict = {}


def cfg() -> dict:
    m = RULES.stat().st_mtime
    if _C.get("m") != m:
        c = json.loads(RULES.read_text())
        dt.date.fromisoformat(c["valid_from"])
        _C.update(m=m, c=c)
    return _C["c"]


def folder(data_dir) -> Path:
    return Path(data_dir) / "swing"


def write_json(f: Path, d):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, default=float))
    tmp.replace(f)


def read_json(f: Path, default=None):
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return default


# ---------------------------------------------------------------- the files
def fetch(url: str, tries: int = 3) -> bytes | None:
    """The file, or None when NSE has none for that day (a holiday, or not out yet)."""
    import requests
    from .bhav import UA
    err = None
    for k in range(tries):
        try:
            r = requests.get(url, headers={"User-Agent": UA, "Referer": "https://www.nseindia.com/"}, timeout=40)
            if r.status_code == 404:
                return None
            if r.status_code == 200:
                return None if r.content[:60].lstrip().startswith(b"<") else r.content
            err = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            err = str(e)[:100]
        time.sleep(1.5 * (k + 1))
    raise RuntimeError(f"NSE file {url.rsplit('/', 1)[-1]}: {err}")


def of_day(x: pd.DataFrame, col: str, day: dt.date) -> pd.DataFrame:
    """Only the rows of that day. On many holidays NSE serves the day before under the holiday's name (77 days since June 2020)."""
    return x[pd.to_datetime(x[col].astype(str).str.strip(), dayfirst=True, errors="coerce", format="mixed").dt.date == day]


def shares(raw: bytes, day: dt.date) -> pd.DataFrame:
    if raw[:2] == b"PK":                                             # 8 Aug 2022 is an Excel file: that one day is left out
        return pd.DataFrame()
    x = pd.read_csv(io.BytesIO(raw), encoding_errors="replace")
    x.columns = [c.strip() for c in x.columns]
    x = of_day(x, "DATE1", day)
    ser = x.SERIES.astype(str).str.strip()
    x = x[ser.isin(["EQ", "BE", "BZ"])]
    n = lambda c: pd.to_numeric(x[c], errors="coerce").astype("float32")
    d = pd.DataFrame({"sym": x.SYMBOL.astype(str).str.strip(), "o": n("OPEN_PRICE"), "h": n("HIGH_PRICE"), "l": n("LOW_PRICE"),
                      "c": n("CLOSE_PRICE"), "v": n("TTL_TRD_QNTY"), "dq": n("DELIV_QTY"), "tv": n("TURNOVER_LACS")})
    d = d[(d.c > 0) & (d.h >= d.l) & ~d.sym.str.contains("-RE", regex=False)]
    return d.sort_values("tv").drop_duplicates("sym", keep="last").sort_values("sym").reset_index(drop=True)


def indices(raw: bytes, day: dt.date) -> pd.DataFrame:
    x = pd.read_csv(io.BytesIO(raw), encoding_errors="replace")
    x.columns = [c.strip() for c in x.columns]
    x = of_day(x, "Index Date", day)
    n = lambda c: pd.to_numeric(x[c], errors="coerce").astype("float32")
    return pd.DataFrame({"sym": x["Index Name"].astype(str).str.strip(), "o": n("Open Index Value"), "h": n("High Index Value"),
                         "l": n("Low Index Value"), "c": n("Closing Index Value")}).dropna(subset=["c"]).reset_index(drop=True)


def options(raw: bytes, day: dt.date) -> pd.DataFrame:
    """The stock options of NSE's F&O file that traded, with their closing prices."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    x = pd.read_csv(z.open(z.namelist()[0]), low_memory=False)
    x = of_day(x, "TradDt", day)
    x = x[(x.FinInstrmTp == "STO") & (x.TtlTradgVol > 0)]
    x = x[(x.StrkPric / x.UndrlygPric - 1).abs() < .15]
    return pd.DataFrame({"sym": x.TckrSymb, "exp": x.XpryDt.astype(str).str[:10], "k": x.StrkPric.astype("float32"), "side": x.OptnTp,
                         "c": x.ClsPric.astype("float32"), "v": x.TtlTradgVol.astype("float32"), "und": x.UndrlygPric.astype("float32"),
                         "lot": x.NewBrdLotQty.astype("float32")}).reset_index(drop=True)


def companies(listed: bytes | None, industry: bytes | None) -> dict:
    """{symbol: [name, industry or None]} of every listed company. Funds (gold, liquid, index) are not on NSE's company list."""
    if not listed:
        return {}
    x = pd.read_csv(io.BytesIO(listed), encoding_errors="replace")
    x.columns = [c.strip() for c in x.columns]
    ind = {}
    if industry:
        y = pd.read_csv(io.BytesIO(industry), encoding_errors="replace")
        ind = {str(s).strip(): str(i).strip() for s, i in zip(y.Symbol, y.Industry)}
    return {str(s).strip(): [str(n).strip(), ind.get(str(s).strip())] for s, n in zip(x.SYMBOL, x["NAME OF COMPANY"])}


def url(kind: str, d: dt.date) -> str:
    if kind == "cm":
        return f"{SITE}/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"
    if kind == "ix":
        return f"{SITE}/content/indices/ind_close_all_{d:%d%m%Y}.csv"
    from .bhav import url_for
    return url_for(d)


PARSE = {"cm": shares, "ix": indices, "opt": options}


def have(data_dir, kind: str) -> dict:
    """month -> the days of it on disk."""
    return read_json(folder(data_dir) / kind / "days.json", {}) or {}


def update(data_dir, now: dt.datetime | None = None, log=print, should_stop=lambda: False, get=fetch) -> dict:
    """Every missing day of every kind, oldest month first, a month written as soon as it is complete. A day NSE has no file
    for is remembered as a holiday once it is four days old."""
    c, now = cfg(), now or dt.datetime.now(IST)
    from .histwin import swing_since
    today = now.date()
    out, err = {}, None
    for kind in ("cm", "ix", "opt"):
        first = swing_since() if kind != "opt" else dt.date.fromisoformat(c["options_from"])
        d0 = folder(data_dir) / kind
        got, none = have(data_dir, kind), set(read_json(d0 / "none.json", []) or [])
        known = {x for v in got.values() for x in v} | none
        want = [first + dt.timedelta(i) for i in range((today - first).days + 1)]
        want = [d for d in want if d.weekday() < 5 and d.isoformat() not in known]
        months: dict = {}
        for d in want:
            months.setdefault(d.isoformat()[:7], []).append(d)
        new = 0
        for m, ds in sorted(months.items()):
            if should_stop():
                break

            def one(d):
                try:
                    raw = get(url(kind, d))
                    time.sleep(float(c.get("pace_s", 0.2)))
                    return d, (PARSE[kind](raw, d) if raw else None), None
                except Exception as e:
                    return d, None, str(e)[:140]
            with ThreadPoolExecutor(3) as p:
                rows = list(p.map(one, ds))
            frames = [x.assign(day=d.isoformat()) for d, x, e in rows if x is not None and len(x)]
            err = next((f"{d}: {e}" for d, _, e in rows if e), err)
            none |= {d.isoformat() for d, x, e in rows if (x is None or not len(x)) and e is None and (today - d).days >= 4}
            if frames:
                f = d0 / f"{m}.parquet"
                old = [pd.read_parquet(f)] if f.exists() else []
                d0.mkdir(parents=True, exist_ok=True)
                tmp = f.with_suffix(".tmp")
                pd.concat(old + frames, ignore_index=True).to_parquet(tmp, index=False, compression="zstd")
                tmp.replace(f)
                got[m] = sorted(set(got.get(m) or []) | {x.day.iloc[0] for x in frames})
                write_json(d0 / "days.json", got)
                new += len(frames)
            write_json(d0 / "none.json", sorted(none))
            if len(months) > 3:
                log(f"daily files ({ {'cm': 'shares', 'ix': 'indices', 'opt': 'stock options'}[kind]}): {m} ready, {sum(len(v) for v in got.values())} of "
                    f"{sum(len(v) for v in got.values()) + sum(len(v) for k, v in months.items() if k > m)} days")
        out[kind] = {"days": sum(len(v) for v in got.values()), "new": new, "last": max((x for v in got.values() for x in v), default=None)}
    f = folder(data_dir) / "names.json"
    if not f.exists() or time.time() - f.stat().st_mtime > 7 * 86400:
        try:
            nm = companies(get(f"{SITE}/content/equities/EQUITY_L.csv"), get(f"{SITE}/content/indices/ind_niftytotalmarket_list.csv"))
            if len(nm) > 1000:
                write_json(f, nm)
        except Exception as e:
            err = err or f"company list: {str(e)[:100]}"
    out["error"] = err
    return out


def read(data_dir, kind: str, since: str | None = None, syms=None) -> pd.DataFrame:
    fs = sorted((folder(data_dir) / kind).glob("????-??.parquet"))
    if since:
        fs = [f for f in fs if f.stem >= since[:7]]
    flt = [("sym", "in", sorted(syms))] if syms is not None else None
    x = [pd.read_parquet(f, filters=flt) for f in fs]
    if not x:
        return pd.DataFrame()
    x = pd.concat(x, ignore_index=True).drop_duplicates(["sym", "day"] if kind != "opt" else None)
    if since:
        x = x[x.day >= since]
    return x.sort_values(["sym", "day"]).reset_index(drop=True)


# ---------------------------------------------------------------- candles
def known_steps(data_dir) -> dict:
    """{(share, ex-date): what the price is multiplied by} from the app's own list of splits and bonuses (live/corpact.py)."""
    out: dict = {}
    for r in (read_json(Path(data_dir) / "corp_actions.json", {}) or {}).get("rows") or []:
        if r.get("factor") and r.get("ex_date") and r["factor"] != 1:
            k = (r["sym"], r["ex_date"])
            out[k] = out.get(k, 1) * float(r["factor"])
    return out


def adjust(P: pd.DataFrame, known: dict | None = None) -> pd.DataFrame:
    """Splits, bonuses and demergers out of the prices. A share cannot open 22% lower or 45% higher than it closed (circuits, and
    F&O shares did so only on such days in five years): the step nearest to the jump is taken out of all earlier days. A smaller
    step (a 1:4 bonus) is taken only when the app's list names it and the open shows it."""
    lc = P.groupby("sym", sort=False).c.shift()
    r = (P.o / lc).to_numpy(dtype=float)
    f = np.ones(len(P))
    j = np.flatnonzero(((r < .78) | (r > 1.45)) & (lc.to_numpy(dtype=float) > 1))
    if len(j):
        q = r[j]
        near = STEPS[np.abs(np.log(q[:, None] / STEPS[None])).argmin(1)]
        f[j] = np.where((q < 1) & (np.abs(np.log(q / near)) < .12), near, q)
    if known:
        day, sym = P.day.to_numpy(), P.sym.to_numpy()
        for i in np.flatnonzero((day >= min(d for _, d in known)) & (f == 1)):
            q = known.get((sym[i], day[i]))
            if q and r[i] > 0 and abs(np.log(r[i] / q)) < .1:
                f[i] = q
    P = P.assign(step=f)
    k = P.groupby("sym", sort=False).step.transform(lambda x: x[::-1].cumprod()[::-1].shift(-1).fillna(1))
    for c in ("o", "h", "l", "c"):
        P[c] = P[c] * k
    P["v"], P["dq"] = P.v / k, P.dq / k
    return P.drop(columns="step")


# ---------------------------------------------------------------- the facts of one share
def ema(x: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(x).ewm(span=n, adjust=False, min_periods=n).mean().to_numpy()


def _mean(x, n):
    return pd.Series(x).rolling(n).mean().to_numpy()


def rsi_day(c: np.ndarray, k: int = 14) -> np.ndarray:
    d = np.diff(c, prepend=np.nan)
    e = lambda y: pd.Series(y).ewm(alpha=1 / k, min_periods=k, adjust=False).mean().to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        return 100 - 100 / (1 + e(np.where(np.isnan(d), np.nan, np.clip(d, 0, None))) / e(np.where(np.isnan(d), np.nan, np.clip(-d, 0, None))))


def rsi_closes(C: np.ndarray, k: int = 14) -> float | None:
    """Wilder's RSI on closes, the last one being the candle still running."""
    if len(C) <= k + 1:
        return None
    d = np.diff(C)
    u, w = np.clip(d, 0, None), np.clip(-d, 0, None)
    a, b = u[:k].mean(), w[:k].mean()
    for i in range(k, len(d)):
        a, b = (a * (k - 1) + u[i]) / k, (b * (k - 1) + w[i]) / k
    return 100.0 if b == 0 else float(100 - 100 / (1 + a / b))


def candles(x: dict, key: np.ndarray) -> dict:
    """The day candles put together by week or month; the last one is still running."""
    new = np.r_[True, key[1:] != key[:-1]]
    a = np.flatnonzero(new)
    z = np.r_[a[1:], len(key)]
    return {"o": x["o"][a], "c": x["c"][z - 1], "h": np.maximum.reduceat(x["h"], a), "l": np.minimum.reduceat(x["l"], a)}


def heikin(w: dict) -> int:
    """+1 when the running Heikin Ashi candle is green, -1 when it is red."""
    hc = (w["o"] + w["h"] + w["l"] + w["c"]) / 4
    ho = (w["o"][0] + w["c"][0]) / 2
    for i in range(1, len(hc)):
        ho = (ho + hc[i - 1]) / 2
    return int(np.sign(hc[-1] - ho))


def facts(x: dict) -> dict | None:
    """x: one share's adjusted candles as arrays o h l c v dq tv and its days. Every fact is as of the last candle."""
    c, h, l, o, v, dq = (np.asarray(x[k], dtype=float) for k in ("c", "h", "l", "o", "v", "dq"))
    n = len(c)
    if n < 60 or not c[-1] > 0:
        return None
    A = {"o": o, "h": h, "l": l, "c": c}
    at = lambda s, k=0: (float(s[-1 - k]) if len(s) > k and np.isfinite(s[-1 - k]) else None)
    back = lambda k: float(c[-1] / c[-1 - k] - 1) if n > k else None
    f = {"n": n, "open": at(o), "high": at(h), "low": at(l), "close": at(c), "prev_close": at(c, 1), "value_cr": float(np.nanmedian(x["tv"][-20:]) / 100)}
    a44, e21 = _mean(c, 44), ema(c, 21)
    f.update(avg44=at(a44), avg44_5=at(a44, 5), avg44_15=at(a44, 15), avg50=at(_mean(c, 50)), avg200=at(_mean(c, 200)), ema21=at(e21),
             band55=at(ema(h, 55)))
    r = rsi_day(c)
    f.update(rsi=at(r), rsi_1=at(r, 1), rsi_min5=float(np.nanmin(r[-5:])) if np.isfinite(r[-5:]).any() else None)
    m = ema(c, 12) - ema(c, 26)
    s = m - pd.Series(m).ewm(span=9, adjust=False).mean().to_numpy()
    f.update(macd_side=float(np.sign(at(s) or 0)), macd_side_1=float(np.sign(at(s, 1) or 0)))
    d = pd.to_datetime(pd.Series(x["day"]))
    for tag, key in (("week", d.dt.strftime("%G-%V").to_numpy()), ("month", d.dt.strftime("%Y-%m").to_numpy())):
        w = candles(A, key)
        f[f"rsi_{tag}"] = rsi_closes(w["c"])
        if tag == "week":
            f["ha_week"] = heikin(w)
        if len(w["c"]) >= 14:
            lo, hi = w["l"][-14:].min(), w["h"][-14:].max()
            f[f"stoch_{tag}"] = float(100 * (c[-1] - lo) / (hi - lo)) if hi > lo else None
        f[f"avg10_{tag}"] = float(w["c"][-10:].mean()) if len(w["c"]) >= 10 else None
    prior = lambda y, k, fn: float(fn(y[-1 - k:-1])) if n > min(k, 200) else None
    f.update(high250=prior(h, 250, np.max), low250=prior(l, 250, np.min), high20=prior(h, 20, np.max), low20=prior(l, 20, np.min),
             high_all=float(h[:-1].max()), years=round((d.iloc[-1] - d.iloc[0]).days / 365.25, 1))
    f["near_high"] = c[-1] / f["high250"] if f["high250"] else None
    for k in (1, 5, 20, 60, 120, 250):
        f[f"r{k}"] = back(k)
    f["mom12"] = float(c[-21] / c[-251] - 1) if n > 250 else None
    f["mom6"] = float(c[-21] / c[-121] - 1) if n > 120 else None
    pv = v[-21:-1].mean() if n > 20 else 0
    f["vol_x"] = float(v[-1] / pv) if pv > 0 and v[-1] > 0 else None
    with np.errstate(divide="ignore", invalid="ignore"):
        share = np.where(v > 0, dq / v, np.nan)
    f["deliv"] = at(share)
    good = np.isfinite(dq) & (dq > 0)
    if good[-60:].sum() >= 30:
        last = np.flatnonzero(good)[-1]                              # today's delivery is out only in the evening
        pd_ = dq[last - 20:last].mean() if last >= 20 else 0
        f["deliv_x"] = float(dq[last] / pd_) if last == n - 1 and pd_ > 0 else None
        y = share[:last + 1]
        f["deliv20"] = float(np.nanmean(y[-20:]))
        old = np.nanmean(y[-80:-60]) if len(y) >= 80 and np.isfinite(y[-80:-60]).any() else np.nan
        f["deliv_trend"] = float(f["deliv20"] / old) if old > 0 else None
    pc = np.r_[np.nan, c[:-1]]
    tr = np.fmax(h, pc) - np.fmin(l, pc)
    f["day_range"] = float(np.nanmean(tr[-14:]) / c[-1])
    f["pos"] = float((c[-1] - l[-1]) / (h[-1] - l[-1])) if h[-1] > l[-1] else None
    if n > 60:
        width = lambda a, b: float(h[a:b].max() / l[a:b].min() - 1)
        f.update(width10=width(-10, None), width20=width(-30, -10), width40=width(-60, -30))
    return f


def holds(f: dict, conds: list) -> bool:
    """Do all conditions hold? [fact, op, fact or number] or [fact, op, fact, times]. An unknown fact is a no."""
    for c in conds:
        a, op, b = c[0], c[1], c[2]
        y = f.get(b) if isinstance(b, str) else b
        x = f.get(a)
        if x is None or y is None or not OPS[op](x, y * (c[3] if len(c) > 3 else 1)):
            return False
    return True


def table(P: pd.DataFrame, c: dict | None = None, least: int = 60) -> pd.DataFrame:
    """The facts of every share in P (adjusted candles), one row a share, with the setups that stand today."""
    c = c or cfg()
    out = []
    for s, g in P.groupby("sym", sort=False):
        if len(g) < least:
            continue
        f = facts({k: g[k].to_numpy() for k in ("o", "h", "l", "c", "v", "dq", "tv", "day")})
        if f:
            out.append({"sym": s, "day": g.day.iloc[-1], **f, "setups": [q["id"] for q in c["setups"] if holds(f, q["when"])]})
    return pd.DataFrame(out)


def score(T: pd.DataFrame, names: list) -> pd.Series:
    """0-100: a share's place among the others in T, by the sum of its places in each of the named facts (unknown = middle)."""
    s = sum(pd.to_numeric(T[k], errors="coerce").rank(pct=True).fillna(.5) for k in names)
    return (s.rank(pct=True) * 100).round(1)


# ---------------------------------------------------------------- words
def words(f: dict) -> str:
    """What is going on in this share, in one line."""
    c, a50, a200 = f["close"], f.get("avg50"), f.get("avg200")
    if a50 and a200:
        t = ("Rising: above its 50 and 200 day averages" if c > a50 > a200 else "Falling: below its 50 and 200 day averages" if c < a50 < a200
             else "Turning up: back above its 50 day average" if c > a50 else "Losing strength: below its 50 day average")
    else:
        t = "Short history"
    p = [t]
    if f.get("near_high"):
        g = (1 - f["near_high"]) * 100
        p.append("above its old 52-week high" if g <= 0 else "just under its 52-week high" if g < 1 else f"{g:.0f}% below its 52-week high")
    w, m = f.get("rsi_week"), f.get("rsi_month")
    if w and m:
        p.append("week and month strong" if w > 60 and m > 60 else "week and month weak" if w < 40 and m < 40 else
                 "month strong, week resting" if m > 60 else "month weak, week recovering" if m < 40 and w > 50 else "week and month in the middle")
    if (f.get("vol_x") or 0) >= 2:
        p.append(f"{f['vol_x']:.1f}x its usual volume")
    if f.get("deliv_trend"):
        if f["deliv_trend"] >= 1.15:
            p.append("more of it taken home than three months ago")
        elif f["deliv_trend"] <= .85:
            p.append("less of it taken home than three months ago")
    return ", ".join(p) + "."


def round_row(r: dict) -> dict:
    out = {}
    for k, v in r.items():
        if isinstance(v, (float, np.floating)):
            out[k] = None if not np.isfinite(v) else round(float(v), 4 if abs(v) < 20 else 2)
        else:
            out[k] = v.item() if isinstance(v, np.generic) else v
    return out


# ---------------------------------------------------------------- market and sectors
def market(X: pd.DataFrame, T: pd.DataFrame) -> dict:
    """The indices, how many shares take part, and the long market cycle (the transcript's monthly rate of change)."""
    out = {"indices": []}
    for s, name in (("Nifty 50", "Nifty 50"), ("Nifty Bank", "Bank Nifty"), ("NIFTY Midcap 100", "Midcap 100"), ("NIFTY Smallcap 100", "Smallcap 100"),
                    ("Nifty Midcap 100", "Midcap 100"), ("Nifty Smallcap 100", "Smallcap 100")):
        g = X[X.sym == s]
        if len(g) < 60 or any(i["name"] == name for i in out["indices"]):
            continue
        c = g.c.to_numpy(dtype=float)
        a50, a200 = c[-50:].mean(), c[-200:].mean() if len(c) >= 200 else None
        M = g.groupby(g.day.str[:7]).c.last().to_numpy(dtype=float)
        k = 18 if "Nifty 50" == s else 20
        out["indices"].append(round_row({"name": name, "close": c[-1], "r1": c[-1] / c[-2] - 1, "r20": c[-1] / c[-21] - 1, "r60": c[-1] / c[-61] - 1 if len(c) > 60 else None,
                                         "above50": bool(c[-1] > a50), "above200": bool(a200 and c[-1] > a200), "from_high": c[-1] / g.h.to_numpy(dtype=float)[-250:].max() - 1,
                                         "roc": M[-1] / M[-1 - k] - 1 if len(M) > k else None, "roc_months": k}))
    v = X[X.sym == "India VIX"].c.to_numpy(dtype=float)
    if len(v):
        y = v[-250:]
        out["vix"] = {"now": round(float(v[-1]), 2), "place": round(100 * float((y <= v[-1]).mean()))}
    ok = T[T.avg200.notna()]
    if len(ok):
        out["breadth"] = {"n": len(ok), "above50": round(100 * float((ok.close > ok.avg50).mean())), "above200": round(100 * float((ok.close > ok.avg200).mean())),
                          "new_high": int((ok.high > ok.high250).sum()), "new_low": int((ok.low < ok.low250).sum())}
    return out


def sectors(T: pd.DataFrame, least: int = 4) -> list:
    out = []
    for s, g in T[T.sector.notna()].groupby("sector"):
        if len(g) < least:
            continue
        out.append({"sector": s, "n": len(g), "r5": g.r5.mean(), "r20": g.r20.mean(), "r60": g.r60.mean(), "r120": g.r120.mean(),
                    "above50": 100 * float((g.close > g.avg50).mean()), "near": 100 * float((g.near_high >= .95).mean()),
                    "score": g.score.mean(), "best": g.sort_values("score", ascending=False).sym.head(3).tolist()})
    out.sort(key=lambda x: -(x["r60"] if x["r60"] == x["r60"] else -9))
    return [{**round_row(x), "rank": i + 1} for i, x in enumerate(out)]


# ---------------------------------------------------------------- the frozen lists and their grade
def freeze(data_dir, day: str, T: pd.DataFrame, n: int):
    f = folder(data_dir) / "lists.json"
    d = read_json(f, {}) or {}
    if day not in d:
        t = T.sort_values("score", ascending=False)
        d[day] = {"best": t.sym.head(n).tolist(), "all": sorted(T.sym)}
        for old in sorted(d)[:-400]:
            d.pop(old)
        write_json(f, d)


def grade(data_dir, P: pd.DataFrame, holds_=(5, 10, 20)) -> dict:
    """Each frozen list against the average share of the same evening: bought at the next open, looked at after 5 / 10 / 20 sessions."""
    d = read_json(folder(data_dir) / "lists.json", {}) or {}
    if not d:
        return {"days": 0}
    days = sorted(P.day.unique())
    at = {x: i for i, x in enumerate(days)}
    O, C = (P[P.day >= min(d)].pivot_table(index="day", columns="sym", values=k) for k in ("o", "c"))
    rows = []
    for day, x in sorted(d.items()):
        i = at.get(day)
        if i is None or i + 1 >= len(days):
            continue
        for h in holds_:
            if i + h >= len(days):
                continue
            r = (C.loc[days[i + h]] / O.loc[days[i + 1]] - 1) * 100
            rows.append({"day": day, "h": h, "best": float(r.reindex(x["best"]).mean()), "all": float(r.reindex(x["all"]).mean())})
    out = {"days": len(d), "first": min(d)}
    for h in holds_:
        z = [r for r in rows if r["h"] == h]
        if z:
            e = np.array([r["best"] - r["all"] for r in z])
            out[str(h)] = {"n": len(z), "best": round(float(np.mean([r["best"] for r in z])), 2), "all": round(float(np.mean([r["all"] for r in z])), 2),
                           "ahead": round(float(e.mean()), 2), "days_ahead": round(100 * float((e > 0).mean()))}
    return out


# ---------------------------------------------------------------- the job
def members(data_dir) -> list:
    """The shares that have futures and options (the engine writes them; the options file knows them too)."""
    return read_json(folder(data_dir) / "fo.json", []) or []


def build(data_dir, log=print) -> dict:
    """data/swing/view.json (every share's analysis) and chart.parquet (their candles for the page)."""
    c = cfg()
    t0 = time.time()
    P = read(data_dir, "cm")
    if P.empty or P.day.nunique() < 120:
        return {"error": f"only {0 if P.empty else P.day.nunique()} days of candles so far"}
    day = P.day.max()
    now = P[P.day >= sorted(P.day.unique())[-20]].groupby("sym").tv.median()
    fo = set(members(data_dir))
    nm = read_json(folder(data_dir) / "names.json", {}) or {}
    keep = {s for s in now[now >= 100 * float(c["min_value_cr"])].index if s in nm or not nm} | fo      # companies only, no funds
    P = adjust(P[P.sym.isin(keep)].reset_index(drop=True), known_steps(data_dir))
    T = table(P, c)
    T = T[(T.day == day) & (T.close >= float(c["min_price"]))].reset_index(drop=True)
    T["name"], T["sector"] = T.sym.map(lambda s: (nm.get(s) or [None, None])[0]), T.sym.map(lambda s: (nm.get(s) or [None, None])[1])
    T["fo"] = T.sym.isin(fo)
    T["score"] = score(T, c["score"]["facts"])
    X = read(data_dir, "ix")
    sec = sectors(T)
    rank = {x["sector"]: x["rank"] for x in sec}
    rows = []
    for r in T.sort_values("score", ascending=False).to_dict("records"):
        rows.append({**round_row(r), "words": words(r), "sector_rank": rank.get(r["sector"])})
    freeze(data_dir, day, T, int(c["score"]["best"]))
    view = {"day": day, "built": time.time(), "secs": None, "shares": rows, "sectors": sec, "market": market(X, T), "grade": grade(data_dir, P),
            "days": int(P.day.nunique()), "first": P.day.min()}
    K = P[P.sym.isin(set(T.sym))]
    K = K[K.day >= sorted(K.day.unique())[-min(500, K.day.nunique())]]
    f = folder(data_dir) / "chart.parquet"
    K[["sym", "day", "o", "h", "l", "c", "v"]].to_parquet(f.with_suffix(".tmp"), index=False, compression="zstd", row_group_size=20000)
    f.with_suffix(".tmp").replace(f)
    view["secs"] = round(time.time() - t0, 1)
    write_json(folder(data_dir) / "view.json", view)
    log(f"every share's analysis for {day}: {len(rows)} shares in {view['secs']:.0f} s")
    return {"day": day, "shares": len(rows)}


def decide(data_dir, live: dict, day: str) -> dict:
    """The F&O shares' facts at the decision, with today's candle so far: live = {sym: [open, high, low, last, volume]}."""
    c = cfg()
    P = read(data_dir, "cm", syms=set(live))
    P = P[P.day < day]
    if P.empty:
        return {"error": "no daily candles yet"}
    last = P.day.max()
    add = pd.DataFrame([{"sym": s, "day": day, "o": x[0], "h": x[1], "l": x[2], "c": x[3], "v": x[4] or np.nan, "dq": np.nan, "tv": np.nan}
                        for s, x in live.items() if all(x[:4])])
    P = adjust(pd.concat([P, add], ignore_index=True).sort_values(["sym", "day"]).reset_index(drop=True), known_steps(data_dir))
    P["tv"] = P.groupby("sym", sort=False).tv.ffill()
    T = table(P, c)
    T = T[T.day == day].reset_index(drop=True)
    T["score"] = score(T, c["score"]["facts"])
    keep = ["sym", "close", "score", "setups", "r1", "r60", "near_high", "rsi", "rsi_week", "rsi_month", "avg44", "ema21"]
    return {"day": day, "candles_to": last, "shares": [{**round_row({k: r.get(k) for k in keep}), "words": words(r)} for r in T.to_dict("records")]}


def run(data_dir, log=print, should_stop=lambda: False, live: dict | None = None, day: str | None = None, files_only: bool = False) -> dict:
    """The job: the 15:18 facts when `live` is given, else the evening's files, analysis, lists and grades (files_only: just the files)."""
    if live:
        out = decide(data_dir, live, day)
        write_json(folder(data_dir) / "decide.json", out)
        return {k: v for k, v in out.items() if k != "shares"} | {"n": len(out.get("shares") or [])}
    got = update(data_dir, log=log, should_stop=should_stop)
    seen = read_json(folder(data_dir) / "view.json", {}) or {}
    out = {"files": got, "error": got.get("error")}
    stale = seen.get("day") != got["cm"]["last"] or seen.get("ix_day") != got["ix"]["last"] or seen.get("rules") != RULES.stat().st_mtime
    if got["cm"]["last"] and stale and not files_only and not should_stop():
        out["view"] = build(data_dir, log)
        v = read_json(folder(data_dir) / "view.json", {}) or {}
        if v.get("day"):
            v["rules"], v["ix_day"] = RULES.stat().st_mtime, got["ix"]["last"]
            write_json(folder(data_dir) / "view.json", v)
    return out
