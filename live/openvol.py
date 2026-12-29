"""V · Opening Volume: the stocks with the most unusual opening volume, bought with 4 lots and sold in parts (paper only).

Mandeep, 25 Dec 2026. Every number is a bullet in rules/opening_volume.json; this file is the gun.

Entry. After the first half hour every F&O stock's volume is divided by its own average of the same half hour on the
earlier recorded days. The 20 highest are the day's list. A green first candle asks for a call, a red one for a put, and
the buy comes when a finished 1-minute candle has gone past the first half hour's high (call) or low (put).

Exit, on every fresh price:
  1. the stop lies where 4 lots lose at most 60% of what they would make at a very good move (a share of the stock's
     usual day range), charges included;
  2. at +15% one lot is sold and the stop of the others moves to where the whole trade ends at zero after charges;
  3. once the very good move is there and the stock's momentum slows, two lots are sold;
  4. the last lot keeps half of its best gain, and is out at 15:15;
  5. when the day (booked and open) is Rs 20,000 up, lots are sold until that much is booked. If the day falls back to it,
     the rest is sold too. After that only the strongest names of the list are bought.

A stop is a price at which the app sells, not a promise: when an option jumps over it, the trade can still end a little
below zero after step 2.

A trade is one row in the paper ledger. A part that is sold becomes a row of its own, with its own charges.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path

from . import fillcheck, paper, session
from .clock import IST
from .practice import is_practice

RULES = Path(__file__).resolve().parents[1] / "rules" / "opening_volume.json"
DIR = "opening_volume"                      # data/opening_volume/<source>_<day>.json: the averages the day started with
KIND = "opening_volume"
_C: dict = {}


def cfg() -> dict:
    mt = RULES.stat().st_mtime
    if _C.get("mt") != mt:
        c = json.loads(RULES.read_text())
        dt.date.fromisoformat(c["valid_from"])
        if not (c["free_lots"] + c["peak_lots"] < c["lots"] and 0 < c["loss_share_of_profit"] < 1
                and 0 < c["min_stop_pct"] < c["max_stop_pct"] < 100 and 0 <= c["trail_keep"] < 1 and c["day_lock"] > 0):
            raise ValueError("rules/opening_volume.json: the lots, stops or limits do not fit together")
        _C.update(mt=mt, c=c)
    return _C["c"]


def spec(c: dict) -> dict:
    return {"name": c["name"], "short": "Unusual opening volume, 4 lots, sold in parts", "review": "show", "ranked": True,
            "capital": c["capital"], "pick": {"own_risk": True},
            "explain": (f"The {c['top']} stocks with the most unusual volume in the first {c['first_min']} minutes. Buys "
                        f"{c['lots']} lots on the break of that range. Sells {c['free_lots']} lot at +{c['free_at_pct']}%, "
                        f"{c['peak_lots']} when a big move slows, and trails the last. Books ₹{c['day_lock']:,} once the day "
                        f"is up that much. The numbers stay fixed until {c['test_until']}."),
            "paper": {"max_open": 99, "max_trades_day": 999, "max_lots": c["lots"], "stop_pct": c["max_stop_pct"],
                      "max_daily_loss_pct": 100, "cooloff_min": 0, "profit_lock": 0, "max_hold_min": 400}}


# ---------------------------------------------------------------- the money of a part sale
def fees(entry: float, exit: float, qty: int, orders: int) -> float:
    from lab.engine import charge_amount
    return charge_amount(entry * qty, exit * qty, orders)


def net_of(entry: float, exit: float, qty: int, orders: int = 2) -> float:
    return (exit - entry) * qty - fees(entry, exit, qty, orders)


def price_for(net: float, entry: float, qty: int, orders: int) -> float:
    """The exit price at which these lots bring `net` after charges (the charges are linear in the exit price)."""
    a, b = net_of(entry, 0.0, qty, orders), net_of(entry, entry, qty, orders)
    return max(0.0, (net - a) / (b - a) * entry)


def plan(entry: float, lot: int, spot: float, day_range_pct: float, c: dict) -> dict | None:
    """The very good move, the profit it would bring on all lots and the stop that risks at most 60% of it.
    None when that stop is so close that the option's ordinary jitter would hit it."""
    qty = lot * int(c["lots"])
    good = c["option_delta"] * c["good_move_of_day_range"] * day_range_pct / 100 * spot / entry
    profit = net_of(entry, entry * (1 + good), qty, 4)
    if profit <= 0:
        return None
    stop = max(price_for(-c["loss_share_of_profit"] * profit, entry, qty, 2), entry * (1 - c["max_stop_pct"] / 100))
    if 1 - stop / entry < c["min_stop_pct"] / 100:
        return None
    return {"good": round(good, 4), "profit": round(profit), "loss": round(-net_of(entry, stop, qty)), "stop": round(stop, 2)}


