"""4.07 Swing F&O: calls held for days, from the analysis to the paper trade, once a day at 15:18 (paper only).

Mandeep, 30 Dec 2026, 16:15: "swing fno ka system banao aur pura funnel analysis se lekar trade tak sab banana hai". Every number
is a bullet in rules/swing.json; this file and lab/swingdata.py (candles, facts, ranking) are the gun.

The funnel, at 15:18 with today's nearly finished candle:
  every F&O share -> strong against the others -> one of the account's setups stands today -> the monthly expiry has the right
  number of sessions left -> no split or bonus on the way -> its at-the-money call can be bought (spread, price of one lot)
  -> not held already -> the strongest ones, as far as places and money go -> bought on paper, at the quantity really there.

The exits, looked at once a day at the same time, exits first: 40% down; half of a gain that was above 40% is gone; 15
sessions; three sessions before the expiry (stock options end in delivery of the shares). Nothing is sold in between: the five
years it was tested on had one price a day.

Evenings (its own thread, outside market hours): NSE's daily files, every share's analysis, the frozen lists, and the official
closing prices of what is held, for a day the app was off.

Paper only: no broker order, no real account. Its own book in data/swing/book.json: no other account, alert or model reads it.
Quotes: one Dhan market-data call through lab/dhan.py, or the app's own feed when Dhan does not answer.
"""
from __future__ import annotations

import datetime as dt
import os
import threading
import time
from pathlib import Path

from lab import swingdata as SD
from . import corpact, errlog, session
from .fillcheck import walk
from .practice import is_practice
from .universe import contract_lot

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NO_FILES = "STOCKWAY_NO_DAILY_FILES"                      # set by tests/conftest.py: a test never downloads NSE's files
STEPS = (("all", "F&O shares looked at"), ("strong", "Strong against the others"), ("setup", "A setup stands today"),
         ("window", "Right number of sessions to the expiry"), ("clean", "No split, bonus or demerger on the way"),
         ("option", "The call can be bought"), ("free", "Not held already"), ("bought", "Bought on paper"))


# ---------------------------------------------------------------- the calendar
def sessions(a: dt.date, b: dt.date) -> int:
    """Market days after a, up to and with b."""
    n, d = 0, a
    while d < b:
        d += dt.timedelta(days=1)
        n += session.session(d) is not None
    return n


def contract(expiries: list, today: dt.date, acc: dict) -> tuple:
    """(expiry, sessions left): the nearest expiry with at least `nearest_from` sessions, as in the test."""
    for e in sorted(x for x in expiries if x > today):
        n = sessions(today, e)
        if n >= int(acc["nearest_from"]):
            return e, n
    return None, None


def window(expiries: list, today: dt.date, acc: dict) -> dict:
    """Can the account buy today, and if not, from which day on?"""
    lo, hi = acc["sessions_left"]
    e, n = contract(expiries, today, acc)
    out = {"expiry": e.isoformat() if e else None, "left": n, "open": bool(n is not None and lo <= n <= hi), "next": None, "until": None}
    d = today
    for _ in range(45):
        d += dt.timedelta(days=1)
        if session.session(d) is None:
            continue
        _, m = contract(expiries, d, acc)
        ok = m is not None and lo <= m <= hi
        if out["open"] and not ok:
            break
        if out["open"]:
            out["until"] = d.isoformat()
        elif ok:
            out["next"] = d.isoformat()
            break
    if out["open"] and not out["until"]:
        out["until"] = today.isoformat()
    return out


