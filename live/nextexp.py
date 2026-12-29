"""4.04 The next expiry, recorded next to the nearest one (gun; rules/next_expiry.json).

A stock's options get dear to trade in the last days before the monthly expiry, and until 4.03 the next expiry was in no
recording, so nobody could say whether it is the better contract then. From `days_before` days before the nearest expiry
on, once a minute in the session, one Dhan quote call (at most 1,000 options) asks the at-the-money call and put of both
expiries of every F&O stock. Same moment, same source, so the two can be compared. On other days one call at `probe`.

Written: data/nextexp/<day>/<HHMM>.parquet every `flush_min` minutes, one file data/nextexp/<day>.parquet after the close;
data/nextexp.json has each day's comparison:
  spread_pct   the spread in % of the option's price (the app's usual limit is 2%)
  move_pct     the move of the stock that pays the spread, in % of its price (at the money an option gains about half of
               the stock's move): the fair comparison, because the next expiry's option costs more and moves less in %.
  lots_pct     4.05: the same for `lots_shown` lots (rules/real_quantity.json), bought and sold through the five prices of
               each side; lots_share = how many of the quotes hold that many lots.

Record only: nothing reads it to alert or trade, the prices do not enter the app's state. The call goes through
lab/dhan.py (the app-wide pace and daily count) as a background call. Market data only: no account call.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path

from . import errlog, session
from .universe import contract_lot

CFG_FILE = Path(__file__).resolve().parents[1] / "rules" / "next_expiry.json"
FOLDER, OUT = "nextexp", "nextexp.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULTS = {"on": False, "days_before": 10, "every_s": 60, "probe": "10:00", "flush_min": 15, "limit_pct": 2.0}
COLS = ["ts", "sym", "expiry", "next", "strike", "side", "key", "lot", "spot", "ltp", "bid", "ask", "bidq", "askq", "vol", "oi",
        "bids", "asks"]                                   # 4.05: the five prices of each side, [price, quantity, price, ...]
_C: dict = {}


def cfg() -> dict:
    try:
        m = CFG_FILE.stat().st_mtime
        if _C.get("m") != m:
            _C.update(m=m, v=json.loads(CFG_FILE.read_text()))
        return {**DEFAULTS, **_C["v"]}
    except Exception:
        return dict(DEFAULTS)


def expiries(u, today: dt.date) -> tuple:
    """(nearest, next) expiry of a stock; next is None when the list has no later one."""
    left = [e for e in u.expiries if e >= today]
    return (left[0] if left else None), (left[1] if len(left) > 1 else None)


def window(uni, today: dt.date, c: dict) -> dict:
    """Is today one of the days that count? {on, near, first}: the stocks' nearest expiry and the first recorded day for it."""
    near = min((e for e in (expiries(u, today)[0] for u in uni.stocks) if e), default=None)
    first = near - dt.timedelta(days=int(c["days_before"])) if near else None
    return {"near": near, "first": first,
            "on": bool(near and c["on"] and today >= first and today.isoformat() >= str(c.get("valid_from") or ""))}


def wanted(uni, state, today: dt.date, most: int) -> list:
    """The options to ask, stock by stock (a stock is asked whole or not at all): rows without prices."""
    out = []
    for u in sorted(uni.stocks, key=lambda x: x.symbol):
        i = state.get(u.key)
        spot = getattr(i, "ltp", None) if i is not None else None
        near, nxt = expiries(u, today)
        if not spot or not near or not nxt:
            continue
        rows = []
        for e in (near, nxt):
            ks = u.strikes(e)
            if not ks:
                continue
            k = min(ks, key=lambda x: (abs(x - spot), x))
            for side in ("CE", "PE"):
                o = u.chains[e][k].get(side)
                if o is not None and str(o.key).startswith("NSE_FO|"):
                    rows.append({"sym": u.symbol, "expiry": e.isoformat(), "next": e == nxt, "strike": float(k), "side": side,
                                 "key": o.key, "lot": contract_lot(u.symbol, e.isoformat(), u.lot), "spot": float(spot)})
        if len(out) + len(rows) > most:
            break
        out += rows
    return out


def five(res: dict, rev: dict) -> dict:
    """The quote answer's five prices: {key: (bids, asks)}, each [price, quantity, ...] from the best on."""
    out = {}
    for seg, rows in ((res or {}).get("data") or {}).items():
        for sid, q in (rows if isinstance(rows, dict) else {}).items():
            key, d = rev.get((seg, str(sid))), (q.get("depth") if isinstance(q, dict) else None) or {}
            if key is not None:
                out[key] = tuple([v for x in (d.get(s) or []) if x and x.get("price") and x.get("quantity")
                                  for v in (round(float(x["price"]), 2), float(x["quantity"]))] for s in ("buy", "sell"))
    return out