def slowing(closes: list, side: int, c: dict) -> bool:
    """`closes`: the stock's finished 1-minute closes, from slow_minutes before the entry on."""
    n = int(c["slow_minutes"])
    v = [side * (closes[i] - closes[i - n]) for i in range(n, len(closes))]
    return bool(v) and v[-1] <= c["slow_share"] * max(max(v), 0.0)


# ---------------------------------------------------------------- what is usual for each stock
def _factor(actions: list, sym: str, after: str, upto: str) -> float:
    f = 1.0
    for r in actions:
        if r.get("sym") == sym and r.get("factor") and after < r["ex_date"] <= upto:
            f *= float(r["factor"])
    return f


def baseline(data_dir, source: str, day: str, c: dict) -> dict:
    """Per stock: its average first-half-hour volume and day range on the last complete recorded days before `day`.
    A split or bonus since then changes the number of shares: the older volumes are put on today's scale."""
    import pandas as pd
    from lab import histwin
    from . import corpact
    since = histwin.since().isoformat()
    source = "upstox" if is_practice(source) else source
    files = sorted((Path(data_dir) / "recordings").glob(f"{source}_????-??-??_bars.parquet"), reverse=True)
    actions = corpact.load(data_dir).get("rows") or []
    vol, rng, used = {}, {}, []
    for f in files:
        d = f.name[len(source) + 1:len(source) + 11]
        if not since <= d < day:
            continue
        if len(used) >= int(c["history_days"]):
            break
        start, end = session.bounds(d)
        b = pd.read_parquet(f, columns=["sym", "t", "o", "h", "l", "v"])
        b = b[(b.t >= start) & (b.t < end)].sort_values("t")
        first = b[b.t < start + 60 * c["first_min"]]
        if first.t.nunique() < c["first_min"] or b.t.nunique() < c["min_day_minutes"]:
            continue                                 # the app started late or stopped early that day
        used.append(d)
        for sym, v in first.groupby("sym").v.sum().items():
            if v > 0:
                vol.setdefault(sym, []).append(float(v) / _factor(actions, sym, d, day))
        g = b.groupby("sym")
        for sym, r in ((g.h.max() - g.l.min()) / g.o.first() * 100).items():
            rng.setdefault(sym, []).append(float(r))
    need = int(c["min_history_days"])
    return {"day": day, "days": sorted(used),
            "syms": {s: [round(sum(v) / len(v), 2), round(sum(rng[s]) / len(rng[s]), 4)]
                     for s, v in sorted(vol.items()) if len(v) >= need and rng.get(s)}}


def opening_minutes(rows: list, start: float, c: dict) -> int:
    return len({b[0] for b in rows or [] if start <= b[0] < start + 60 * c["first_min"]})


def rank(base: dict, bars: dict, start: float, c: dict) -> list:
    """The day's list. bars: {sym: [[minute, o, h, l, c, v], ...]} of today."""
    end = start + 60 * c["first_min"]
    rows = []
    for sym, (usual, day_range) in base["syms"].items():
        f = sorted((b for b in bars.get(sym) or [] if start <= b[0] < end), key=lambda b: b[0])
        if len({b[0] for b in f}) < c["min_first_bars"] or usual <= 0:
            continue
        ratio = sum(b[5] or 0 for b in f) / usual
        if ratio >= c["min_ratio"]:
            move = f[-1][4] - f[0][1]
            rows.append({"sym": sym, "ratio": round(ratio, 3), "side": (move > 0) - (move < 0), "range": day_range,
                         "high": max(b[2] for b in f), "low": min(b[3] for b in f)})
    rows.sort(key=lambda r: (-r["ratio"], r["sym"]))
    return [dict(r, rank=i) for i, r in enumerate(rows[:int(c["top"])], 1)]


