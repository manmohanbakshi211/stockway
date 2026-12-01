"""3.12: footprint chart: inside every candle, how much was bought and sold at each price.

Mandeep (28 Nov 2026, a LuxAlgo footprint screenshot): "like this"; (29 Nov): "fortune chart ke pehle or main chart ke
baad banao chart page par".

Gun (this file): every feed update that traded (live/state.py classifies it: at or above the ask = buyer, at or below
the bid = seller, else the tick rule) is added here as (minute, price, quantity, side) of its instrument, summed per
minute and price, with the minute's open / high / low / close. A view groups minutes into candles (1, 3, 5, 15
minutes) and prices into rows, and gives per candle: sell x buy per row, delta, volume, the POC (the row with the most
volume), the value area, diagonal imbalances and stacked imbalances. Saved once every few minutes to
data/footprint/<day>.npz (real market only), so a restart keeps the day and earlier days can be looked at again.
Bullets: rules/footprint.json (rows per candle, imbalance ratio, value area, timeframes, days kept).

An index has no trades of its own: its near-month futures are recorded (the chart says so). The numbers are the app's
own classification of Upstox's updates, close to but not the exchange's tick-by-tick data. Display only.

3.17 (Mandeep, 1 Dec 2026: "current market ka volume foot print banana hai jo stocks us index mein hain unki volume or
weightage calculate ... futures ka jo bana hua hai usko bhi rakhna hai ... button dedo current market aur futures ke
liye"): an index also gets a "current market" footprint from ALL its stocks (lab/idxflow.py members and weights,
rules/index_members.json, dated): every classified trade of a member adds its traded value in rupees x its weight in
the index, as bought or sold, at the index's own price at that moment (live/state.py). Kept under the key IXM|<index>
in the same book, saved and restored with it. The futures footprint stays as it was; the chart picks either.
"""
from __future__ import annotations

import array
import datetime as dt
import json
import math
import threading
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CFG_FILE = ROOT / "rules" / "footprint.json"
FOLDER = "footprint"
IST_OFFSET = 19800
SESSION_MIN = 375
DEFAULTS = {"tfs": [1, 3, 5, 15], "default_tf": 5, "rows_per_candle": 12,
            "row_steps": [0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5, 10, 20, 25, 50, 100, 200, 250, 500],
            "imbalance_ratio": 3.0, "imbalance_min_share": 0.1, "stacked_min": 3, "value_area": 0.7, "candles": 60,
            "save_every_s": 600, "keep_days": 20}
_CFG = [None, None]


def cfg() -> dict:
    try:
        mt = CFG_FILE.stat().st_mtime
        if _CFG[0] != mt:
            _CFG[1], _CFG[0] = {**DEFAULTS, **json.loads(CFG_FILE.read_text())}, mt
        return _CFG[1]
    except Exception:
        return dict(DEFAULTS)