def lots_move(r, lots: int) -> float | None:
    """The stock's move in % that pays for buying and selling `lots` lots of this option at this moment."""
    from .fillcheck import walk
    pairs = lambda a: list(zip(a[::2], a[1::2])) if a is not None else []
    qty = int(r.lot or 0) * lots
    b, s = walk(pairs(r.asks), qty, "buy"), walk(pairs(r.bids), qty, "sell")
    return None if not b or not s or b[1] or s[1] else 2 * (b[0] - s[0]) / r.spot * 100


def compare(df, limit: float) -> dict:
    """One day's rows -> {near: {...}, next: {...}}. Only quotes with a bid and an ask count; how many had none is said."""
    out = {}
    for name, g in (("near", df[~df.next.astype(bool)]), ("next", df[df.next.astype(bool)])):
        q = g[(g.bid > 0) & (g.ask >= g.bid)]
        if not len(q):
            out[name] = {"asked": int(len(g)), "quotes": 0}
            continue
        spread = (q.ask - q.bid) / (q.ask + q.bid) * 200
        by = spread.groupby(q.sym).median()
        out[name] = {"asked": int(len(g)), "quotes": int(len(q)), "stocks": int(len(by)), "spread_pct": round(float(spread.median()), 2),
                     "under": round(100 * float((spread < limit).mean()), 1), "stocks_under": int((by < limit).sum()),
                     "move_pct": round(float((2 * (q.ask - q.bid) / q.spot * 100).median()), 3),
                     "premium_pct": round(float(((q.ask + q.bid) / 2 / q.spot * 100).median()), 2)}
        if "asks" in q:                                    # 4.05: for several lots, through the five prices
            from .fillcheck import cfg as real_quantity
            lots = int(real_quantity()["lots_shown"])
            m = [x for x in (lots_move(r, lots) for r in q.itertuples()) if x is not None]
            out[name].update(lots=lots, lots_share=round(100 * len(m) / len(q), 1),
                             lots_pct=round(float(sorted(m)[len(m) // 2]), 3) if m else None)
    return out


class NextExpiry:
    def __init__(self, engine, client, data_dir, log=print):
        self.e, self.d, self.log = engine, client, log
        self.dir = Path(data_dir) / FOLDER
        self.out = Path(data_dir) / OUT
        self.stop_ev = threading.Event()
        self.rows: list = []
        self.day = None                          # the day self.rows belong to
        self.asked_min = self.flushed = self.closed_day = self.tidied = None
        self.n = {"day": None, "calls": 0, "options": 0, "quoted": 0}
        self.error_at = None
        self.error = None
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self._loop, daemon=True, name="next-expiry")
        self.thread.start()

    def stop(self):
        self.stop_ev.set()
        self.flush()

    def _fail(self, text):
        self.error_at = dt.datetime.now(IST).strftime("%H:%M")
        self.error = str(text)[:160]
        errlog.note("Dhan next expiry", self.error, self.log)

    def _loop(self):
        while not self.stop_ev.is_set():
            wait = 5.0
            try:
                self.tick(dt.datetime.now(IST))
            except PermissionError as e:                      # no valid token: the login card says so too
                self._fail(e)
                wait = 300.0
            except Exception as e:
                busy = getattr(e, "status", None) == 429
                if not busy or getattr(e, "sent", True):      # a call the app held back itself (Dhan's pause) is no error
                    self._fail(e)
                wait = 60.0
            self.stop_ev.wait(wait)

    def tick(self, now: dt.datetime) -> int:
        """Called every few seconds: one call a minute on the days that count, one at `probe` on the others."""
        c, day = cfg(), now.date().isoformat()
        uni = getattr(self.e, "uni", None)
        if not c["on"] or uni is None or day < str(c.get("valid_from") or ""):
            return 0
        if self.tidied != day:                                # a day the app was closed on before its close: finished now
            self.tidied = day
            for d in sorted(self.dir.glob("????-??-??")):
                if d.is_dir() and d.name < day:
                    finish(self.dir.parent, d.name, self.log)
        a, z = session.bounds(day)
        ts = now.timestamp()
        if ts >= z + 60:
            self.close(day)
            return 0
        if not getattr(self.e, "trading_open", False) or not a + 60 <= ts < z:
            return 0
        if self.n["day"] != day:
            self.n = {"day": day, "calls": 0, "options": 0, "quoted": 0}
        slot = int((ts - a) // max(60.0, float(c["every_s"])))
        if not window(uni, now.date(), c)["on"]:
            if self.n["calls"] or now.strftime("%H:%M") < str(c["probe"]):
                return 0
        if (day, slot) == self.asked_min:
            return 0
        self.asked_min = (day, slot)
        got = self.ask(now)
        m = int((ts - a) // 60) // max(1, int(c["flush_min"]))
        if self.flushed is None or self.flushed[0] != day:
            self.flushed = (day, m)
        elif m != self.flushed[1]:
            self.flushed = (day, m)
            self.flush()
        return got

    def ask(self, now: dt.datetime) -> int:
        """One quote call for all of them; an option without an answer keeps its row without prices."""
        from lab.market_limits import DHAN
        from .dhanrecord import quote_ticks
        want = wanted(self.e.uni, self.e.state, now.date(), int(DHAN["quote_batch"]))
        if not want:
            return 0
        rev = {("NSE_FNO", r["key"].split("|", 1)[1]): r["key"] for r in want}
        res = self.d.post("/marketfeed/quote", {"NSE_FNO": [int(s) for _, s in rev]}, tries=1)
        got = {t["key"]: t for t in quote_ticks(res, rev)}
        all5 = five(res, rev)
        day = now.date().isoformat()
        if self.day != day:
            self.flush()
            self.day = day
        ts = round(now.timestamp(), 1)
        for r in want:
            t = got.get(r["key"]) or {}
            bids, asks = all5.get(r["key"]) or ([], [])
            self.rows.append({**r, "ts": ts, "bids": bids, "asks": asks,
                              **{k: t.get(k) for k in ("ltp", "bid", "ask", "bidq", "askq", "vol", "oi")}})
        n = sum(1 for t in got.values() if t.get("bid") and t.get("ask"))
        self.n["calls"] += 1
        self.n["options"], self.n["quoted"] = len(want), n
        self.error_at = None
        self.error = None
        return n

    def flush(self):
        """The rows so far to a part file: a restart loses nothing and overwrites nothing."""
        import pandas as pd
        rows, self.rows = self.rows, []
        if not rows:
            return
        d = self.dir / self.day
        d.mkdir(parents=True, exist_ok=True)
        f = d / (dt.datetime.fromtimestamp(rows[0]["ts"], IST).strftime("%H%M%S") + ".parquet")
        tmp = f.with_suffix(".tmp")
        pd.DataFrame(rows, columns=COLS).to_parquet(tmp, index=False)
        tmp.replace(f)

    def close(self, day: str):
        """After the close, once: the parts to one file, and the day's comparison."""
        if self.closed_day == day:
            return
        self.flush()
        self.closed_day = day
        finish(self.dir.parent, day, self.log)

    def view(self) -> dict:
        c = cfg()
        uni = getattr(self.e, "uni", None)
        w = window(uni, dt.datetime.now(IST).date(), c) if uni is not None else {}
        return {"on": bool(c["on"]), "recording": bool(w.get("on")), "near": w["near"].isoformat() if w.get("near") else None,
                "first": w["first"].isoformat() if w.get("first") else None, "calls": self.n["calls"], "options": self.n["options"],
                "quoted": self.n["quoted"], "error": self.error, "error_at": self.error_at, "last": last(self.dir.parent)}


def finish(data_dir, day: str, log=print) -> dict | None:
    """The day's parts to one file and its line in data/nextexp.json. Run again it gives the same."""
    import pandas as pd
    d, f = Path(data_dir) / FOLDER / day, Path(data_dir) / FOLDER / f"{day}.parquet"
    parts = sorted(d.glob("*.parquet")) if d.is_dir() else []
    frames = ([pd.read_parquet(f)] if f.exists() else []) + [pd.read_parquet(p) for p in parts]
    if not frames:
        return None
    df = pd.concat([x for x in frames if len(x)], ignore_index=True).drop_duplicates(["ts", "key"], keep="last").sort_values(["ts", "sym"])
    if parts:
        tmp = f.with_suffix(".tmp")
        df.to_parquet(tmp, index=False)
        tmp.replace(f)
        for p in parts:                                      # the app's own part files, now inside the day's file
            p.unlink()
        d.rmdir()
    near = str(df[~df.next.astype(bool)].expiry.min())
    row = {"day": day, "minutes": int(df.ts.nunique()), "days_left": (dt.date.fromisoformat(near) - dt.date.fromisoformat(day)).days,
           **compare(df, float(cfg()["limit_pct"]))}
    out = Path(data_dir) / OUT
    try:
        have = json.loads(out.read_text())
    except (OSError, ValueError):
        have = {"days": {}}
    have["days"][day] = row
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(have, indent=1))
    tmp.replace(out)
    a, b = row["near"], row["next"]
    log(f"Next expiry {day}: {row['minutes']} minutes, {row['days_left']} days left; spread nearest {a.get('spread_pct')}% "
        f"({a.get('stocks_under', 0)} stocks under the limit), next {b.get('spread_pct')}% ({b.get('stocks_under', 0)})")
    return row


def last(data_dir) -> dict | None:
    try:
        days = json.loads((Path(data_dir) / OUT).read_text())["days"]
        return days[max(days)]
    except (OSError, ValueError, KeyError):
        return None