# ---------------------------------------------------------------- the ledger: sells in parts
class PartsBook(paper.PaperBook):
    """A paper account whose trades leave in parts. Entries, cash and records are the common ones."""

    def __init__(self, *a, owner=None, **k):
        super().__init__(*a, **k)
        self.owner = owner
        self._good: dict = {}                    # trade id -> its last usable bid: what an option without one counts as

    def guard(self, now) -> dict:
        rows = self.today(now)
        done = self.owner.locked(now) or self.owner.stopped(now)
        return {"blocked": False, "why": None, "booked_today": round(sum(t["net"] or 0 for t in rows if t["status"] == "closed"), 2),
                "trades_today": len({t["entry_ts"] for t in rows}), "loss_limit": 0, "risk_per_trade": 0, "day_done": bool(done)}

    def today(self, now) -> list:
        day = now.date().isoformat()
        return [t for t in self.store.trades(source=self.source, limit=1000) if t["day"] == day]

    def summary(self, state=None) -> dict:
        """The common summary counts rows. A trade sold in three parts is one trade here."""
        out = super().summary(state)
        whole: dict = {}
        for t in self.store.trades(source=self.source, limit=2000):
            if t["status"] not in ("open", "closed"):    # a voided fill counts nowhere
                continue
            w = whole.setdefault((t["opt_key"], t["entry_ts"]), [0.0, False])
            w[0] += t["net"] or 0
            w[1] |= t["status"] == "open"
        done = [n for n, still in whole.values() if not still]
        out.update(n=len(done), win_rate=round(100 * sum(n > 0 for n in done) / len(done)) if done else None, parts=len(out["closed"]))
        return out

    def _sell(self, t: dict, lots: int, px: float, now, reason: str, und=None) -> float:
        """Sell some lots of an open row. The last lots close the row, a part becomes a closed row of its own. The buy was
        one order: only the first part pays its brokerage."""
        first = not any(x["status"] == "closed" and x["opt_key"] == t["opt_key"] and x["entry_ts"] == t["entry_ts"]
                        for x in self.today(now))
        lots = min(int(lots), int(t["lots"]))
        qty = int(t["lot"]) * lots
        gross = round((px - t["entry"]) * qty, 2)
        cost = round(fees(t["entry"], px, qty, 2 if first else 1), 2)
        done = dict(exit_ts=now.timestamp(), exit=px, reason=reason, status="closed", gross=gross, costs=cost,
                    net=round(gross - cost, 2), last=px)
        fillcheck.note(self.source, t["opt_key"], "sell", qty, int(t["lot"]), px, now.timestamp(), now.date().isoformat())   # 4.05
        if und is not None and getattr(und, "ltp", None):
            done.update(und_exit=und.ltp, und_last=und.ltp)
        left = int(t["lots"]) - lots
        if left:
            share = {"lots": lots, "qty": qty, "capital": round(t["entry"] * qty, 2)}
            keep = {"lots": left, "qty": int(t["lot"]) * left, "capital": round(t["entry"] * int(t["lot"]) * left, 2)}
            self.store.update_trade(t["id"], **keep)
            self.store.add_trade({**{k: v for k, v in t.items() if k != "id" and not isinstance(v, (dict, list))}, **share, **done,
                                  "plan": json.dumps({"style": "part", "of": t["id"]})})
            t.update(keep)
        else:
            self.store.update_trade(t["id"], **done)
            t.update(lots=0, status="closed")
        paper.VER[0] += 1
        self.log(f"Paper SELL {t['label']} × {lots} @ {px:.2f} ({reason}) net ₹{done['net']:,.0f}")
        return done["net"]

    def _update(self, state, now, force_close, fast):
        rows = self.open_trades()
        if not rows:
            return []
        from .state import fill_gap_for, quote_lagged
        c, own = self.owner.c, self.owner
        gap = fill_gap_for(now.date().isoformat())
        over = force_close or now.strftime("%H:%M") >= self.cfg["exit_time"]
        booked = sum(t["net"] or 0 for t in self.today(now) if t["status"] == "closed")
        sold, live = [], []

        def sell(t, lots, px, why, und):
            nonlocal booked
            booked += self._sell(t, lots, px, now, why, und)
            sold.append(t["id"])

        for t in (dict(r) for r in rows):
            inst = state.get(t["opt_key"])
            und = state.get(t["und_key"]) if t.get("und_key") else None
            bid = (getattr(inst, "bid", None) or 0) if inst else 0
            if over:
                last = bid or (getattr(inst, "ltp", None) if inst else None) or t["last"] or t["entry"]
                sell(t, t["lots"], last, "end of day", und)
                continue
            if bid <= 0:                                 # nobody is bidding right now: nothing can be sold
                live.append((t, self._good.get(t["id"], t["entry"]), False))
                continue
            p = json.loads(t.get("plan") or "null") or {"style": "parts", "stage": 0}
            was = (t["peak"], t["stop"], t.get("plan"))
            if bid <= t["stop"]:
                sell(t, t["lots"], bid, ("stop loss", "no-loss stop", "trailing stop")[p["stage"]], und)
                continue
            lagged = quote_lagged(inst, gap)             # the stop keeps working on such a quote, profits wait for a fresh one
            if not lagged:
                self._good[t["id"]] = bid
                t["peak"] = max(t["peak"] or 0, bid)
                if p["stage"] == 0 and bid >= t["entry"] * (1 + c["free_at_pct"] / 100):
                    if t["lots"] > 1:                    # the day's booking may have left one lot: that one trails
                        sell(t, min(c["free_lots"], t["lots"] - 1), bid, "1 lot: the rest is free of loss", und)
                    made = sum(x["net"] or 0 for x in self.today(now) if x["status"] == "closed"
                               and x["opt_key"] == t["opt_key"] and x["entry_ts"] == t["entry_ts"])
                    zero = price_for(-made, t["entry"], int(t["lot"]) * int(t["lots"]), 1)
                    t["stop"] = max(t["stop"], round(zero + 0.005, 2))
                    p["stage"] = 1
                if p["stage"] == 1:
                    p["big"] = bool(p.get("big") or bid >= t["target"])
                    if t["lots"] == 1:
                        p["stage"] = 2
                    elif p["big"] and own.slow(t, now):
                        sell(t, min(c["peak_lots"], t["lots"] - 1), bid, "2 lots: the big move slowed", und)
                        p["stage"] = 2
                if p["stage"] == 2:
                    t["stop"] = max(t["stop"], round(t["entry"] + c["trail_keep"] * (t["peak"] - t["entry"]), 2))
            t["plan"] = json.dumps(p)
            new = {"peak": t["peak"], "stop": t["stop"], "plan": t["plan"]} if (t["peak"], t["stop"], t["plan"]) != was else {}
            if not fast:
                new.update(last=inst.ltp or bid, **({"und_last": und.ltp} if und is not None and und.ltp else {}))
            if new:
                self.store.update_trade(t["id"], **new)
            live.append((t, self._good.get(t["id"], t["entry"]), not lagged))
        if not over:
            self._day(live, booked, now, sell)
        return sold

    def _day(self, live, booked, now, sell):
        """The day's money: Rs 20,000 is booked once the day is that much up, and kept."""
        c, own = self.owner.c, self.owner
        parted = {(x["opt_key"], x["entry_ts"]) for x in self.today(now) if x["status"] == "closed"}
        orders = lambda t: 1 if (t["opt_key"], t["entry_ts"]) in parted else 2
        worth = lambda t, px, lots: net_of(t["entry"], px, int(t["lot"]) * lots, orders(t))
        total = booked + sum(worth(t, px, t["lots"]) for t, px, _ in live)
        now_ = [(t, px) for t, px, ok in live if ok]           # what can be sold at this moment
        if own.locked(now):
            if total <= c["day_lock"]:
                for t, px in now_:
                    sell(t, t["lots"], px, "the day's profit is kept", None)
        elif total >= c["day_lock"]:
            own.lock(now, total)
            for t, px in sorted(now_, key=lambda x: -worth(x[0], x[1], 1)):       # the best lots first
                if booked >= c["day_lock"] or worth(t, px, 1) <= 0:
                    break
                n = next((k for k in range(1, int(t["lots"])) if booked + worth(t, px, k) >= c["day_lock"]), int(t["lots"]))
                booked += worth(t, px, n)
                sell(t, n, px, f"day at ₹{c['day_lock']:,}: booked", None)
        elif c.get("day_loss") and total <= -float(c["day_loss"]) and (live or not own.stopped(now)):
            if not own.stopped(now):
                own.stop_day(now, total)
            for t, px in now_:
                sell(t, t["lots"], px, "day's loss limit", None)