def day_start(ts: float) -> int:
    """Epoch seconds of 00:00 IST of the day of ts."""
    return int((int(ts) + IST_OFFSET) // 86400 * 86400 - IST_OFFSET)


def session_start(d0: int) -> int:
    return d0 + (9 * 60 + 15) * 60


class Book:
    """Every classified trade of the recorded instruments today, per minute and price."""

    def __init__(self):
        self.lock = threading.Lock()
        self.keys: set = set()
        self.names: dict = {}             # key -> (symbol, label)
        self.d0: int | None = None        # 00:00 IST of the day being recorded
        self.cur: dict = {}               # key -> [minute, {price_paise: [buy, sell]}, [o, h, l, c]]
        self.rows: dict = {}              # key -> [minutes, price_paise, buy, sell] (array module, flat)
        self.bars: dict = {}              # key -> [minutes, o, h, l, c]
        self.n = 0                        # trades added today
        self.saved_at = None
        self.saved_n = 0

    def set_keys(self, names: dict):
        """names: {key: (symbol, label)} of the instruments to record (each stock; each index's near futures)."""
        with self.lock:
            self.names = dict(names)
            self.keys = set(names)

    # ---------------------------------------------------------------- recording (the feed thread)
    def add(self, key: str, minute: int, px: float, qty: float, side: int):
        if key not in self.keys or not qty or not px or not side:
            return
        p = int(round(px * 100))
        with self.lock:
            if self.d0 is None or not (self.d0 <= minute < self.d0 + 86400):
                self._new_day(minute)
            c = self.cur.get(key)
            if c is None or c[0] != minute:
                if c is not None:
                    self._flush(key, c)
                c = self.cur[key] = [minute, {}, [px, px, px, px]]
            d = c[1].get(p)
            if d is None:
                d = c[1][p] = [0.0, 0.0]
            d[0 if side > 0 else 1] += qty
            b = c[2]
            if px > b[1]:
                b[1] = px
            if px < b[2]:
                b[2] = px
            b[3] = px
            self.n += 1

    def _new_day(self, minute: int):
        self.d0 = day_start(minute)
        self.cur, self.rows, self.bars, self.n = {}, {}, {}, 0

    def _flush(self, key, c):
        m, prices, b = c
        r = self.rows.get(key)
        if r is None:
            r = self.rows[key] = [array.array("q"), array.array("q"), array.array("f"), array.array("f")]
        for p in sorted(prices):
            bs = prices[p]
            r[0].append(m)
            r[1].append(p)
            r[2].append(bs[0])
            r[3].append(bs[1])
        x = self.bars.get(key)
        if x is None:
            x = self.bars[key] = [array.array("q")] + [array.array("d") for _ in range(4)]
        x[0].append(m)
        for i in range(4):
            x[i + 1].append(b[i])

    def export(self, key: str):
        """(M, P, B, S, BM, O, H, L, C) numpy arrays of one instrument, the minute in progress included."""
        with self.lock:
            r = self.rows.get(key)
            x = self.bars.get(key)
            M, P, B, S = ([np.frombuffer(a, dtype=t).copy() for a, t in zip(r, ("i8", "i8", "f4", "f4"))] if r
                          else [np.zeros(0, t) for t in ("i8", "i8", "f4", "f4")])
            BM, O, H, L, C = ([np.frombuffer(a, dtype=t).copy() for a, t in zip(x, ("i8", "f8", "f8", "f8", "f8"))] if x
                              else [np.zeros(0, t) for t in ("i8", "f8", "f8", "f8", "f8")])
            c = self.cur.get(key)
            if c:
                ps = sorted(c[1])
                M = np.concatenate([M, np.full(len(ps), c[0], "i8")])
                P = np.concatenate([P, np.array(ps, "i8")])
                B = np.concatenate([B, np.array([c[1][p][0] for p in ps], "f4")])
                S = np.concatenate([S, np.array([c[1][p][1] for p in ps], "f4")])
                BM = np.concatenate([BM, [c[0]]])
                O, H, L, C = (np.concatenate([a, [v]]) for a, v in zip((O, H, L, C), c[2]))
        return M, P, B, S, BM, O, H, L, C

    def has(self, key: str) -> bool:
        return bool(self.rows.get(key) or self.cur.get(key))

    def day(self) -> str | None:
        return dt.datetime.fromtimestamp(self.d0 + 43200, dt.timezone(dt.timedelta(seconds=IST_OFFSET))).date().isoformat() \
            if self.d0 is not None else None

    # ---------------------------------------------------------------- saving (real market only)
    def save(self, data_dir) -> Path | None:
        """The whole day so far to data/footprint/<day>.npz (written aside, then swapped in)."""
        if self.d0 is None or not self.n:
            return None
        keys = sorted(set(self.rows) | set(self.cur))
        parts = {k: [] for k in ("rk", "m", "p", "b", "s", "bk", "bm", "o", "h", "l", "c")}
        for i, key in enumerate(keys):
            M, P, B, S, BM, O, H, L, C = self.export(key)
            parts["rk"].append(np.full(len(M), i, "i4"))
            parts["bk"].append(np.full(len(BM), i, "i4"))
            for k, a in zip(("m", "p", "b", "s", "bm", "o", "h", "l", "c"), (M, P, B, S, BM, O, H, L, C)):
                parts[k].append(a)
        arrs = {k: (np.concatenate(v) if v else np.zeros(0)) for k, v in parts.items()}
        meta = {"day": self.day(), "d0": self.d0, "keys": keys, "names": {k: list(self.names.get(k) or (k, k)) for k in keys},
                "n": self.n, "saved": time.time()}
        d = Path(data_dir) / FOLDER
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{meta['day']}.npz"
        tmp = d / f".{meta['day']}.tmp.npz"
        np.savez_compressed(tmp, meta=np.array(json.dumps(meta)), **arrs)
        tmp.replace(f)
        self.saved_at, self.saved_n = time.time(), self.n
        return f

    @classmethod
    def load(cls, f) -> "Book":
        """A saved day as a Book (to view it, or to carry on recording today after a restart)."""
        z = np.load(f, allow_pickle=False)
        meta = json.loads(str(z["meta"]))
        bk = cls()
        bk.d0, bk.n = int(meta["d0"]), int(meta.get("n") or 0)
        bk.names = {k: tuple(v) for k, v in (meta.get("names") or {}).items()}
        bk.keys = set(bk.names)
        keys = meta["keys"]
        rk, bkk = z["rk"].astype(int), z["bk"].astype(int)
        for i, key in enumerate(keys):
            sel, selb = rk == i, bkk == i
            bk.rows[key] = [array.array("q", z["m"][sel].astype("i8").tobytes()), array.array("q", z["p"][sel].astype("i8").tobytes()),
                            array.array("f", z["b"][sel].astype("f4").tobytes()), array.array("f", z["s"][sel].astype("f4").tobytes())]
            bk.bars[key] = [array.array("q", z["bm"][selb].astype("i8").tobytes())] + \
                           [array.array("d", z[k][selb].astype("f8").tobytes()) for k in ("o", "h", "l", "c")]
        return bk

    def restore(self, data_dir, today: str):
        """After a restart: today's saved trades come back (new ones keep adding)."""
        f = Path(data_dir) / FOLDER / f"{today}.npz"
        if not f.exists():
            return 0
        old = Book.load(f)
        with self.lock:
            if self.n:                               # already recording: never mix
                return 0
            keep_names, keep_keys = self.names, self.keys
            self.d0, self.n, self.rows, self.bars, self.cur = old.d0, old.n, old.rows, old.bars, {}
            self.names = {**old.names, **keep_names}
            self.keys = keep_keys or set(old.names)
        return old.n


def saved_days(data_dir) -> list:
    d = Path(data_dir) / FOLDER
    return sorted(f.stem for f in d.glob("????-??-??.npz")) if d.exists() else []


def prune(data_dir, keep_days: int | None = None) -> int:
    """Days older than keep_days are removed (the app's own files)."""
    k = int(keep_days or cfg()["keep_days"])
    days = saved_days(data_dir)
    gone = 0
    for day in days[:-k] if k > 0 else []:
        try:
            (Path(data_dir) / FOLDER / f"{day}.npz").unlink()
            gone += 1
        except OSError:
            pass
    return gone


# -------------------------------------------------------------------- candles and rows
def nice_row(span: float, c: dict) -> float:
    """The smallest row step (rules/footprint.json row_steps) that gives at most rows_per_candle rows for a candle of
    this price span."""
    steps = [float(s) for s in c.get("row_steps") or DEFAULTS["row_steps"]]
    want = span / max(1, int(c.get("rows_per_candle") or 12))
    for s in steps:
        if s >= want:
            return s
    return steps[-1]


def candles(M, P, B, S, BM, O, H, L, C, t0: int, tf: int, n: int | None = None, row: float | None = None,
            c: dict | None = None) -> dict:
    """Candles of tf minutes from the session start t0, each with its price rows (see the module notes)."""
    c = c or cfg()
    n = int(n or c["candles"])
    span_s = tf * 60
    okb = (BM >= t0) & (BM < t0 + SESSION_MIN * 60)
    if not okb.any():
        return {"candles": [], "row": row}
    BM, O, H, L, C = BM[okb], O[okb], H[okb], L[okb], C[okb]
    o_ = np.argsort(BM, kind="stable")
    BM, O, H, L, C = BM[o_], O[o_], H[o_], L[o_], C[o_]
    bb = (BM - t0) // span_s
    ub = np.unique(bb)[-n:]
    keep = np.isin(bb, ub)
    bb, O, H, L, C = bb[keep], O[keep], H[keep], L[keep], C[keep]
    hi = {u: float(H[bb == u].max()) for u in ub}
    lo = {u: float(L[bb == u].min()) for u in ub}
    if not row:
        spans = [hi[u] - lo[u] for u in ub if hi[u] > lo[u]]
        row = nice_row(float(np.median(spans)) if spans else 0.05, c)
    rp = max(1, int(round(row * 100)))
    okr = (M >= t0) & (M < t0 + SESSION_MIN * 60)
    M, P, B, S = M[okr], P[okr], B[okr], S[okr]
    rb = (M - t0) // span_s
    sel = np.isin(rb, ub)
    rb, P, B, S = rb[sel], P[sel], B[sel].astype(float), S[sel].astype(float)
    ridx = P // rp
    ratio = float(c.get("imbalance_ratio") or 3.0)
    min_share = float(c.get("imbalance_min_share") or 0.1)
    stacked_min = int(c.get("stacked_min") or 3)
    va = float(c.get("value_area") or 0.7)
    out = []
    for u in ub:
        m = rb == u
        first = np.nonzero(bb == u)[0]
        cd = {"t": int(t0 + u * span_s + IST_OFFSET), "o": float(O[first[0]]), "h": hi[u], "l": lo[u], "c": float(C[first[-1]])}
        if not m.any():
            out.append({**cd, "buy": 0, "sell": 0, "delta": 0, "vol": 0, "rows": [], "stacked": []})
            continue
        ks, inv = np.unique(ridx[m], return_inverse=True)
        bu = np.bincount(inv, weights=B[m], minlength=len(ks))
        se = np.bincount(inv, weights=S[m], minlength=len(ks))
        tot = bu + se
        mx = float(tot.max()) if len(tot) else 0.0
        pos = {int(k): i for i, k in enumerate(ks)}
        flags = np.zeros(len(ks), int)
        for i, k in enumerate(ks):
            below = se[pos[int(k) - 1]] if int(k) - 1 in pos else 0.0
            above = bu[pos[int(k) + 1]] if int(k) + 1 in pos else 0.0
            if bu[i] >= ratio * max(below, 1.0) and bu[i] >= min_share * mx:
                flags[i] |= 1
            if se[i] >= ratio * max(above, 1.0) and se[i] >= min_share * mx:
                flags[i] |= 2
        stacked = []
        for bit, side in ((1, "buy"), (2, "sell")):
            run = []
            for i, k in enumerate(ks):
                if flags[i] & bit and (not run or int(k) == int(ks[run[-1]]) + 1):
                    run.append(i)
                    continue
                if len(run) >= stacked_min:
                    stacked.append([round(int(ks[run[0]]) * rp / 100, 2), round((int(ks[run[-1]]) + 1) * rp / 100, 2), side])
                run = [i] if flags[i] & bit else []
            if len(run) >= stacked_min:
                stacked.append([round(int(ks[run[0]]) * rp / 100, 2), round((int(ks[run[-1]]) + 1) * rp / 100, 2), side])
        ip = int(np.argmax(tot))
        lo_i = hi_i = ip
        acc, total = float(tot[ip]), float(tot.sum())
        while acc < va * total and (lo_i > 0 or hi_i < len(ks) - 1):
            nxt_up = tot[hi_i + 1] if hi_i < len(ks) - 1 else -1
            nxt_dn = tot[lo_i - 1] if lo_i > 0 else -1
            if nxt_up >= nxt_dn:
                hi_i += 1
                acc += float(tot[hi_i])
            else:
                lo_i -= 1
                acc += float(tot[lo_i])
        rows = [[round(int(k) * rp / 100, 2), round(float(se[i])), round(float(bu[i])), int(flags[i])]
                for i, k in sorted(enumerate(ks), key=lambda x: -int(x[1]))]
        out.append({**cd, "buy": round(float(bu.sum())), "sell": round(float(se.sum())), "delta": round(float(bu.sum() - se.sum())),
                    "vol": round(total), "poc": round(int(ks[ip]) * rp / 100, 2),
                    "vah": round((int(ks[hi_i]) + 1) * rp / 100, 2), "val": round(int(ks[lo_i]) * rp / 100, 2),
                    "rows": rows, "stacked": stacked})
    return {"candles": out, "row": row}


# -------------------------------------------------------------------- the chart page's view
_FILE_BOOK: dict = {}


def _file_book(data_dir, day: str):
    f = Path(data_dir) / FOLDER / f"{day}.npz"
    if not f.exists():
        return None
    mt = f.stat().st_mtime
    hit = _FILE_BOOK.get("b")
    if hit and hit[0] == (str(f), mt):
        return hit[1]
    bk = Book.load(f)
    _FILE_BOOK["b"] = ((str(f), mt), bk)
    return bk


MARKET = "IXM|"                    # 3.17: an index's "current market" footprint (its stocks, weighted)


def market_key(sym: str) -> str:
    return MARKET + sym


def market_label(sym: str, n: int) -> str:
    return f"{sym} current market (its {n} stocks, by weight)"


def market_map(uni, day=None) -> tuple:
    """3.17: (names, fpx, cover) for every index that has members (lab/idxflow.py): names {IXM|index: (index, label)},
    fpx {member stock key: [(IXM|index, index key, weight)]} for live/state.py, cover {index: % of weight live}."""
    from lab import idxflow
    names, fpx, cover = {}, {}, {}
    for ix in idxflow.indexes():
        u = uni.underlyings.get(ix) if uni else None
        if u is None or not u.is_index:
            continue
        w = idxflow.members(ix, day)
        if not w:
            continue
        got = 0.0
        for s_, wf in w.items():
            m = uni.underlyings.get(s_)
            if m is None or m.is_index:
                continue
            fpx.setdefault(m.key, []).append((market_key(ix), u.key, float(wf)))
            got += wf
        names[market_key(ix)] = (ix, market_label(ix, len(w)))
        cover[ix] = round(100 * got, 1)
    return names, fpx, cover


def resolve(e, sym: str, mode: str = "futures"):
    """(feed key, label) of the instrument a symbol's footprint uses, from the running universe. An index: its near
    futures, or (mode "market") its stocks by weight."""
    uni = getattr(e, "uni", None)
    u = uni.underlyings.get(sym) if uni else None
    if not u:
        return None, None
    if u.is_index:
        if mode == "market":
            bk = getattr(e, "fp", None)
            nm = (getattr(bk, "names", {}) or {}).get(market_key(sym)) if bk is not None else None
            return market_key(sym), (nm[1] if nm else f"{sym} current market (its stocks, by weight)")
        return (u.fut_key, f"{sym} futures (near month)") if u.fut_key else (None, None)
    return u.key, sym


def view(e, sym: str, tf: int = 5, n: int | None = None, row: float | None = None, day: str | None = None,
         mode: str = "futures") -> dict:
    c = cfg()
    tf = int(tf) if int(tf) in [int(x) for x in c["tfs"]] else int(c["default_tf"])
    sym = sym.upper()
    mode = "market" if mode == "market" else "futures"
    bk = getattr(e, "fp", None)
    uni = getattr(e, "uni", None)
    u_ = uni.underlyings.get(sym) if uni else None
    if u_ is None:                                   # the app is not running: the saved days still answer
        from lab import idxflow
        is_ix = sym in idxflow.indexes()
    else:
        is_ix = bool(u_.is_index)
    key, label = resolve(e, sym, mode if is_ix else "futures")
    src = "live"
    if day or not (bk is not None and key and bk.has(key)):
        src = "saved"
        days = saved_days(e.data_dir)
        pick = [day] if day else days[::-1]
        bk, key2 = None, None
        for d_ in pick:
            b_ = _file_book(e.data_dir, d_)
            if not b_:
                continue
            if is_ix and mode == "market":
                k_ = market_key(sym) if market_key(sym) in b_.names else None
            else:
                k_ = key if key and key in b_.names else next(
                    (k for k, v in b_.names.items() if v and v[0] == sym and not str(k).startswith(MARKET)), None)
            if k_ and b_.has(k_):
                bk, key2 = b_, k_
                break
        key = key2
        if key and bk:
            label = (bk.names.get(key) or (sym, sym))[1]
    mkt = is_ix and mode == "market"
    base = {"sym": sym, "tf": tf, "tfs": c["tfs"], "inst": label, "source": src, "days": saved_days(e.data_dir)[-int(c["keep_days"]):],
            "modes": ["market", "futures"] if is_ix else [], "mode": mode if is_ix else None, "units": "rupees" if mkt else "units",
            "about": "Buyers and sellers at each price inside every candle, from the app's own buyer / seller "
                     "classification of the feed (close to, not equal to, the exchange's tick data)."
                     + (" Current market: every one of the index's stocks, its traded value in rupees x its weight in the index, "
                        "bought or sold, placed at the index's own price at that moment (numbers in rupees, weighted)." if mkt else
                        " An index has no trades of its own: these are its near-month futures." if label and "futures" in label else "")}
    if not bk or not key:
        return {**base, "candles": [], "message": ("No current-market trades recorded yet: this footprint is built from the index's "
                "stocks while the live scanner runs (from 3.17 on)." if mkt else "No trades recorded for this symbol yet: the "
                "footprint collects each trade while the live scanner runs (from 3.12 on)") + " It keeps " + str(c["keep_days"]) + " days."}
    arrs = bk.export(key)
    t0 = session_start(bk.d0)
    res = candles(*arrs, t0=t0, tf=tf, n=n, row=row, c=c)
    return {**base, **res, "day": bk.day(), "updated": time.time(), "steps": c["row_steps"]}
