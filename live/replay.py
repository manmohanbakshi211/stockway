"""2.76 Replay a past day (the idea copied from Tanu's rehearsal: a past market day through the whole live path).

A day the live scanner recorded (data/recordings/upstox_<day>_*.parquet) is played back through the same engine: the
same scanner, alerts, risk check, paper trades, test bench and trials, on a replay clock 5-30x faster than real time.
- Index and stock prices: the day's 1-minute candles (open, the two extremes, close inside each minute).
- Futures, options, VIX, Sensex: the minute snapshots; an option only in the recorded full chains: those chains.
- Full option chains (what the scanner asks the broker for): the recorded chains, never one from later on the clock.
- Headlines: the recorded news, as they were seen that day.
- Daily history and IV history: the copies the scanner had that morning (IV history cut before that day).
Nothing is fetched from a broker for the replayed day.

Kept apart like the simulator: source 'replay' (alerts, paper trades, bench, trials; cleared when the next replay
starts), its own recording folder (data/replay), no Telegram, no automatic AI notes, never a real order.
Honest limits: one price path per minute (not every tick); world markets and FII figures are today's; the models in use
were trained after that day, so a replay is a rehearsal of the system, not a fair test (the Lab's holdout is)."""
from __future__ import annotations

import collections
import datetime as dt
import gzip
import json
import threading
import time
import urllib.parse
from pathlib import Path

import numpy as np

from .clock import IST, Clock

STEP_S = 5.0                       # replay clock seconds per step
SPEEDS = (5, 10, 20, 30)
DEFAULT_SPEED = 10
PARTS = ("minutes", "bars", "chains")
MAX_WAIT_S = 8.0                   # a replay minute waits at most this long (real seconds) for one analysis pass
COLS = ("ltp", "vol", "oi", "iv", "bid", "ask", "tbq", "tsq", "cvd")
STORE_TABLES = ("alerts", "paper", "outcomes", "strat_trades", "plan_outcomes", "trial_alerts", "nextcandle",
                "candlecast", "line_touches", "mind_reads", "decisions")


def _rec_dir(data_dir) -> Path:
    return Path(data_dir) / "recordings"


def _part(data_dir, day: str, part: str) -> Path:
    return _rec_dir(data_dir) / f"upstox_{day}_{part}.parquet"


def _regular(day: dt.date) -> bool:
    from . import session as SESSION
    s = SESSION.session(day)
    return bool(s and s["kind"] == "regular" and s["open"].time() == dt.time(9, 15) and s["close"].time() == dt.time(15, 30))


def previous_session(day: dt.date) -> dt.date | None:
    from . import session as SESSION
    d = day
    for _ in range(12):
        d -= dt.timedelta(days=1)
        if SESSION.session(d):
            return d
    return None


def speed_of(v) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return float(DEFAULT_SPEED)
    return float(min(SPEEDS, key=lambda s: abs(s - v)))


def days(data_dir, today: dt.date | None = None) -> list:
    """Recorded real-market days a replay can play: finished recordings (parquet) of regular sessions, newest first."""
    today = today or dt.datetime.now(IST).date()
    out = []
    for f in sorted(_rec_dir(data_dir).glob("upstox_*_minutes.parquet"), reverse=True):
        day = f.name[len("upstox_"):len("upstox_") + 10]
        try:
            d = dt.date.fromisoformat(day)
        except ValueError:
            continue
        ps = [_part(data_dir, day, p) for p in PARTS]
        if d > today or not all(p.exists() for p in ps) or not _regular(d):
            continue
        out.append({"day": day, "label": d.strftime("%a %d %b %Y"), "mb": round(sum(p.stat().st_size for p in ps) / 1e6, 1),
                    "news": _part(data_dir, day, "news").exists()})
    return out


def prepare_store(store, day: str, data_dir=None, log=print, keep=False) -> dict:
    """Before a replay: the last replay's rows go (alerts, paper trades, grades: source 'replay' only), and the day's
    morning copies are put in place: daily history as of that morning, IV history cut before that day.
    keep (3.96): the copy already holds the live record up to that minute under the replay's name (lab/tapeparts.py)."""
    gone = {}
    with store.lock:
        for t in () if keep else STORE_TABLES:
            try:
                gone[t] = store.db.execute(f"DELETE FROM {t} WHERE source='replay' OR source LIKE 'replay#%'").rowcount
            except Exception:
                pass
        store.db.commit()
    if hasattr(store, "paper_changed"):                  # 2.99: the store's cached paper rows are out of date
        store.paper_changed()
    daily = store.get(f"daily:upstox:{day}") or {}
    if daily:
        store.put(f"daily:replay:{day}", daily)
    hist = store.get("ivhist:upstox", {}) or {}
    store.put("ivhist:replay", {s: [r for r in rows if str(r[0]) < day] for s, rows in hist.items()})
    if data_dir is not None:                        # the last replay's own recording (data/replay), never the real ones
        for f in (Path(data_dir) / "replay" / "recordings").glob("replay_*"):
            try:
                f.unlink()
            except Exception:
                pass
    return {"cleared": gone, "daily": bool(daily)}