# ---------------------------------------------------------------- the funnel (pure: the same rows, quotes and book give the same trades)
def funnel(rows: list, find, held: set, places: int, money: float, capital: float, c: dict) -> dict:
    """rows: the F&O shares' facts at the decision. find(row) -> the call the rule wants, with its quote:
    {"why": words} when there is none, else {key, label, expiry, strike, left, lot, asks: [(price, quantity)], bid, ask}."""
    acc = c["account"]
    names = {s["id"]: s["name"] for s in c["setups"]}
    count = {k: 0 for k, _ in STEPS}
    count["all"] = len(rows)
    out, buys = [], []
    for r in sorted(rows, key=lambda x: (-(x.get("score") or 0), x["sym"])):
        if (r.get("score") or 0) < float(acc["min_score"]):
            continue
        count["strong"] += 1
        on = [s for s in (r.get("setups") or []) if s in acc["setups"]]
        if not on:
            continue
        count["setup"] += 1
        x = {"sym": r["sym"], "score": r["score"], "close": r["close"], "setups": [names[s] for s in on], "words": r.get("words")}
        out.append(x)
        o = find(r)
        x.update({k: o.get(k) for k in ("label", "key", "expiry", "strike", "left", "lot", "bid", "ask") if k in o})
        step = o.get("step")
        if o.get("why"):
            x.update(why=o["why"], at=step or "option")
            for k in ("window", "clean"):
                if step == k:
                    break
                count[k] += 1
            continue
        count["window"] += 1
        count["clean"] += 1
        spread = (o["ask"] - o["bid"]) / (o["ask"] + o["bid"]) * 200 if o.get("bid") and o.get("ask") else None
        lot = int(o["lot"])
        one = o["ask"] * lot if o.get("ask") else None
        x["spread_pct"], x["one_lot"] = (round(spread, 2) if spread is not None else None), (round(one) if one else None)
        if spread is None:
            x.update(why="no buyer or seller in the call", at="option")
            continue
        if spread > float(acc["max_spread_pct"]):
            x.update(why=f"spread {spread:.1f}% (limit {acc['max_spread_pct']:g}%)", at="option")
            continue
        if one > capital * float(acc["max_lot_pct"]) / 100:
            x.update(why=f"one lot costs ₹{one:,.0f}, more than {acc['max_lot_pct']:g}% of the account", at="option")
            continue
        count["option"] += 1
        if r["sym"] in held:
            x.update(why="held already", at="free")
            continue
        count["free"] += 1
        lots = max(1, int(capital * float(acc["premium_pct"]) / 100 // one))
        px, short = walk(o["asks"] or [(o["ask"], lot * lots)], lot * lots, "buy")
        if len(buys) >= min(int(acc["new_a_day"]), places):
            x.update(why="stronger names took today's places" if places else f"all {acc['max_open']} places are taken", at="bought")
            continue
        if px * lot * lots > money:
            x.update(why="not enough free money", at="bought")
            continue
        money -= px * lot * lots
        count["bought"] += 1
        x.update(at="done", lots=lots)
        buys.append({**x, "price": round(px, 2), "beyond": int(short), "setup_ids": on})
    return {"count": count, "names": out, "buys": buys}


def exit_reason(pct: float, peak: float, held: int, left: int, acc: dict) -> str | None:
    """Why the trade ends at this look, or None. The same rule as in the five-year test (research: claude/swing_1230.md)."""
    x = acc["exit"]
    if pct <= -float(x["stop_pct"]):
        return f"{x['stop_pct']:g}% down"
    if peak >= float(x["trail_from_pct"]) and pct <= peak * float(x["trail_keep"]):
        return f"half of its best gain ({peak:+.0f}%) is gone"
    if left <= int(x["sessions_before_expiry"]):
        return f"{x['sessions_before_expiry']} sessions before the expiry"
    if held >= int(x["max_sessions"]):
        return f"{x['max_sessions']} sessions held"
    return None


# ---------------------------------------------------------------- is it luck?
def luck(O, trades: list, c: dict, draws: int = 2000, seed: int = 7) -> dict | None:
    """The closed trades against calls picked blind on the same evenings: every F&O share's at-the-money call of the same expiry, sold
    by the same rule, all on NSE's official closing prices. p = how often blind picks did at least as well."""
    import numpy as np
    acc, done = c["account"], [t for t in trades if t["status"] == "closed"]
    if O is None or not len(O) or not done:
        return None
    O = O[(O.side == acc["side"])]
    days = sorted(O.day.unique())
    at = {d: i for i, d in enumerate(days)}

    def outcome(p: dict, i0: int, e0: float, left: int) -> float | None:
        peak, last = 0.0, None
        for n in range(1, int(acc["exit"]["max_sessions"]) + 1):
            if i0 + n >= len(days):
                return None
            y = p.get(days[i0 + n])
            last = y if y else last
            pct = ((last or e0) / e0 - 1) * 100
            peak = max(peak, pct)
            if exit_reason(pct, peak, n, left - n, acc):
                return pct
        return None
    pools, ours = [], []
    for t in done:
        i0 = at.get(t["day"])
        if i0 is None:
            continue
        g = O[(O.exp == t["expiry"]) & (O.day >= t["day"])]
        z = g[(g.day == t["day"]) & (g.v >= 200)]
        z = z.assign(far=(z.k / z.und - 1).abs()).sort_values("far").drop_duplicates("sym")
        z = z[z.far < .03]
        path = {k: dict(zip(x.day, x.c)) for k, x in g.merge(z[["sym", "k"]], on=["sym", "k"]).groupby("sym")}
        res = {r.sym: outcome(path.get(r.sym) or {}, i0, float(r.c), t["left"]) for r in z.itertuples()}
        mine = g[(g.sym == t["sym"]) & (abs(g.k - t["strike"]) < .01)]
        e0 = mine[mine.day == t["day"]].c
        me = outcome(dict(zip(mine.day, mine.c)), i0, float(e0.iloc[0]), t["left"]) if len(e0) else None
        blind = [v for v in res.values() if v is not None]
        if me is not None and len(blind) >= 20:
            ours.append(me)
            pools.append(np.array(blind))
    if not ours:
        return None
    rng = np.random.default_rng(seed)
    sums = sum(rng.choice(p, draws) for p in pools) / len(ours)
    return {"n": len(ours), "ours": round(float(np.mean(ours)), 1), "blind": round(float(np.median(sums)), 1), "p": round(float((sums >= np.mean(ours)).mean()), 3)}


def verdict(trades: list, lk: dict | None, c: dict) -> dict:
    """PASS or FAIL only after the written numbers of closed trades; before that, how far it is."""
    t = c["account"]["test"]
    done = [x for x in trades if x["status"] == "closed"]
    looks = list(t["looks"])
    out = {"closed": len(done), "looks": looks, "next": next((k for k in looks if k > len(done)), None), "state": "collecting"}
    past = [k for k in looks if k <= len(done)]
    if past:
        net = sum(x["net"] for x in done)
        good = net > 0 and lk is not None and lk["p"] * len(looks) < float(t["p"])
        out["state"] = "passed" if good else "failed" if len(past) == len(looks) else "not yet"
    return out


# ---------------------------------------------------------------- the account
class Swing:
    def __init__(self, engine):
        self.e, self.log = engine, engine.log
        self.dir = SD.folder(engine.data_dir)
        self.file = self.dir / "book.json"
        self.lock = threading.RLock()
        self.prev = self.dir / "book.prev.json"             # the book as it stood before today's first change
        self.b = SD.read_json(self.file, None) if self.file.exists() else {}
        lost = self.b is None
        if lost:                                           # unreadable: set aside, never written over
            self.file.replace(self.file.with_name(f"book.unreadable-{int(time.time())}.json"))
            self.b = SD.read_json(self.prev, {}) or {}
        for k, v in (("trades", []), ("days", {}), ("msgs", [])):
            self.b.setdefault(k, v)
        self.error, self.error_at = self.b.get("error"), self.b.get("error_at")
        self.files_error = None
        self.tried: dict = {}
        self.marked = self.files_try = 0.0
        self.live: dict = {}                               # open trade id -> the last price seen, for the page
        self.src = None
        self.busy = None                                   # the evening thread
        self.stop_ev = threading.Event()
        self.thread = None
        if lost:
            self._fail(f"the book could not be read: it was set aside, yesterday's copy with {len(self.b['trades'])} trades is used")

    # ---- running
    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, daemon=True, name="swing")
            self.thread.start()

    def stop(self):
        self.stop_ev.set()

    def _loop(self):
        while not self.stop_ev.is_set():
            try:
                self.tick(dt.datetime.now(IST))
            except Exception as e:
                self._fail(f"{type(e).__name__}: {e}")
                self.stop_ev.wait(60)
            self.stop_ev.wait(5)

    def _fail(self, text: str):
        self.error, self.error_at = str(text)[:200], dt.datetime.now(IST).strftime("%d %b %H:%M")
        self.b.update(error=self.error, error_at=self.error_at)
        errlog.note("Swing", self.error, self.log)

    def _ok(self):
        self.error = self.error_at = None
        self.b.update(error=None, error_at=None)

    def practice(self) -> bool:
        e = self.e
        return is_practice(getattr(e, "source", None) or e.cfg()["live"]["source"])

    def capital(self) -> float:
        p = getattr(self.e, "paper", None)
        return float((p.cfg.get("capital") if p is not None else None) or (self.e.cfg().get("paper") or {}).get("capital") or 500000)

    def tick(self, now: dt.datetime):
        c = SD.cfg()
        if not c["on"] or self.practice():
            return
        self._evening(now, c)
        acc, day = c["account"], now.date().isoformat()
        if not acc["on"] or day < c["valid_from"] or session.session(now.date()) is None:
            return
        hm = now.strftime("%H:%M")
        if acc["entry_at"] <= hm < acc["buy_until"] and day not in self.b["days"]:
            if time.time() - self.tried.get(day, 0) > 45:
                self.tried[day] = time.time()
                self.decide(now, c)
        elif hm >= acc["buy_until"] and day not in self.b["days"]:
            self.b["days"][day] = {"at": hm, "missed": True, "error": self.error or "the app was not ready at the decision time"}
            self._save()
        elif session.is_open(now) and self.open() and time.time() - self.marked > float(acc["mark_every_s"]):
            self.marked = time.time()
            self._look()

    def open(self) -> list:
        return [t for t in self.b["trades"] if t["status"] == "open"]

    def _save(self):
        with self.lock:
            for d in sorted(self.b["days"])[:-250]:
                self.b["days"].pop(d)
            self.b["msgs"] = self.b["msgs"][-200:]
            if self.file.exists() and (not self.prev.exists() or dt.date.fromtimestamp(self.prev.stat().st_mtime) < dt.date.today()):
                self.prev.write_bytes(self.file.read_bytes())
            SD.write_json(self.file, self.b)

    def _say(self, now, text: str, kind: str):
        self.b["msgs"].append({"ts": now.timestamp(), "kind": kind, "text": text})
        self.log(f"Swing: {text}")
        tg = getattr(self.e, "telegram", None)
        if tg is not None:
            try:
                tg.send(f"{'🟢' if kind == 'buy' else '🔵'} <b>Swing</b> (paper) " + text.replace("&", "&amp;").replace("<", "&lt;"))
            except Exception as e:
                self.log(f"Swing: Telegram message not sent: {e}")

    # ---- prices
    def quotes(self, keys: list) -> dict:
        """key -> {bid, ask, ltp, bids, asks}. Dhan's quote call first (five prices a side), the app's own feed for the rest."""
        out, why = {}, None
        d = self._dhan()
        ask = [k for k in dict.fromkeys(keys) if str(k).startswith("NSE_FO|")]
        if d is not None and ask:
            from .dhanrecord import quote_ticks
            from .nextexp import five
            rev = {("NSE_FNO", k.split("|", 1)[1]): k for k in ask}
            try:
                res = d.post("/marketfeed/quote", {"NSE_FNO": [int(s) for _, s in rev]}, tries=2)
                lv = five(res, rev)
                pairs = lambda a: list(zip(a[::2], a[1::2]))
                for t in quote_ticks(res, rev):
                    b, a = lv.get(t["key"]) or ([], [])
                    out[t["key"]] = {"bid": t.get("bid"), "ask": t.get("ask"), "ltp": t.get("ltp"), "bids": pairs(b), "asks": pairs(a), "src": "Dhan"}
            except Exception as e:
                why = str(e)[:120]
        st = getattr(self.e, "state", None)
        for k in keys:
            if (out.get(k) or {}).get("bid") or st is None:
                continue
            i = st.get(k)
            if i is not None and i.bid and i.ask:
                out[k] = {"bid": i.bid, "ask": i.ask, "ltp": i.ltp, "bids": [(i.bid, i.bidq or 0)] if i.bidq else [],
                          "asks": [(i.ask, i.askq or 0)] if i.askq else [], "src": "app"}
        self.src = f"Dhan did not answer ({why}): the app's own prices" if why else "Dhan" if d is not None else "the app's own prices"
        return out

    def _dhan(self):
        try:
            from lab.dhan import Dhan
            from lab.dhan_token import latest
            lab = self.e.cfg().get("lab") or {}
            tok = latest() or lab.get("dhan_token")
            return Dhan(lab["dhan_client_id"], tok, per_sec=1.0) if tok and lab.get("dhan_client_id") else None
        except Exception:
            return None

    def _look(self):
        """Between the decisions: the open trades' prices for the page only. Nothing is sold here."""
        q = self.quotes([t["key"] for t in self.open()])
        for t in self.open():
            x = q.get(t["key"]) or {}
            if x.get("bid"):
                self.live[t["id"]] = {"ts": time.time(), "bid": x["bid"], "pct": round((x["bid"] / t["entry"] - 1) * 100, 1)}

    # ---- the decision
    def candles(self) -> dict:
        """Today's candle so far of every F&O share: [open, high, low, last, volume]."""
        out, st = {}, self.e.state
        for u in self.e.uni.stocks:
            i = st.get(u.key)
            if i is not None and i.ltp and i.day_o and i.day_h and i.day_l:
                out[u.symbol] = [float(i.day_o), max(float(i.day_h), float(i.ltp)), min(float(i.day_l), float(i.ltp)), float(i.ltp), float(i.vol or 0)]
        return out

    def decide(self, now: dt.datetime, c: dict, facts=None):
        """Once a day: the exits, then the funnel and the buys. Tried again every minute until buy_until when something is missing."""
        acc, day = c["account"], now.date().isoformat()
        uni = getattr(self.e, "uni", None)
        if uni is None:
            return self._fail("no list of F&O shares yet")
        cap = self.capital()
        self._exits(now, acc)
        out = {"at": now.strftime("%H:%M"), "sold": sum(t.get("exit_day") == day for t in self.b["trades"]), "source": self.src}
        exps = sorted({e for u in uni.stocks for e in u.expiries})
        out["window"] = window(exps, now.date(), acc)
        lv = self.candles()
        if len(lv) < 0.6 * len(uni.stocks):
            return self._fail(f"live candles of only {len(lv)} of {len(uni.stocks)} F&O shares: no new trade until they are there")
        if facts is None:
            from lab import proc
            proc.run("swing", self.e.data_dir, log=lambda m: None, live=lv, day=day)
            facts = SD.read_json(self.dir / "decide.json", {}) or {}
        if facts.get("day") != day or facts.get("error"):
            return self._fail(facts.get("error") or "today's facts were not ready")
        want = session.prev_session(now.date()).isoformat()
        if (facts.get("candles_to") or "") < want:
            return self._fail(f"NSE's daily candles end on {facts.get('candles_to')}, not on {want}: nothing is bought on old facts")
        rows = facts["shares"]
        acts = {s for s in (r["sym"] for r in rows)
                if any(a.get("kind") in ("split", "bonus", "demerger") for a in corpact.near(self.e.data_dir, s, now.date(), int(acc["no_action_days"])))}
        picked: dict = {}
        for r in rows:
            if (r.get("score") or 0) < float(acc["min_score"]) or not set(r.get("setups") or []) & set(acc["setups"]):
                continue
            u = uni.underlyings.get(r["sym"])
            e, left = contract(u.expiries, now.date(), acc) if u is not None else (None, None)
            lo, hi = acc["sessions_left"]
            if e is None or not lo <= left <= hi:
                picked[r["sym"]] = {"step": "window", "why": f"{left if left is not None else 'no'} sessions to the expiry (the rule buys with {lo} to {hi})"}
                continue
            if r["sym"] in acts:
                picked[r["sym"]] = {"step": "clean", "why": "a split, bonus or demerger falls into the time it would be held"}
                continue
            ks = u.strikes(e)
            k = min(ks, key=lambda x: (abs(x - r["close"]), x)) if ks else None
            o = u.chains[e][k].get(acc["side"]) if k is not None else None
            if o is None:
                picked[r["sym"]] = {"step": "option", "why": "no at-the-money call in the list"}
                continue
            picked[r["sym"]] = {"key": o.key, "label": f"{r['sym']} {k:g} {acc['side']} {e:%d %b}", "expiry": e.isoformat(), "strike": float(k),
                                "left": left, "lot": contract_lot(r["sym"], e.isoformat(), u.lot)}
        q = self.quotes([x["key"] for x in picked.values() if x.get("key")])
        out["source"] = self.src

        def find(r):
            x = picked[r["sym"]]
            y = q.get(x.get("key")) or {}
            return {**x, "asks": y.get("asks") or [], "bid": y.get("bid"), "ask": y.get("ask")}
        op = self.open()
        free = cap + sum(t.get("net") or 0 for t in self.b["trades"] if t["status"] == "closed") - sum(t["paid"] for t in op)
        f = funnel(rows, find, {t["sym"] for t in op}, int(acc["max_open"]) - len(op), free, cap, c)
        out.update(count=f["count"], names=f["names"])
        for x in f["buys"]:
            self._buy(now, x, acc)
        self.b["days"][day] = out
        self._ok()
        self._save()

    def _buy(self, now, x: dict, acc: dict):
        qty = x["lot"] * x["lots"]
        t = {"id": max([y["id"] for y in self.b["trades"]] or [0]) + 1, "status": "open", "day": now.date().isoformat(), "at": now.strftime("%H:%M"),
             "sym": x["sym"], "key": x["key"], "label": x["label"], "expiry": x["expiry"], "strike": x["strike"], "side": acc["side"], "left": x["left"],
             "lot": x["lot"], "lots": x["lots"], "qty": qty, "entry": x["price"], "paid": round(x["price"] * qty, 2), "spot": x["close"],
             "setups": x["setups"], "score": x["score"], "words": x["words"], "spread_pct": x["spread_pct"], "peak": 0.0, "marks": []}
        self.b["trades"].append(t)
        e = acc["exit"]
        self._say(now, f"BUY {t['label']} at ₹{t['entry']:.2f}, {t['lots']} lot{'s' if t['lots'] > 1 else ''} (₹{t['paid']:,.0f}). Why: {', '.join(x['setups'])}; "
                       f"stronger than {x['score']:.0f}% of the F&O shares. Looked at once a day at {acc['entry_at']}: out at ₹{t['entry'] * (1 - e['stop_pct'] / 100):.2f} or lower, "
                       f"when half of a gain above {e['trail_from_pct']:g}% is gone, or after {e['max_sessions']} sessions.", "buy")

    def _exits(self, now: dt.datetime, acc: dict):
        """Every open trade's look of the day. No price: said, and looked at again the next minute until buy_until."""
        from .paper import costs
        op, day = self.open(), now.date().isoformat()
        if not op:
            return
        q = self.quotes([t["key"] for t in op])
        blind = []
        for t in op:
            if t["marks"] and t["marks"][-1][0] == day:
                continue
            x = q.get(t["key"]) or {}
            got = walk(x.get("bids") or ([(x["bid"], t["qty"])] if x.get("bid") else []), t["qty"], "sell")
            if not got:
                blind.append(t["label"])
                continue
            px = round(got[0], 2)
            pct = (px / t["entry"] - 1) * 100
            t["peak"] = round(max(t["peak"], pct), 2)
            t["marks"].append([day, px])
            left = sessions(now.date(), dt.date.fromisoformat(t["expiry"]))
            why = exit_reason(pct, t["peak"], sessions(dt.date.fromisoformat(t["day"]), now.date()), left, acc)
            if not why and any(a.get("kind") in ("split", "bonus", "demerger") for a in corpact.near(self.e.data_dir, t["sym"], now.date(), 1)):
                why = "a split, bonus or demerger comes next session"
            if why:
                fee = costs(t["entry"], px, t["qty"])
                t.update(status="closed", exit=px, exit_day=day, exit_at=now.strftime("%H:%M"), reason=why, fees=fee, net=round((px - t["entry"]) * t["qty"] - fee, 2),
                         pct=round(pct, 1))
                self.live.pop(t["id"], None)
                self._say(now, f"SELL {t['label']} at ₹{px:.2f} ({pct:+.0f}%, {'+' if t['net'] >= 0 else '−'}₹{abs(t['net']):,.0f} after charges): {why}.", "sell")
            else:
                self.live[t["id"]] = {"ts": time.time(), "bid": px, "pct": round(pct, 1)}
        self._save()
        if blind:
            self._fail(f"no price for {', '.join(blind)} at the look of {day}: held on")

    # ---- the evening
    def _evening(self, now: dt.datetime, c: dict):
        """New daily files wanted? Then in a thread of its own: the 15:18 look never waits for a download."""
        if os.environ.get(NO_FILES) == "1" or (self.busy is not None and self.busy.is_alive()) or time.time() - self.files_try < 1800:
            return
        market = self.e.lab_paused()
        if market:                                        # the app was off last evening: the few files the 15:18 look needs, nothing else
            have = max((d for v in SD.have(self.e.data_dir, "cm").values() for d in v), default=None)
            want = session.prev_session(now.date())
            if have is None or not 0 < sessions(dt.date.fromisoformat(have), want) <= 5:
                return
        last = now.date() if session.session(now.date()) is not None and now.strftime("%H:%M") >= c["evening"] else session.prev_session(now.date())
        seen = SD.read_json(self.dir / "view.json", {}) or {}
        if not market and min(seen.get("day") or "", seen.get("ix_day") or "") >= last.isoformat() and seen.get("rules") == SD.RULES.stat().st_mtime:
            return
        self.files_try = time.time()
        self.busy = threading.Thread(target=self._files, args=(market,), daemon=True, name="swing-files")
        self.busy.start()

    def _files(self, only: bool = False):
        from lab import proc
        try:
            uni = getattr(self.e, "uni", None)
            if uni is not None and uni.stocks:
                SD.write_json(self.dir / "fo.json", sorted(u.symbol for u in uni.stocks))
            r = proc.run("swing", self.e.data_dir, log=lambda m: self.log(f"Swing: {m}"), should_stop=self.stop_ev.is_set,
                         pause=None if only else self.e.lab_paused, files_only=only) or {}
            self.files_error = r.get("error") or (r.get("view") or {}).get("error")
            self._fill_marks()
            if not only:
                self._judge()
        except Exception as e:
            self.files_error = f"{type(e).__name__}: {e}"[:200]
        if self.files_error:
            errlog.note("Swing daily files", self.files_error, self.log)

    def _fill_marks(self):
        """A day the app was off at 15:18: the official closing price stands in for the look (its best gain counts; a sale does not)."""
        op = self.open()
        if not op:
            return
        O = SD.read(self.e.data_dir, "opt", since=min(t["day"] for t in op), syms={t["sym"] for t in op})
        if O.empty:
            return
        with self.lock:
            for t in op:
                g = O[(O.sym == t["sym"]) & (O.exp == t["expiry"]) & ((O.k - t["strike"]).abs() < .01) & (O.side == t["side"]) & (O.day > t["day"])]
                have = {m[0] for m in t["marks"]}
                new = [[d, round(float(p), 2)] for d, p in zip(g.day, g.c) if d not in have and d < dt.datetime.now(IST).date().isoformat()]
                if new and t["status"] == "open":
                    t["marks"] = sorted(t["marks"] + new)
                    t["peak"] = round(max([t["peak"]] + [(p / t["entry"] - 1) * 100 for _, p in new]), 2)
            self._save()

    def _judge(self):
        done = [t for t in self.b["trades"] if t["status"] == "closed"]
        if not done or (self.b.get("luck") or {}).get("closed") == len(done):
            return
        O = SD.read(self.e.data_dir, "opt", since=min(t["day"] for t in done))
        self.b["luck"] = {"closed": len(done), **(luck(O, done, SD.cfg()) or {"n": 0})}
        self._save()

    # ---- the pages
    def preview(self, view: dict, c: dict) -> list:
        """The F&O shares that would reach the option step if the next session closed like the last one."""
        import pandas as pd
        fo = [r for r in view.get("shares") or [] if r.get("fo")]
        if not fo:
            return []
        s = SD.score(pd.DataFrame(fo), c["score"]["facts"])
        acc, names = c["account"], {x["id"]: x["name"] for x in c["setups"]}
        out = [{"sym": r["sym"], "score": float(v), "close": r["close"], "setups": [names[k] for k in r["setups"] if k in acc["setups"]], "words": r["words"]}
               for r, v in zip(fo, s) if v >= float(acc["min_score"]) and set(r["setups"]) & set(acc["setups"])]
        return sorted(out, key=lambda x: -x["score"])

    def brief(self) -> dict:
        """For the menu and the pop-up: what is open and the last message."""
        m = self.b["msgs"][-1] if self.b["msgs"] else None
        return {"open": len(self.open()), "last": m}

    def account(self) -> dict:
        c = SD.cfg()
        acc, now = c["account"], dt.datetime.now(IST)
        uni = getattr(self.e, "uni", None)
        view = SD.read_json(self.dir / "view.json", {}) or {}
        with self.lock:
            tr = [dict(t) for t in self.b["trades"]]
            days = {k: v for k, v in sorted(self.b["days"].items())[-30:]}
            msgs, lk = self.b["msgs"][-30:][::-1], self.b.get("luck")
        done = [t for t in tr if t["status"] == "closed"]
        op = [t for t in tr if t["status"] == "open"]
        for t in op:
            x = self.live.get(t["id"]) or ({"bid": t["marks"][-1][1], "day": t["marks"][-1][0]} if t["marks"] else {})
            t["now"] = x.get("bid")
            t["pct"] = round((x["bid"] / t["entry"] - 1) * 100, 1) if x.get("bid") else None
            t["open_pnl"] = round((x["bid"] - t["entry"]) * t["qty"]) if x.get("bid") else None
            t["held"] = sessions(dt.date.fromisoformat(t["day"]), now.date())
            t["to_go"] = sessions(now.date(), dt.date.fromisoformat(t["expiry"]))
            t["stop_at"] = round(t["entry"] * (1 - acc["exit"]["stop_pct"] / 100), 2)
            t["trail_at"] = round(t["entry"] * (1 + t["peak"] * acc["exit"]["trail_keep"] / 100), 2) if t["peak"] >= acc["exit"]["trail_from_pct"] else None
        net = sum(t["net"] for t in done)
        eq, top, fall = 0.0, 0.0, 0.0
        for t in sorted(done, key=lambda x: (x["exit_day"], x["id"])):
            eq += t["net"]
            top = max(top, eq)
            fall = min(fall, eq - top)
        w = window(sorted({e for u in uni.stocks for e in u.expiries}), now.date(), acc) if uni is not None and uni.stocks else None
        return {"on": bool(c["on"] and acc["on"]), "from": c["valid_from"], "name": acc["name"], "rules": acc, "puts": c["puts"], "steps": [list(s) for s in STEPS],
                "window": w, "days": days, "open": op, "closed": done[::-1][:200], "messages": msgs, "capital": self.capital(),
                "sum": {"closed": len(done), "won": sum(t["net"] > 0 for t in done), "net": round(net), "open_pnl": round(sum(t["open_pnl"] or 0 for t in op)),
                        "out": round(sum(t["paid"] for t in op)), "worst_fall": round(fall)},
                "test": verdict(tr, lk if lk and lk.get("n") else None, c), "luck": lk, "preview": self.preview(view, c), "preview_day": view.get("day"),
                "setup_names": {s["id"]: s["name"] for s in c["setups"]}, "error": self.error, "error_at": self.error_at, "source": self.src}

    def status(self) -> dict:
        """The System page's line."""
        d = SD.read_json(self.dir / "view.json", {}) or {}
        n = {k: sum(len(v) for v in SD.have(self.e.data_dir, k).values()) for k in ("cm", "ix", "opt")}
        return {"on": bool(SD.cfg()["on"]), "day": d.get("day"), "shares": len(d.get("shares") or []), "files": n, "loading": bool(self.busy is not None and self.busy.is_alive()),
                "error": self.files_error or self.error, "open": len(self.open())}


SHOWN = ("sym", "name", "sector", "sector_rank", "fo", "score", "setups", "words", "close", "r1", "r5", "r20", "r60", "r250", "value_cr", "near_high", "high250",
         "low250", "avg44", "avg50", "avg200", "ema21", "rsi", "rsi_week", "rsi_month", "vol_x", "deliv", "deliv20", "deliv_x", "deliv_trend", "mom12", "day_range",
         "ha_week", "stoch_week", "width10")


def shares_view(data_dir) -> dict:
    """The analysis page: every share's facts, the market, the sectors, the lists' grade."""
    c = SD.cfg()
    v = SD.read_json(SD.folder(data_dir) / "view.json", {}) or {}
    v["shares"] = [{k: r.get(k) for k in SHOWN} for r in v.get("shares") or []]
    return {**v, "setup_info": [{k: s[k] for k in ("id", "name", "from", "side", "record")} for s in c["setups"]], "score_info": c["score"],
            "record_words": c["record_words"], "min_value_cr": c["min_value_cr"]}


def share_view(data_dir, sym: str) -> dict:
    """One share: its daily candles for the chart, and what the app knows about the company."""
    import pandas as pd
    f = SD.folder(data_dir) / "chart.parquet"
    rows = []
    if f.exists():
        x = pd.read_parquet(f, filters=[("sym", "==", sym)]).sort_values("day")
        rows = [[d, *(round(float(v), 2) for v in (o, h, l, cl)), int(vo)] for d, o, h, l, cl, vo in zip(x.day, x.o, x.h, x.l, x.c, x.v.fillna(0))]
    co = SD.read_json(Path(data_dir) / "company" / f"{sym}.json", {}) or {}
    d = co.get("data") if isinstance(co.get("data"), dict) else {}
    a, r, h = (d.get(k) or {} for k in ("CO", "RATIOS", "SHP"))
    num = lambda v: round(float(v), 2) if isinstance(v, (int, float)) else None
    info = {"industry": a.get("INDUSTRY"), "market_cap_cr": num(a.get("MARKET_CAP")), "pe": num(r.get("PE_RATIO")), "pe_vs_sector": num(r.get("PE_TO_SECTOR_PE")),
            "pb": num(r.get("PB_RATIO")), "roe": num(r.get("ROE")), "roce": num(r.get("ROCE")), "debt": num(r.get("DEBT_TO_EQUITY")), "dividend": num(a.get("DIVIDEND_YIELD")),
            "promoter": num(h.get("PROMOTER_HOLDING")), "fii": num(h.get("FII_HOLDING")), "fii_change": num(h.get("CHANGE_IN_FII_HOLDING")),
            "dii": num(h.get("DII_HOLDING")), "dii_change": num(h.get("CHANGE_IN_DII_HOLDING"))} if d else None
    return {"sym": sym, "candles": rows, "company": info, "company_at": co.get("at")}
