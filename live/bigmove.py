"""Big move ahead, live (3.31, shadow): the chance that a symbol's at-the-money option moves 20% either way in the next
hour, for every alert, from the same facts the Lab model learned on (lab/bigmove.py derive / market).

Shadow: the reading is recorded on the alert (data.bigmove) and read only by the paper account best_buy_bm (Best buy
that skips alerts in the bottom third). Nothing the user sees or trades elsewhere changes. A missing model, a missing
chain or too few bars give no reading (never an error).
"""
from __future__ import annotations

import datetime as dt
import math
import statistics
import time

import numpy as np
import pandas as pd

from lab import bigmove as B

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _spot_series(rows: list, day: dt.date) -> np.ndarray | None:
    """Closes by minute from 09:15 (index 0) up to the last bar, gaps carried forward."""
    t0 = dt.datetime.combine(day, dt.time(9, 15), tzinfo=IST).timestamp()
    xs = {}
    for r in rows or []:
        try:
            ts = float(r[0])
            ts = ts * 60 if ts < 1e8 else ts
            m = int((ts - t0) // 60)
            if 0 <= m < 375 and r[4]:
                xs[m] = float(r[4])
        except (TypeError, ValueError, IndexError):
            continue
    if not xs:
        return None
    last = max(xs)
    s = pd.Series(np.nan, index=range(last + 1))
    for m, v in xs.items():
        s[m] = v
    return s.ffill().bfill().to_numpy()


def raw_at(spot: np.ndarray, t: int) -> dict:
    """The same raw facts as lab/bigmove._day_rows at minute t (closes only)."""
    w0, w1 = max(0, t - 29), t + 1
    p = spot[t]
    return {"m": t, "spot": p, "open": spot[0],
            "r5": p / spot[max(0, t - 5)] - 1, "r10": p / spot[max(0, t - 10)] - 1, "r30": p / spot[max(0, t - 30)] - 1,
            "rng10": (spot[max(0, t - 9):w1].max() - spot[max(0, t - 9):w1].min()) / p,
            "rng30": (spot[w0:w1].max() - spot[w0:w1].min()) / p,
            "dayhi": spot[:w1].max() / p - 1, "daylo": spot[:w1].min() / p - 1, "daymove": p / spot[0] - 1}


def med_dr(d_ohlc: list, day: dt.date) -> tuple[float | None, float | None]:
    """Median (high - low) / open of the 20 finished days before `day`, and the last finished close."""
    done = [r for r in (d_ohlc or []) if str(r[0])[:10] < day.isoformat() and r[1]]
    if not done:
        return None, None
    rs = [(float(r[2]) - float(r[3])) / float(r[1]) for r in done[-20:]]
    return (statistics.median(rs) if len(rs) >= 5 else None), float(done[-1][4])


class BigMove:
    def __init__(self, engine):
        self.e = engine
        self._mkt = (None, None)

    def _obj(self):
        return B.load(self.e.data_dir)

    def _sym_raw(self, sym: str, day: dt.date, t: int | None = None) -> dict | None:
        b = self.e.state.bars.get(sym) if self.e.state else None
        spot = _spot_series([list(x) for x in tuple(b.bars)] if b else [], day)
        if spot is None or len(spot) < 16:
            return None
        t = len(spot) - 1 if t is None else min(t, len(spot) - 1)
        r = raw_at(spot, t)
        md, pc = med_dr((self.e.daily.get(sym) or {}).get("d_ohlc"), day)
        r.update(sym=sym, day=day.isoformat(), med_dr=md, prev_c=pc)
        return r

    def _market(self, day: dt.date, t: int) -> dict:
        key = (day, t)
        if self._mkt[0] == key:
            return self._mkt[1]
        rows = []
        for u in list(getattr(self.e.uni, "stocks", []) or []):
            r = self._sym_raw(u.symbol, day, t)
            if r and r.get("med_dr") and r["m"] == t:
                rows.append((math.copysign(1, r["r30"]) if r["r30"] else 0.0, r["rng30"] / r["med_dr"]))
        out = {"br30": float(np.mean([x[0] for x in rows])) if len(rows) >= 20 else np.nan,
               "act": float(np.median([x[1] for x in rows])) if len(rows) >= 20 else np.nan}
        n = self._sym_raw("NIFTY", day, t)
        if n and n.get("med_dr"):
            out.update(nf_r30d=n["r30"] / n["med_dr"], nf_rng30d=n["rng30"] / n["med_dr"],
                       nf_daymove_n=n["daymove"] / n["med_dr"])
        self._mkt = (key, out)
        return out

    def _chain(self, sym: str, spot: float) -> dict:
        ch = (getattr(self.e, "full_chains", None) or {}).get(sym) or {}
        rows = ch.get("rows") or []
        if not rows:
            return {}
        r = min(rows, key=lambda x: abs(float(x["strike"]) - spot))
        ce, pe = r.get("CE") or {}, r.get("PE") or {}
        out = {"e_CE": ce.get("ltp"), "e_PE": pe.get("ltp"), "expiry": ch.get("expiry")}
        ivs = [x.get("iv") for x in (ce, pe) if x.get("iv")]
        out["iv"] = sum(ivs) / len(ivs) if ivs else None
        old = []
        for x in (ce, pe):
            i = self.e.state.get(x.get("key")) if x.get("key") and self.e.state else None
            h = i.ago(30) if i is not None else None
            if h and len(h) > 4 and h[4]:
                old.append(h[4] * 100 if h[4] < 3 else h[4])
        out["iv30"] = sum(old) / len(old) if old else None
        return out

    def score(self, sym: str, now: dt.datetime) -> dict | None:
        obj = self._obj()
        if not obj:
            return None
        c = B.cfg().get("live") or {}
        if c.get("enabled") is False:
            return None
        hm = now.astimezone(IST).strftime("%H:%M")
        if hm < c.get("first_hm", "09:30") or hm > c.get("last_hm", "15:00"):
            return None
        day = now.astimezone(IST).date()
        r = self._sym_raw(sym, day)
        if not r or not r.get("med_dr") or not r.get("prev_c"):
            return None
        ch = self._chain(sym, r["spot"])
        if not ch.get("e_CE") or not ch.get("e_PE"):
            return None
        iv, iv30 = ch.get("iv"), ch.get("iv30")
        r.update(e_CE=float(ch["e_CE"]), e_PE=float(ch["e_PE"]), iv=iv if iv else np.nan,
                 iv_chg30=(iv - iv30) if iv and iv30 else np.nan)
        try:
            exp = dt.date.fromisoformat(str(ch.get("expiry"))[:10])
            r["dte"] = float((exp - day).days)
        except ValueError:
            r["dte"] = B.dte(sym, day)
        r.update(self._market(day, r["m"]))
        df = B.derive(pd.DataFrame([r]))
        df["rel_mkt"] = df["r30d"] - df.get("nf_r30d", np.nan)
        for k in B.FEATS:
            if k not in df:
                df[k] = np.nan
        p = B.predict(obj, df).iloc[0]
        cuts = obj.get("cuts") or {}
        return {"p": round(float(p.p_any) * 100), "ce": round(float(p.p_ce) * 100), "pe": round(float(p.p_pe) * 100),
                "band": B.band(float(p.p_any), cuts), "m": int(r["m"]), "model": obj.get("train_to")}