# ---------------------------------------------------------------- the day's list and the buys
class OpeningVolume:
    def __init__(self, group, c: dict):
        self.group, self.c, self.id = group, c, c["id"]
        self.base = None                         # a new object every day: the session recording keeps it (tape.OUTSIDE)
        self.why = "waiting for the market"
        self._making = None
        self._day_state = {}
        self.minute = None
        self.missed: dict = {}

    def make_book(self, cfg_, log, on_open):
        return PartsBook(self.group.store, f"{self.group.source}#{self.id}", cfg_, log, on_open=on_open, owner=self)

    # -- what the day remembers (a restart goes on with the same list; a replay never reads what live knew later)
    def _state(self, now) -> dict:
        day = now.date().isoformat()
        if self._day_state.get("day") != day:
            s = self.group.store.get(f"openvol:{self.group.source}") or {}
            s = s if s.get("day") == day else {"day": day}
            for k in ("picks", "lock", "stop"):
                if s.get(k) and s[k]["at"] > now.timestamp():
                    s.pop(k)
            s["no"] = {k: v for k, v in (s.get("no") or {}).items() if v[0] <= now.timestamp()}
            self._day_state = s
        return self._day_state

    def _save(self, now, key, value):
        s = self._state(now)
        s[key] = {"at": now.timestamp(), "v": value}
        self.group.store.put(f"openvol:{self.group.source}", s)

    def locked(self, now) -> bool:
        return bool(self._state(now).get("lock"))

    def stopped(self, now) -> bool:
        return bool(self._state(now).get("stop"))

    def lock(self, now, total):
        self._save(now, "lock", round(total))
        self.group.log(f"{self.c['name']}: the day is ₹{total:,.0f} up, ₹{self.c['day_lock']:,} is booked")

    def stop_day(self, now, total):
        self._save(now, "stop", round(total))
        self.group.log(f"{self.c['name']}: the day's loss limit is reached (₹{total:,.0f})")

    def picks(self, now) -> list | None:
        p = self._state(now).get("picks")
        return p["v"] if p else None

    def slow(self, t: dict, now) -> bool:
        n = int(self.c["slow_minutes"])
        since = int(t["entry_ts"] // 60) * 60 - 60 * (n + 1)
        rows = [b for b in self.group.bars(t["sym"]) if since <= b[0] and b[0] + 60 <= now.timestamp()]
        return slowing([b[4] for b in rows], 1 if t["side"] == "CE" else -1, self.c)

    # -- the averages
    def _enabled(self, now) -> bool:
        g = self.group
        return now.date().isoformat() >= self.c["valid_from"] and (
            not is_practice(g.source) or (g.source == "replay" and g.replay_day == now.date().isoformat()))

    def _base_for(self, day: str):
        if self.base and self.base["day"] == day:
            return self.base
        g = self.group
        f = Path(g.data_dir) / DIR / f"upstox_{day}.json" if g.data_dir else None
        if f is not None and f.exists():
            try:
                b = json.loads(f.read_text())
                if b["day"] == day and b["syms"]:
                    self.base = b
                    return b
            except Exception as exc:
                g.log(f"{self.c['name']}: saved averages unreadable, made again ({exc})")
        if g.data_dir is None:
            return None

        def make():
            try:
                b = baseline(g.data_dir, g.source, day, self.c)
                if b["syms"]:
                    if not is_practice(g.source):
                        f.parent.mkdir(parents=True, exist_ok=True)
                        tmp = f.with_suffix(".tmp")
                        tmp.write_text(json.dumps(b))
                        tmp.replace(f)
                    self.base = b
                else:
                    self.why = f"only {len(b['days'])} complete recorded days before today, {self.c['min_history_days']} are needed"
            except Exception as exc:
                self.why = f"the usual volumes could not be read: {exc}"
                g.log(f"{self.c['name']}: {self.why}")

        if is_practice(g.source):
            make()                                       # a replay waits for it: the same minute as live
        elif self._making is None or self._making[0] != day or (not self._making[1].is_alive() and self.minute % 600 == 0):
            th = threading.Thread(target=make, daemon=True, name="opening-volume")
            self._making = (day, th)
            th.start()
        return self.base if self.base and self.base["day"] == day else None

    # -- once a minute, from the engine's loop
    def flush(self, state, now):
        minute = int(now.timestamp() // 60) * 60
        if self.minute == minute or not self._enabled(now):
            return
        self.minute = minute
        g, c, day = self.group, self.c, now.date().isoformat()
        if g.bars is None or g.option is None or g.stock is None:
            return
        start, end = session.bounds(day)
        if end - start < 5 * 3600:
            self.why = "short session: no trades"
            return
        base = self._base_for(day)
        at = start + 60 * c["first_min"]
        if minute < at:
            self.why = f"the list comes at {dt.datetime.fromtimestamp(at, IST):%H:%M}"
            return
        if minute >= end:
            return
        rows = self.picks(now)
        if rows is None:
            if base is None:
                return
            names = [s for s in base["syms"] if g.stock(s)]
            bars = {s: g.bars(s) for s in names}
            # After a late start the opening candles are filled in stock by stock (24 Dec 2026: login 09:25, the last at
            # 09:56). A list made before that ranks half-filled stocks by volumes that are too small.
            short = [s for s in names if opening_minutes(bars[s], start, c) < c["min_first_bars"]]
            if len(short) > c["max_missing_share"] * len(names) and minute < at + 60 * c["wait_for_candles_min"]:
                self.why = f"waiting for the opening candles of {len(short)} of {len(names)} stocks"
                return
            rows = rank({"syms": {s: base["syms"][s] for s in names}}, bars, start, c)
            if not rows:
                self.why = "no stock has a complete first half hour with unusual volume"
                return
            self._save(now, "picks", rows)
            g.log(f"{c['name']}: today's list: " + ", ".join(f"{r['sym']} {r['ratio']:.1f}x" for r in rows[:8]) + " …")
        self.why = None
        bk = g.books.get(self.id)
        if not bk or not bk.allow_entries or not bk.cfg.get("auto") or now.strftime("%H:%M") > c["last_entry"]:
            return
        taken = {t["sym"] for t in bk.today(now)}
        due = []
        for r in rows:
            if r["sym"] in taken or r["sym"] in self._state(now).get("no", {}) or not r["side"]:
                continue
            for b in g.bars(r["sym"]):
                if at <= b[0] and b[0] + 60 <= now.timestamp() and (b[2] > r["high"] if r["side"] > 0 else b[3] < r["low"]):
                    due.append((b[0], r["rank"], r))
                    break
        for t0, _, r in sorted(due, key=lambda x: x[:2]):
            late = now.timestamp() - (t0 + 60) > c["entry_within_s"]
            why = self.missed.get(r["sym"], "the break came before the list or the app was ready") if late else self._buy(bk, r, state, now)
            if why is None:
                g._count(self.id, now, None)
                continue
            self.missed[r["sym"]] = why
            if late or not why.startswith("waiting"):
                s = self._state(now)
                s.setdefault("no", {})[r["sym"]] = [now.timestamp(), why]
                g.store.put(f"openvol:{g.source}", s)
                g._count(self.id, now, why)

    def _buy(self, bk, r: dict, state, now) -> str | None:
        """None: bought. "waiting ...": asked again next minute, for three minutes. Anything else is final for the day."""
        c, g = self.c, self.group
        if self.stopped(now):
            return "the day's loss limit was reached"
        if self.locked(now) and not (r["rank"] <= c["strong_rank"] and r["ratio"] >= c["strong_ratio"]):
            return f"₹{c['day_lock']:,} is booked today: only the strongest names now"
        u = g.stock(r["sym"])
        opt = g.option(r["sym"], "up" if r["side"] > 0 else "down")
        q = state.get(opt["key"]) if opt else None
        if q is None or not (q.bid or 0) > 0 or not (q.ask or 0) >= q.bid:
            return "waiting for a price of the option"
        if now.timestamp() - (getattr(q, "_qt", None) or 0) > c["quote_max_seconds"]:
            return "waiting for a fresh price of the option"
        if (q.ask - q.bid) / ((q.ask + q.bid) / 2) * 100 >= c["max_spread_pct"]:
            return "the option's bid and ask are too far apart"
        und = state.get(u.key)
        if und is None or not und.ltp:
            return "waiting for the stock's price"
        from .state import fill_gap_for, quote_lagged
        closed = bk.market_ok(state, now, opt["key"], u.key)
        if closed or quote_lagged(q, fill_gap_for(now.date().isoformat())):
            return "waiting: " + (closed or "the option's quote is far from its last price")
        p = plan(float(q.ask), int(opt["lot"]), float(und.ltp), r["range"], c)
        if p is None:
            return "a stop within 60% of the expected profit would be too close"
        if bk.need(q.ask, int(opt["lot"]), 1, und.ltp) * c["lots"] > bk.free_cash(state):
            return f"not enough free money for {c['lots']} lots"
        tid = bk._open(state, now, sym=r["sym"], kind=KIND, opt=opt, entry=float(q.ask), ltp=q.ltp, lots=c["lots"], direction=1,
                       manual=0, und_key=u.key, route=f"ov:{r['rank']}:{r['ratio']:.1f}",
                       why=f"opening volume {r['ratio']:.1f}x, rank {r['rank']}",
                       exit=[p["good"] * 100, (1 - p["stop"] / q.ask) * 100, 400])
        if not tid:
            return "waiting: " + (bk.last_why or "the paper account said no")
        bk.store.update_trade(tid, plan=json.dumps({"style": "parts", "stage": 0, "aim": p["profit"], "risk": p["loss"]}))
        return None

    # -- the page
    def view(self, now) -> dict:
        s = self._state(now)
        c = self.c
        taken = {t["sym"] for t in self.group.books[self.id].today(now)} if self.id in self.group.books else set()
        return {"id": self.id, "name": c["name"], "valid_from": c["valid_from"], "test_until": c["test_until"],
                "status": None if self.picks(now) else self.why, "locked": (s.get("lock") or {}).get("v"), "stopped": (s.get("stop") or {}).get("v"),
                "day_lock": c["day_lock"], "history": (self.base or {}).get("days"),
                "rules": {k: c[k] for k in ("lots", "free_lots", "free_at_pct", "peak_lots", "trail_keep", "loss_share_of_profit",
                                            "max_stop_pct", "day_loss", "strong_rank", "strong_ratio", "top", "first_min")},
                "picks": [{"rank": r["rank"], "sym": r["sym"], "ratio": r["ratio"], "side": r["side"],
                           "level": r["high"] if r["side"] > 0 else r["low"],
                           "state": "bought" if r["sym"] in taken else (s.get("no") or {}).get(r["sym"], [0, None])[1]
                           or ("no direction" if not r["side"] else "waiting for the break")} for r in self.picks(now) or []]}


def exit_words(t: dict) -> dict | None:
    """The plain words for an open row on the Paper page (paper.exit_view)."""
    try:
        p = json.loads(t.get("plan") or "null") or {}
        if p.get("style") != "parts":
            return None
        c = cfg()
        nxt = (f"1 lot out at {t['entry'] * (1 + c['free_at_pct'] / 100):.2f}",
               f"2 lots out when the move slows after {t['target']:.2f}", "the last lot trails")[p["stage"]]
        return {"style": "parts", "next": nxt, "premium_stop": t["stop"], "aim": p.get("aim"), "risk": p.get("risk"),
                "words": f"{nxt}; all out at {t['stop']:.2f} or at 15:15"}
    except Exception:
        return None