# ---------------------------------------------------------------- the recorded day in memory
class Recording:
    """One recorded day as arrays (a full day of ~3,400 instruments is about 100 MB)."""

    def __init__(self, data_dir, day: str, daily: dict | None = None, log=print, *, scan_replay=False):
        import pandas as pd
        self.scan_replay = scan_replay
        self.data_dir, self.day, self.log = Path(data_dir), day, log
        self.d = dt.date.fromisoformat(day)
        self.daily = daily or {}
        self.open_ts = dt.datetime.combine(self.d, dt.time(9, 15), IST).timestamp()
        self.close_ts = dt.datetime.combine(self.d, dt.time(15, 30), IST).timestamp()
        mcols = ["ts", "key", *COLS]
        try:                                                 # 3.77: days recorded since the trade-count column exists
            import pyarrow.parquet as _pq
            if "ntrd" in _pq.ParquetFile(_part(data_dir, day, "minutes")).schema.names:
                mcols.append("ntrd")
        except Exception:
            pass
        m = pd.read_parquet(_part(data_dir, day, "minutes"), columns=mcols)
        m = m[m["ltp"].notna() & (m["ltp"] > 0)].sort_values("ts", kind="stable").reset_index(drop=True)
        if "ntrd" in m.columns:
            self.has_trades_col = True
            self.m_ntrd = np.nan_to_num(m["ntrd"].to_numpy(np.float64))
        else:
            self.has_trades_col = False
            self.m_ntrd = None
        self.m_ts = m["ts"].to_numpy(np.int64)
        self.m_key = m["key"].to_numpy(object)
        self.m_val = m[list(COLS)].to_numpy(np.float64)
        self.m_by_key = dict(m.groupby("key", sort=False).indices)
        b = pd.read_parquet(_part(data_dir, day, "bars"))
        b = b.drop_duplicates(["sym", "t"], keep="last").sort_values(["sym", "t"])
        self.bars = {}
        for s, g in b.groupby("sym", sort=False):
            a = g[["t", "o", "h", "l", "c", "v"]].to_numpy(np.float64)
            a = a[(a[:, 0] >= self.open_ts) & (a[:, 0] < self.close_ts)]
            if len(a):
                self.bars[s] = a
        c = pd.read_parquet(_part(data_dir, day, "chains"))
        c = c[c["key"].notna()].sort_values("ts", kind="stable").reset_index(drop=True)
        c["expiry"] = c["expiry"].astype(str).str[:10]
        self.c = c
        self.c_ts = c["ts"].to_numpy(np.int64)
        self.c_by_key = dict(c.groupby("key", sort=False).indices)
        self.c_snaps = {}                                     # (sym, expiry) -> sorted snapshot times
        for (s, e), g in c.groupby(["sym", "expiry"], sort=False):
            self.c_snaps[(s, str(e))] = np.unique(g["ts"].to_numpy(np.int64))
        self.c_group = dict(c.groupby(["sym", "expiry", "ts"], sort=False).indices)
        self.news = []
        f = _part(data_dir, day, "news")
        if f.exists():
            try:
                n = pd.read_parquet(f).sort_values("seen")
                for r in n.itertuples(index=False):
                    self.news.append({"ts": float(r.ts), "seen": float(r.seen), "source": r.source, "title": r.title,
                                      "link": r.link, "syms": [x for x in str(r.syms or "").split(",") if x],
                                      "tone": int(r.tone or 0)})
            except Exception as e:
                log(f"Replay: recorded news not read ({e})")
        self.lots = {}
        f = _part(data_dir, day, "metrics")
        if f.exists():                                        # the lot sizes of that day (they change over time)
            try:
                x = pd.read_parquet(f).sort_values("ts").groupby("sym").first()
                for s, r in x.iterrows():
                    lot = (json.loads(r["data"]) or {}).get("lot")
                    if lot:
                        self.lots[s] = int(lot)
            except Exception as e:
                log(f"Replay: lot sizes of that day not read ({e})")
        self.prev = {}                                        # key -> (close, oi) at the end of the previous session
        self.prev_day = previous_session(self.d)
        if self.prev_day is not None and _part(data_dir, self.prev_day.isoformat(), "minutes").exists():
            try:
                y = pd.read_parquet(_part(data_dir, self.prev_day.isoformat(), "minutes"), columns=["ts", "key", "ltp", "oi"])
                y = y[y["ltp"] > 0].sort_values("ts").groupby("key").last()
                self.prev = {k: (float(r.ltp), (float(r.oi) if r.oi == r.oi and r.oi else None)) for k, r in y.iterrows()}
            except Exception as e:
                log(f"Replay: previous day's closes not read ({e})")
        self._hist_cache = {}
        # 3.77: the day's real order flow, rebuilt from the recording's per-minute cumulative volume and
        # buy-minus-sell volume (cvd). The live feed classifies every tick; a replay only sends a few price
        # points a minute, so its own tick split is not the day's order flow - the funnel's flow check and the
        # flow alerts read this instead (feed_state_flow). Trade counts are a stated fallback unless the
        # recording carries its own 'ntrd' column.
        self._i_vol = COLS.index("vol")
        self._i_cvd = COLS.index("cvd")
        self._flow_cache, self._rebuild_cache, self._flow_done = {}, {}, {}

    # ------------------------------------------------------------ prices at a time (never later)
    def bar_at(self, sym, ts):
        """The 1-minute candle recorded for the minute running at `ts` and the price inside it: open, then the extreme
        on the side away from the close, the other extreme, then the close (a quarter of the minute each).
        Returns (price, stage 0-3, bar), or None when no candle was recorded for that minute (the snapshots carry it)."""
        a = self.bars.get(sym)
        if a is None:
            return None
        minute = int(ts // 60) * 60
        i = int(np.searchsorted(a[:, 0], minute, side="left"))
        if i >= len(a) or a[i, 0] != minute:
            return None
        bar = a[i]
        stage = min(3, int((ts - minute) // 15))
        o, h, lo, c = (float(x) for x in bar[1:5])
        path = (o, lo, h, c) if c >= o else (o, h, lo, c)
        return path[stage], stage, bar

    def vwap_at(self, sym, ts) -> float | None:
        """3.69: the day's VWAP up to `ts` from the recorded 1-minute candles (typical price x volume), with the running
        minute counted up to its stage, the way the exchange's average traded price grows. The live feed sends it as
        'atp'; a replay never had it, so VWAP was missing and the technical funnel's must-pass VWAP check failed on
        every replayed alert (no five-account trade in a replay before 3.69). None without volume (an index)."""
        a = self.bars.get(sym)
        if a is None:
            return None
        cum = self.__dict__.setdefault("_vw", {}).get(sym)
        if cum is None:
            tp = (a[:, 2] + a[:, 3] + a[:, 4]) / 3
            v = np.nan_to_num(a[:, 5])
            cum = self._vw[sym] = (np.r_[0.0, np.cumsum(tp * v)], np.r_[0.0, np.cumsum(v)])
        minute = int(ts // 60) * 60
        i = int(np.searchsorted(a[:, 0], minute, side="left"))
        pv, vv = float(cum[0][min(i, len(a))]), float(cum[1][min(i, len(a))])
        if i < len(a) and a[i, 0] == minute:                  # the running minute, a quarter at a time
            frac = (min(3, int((ts - minute) // 15)) + 1) / 4
            o, h, lo, c = (float(x) for x in a[i, 1:5])
            path = (o, lo, h, c) if c >= o else (o, h, lo, c)
            seen = path[:int(frac * 4)]
            v = float(np.nan_to_num(a[i, 5])) * frac
            pv += (max(seen) + min(seen) + seen[-1]) / 3 * v
            vv += v
        return pv / vv if vv > 0 else None

    def fut_vwap_at(self, key, ts) -> float | None:
        """3.69: a futures contract's VWAP up to `ts` from its minute snapshots (price x the volume traded since the
        last one): an index's VWAP comes from its futures, as live."""
        idx = self.m_by_key.get(key)
        if idx is None or not len(idx):
            return None
        cum = self.__dict__.setdefault("_fvw", {}).get(key)
        if cum is None:
            ts_ = self.m_ts[idx]
            px = self.m_val[idx][:, COLS.index("ltp")]
            vol = np.nan_to_num(self.m_val[idx][:, COLS.index("vol")])
            dv = np.clip(np.diff(np.r_[vol[0], vol]), 0, None)
            ok = ts_ >= self.open_ts
            pv, vv = np.cumsum(np.where(ok, px * dv, 0.0)), np.cumsum(np.where(ok, dv, 0.0))
            cum = self._fvw[key] = (ts_, pv, vv)
        j = int(np.searchsorted(cum[0], ts, side="right")) - 1
        if j < 0 or cum[2][j] <= 0:
            return None
        return float(cum[1][j] / cum[2][j])

    def path_vol(self, key, bar, stage):
        """The day's volume inside the minute: the snapshot at the minute's start plus the candle's volume so far."""
        r = self.row_at(key, bar[0])
        base = (r or {}).get("vol")
        if base is None:
            return None
        return float(base + (bar[5] if bar[5] == bar[5] else 0) * (stage + 1) / 4)

    def row_at(self, key, ts):
        """The latest minute snapshot of `key` at or before `ts` (a dict of COLS), else the latest chain row."""
        idx = self.m_by_key.get(key)
        if idx is not None and len(idx):
            j = int(np.searchsorted(self.m_ts[idx], ts, side="right")) - 1
            if j >= 0:
                p = idx[j]
                return {c: _f(v) for c, v in zip(COLS, self.m_val[p])} | {"ts": int(self.m_ts[p])}
        idx = self.c_by_key.get(key)
        if idx is not None and len(idx):
            j = int(np.searchsorted(self.c_ts[idx], ts, side="right")) - 1
            if j >= 0:
                r = self.c.iloc[int(idx[j])]
                return {"ltp": _f(r["ltp"]), "vol": _f(r["vol"]), "oi": _f(r["oi"]), "iv": _f(r["iv"]), "bid": _f(r["bid"]),
                        "ask": _f(r["ask"]), "delta": _f(r["delta"]), "ts": int(r["ts"])}
        return None

    def flow_at(self, minute: int, keys) -> dict:
        """3.77: the day's real order flow for a completed minute, from the recording's per-minute cumulative volume
        and buy-minus-sell volume. Called on the clock entering `minute`: for each key in `keys` that traded, the
        minute's own split -> (label, buy_vol, sell_vol, trades, approx): the volume bought and sold in the minute
        just completed (buy - sell = the change in the day's cvd, from two consecutive minute snapshots), the
        recorded trade count when the recording carries one ('ntrd') else the stated fallback - one per minute that
        traded: the volume is the recording's, the count is not - and `approx` True on such days (the flow reads as
        'approximate'). A completed minute is fed at most once, per key (a cursor), so the engine's flow never
        double-counts. Replay only - live's flow comes from its own classified ticks."""
        out = {}
        for k in keys:
            a = self._flow_cache.get(k)
            if a is None:
                idx = self.m_by_key.get(k)
                if idx is None or len(idx) < 2:
                    continue
                ts = self.m_ts[idx]
                vol = np.nan_to_num(self.m_val[idx][:, self._i_vol])
                cvd = np.nan_to_num(self.m_val[idx][:, self._i_cvd])
                dv = np.diff(np.concatenate(([np.nan], vol)))       # the first snapshot has no previous one: unknown
                dc = np.diff(np.concatenate(([0.0], cvd)))
                buy, sell = (dv + dc) / 2.0, (dv - dc) / 2.0       # buy - sell = the cvd change
                nt = np.zeros_like(dv)
                if self.m_ntrd is not None:
                    nt = np.diff(np.concatenate(([0.0], np.nan_to_num(self.m_ntrd[idx]))))   # cumulative -> the minute's own
                # 3.77: an app restart in the middle of the day resets cvd and ntrd to 0 (and the cumulative volume can
                # step back): that minute's split is UNKNOWN - feeding it would turn into a one-minute buy / sell burst
                # far larger than the minute's volume (the live engine had an EMPTY flow right after its own restart).
                # Unknown: no previous snapshot, the volume did not advance, |dc| > dv (a tiny tolerance), or a
                # negative trade-count step. A known minute always has 0 <= buy, sell and buy + sell = dv.
                eps = 1e-6
                known = (dv > 0) & (buy >= -eps) & (sell >= -eps) & (nt >= 0) & ~np.isnan(dv)
                if self.scan_replay:
                    # A cumulative change across a hole cannot be attributed to one minute.
                    known[1:] &= np.diff(ts) == 60
                buy = np.clip(buy, 0, None)
                sell = np.clip(sell, 0, None)
                if self.m_ntrd is None:
                    nt = known.astype(float)                        # the stated fallback: the minutes that traded
                else:
                    nt = np.where(known, nt, 0.0)
                a = self._flow_cache[k] = {"ts": ts, "buy": buy, "sell": sell, "n": nt, "known": known,
                                           "approx": self.m_ntrd is None}
            j = int(np.searchsorted(a["ts"], minute, side="right")) - 1
            if j < 0 or j <= self._flow_done.get(k, -1):
                continue                                               # already fed (or none recorded by then)
            self._flow_done[k] = j
            if not a["known"][j]:
                continue                                               # an unknown minute (a restart reset): nothing is fed for it
            out[k] = (int(a["ts"][j]) - 60, float(a["buy"][j]), float(a["sell"][j]), int(a["n"][j]), a["approx"])
        return out

    def cp(self, key, sym=None):
        """The previous session's close: the daily history of that morning (indices, stocks), else the previous
        recorded day's last price (futures, options, VIX)."""
        if sym and sym in self.daily:
            c = ((self.daily.get(sym) or {}).get("prev") or {}).get("c")
            if c:
                return float(c)
        p = self.prev.get(key)
        if p:
            return p[0]
        if key.endswith("India VIX"):
            closes = (self.daily.get("_vix") or {}).get("closes") or []
            return float(closes[-1]) if closes else None
        return None

    def chain(self, sym, expiry: str, ts):
        expiry = str(expiry)[:10]                       # 3.77: a caller may pass a date or its string
        snaps = self.c_snaps.get((sym, expiry))
        if snaps is not None:
            j = int(np.searchsorted(snaps, ts, side="right")) - 1
            if j >= 0:
                t = int(snaps[j])
                idx = self.c_group.get((sym, expiry, t))
                return t, ([] if idx is None else self.c.iloc[idx])
        r = self._rebuild_chain(sym, expiry, ts)         # 3.77: before the first recorded chain of the day, the
        if r is not None:                                # minute quotes carry ltp / bid / ask / oi / IV of the
            return int(ts), r                             # streamed options - a chain built from them, marked rebuilt
        return None, []

    def _rebuild_chain(self, sym, expiry: str, ts):
        """3.77: the chain the scanner asks for, from the minute quotes at or before `ts` (the instruments' strikes,
        expiry and side from the recorded chains and that day's instrument list). What the minute quotes hold is what
        they held: ltp, bid, ask, oi and the IV Upstox streamed (not every strike). One rebuild per (symbol, expiry,
        minute), kept. None when no option of the day's quotes matches."""
        import pandas as pd
        minute = int(ts // 60) * 60
        ck = (sym, str(expiry)[:10], minute)
        hit = self._rebuild_cache.get(ck)
        if hit is not None:
            return hit
        keys = [k for k, (s, e, st, sd) in self.opt_keys.items() if s == sym and str(e)[:10] == str(expiry)[:10]]
        rows = []
        for k in keys:
            idx = self.m_by_key.get(k)
            if idx is None or not len(idx):
                continue
            j = int(np.searchsorted(self.m_ts[idx], ts, side="right")) - 1
            if j < 0:
                continue
            p = idx[j]
            ltp, bid, ask, oi, iv = (float(x) for x in self.m_val[p, [COLS.index(c) for c in ("ltp", "bid", "ask", "oi", "iv")]])
            if ltp != ltp or ltp <= 0:
                continue
            s_, e_, st_, sd_ = self.opt_keys[k]
            iv = iv if iv == iv and iv > 0 else None
            iv = None if iv is None else (iv * 100 if iv < 3 else iv)        # as the recorded chains' iv: percent
            rows.append({"ts": minute, "sym": sym, "expiry": str(e_)[:10], "spot": None, "strike": st_, "side": sd_,
                         "key": k, "ltp": ltp, "bid": bid if bid == bid and bid > 0 else None,
                         "ask": ask if ask == ask and ask > 0 else None,
                         "oi": oi if oi == oi else None, "oi_chg": None, "vol": None,
                         "iv": iv, "delta": None, "rebuilt": 1})
        out = None
        if rows:
            out = pd.DataFrame(rows).sort_values("strike")
            sp = self.bar_at(sym, ts)          # the day's own 1-minute candle of the underlying (the spot)
            spot = sp[0] if sp else None
            if spot is not None:
                out["spot"] = spot
        self._rebuild_cache[ck] = out
        return out

    @property
    def opt_keys(self):
        """3.77: every option key the day knows -> (underlying symbol, expiry, strike, side): the recorded chains
        first, then that day's instrument list (keys the recorded chains never held)."""
        hit = getattr(self, "_opt_keys", None)
        if hit is None:
            hit = self._opt_keys = {}
            for r in self.c.drop_duplicates("key").itertuples(index=False):
                if r.key and r.sym and r.strike:
                    hit[str(r.key)] = (r.sym, r.expiry, float(r.strike), str(r.side))
            try:
                f = self._instruments_file()
                if f:
                    import gzip as _gz
                    from . import universe as _U
                    for r in json.load(_gz.open(f)):
                        if r.get("segment") != "NSE_FO" or r.get("instrument_type") not in ("CE", "PE"):
                            continue
                        sym = r.get("underlying_symbol")
                        e = _U._date(r["expiry"])
                        if not sym or e < self.d:
                            continue
                        k = str(r.get("instrument_key"))
                        if k and k not in hit:
                            hit[k] = (sym, e.isoformat(), float(r.get("strike_price") or 0), r["instrument_type"])
            except Exception:
                pass
        return hit

    def _instruments_file(self):
        d = self.data_dir / "instruments"
        fs = sorted(d.glob("NSE_*.json.gz"))
        if not fs:
            return None
        after = [f for f in fs if f.name[4:14] >= self.day]
        return after[0] if after else fs[-1]

    def history_bars(self, sym, frm: dt.date, to: dt.date) -> list:
        """Earlier recorded days' 1-minute candles of `sym` (from frm to `to`, before the replayed day)."""
        import pandas as pd
        out = []
        d = frm
        while d <= to and d < self.d:
            f = _part(self.data_dir, d.isoformat(), "bars")
            if f.exists():
                if d not in self._hist_cache:
                    try:
                        self._hist_cache[d] = pd.read_parquet(f).drop_duplicates(["sym", "t"], keep="last")
                    except Exception:
                        self._hist_cache[d] = None
                b = self._hist_cache[d]
                if b is not None:
                    o = dt.datetime.combine(d, dt.time(9, 15), IST).timestamp()
                    g = b[(b["sym"] == sym) & (b["t"] >= o) & (b["t"] < o + 375 * 60)].sort_values("t")
                    out += [[float(r.t), float(r.o), float(r.h), float(r.l), float(r.c), float(r.v or 0)] for r in g.itertuples()]
            d += dt.timedelta(days=1)
        return out


def _f(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if v != v else v


def universe_for(data_dir, rec: Recording, log=print):
    """That day's instruments: the instrument list nearest that day (this computer keeps the latest one), plus every
    contract the day's recorded chains hold that the list no longer has (expired since), with that day's lot sizes."""
    from . import universe as U
    d = Path(data_dir) / "instruments"
    fs = sorted(d.glob("NSE_*.json.gz"))
    if not fs:
        raise RuntimeError("No instrument list on this computer yet: start the live scanner once (it downloads it).")
    after = [f for f in fs if f.name[4:14] >= rec.day]
    pick = after[0] if after else fs[-1]
    uni = U.build(json.load(gzip.open(pick)), rec.d)
    added = 0
    for r in rec.c.drop_duplicates("key").itertuples(index=False):
        if r.key in uni.by_key or r.sym not in uni.underlyings:
            continue
        u = uni.underlyings[r.sym]
        try:
            e = dt.date.fromisoformat(str(r.expiry)[:10])
        except ValueError:
            continue
        o = U.Option(key=r.key, symbol=r.sym, kind=str(r.side), strike=float(r.strike), expiry=e, lot=U.contract_lot(r.sym, e, u.lot))
        u.chains.setdefault(e, {}).setdefault(o.strike, {})[o.kind] = o
        uni.by_key[o.key] = ("OPT", r.sym, o)
        added += 1
    for s, u in uni.underlyings.items():
        u.expiries = sorted(u.chains)
        lot = rec.lots.get(s)
        if lot and lot != u.lot:
            u.lot = lot
            for strikes in u.chains.values():
                for pair in strikes.values():
                    for o in pair.values():
                        o.lot = U.contract_lot(s, o.expiry, lot)
    log(f"Replay universe: {len(uni.indices)} indices, {len(uni.stocks)} stocks (list {pick.name[4:14]}, "
        f"{added} expired contracts added from the recorded chains)")
    return uni


# ---------------------------------------------------------------- clock, REST and feed
class ReplayClock(Clock):
    """The replayed day's time, moved forward only by the replay feed (5 seconds a step), so no minute is skipped."""

    def __init__(self, day: dt.date, speed: float = DEFAULT_SPEED, start: dt.time = dt.time(9, 15)):
        self.speed = float(speed)
        self.t = dt.datetime.combine(day, start, IST).timestamp()

    def now(self) -> dt.datetime:
        return dt.datetime.fromtimestamp(self.t, IST)

    def ts(self) -> float:
        return self.t

    def set(self, t: float):
        self.t = max(self.t, float(t))


class RecordingREST:
    """Same interface as UpstoxREST, answered from the recording at the replay clock's time (never later)."""

    def __init__(self, rec: Recording, clock: ReplayClock, uni):
        self.rec, self.clock, self.uni = rec, clock, uni
        self.limiter = None
        self.und = {u.key: s for s, u in uni.underlyings.items()}

    def profile(self):
        return {"user_name": f"Replay {self.rec.day}", "user_id": "REPLAY"}

    def quotes(self, keys):
        now, out = self.clock.ts(), {}
        for k in keys:
            sym = self.und.get(k)
            q = None
            b = self.rec.bar_at(sym, now) if sym else None
            if b:
                q = {"last_price": b[0], "volume": self.rec.path_vol(k, b[2], b[1]), "ohlc": {}, "oi": 0}
            if q is None:
                r = self.rec.row_at(k, now)
                if not r:
                    continue
                q = {"last_price": r["ltp"], "volume": r.get("vol"), "oi": r.get("oi"), "ohlc": {}}
            cp = self.rec.cp(k, sym)
            prev = self.rec.prev.get(k)
            q.update(instrument_token=k, prev_close_price=cp, previous_oi=(prev[1] if prev else None), average_price=None,
                     net_change=round(q["last_price"] - cp, 2) if cp else 0, last_trade_time=str(int(now * 1000)))
            out[k] = q
        return out

    def option_chain(self, underlying_key, expiry):
        sym = self.und.get(underlying_key)
        t, rows = self.rec.chain(sym, expiry.isoformat() if hasattr(expiry, "isoformat") else str(expiry), self.clock.ts())
        if t is None or len(rows) == 0:
            return []
        by = {}
        for r in rows.itertuples(index=False):
            by.setdefault(float(r.strike), {})[r.side] = r
        sp0 = rows["spot"].iloc[0] if "spot" in rows else None
        spot = float(sp0) if sp0 == sp0 and sp0 else None        # 3.77: a rebuilt early chain may not carry a spot yet
        out = []
        for k in sorted(by):
            row = {"expiry": str(expiry), "strike_price": k, "underlying_key": underlying_key, "underlying_spot_price": spot}
            for side, name in (("CE", "call_options"), ("PE", "put_options")):
                r = by[k].get(side)
                if r is None:
                    continue
                oi, ch = _f(r.oi), _f(r.oi_chg)
                prev = self.rec.prev.get(r.key)
                row[name] = {"instrument_key": r.key,
                             "market_data": {"ltp": _f(r.ltp), "volume": _f(r.vol), "oi": oi,
                                             "close_price": prev[0] if prev else None, "bid_price": _f(r.bid), "bid_qty": 0,
                                             "ask_price": _f(r.ask), "ask_qty": 0,
                                             "prev_oi": (oi - ch) if oi is not None and ch is not None else (prev[1] if prev else None)},
                             "option_greeks": {"vega": None, "theta": None, "gamma": None, "delta": _f(r.delta),
                                               "iv": _f(r.iv), "pop": None}}
            out.append(row)
        ce = sum(((r.get("call_options") or {}).get("market_data") or {}).get("oi") or 0 for r in out)
        pe = sum(((r.get("put_options") or {}).get("market_data") or {}).get("oi") or 0 for r in out)
        for r in out:
            r["pcr"] = round(pe / ce, 4) if ce else 0
        return out

    def daily_candles(self, key, days=40):
        """Only used when that morning's daily history was not saved: rebuilt from it where it exists."""
        sym = self.und.get(key)
        d = (self.rec.daily.get(sym) or {}) if sym else {}
        rows = d.get("d_ohlc") or []
        if not rows and key.endswith("India VIX"):
            closes = (self.rec.daily.get("_vix") or {}).get("closes") or []
            rows = [[None, c, c, c, c, 0] for c in closes]
        out = []
        for r in rows[-int(days):]:
            day = r[0] or ""
            out.append([f"{day}T00:00:00+05:30", r[1], r[2], r[3], r[4], r[5] if len(r) > 5 else 0, 0])
        return list(reversed(out))

    def get(self, path, params=None):
        """The historical candles the charts ask for: earlier recorded days, and the replayed day up to the clock."""
        p = [urllib.parse.unquote(x) for x in str(path).split("?")[0].split("/")]
        if "historical-candle" not in p:
            return {}
        if "intraday" in p:
            key = p[p.index("intraday") + 1]
            sym = self.und.get(key)
            a = self.rec.bars.get(sym) if sym else None
            if a is None:
                return {"candles": []}
            done = a[a[:, 0] + 60 <= self.clock.ts()]
            return {"candles": [[_iso(r[0]), r[1], r[2], r[3], r[4], r[5], 0] for r in done[::-1]]}
        i = p.index("historical-candle")
        key, to, frm = p[i + 1], p[-2], p[-1]
        sym = self.und.get(key)
        try:
            rows = self.rec.history_bars(sym, dt.date.fromisoformat(frm), dt.date.fromisoformat(to)) if sym else []
        except ValueError:
            rows = []
        return {"candles": [[_iso(r[0]), r[1], r[2], r[3], r[4], r[5], 0] for r in reversed(rows)]}


def _iso(t) -> str:
    return dt.datetime.fromtimestamp(float(t), IST).isoformat()


class RecordingFeed:
    """Same interface as UpstoxFeed / SimFeed. Each step moves the replay clock 5 seconds and sends what happened in
    them for the subscribed instruments; at every new minute it waits (at most 8 s) for one full analysis pass, so a
    slow computer slows the replay instead of skipping minutes."""

    def __init__(self, rec: Recording, clock: ReplayClock, uni, on_ticks, on_status=print, on_news=None, gate=None):
        self.rec, self.clock, self.on_ticks, self.on_status = rec, clock, on_ticks, on_status
        self.on_news, self.gate = on_news, gate
        self.und = {u.key: s for s, u in uni.underlyings.items() if s in rec.bars}
        self.fut_keys = {u.fut_key for u in uni.underlyings.values() if getattr(u, "fut_key", None)}   # 3.69: their VWAP
        self.subs = {"full": set(), "option_greeks": set(), "ltpc": set()}
        self.lock = threading.Lock()
        self.stop_flag = threading.Event()
        self.connected = False
        self.msgs = 0
        self.last_msg = 0.0
        self.thread = None
        self.done = False
        self.sent = {}                     # und key -> (minute, stage) last sent
        self.news_i = 0
        self.waits = 0
        self.end_ts = rec.close_ts + STEP_S
        # 3.88: a day recorded with Dhan as the main feed (3.85) had the strikes only Dhan streams live: the replay
        # feeds those recorded options too (the engine's strike-window recenter hands them over), so replay = live
        self.dhan_extra: set = set()
        try:
            from .feeds import dhan_cfg
            dc = dhan_cfg()
            self.dhan = "recorded" if dc.get("main") and rec.d.isoformat() >= str(dc.get("valid_from") or "9999") else None
        except Exception:
            self.dhan = None

    def start(self):
        self.stop_flag.clear()
        self.thread = threading.Thread(target=self._run, daemon=True, name="replay-feed")
        self.thread.start()

    def stop(self):
        self.stop_flag.set()

    def subscribe(self, keys, mode):
        with self.lock:
            for m in self.subs:
                self.subs[m].difference_update(keys)
            self.subs[mode].update(k for k in keys if k)

    def unsubscribe(self, keys):
        with self.lock:
            for m in self.subs:
                self.subs[m].difference_update(keys)

    def counts(self):
        return {m: len(v) for m, v in self.subs.items()}

    def set_dhan_extra(self, keys) -> int:
        """3.88: the recorded Dhan-only options are fed like the subscribed ones (only on a day recorded with Dhan)."""
        if not self.dhan:
            return 0
        with self.lock:
            self.dhan_extra = set(keys)
        return len(self.dhan_extra)

    def dhan_healthy(self, now=None) -> bool:
        return bool(self.dhan)

    def progress(self) -> float:
        span = self.rec.close_ts - self.rec.open_ts
        return round(max(0.0, min(1.0, (self.clock.ts() - self.rec.open_ts) / span)) * 100, 1)

    def ticks(self, t0: float, t1: float) -> list:
        """What the feed sends for the clock moving from t0 to t1 (t1 is the clock now)."""
        with self.lock:
            subs = set().union(*self.subs.values()) | self.dhan_extra
        out = []
        ltt = int(t1 * 1000)
        barred = set()
        for k in subs & self.und.keys():                       # index and stock prices from the 1-minute candles
            b = self.rec.bar_at(self.und[k], t1)
            if not b:
                continue
            barred.add(k)
            tag = (int(b[2][0]), b[1])
            if self.sent.get(k) == tag:
                continue
            self.sent[k] = tag
            t = {"key": k, "ltp": b[0], "ltt": ltt}
            v = self.rec.path_vol(k, b[2], b[1])
            if v is not None:
                t["vol"] = v
            vw = self.rec.vwap_at(self.und[k], t1)               # 3.69: the average traded price, as the live feed sends
            if vw:
                t["atp"] = round(vw, 2)
            out.append(t)
        lo, hi = np.searchsorted(self.rec.m_ts, [t0, t1], side="right")
        if hi > lo:                                            # minute snapshots that fell in this step
            keys, vals = self.rec.m_key[lo:hi], self.rec.m_val[lo:hi]
            for k, v in zip(keys, vals):
                if k not in subs:
                    continue
                t = {c: float(x) for c, x in zip(COLS, v) if x == x}     # plain floats, as the real feed sends
                if k in barred:                                # the candle path carries price and volume
                    t.pop("ltp", None), t.pop("vol", None), t.pop("bid", None), t.pop("ask", None)
                    if not t:
                        continue
                elif k in self.fut_keys:                       # 3.69: a futures contract's VWAP (indices use it)
                    fv = self.rec.fut_vwap_at(k, t1)
                    if fv:
                        t["atp"] = round(fv, 2)
                t["key"], t["ltt"] = k, ltt
                out.append(t)
        lo, hi = np.searchsorted(self.rec.c_ts, [t0, t1], side="right")
        if hi > lo:                                            # options only the full chains recorded
            part = self.rec.c.iloc[lo:hi]
            for r in part.itertuples(index=False):
                if r.key not in subs:
                    continue
                idx = self.rec.m_by_key.get(r.key)
                # An option added later in the session must not suppress an earlier chain quote.
                # Once minute quotes start, retain their priority (including ties in this batch).
                if idx is not None and (not self.rec.scan_replay or self.rec.m_ts[idx[0]] <= t1):
                    continue
                if _f(r.ltp):
                    t = {"key": r.key, "ltp": _f(r.ltp), "vol": _f(r.vol), "oi": _f(r.oi), "iv": _f(r.iv), "bid": _f(r.bid),
                         "ask": _f(r.ask), "delta": _f(r.delta), "ltt": ltt}
                    out.append({k: v for k, v in t.items() if v is not None})
        return out

    def news(self, t0: float, t1: float) -> list:
        out = []
        while self.news_i < len(self.rec.news) and self.rec.news[self.news_i]["seen"] <= t1:
            out.append(dict(self.rec.news[self.news_i]))
            self.news_i += 1
        return out

    def _wait_gate(self, n0):
        t = time.time()
        while not self.stop_flag.is_set() and time.time() - t < MAX_WAIT_S:
            try:
                if self.gate() > n0:
                    return
            except Exception:
                return
            self.waits += 1
            self.stop_flag.wait(0.05)

    def _deliver(self, t0, t1):
        self.clock.set(t1)
        ticks = self.ticks(t0, t1)
        if ticks:
            self.msgs += 1
            self.last_msg = time.time()
            self.on_ticks(ticks)
        ns = self.news(t0, t1)
        if ns and self.on_news:
            self.on_news(ns)

    def _run(self):
        self.connected = True
        self.on_status(f"Replay feed running: {self.rec.day} at {self.clock.speed:g}x")
        n0 = self.gate() if self.gate else 0
        last_min = int(self.clock.ts() // 60)
        while not self.stop_flag.is_set():
            t0 = self.clock.ts()
            if t0 >= self.end_ts:
                self.done = True
                self.stop_flag.wait(0.5)
                continue
            t1 = t0 + STEP_S
            if int(t1 // 60) != last_min and self.gate is not None:
                self._wait_gate(n0)
                n0 = self.gate()
            last_min = int(t1 // 60)
            try:
                self._deliver(t0, t1)
            except Exception as e:
                self.on_status(f"Replay step at {self.clock.now():%H:%M:%S} skipped: {e}")
            self.stop_flag.wait(STEP_S / max(0.1, self.clock.speed))
        self.connected = False


class ScanFeed(RecordingFeed):
    """Offline experiment. Each reconstructed OHLC point gets a complete, stationary scan.

    Send intervening quotes and news in their usual five-second batches. No wall-clock
    sleeps or competing price thread. Intraminute prices remain estimates, never real ticks.
    """

    def start(self):
        self.connected = True
        self.scans = 0
        self.on_status(f"Replay scan experiment: {self.rec.day}")

    def stop(self):
        super().stop()
        self.connected = False

    def advance(self):
        if self.stop_flag.is_set() or self.done:
            return False
        t = self.clock.ts()
        if not self.scans:
            self._deliver(t - 1, t)
        else:
            until = min(t + 15, self.rec.close_ts)
            while t < until:
                end = min(t + STEP_S, until)
                self._deliver(t, end)
                t = end
        self.done = self.clock.ts() >= self.rec.close_ts
        if not self.done:
            self.scans += 1
        return True


def session_part(data_dir, day: str) -> dict | None:
    """3.96: which part of the day this isolated worker replays (lab/tapeparts.py writes it), or None for a whole day."""
    try:
        return json.loads((Path(data_dir) / "session_tape" / day / "worker" / "part.json").read_text())
    except FileNotFoundError:
        return None


class Turns:
    """3.97, tick replay only. Live scans the closed 5-minute bar in its own thread for 2 to 8 seconds while prices come in, and
    notes in the recording when it began each stock ("bar:..." steps). Here the scan is a second thread too, but it works
    only when it is given the turn: one stock per note, with exactly the prices recorded before that note."""
    WAIT_S = 600

    def __init__(self, job, at: float):
        self.at, self.waits, self.done, self.free = at, None, False, False
        self._go, self._back = threading.Semaphore(0), threading.Semaphore(0)

        def run():
            self._go.acquire()
            try:
                job()
            finally:
                self.done, self.waits = True, None
                self._back.release()
        self.thread = threading.Thread(target=run, daemon=True, name="scan-worker")
        self.thread.start()

    def step(self, name: str):
        """The scan's own thread is about to look at this stock: wait for the turn."""
        if self.free:
            return
        self.waits = name
        self._back.release()
        self._go.acquire()

    def turn(self, name: str | None = None) -> bool:
        """The loop's thread: let the scan do one stock. A note about another stock than the one it waits for is no turn."""
        if self.done or (name is not None and name != self.waits):
            return False
        self._go.release()
        if not self._back.acquire(timeout=self.WAIT_S):
            raise RuntimeError("The bar scan does not come back")
        return True

    def finish(self):
        """Live's scan ended here: whatever is left is done now."""
        self.free = True
        self.turn()


class SessionFeed(ScanFeed):
    """Drive a lab worker from applied market batches and the recorded scanner boundaries only."""
    def __init__(self, *args, engine, **kwargs):
        super().__init__(*args, **kwargs)
        from . import tape
        self.e = engine
        self.books = {}
        folder = Path(engine.data_dir) / "session_tape" / self.rec.day / "worker"
        self.part = session_part(engine.data_dir, self.rec.day)   # 3.96: one part of a day the app was restarted on
        file = folder / "inputs.swz"
        if self.part and not file.exists():
            file = folder / "inputs.swp"                         # packed after an earlier replay (lab/tapepack.py)
        self.events = tape.records(file, cut=bool(self.part and self.part.get("cut")))
        times = folder / "pulse.json"
        self.pulse_times = set(json.loads(times.read_text())) if times.is_file() else None
        self.last_seq = 0
        self.waiting = []
        self.movers = None
        self.fills = self.steps = self.bars = self.stepping = False
        self.ahead, self.marks = collections.deque(), collections.Counter()
        first = next(self.events, None)
        if first is not None:
            self.ahead.append(first)
        self.resumes = bool(first is not None and first[2] == "begin" and first[3].get("resumes"))   # 3.96: see _day_so_far

    def _prefill(self, ts: float):
        """3.96: parts recorded before the tape kept the gap fill (3.94, 3.95): the minutes before the restart come from
        the day's own recording. As live: every instrument's minute history at once, then the candles one symbol after
        the other, the indices first, at the pace they came in."""
        from .gapfill import HIST_MIN
        cur = int(ts // 60) * 60
        lo, hi = np.searchsorted(self.rec.m_ts, [max(self.rec.open_ts, cur - HIST_MIN * 60), cur], side="left")
        rows = {}
        cols = [COLS.index(c) for c in ("ltp", "vol", "oi", "iv")]
        for t, k, v in zip(self.rec.m_ts[lo:hi].tolist(), self.rec.m_key[lo:hi], self.rec.m_val[lo:hi][:, cols].tolist()):
            rows.setdefault(k, []).append((int(t), *(_f(x) for x in v)))
        self.e.state.fill_hists(rows)
        und = self.e.uni.underlyings
        order = sorted(self.rec.bars, key=lambda s: (not getattr(und.get(s), "is_index", False), s))
        pace = float(self.part.get("fill_pace_s") or 2.2)            # measured: 1.4 to 3.7 s a symbol on 22 and 23 Dec
        self.waiting = [(ts + 2 + i * pace, s, self.rec.bars[s][self.rec.bars[s][:, 0] < cur].tolist(), cur)
                        for i, s in enumerate(order)][::-1]

    # ------------------------------------------------------------ 3.96: the prices that came in during one look
    def _more(self):
        """The events up to the next look (that look's own event is the last one)."""
        while not (self.ahead and self.ahead[-1][2] == "scan"):
            x = next(self.events, None)
            if x is None:
                return
            self.ahead.append(x)
            if x[2] == "step":
                self.marks[x[3]] += 1

    def has(self, name: str) -> bool:
        """Did live come to this step in the look the replay is in?"""
        if not self.steps:
            return False
        self._more()
        return self.marks[name] > 0

    def names(self) -> list:
        """The steps live still had ahead of it in this look, in order."""
        if not self.steps:
            return []
        self._more()
        return [x[3] for x in self.ahead if x[2] == "step"]

    def step(self, name: str):
        """The scanner is at this step: take in what live had received by then. A step live did not have changes nothing."""
        if self.stepping or not self.has(name):
            return
        self.stepping = True
        try:
            while self.ahead:
                x = self._pop()
                self._apply(*x)
                if x[2] == "step" and x[3] == name:
                    return
        finally:
            self.stepping = False

    def _pop(self):
        if not self.ahead:
            return next(self.events, None)
        x = self.ahead.popleft()
        if x[2] == "step":
            self.marks[x[3]] -= 1
        return x

    def advance(self):
        if self.stop_flag.is_set() or self.done:
            return False
        while (x := self._pop()) is not None:
            self._apply(*x)
            if x[2] == "scan":
                return True
        if self.part and not self.part.get("last"):          # this part ends where the app was closed, not at the bell
            self.done = True
            self.e.set_status("closed", "Recorded part replayed")
            return False
        raise ValueError("Recorded scan stream ended before the closing scan")

    def _apply(self, seq, ts, kind, data):
        from . import tape
        e = self.e
        if seq <= self.last_seq or kind not in tape.INPUT:
            raise ValueError("Invalid session event")
        if not self.last_seq and kind != "begin" and self.part and not self.part.get("first"):
            self._prefill(ts)
        while self.waiting and self.waiting[-1][0] <= ts:
            _, sym, rows, before = self.waiting.pop()
            e.state.fill_bars(sym, rows, before=before)
        self.last_seq = seq
        # Ordering comes from the state lock. The scanner time is the timestamp live used.
        self.clock.t = float(ts)
        if kind == "scan":
            self.market_open = (data["open"] if data is not None
                                else getattr(self.rec, "open_ts", 0) <= ts < self.rec.close_ts)
            self.done = data["ended"] if data is not None else ts >= self.rec.close_ts
            if not self.done:
                self.scans += 1
        elif kind == "applied":
            self.msgs += 1
            self.last_msg = time.time()
            self.on_ticks(data)
        elif kind == "greeks":
            e.state.set_greeks(data)
        elif kind == "baseline":
            e.state.set_baselines(data)
        elif kind == "filled":                           # what the gap fill put in after a restart, at the same moment
            for sym, rows in (data.get("bars") or {}).items():
                e.state.fill_bars(sym, rows)
            for key, rows in (data.get("hist") or {}).items():
                e.state.fill_hist(key, [tuple(r) for r in rows])
            if data.get("grades"):
                e.tracker.resume(data["grades"], e.und_key_of)
        elif kind == "begin":
            self.fills, self.steps, self.bars = (bool(data.get(k)) for k in ("fills", "steps", "bars"))
        elif kind == "daily":
            e.daily = data
            e.avg_vol = {s: d.get("avg_vol") for s, d in data.items() if isinstance(d, dict) and d.get("avg_vol")}
        elif kind == "chain":
            data["oi"] = {float(k): v for k, v in data["oi"].items()}
            e._cache_chain(data, dt.date.fromisoformat(data["expiry"]))
        elif kind == "depth":
            sym, levels, side, rows = data
            book = self.books.setdefault((sym, levels), {"bid": [], "ask": []})
            book[side], book["ts"] = rows, ts
        elif kind == "fast":
            e._fast_exits(self.clock.now())
        elif kind == "initial_news":
            e.news.items = [{"link": "", **n} for n in data]
        elif kind == "news":                             # the recording keeps no links; a news alert needs the field
            self.on_news([{"link": "", **n} for n in data])
        elif kind == "step":
            if str(data).startswith("bar:"):
                e._scan_turn(data)
        elif kind == "outside":                          # 3.97: a world move or a filing: live got it from outside the feed
            if e.running:
                e._emit_safe(data, self.clock.now(), e.cfg()["live"])
        elif kind == "context":
            if data.get("corr"):                         # 3.96: how Nifty moved with each world market (the alerts' global fact)
                e.world.corr = data["corr"]
            if "calendar" in data:                       # 3.98: the three facts of tape.OUTSIDE
                e.world.calendar = data["calendar"]
            if "movers" in data:
                self.movers = data["movers"]
            if "events" in data and getattr(e, "events", None) is not None:
                with e.events.lock:
                    e.events.items = data["events"]
                e.events._cache.clear()
            if "opening_volume" in data and getattr(getattr(e, "books", None), "openvol", None) is not None:
                e.books.openvol.base = data["opening_volume"]        # 3.99
            if "world" in data:
                e.world.rows = data["world"]
                if e.gift:
                    e.gift.row = data.get("gift")
            for field, value in data.get("nse", {}).items():
                if field in tape.CONTEXT:
                    setattr(e.context, field, value)

    def index_depth(self) -> dict:
        """3.98: the index futures' 200-level books as live's DepthFeed.view gives them (nothing older than 30 s)."""
        from .dhandepth import stats
        out = {}
        for sym in ("NIFTY", "BANKNIFTY"):
            b = self.books.get((sym, 200))
            if b:
                out[sym] = stats(b["bid"], b["ask"]) if self.clock.ts() - b["ts"] <= 30 else None
        return out

    def book_fact(self, sym):
        from .book import cfg
        from .dhandepth import stats
        for levels in (200, 20):
            b = self.books.get((sym, levels))
            if b and 0 <= self.clock.ts() - b["ts"] <= cfg()["fresh_s"]:
                v = stats(b["bid"], b["ask"])
                if v:
                    return dict(v, levels=levels, age_s=round(self.clock.ts() - b["ts"], 1))
