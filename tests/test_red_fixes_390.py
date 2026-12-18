"""3.90: the three red lines of the System page on 18 Dec 2026 (the first day with Dhan as the main feed).

1. Dhan option chains: HTTP 429 "805: Too many requests. Further requests may result in the user being blocked" -
   the gap is 4.2 s, a 429 is never retried at once, the chains rest after one (doubling), and the page shows only
   a recent error.
2. Smart chart lines: the weekly rebuild made a 9-day book (402 touches) over the 1,197-day one - the line book now
   waits for lab_min_days recorded days like every Lab job (3.58) and saves nothing until then.
3. Upstox options streamed: 1,940 of a 1,900 budget - the always-streamed options take their room first (a dated bullet).
Offline: fake clients, a bare engine, tmp folders."""
import datetime as dt
import json
import time
import types
from pathlib import Path

import pytest

from lab import histwin, levelbook as LB
from lab.dhan import DhanError
from live import dhanchain as DC
from live import engine as E
from live import linegrade as LG
from live.clock import IST
from live.universe import Option, Underlying

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ 1. Dhan option chains
class _Client:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def post(self, path, body, tries=None):
        self.calls.append((path, tries))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def _chain_engine():
    exp = dt.date(2026, 12, 29)
    u = Underlying(symbol="NIFTY", name="NIFTY", key="NSE_INDEX|Nifty 50", is_index=True, lot=75, expiries=[exp])
    u.chains[exp] = {26000.0: {"CE": Option(key="NSE_FO|1", symbol="NIFTY", kind="CE", strike=26000.0, expiry=exp, lot=75)}}
    uni = types.SimpleNamespace(underlyings={"NIFTY": u}, by_key={"NSE_FO|1": ("x", "NIFTY")}, ex_tok={})
    st = types.SimpleNamespace(set_greeks=lambda upd: len(upd))
    clock = types.SimpleNamespace(now=lambda: dt.datetime(2026, 12, 21, 10, 0, tzinfo=IST))
    return types.SimpleNamespace(uni=uni, state=st, clock=clock, opt_dhan={"NSE_FO|1"}, inplay={}, alerts_mem=[],
                                 running=True)


def test_rules_keep_a_whole_4_seconds_and_a_rest_after_too_many():
    c = json.loads((ROOT / "rules" / "dhan_chain.json").read_text())
    assert float(c["gap_s"]) >= 4.0 and float(c["gap_s"]) - 0.05 >= 4.0 - 0.05   # 4 s by any rounding of the clock
    assert c["cool_s"] >= 30 and c["cool_max_s"] >= c["cool_s"]
    assert DC.DEFAULTS["gap_s"] >= 13.4
    assert "gap_s\") or 14.0" in (ROOT / "live" / "engine.py").read_text()


def test_a_429_is_asked_once_and_the_chains_rest_doubling_then_reset():
    e = _chain_engine()
    ok = {"data": {"oc": {"26000.000000": {"ce": {"greeks": {"delta": 0.5}, "implied_volatility": 12.0}}}}}
    cl = _Client([DhanError("Dhan /optionchain: too many retries (last answer HTTP 429)", status=429)] * 3 + [ok])
    ch = DC.DhanChains(e, cl, log=lambda m: None, index_map={"NSE_INDEX|Nifty 50": 13})
    c = {**DC.DEFAULTS, "cool_s": 60, "cool_max_s": 200}
    with pytest.raises(DhanError):
        ch.fetch("NIFTY")
    assert cl.calls == [("/optionchain", 1)]                    # asked once: no second call inside Dhan's window
    assert ch.rested(c) == 60 and ch.cool_until > time.time() + 50
    assert ch.rested(c) == 120 and ch.rested(c) == 200          # doubled, up to cool_max_s
    assert ch.n["rate_limited"] == 3
    v = ch.view()
    assert v["rate_limited"] == 3 and v["resting_s"] > 0
    ch.cool = 0.0                                               # what the loop does after a good answer
    assert ch.rested(c) == 60


def test_the_loop_rests_after_a_429_and_calls_nothing_while_resting(monkeypatch):
    e = _chain_engine()
    cl = _Client([DhanError("429", status=429)])
    ch = DC.DhanChains(e, cl, log=lambda m: None, index_map={"NSE_INDEX|Nifty 50": 13})
    monkeypatch.setattr(DC, "cfg", lambda: {**DC.DEFAULTS, "on": True, "gap_s": 0.0, "cool_s": 60})
    waits = []

    def wait(s):
        waits.append(s)
        if len(waits) >= 3:
            ch.stop_ev.set()
        return ch.stop_ev.is_set()
    ch.stop_ev.wait = wait
    ch._loop()
    assert len(cl.calls) == 1                                   # the rest held every later turn
    assert ch.n["errors"] == 1 and ch.n["rate_limited"] == 1 and ch.cool_until > time.time() + 50


def test_the_page_shows_the_chain_error_with_its_time():
    """3.90 showed a chain error for 10 minutes only; 3.92 (Mandeep: "show that not hide it") keeps the day's
    newest error on the page with its time and the day's count (tests/test_errors_shown_392.py)."""
    from live import errlog
    errlog.reset()
    ch = DC.DhanChains(_chain_engine(), _Client([]), log=lambda m: None)
    now = time.time()
    errlog.note(DC.SOURCE, "old 429", now=now - 900, detail="SBIN")
    v = ch.last_error(now)
    assert v["error"] == "old 429 (last: SBIN)" and v["errors_today"] == 1 and v["error_age_s"] == 900
    ch.errors["_token"] = "token rejected"
    assert ch.last_error(now)["error"] == "token rejected"        # a token problem first
    errlog.reset()


# ------------------------------------------------------------------ 2. the line book waits for recorded days
def _history(tmp_path, n_days):
    import numpy as np
    import pandas as pd
    rows = []
    d0 = dt.date(2026, 11, 2)
    k = 0
    day = d0
    while k < n_days:
        if day.weekday() < 5:
            t0 = int(dt.datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST).timestamp())
            base = 26000 + 40 * np.sin(k)
            for m in range(375):
                p = base + 30 * np.sin(m / 25.0 + k)
                rows.append((t0 + 60 * m, p, p + 3, p - 3, p + 1))
            k += 1
        day += dt.timedelta(days=1)
    for sym in ("NIFTY", "BANKNIFTY"):
        f = tmp_path / "history" / sym / "minutes.parquet"
        f.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close"]).to_parquet(f)


def test_a_short_rebuild_waits_and_the_old_book_stays(tmp_path, monkeypatch):
    _history(tmp_path, 32)                                        # 20 warm-up days + 12 graded days
    old = tmp_path / "lab" / "level_book.json"
    old.parent.mkdir(parents=True)
    old.write_text(json.dumps({"cells": {"random": {}}, "touches": 50992}))
    before = old.read_bytes()
    monkeypatch.setattr(histwin, "lab_min_days", lambda: 60)
    monkeypatch.setitem(LB._RUN, "waited", None)
    with pytest.raises(histwin.TooFew) as ex:
        LB.build(tmp_path, log=lambda m: None)
    assert "60 recorded days" in str(ex.value) and "stay" in str(ex.value)
    assert old.read_bytes() == before                             # saved nothing: the 1,197-day book stays
    assert LB._RUN["waited"] and time.time() - LB._RUN["waited"] < 60
    import os
    os.utime(old, (time.time() - 30 * 86400, time.time() - 30 * 86400))   # a month old: due for a rebuild
    assert LG.maybe_rebuild(tmp_path, market_open=False, log=lambda m: None) is False   # asked again a day later
    monkeypatch.setitem(LB._RUN, "waited", time.time() - 2 * 86400)
    monkeypatch.setattr(LB, "rebuild_async", lambda d, log=print: True)
    assert LG.maybe_rebuild(tmp_path, market_open=False, log=lambda m: None) is True


def test_enough_recorded_days_still_build_a_book(tmp_path, monkeypatch):
    _history(tmp_path, 32)
    monkeypatch.setattr(histwin, "lab_min_days", lambda: 5)
    b = LB.build(tmp_path, log=lambda m: None)
    assert b["touches"] > 0 and (tmp_path / "lab" / "level_book.json").exists()


# ------------------------------------------------------------------ 3. the Upstox option budget
def _und(sym, is_index, strikes, exp, key, base):
    u = Underlying(symbol=sym, name=sym, key=key, is_index=is_index, lot=50, expiries=[exp])
    u.chains[exp] = {k: {s: Option(key=f"NSE_FO|{base + i * 2 + j}", symbol=sym, kind=s, strike=k, expiry=exp, lot=50)
                         for j, s in enumerate(("CE", "PE"))} for i, k in enumerate(strikes)}
    return u


class _Feed:
    def __init__(self):
        self.sub = []

    def subscribe(self, keys, mode):
        self.sub += list(keys)

    def unsubscribe(self, keys):
        pass


def _budget_engine(day, pinned):
    exp = dt.date(2026, 12, 29)
    idx = _und("NIFTY", True, [float(x) for x in range(25000, 27001, 50)], exp, "NSE_INDEX|Nifty 50", 1000)
    stocks = [_und(f"S{i}", False, [float(x) for x in range(900, 1101, 10)], exp, f"NSE_EQ|S{i}", 10000 + 1000 * i)
              for i in range(6)]
    prices = {"NSE_INDEX|Nifty 50": 26010.0, **{s.key: 1001.0 for s in stocks}}
    e = object.__new__(E.LiveEngine)
    e.opt_subs, e.pinned, e._alert_stream_holds = set(), set(pinned), {}
    e.feed = _Feed()
    e._seed_later = lambda keys, why: None
    e.state = types.SimpleNamespace(get=lambda k, d=None: types.SimpleNamespace(ltp=prices[k]) if k in prices else d)
    e.clock = types.SimpleNamespace(now=lambda: dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=IST),
                                    ts=lambda: dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=IST).timestamp())
    e.cfg = lambda: {"live": {"option_budget": 60, "index_strikes": 2, "top_stock_strikes": 2}}
    e.paper = e.books = e.desk = e.expiry = None
    e.uni = types.SimpleNamespace(indices=[idx], underlyings={"NIFTY": idx, **{s.symbol: s for s in stocks}})
    e._rank_stocks = lambda: stocks
    return e, stocks


def test_the_always_streamed_options_take_their_room_first():
    far = {f"NSE_FO|{90000 + i}" for i in range(20)}             # 20 pinned options outside every window
    e, _ = _budget_engine(dt.date(2026, 12, 21), far)
    E.LiveEngine._recenter(e)
    assert far <= e.opt_subs and len(e.opt_subs) <= 60            # inside the budget, the pinned ones kept
    old, _ = _budget_engine(dt.date(2026, 12, 18), far)          # before valid_from: as traded (over the budget)
    E.LiveEngine._recenter(old)
    assert len(old.opt_subs) > 60 and far <= old.opt_subs


def test_options_already_in_a_window_are_counted_once():
    e0, stocks = _budget_engine(dt.date(2026, 12, 21), set())
    E.LiveEngine._recenter(e0)
    inside = set(sorted(e0.opt_subs)[:10])                       # pinned options that are already streamed
    e1, _ = _budget_engine(dt.date(2026, 12, 21), inside)
    E.LiveEngine._recenter(e1)
    assert e1.opt_subs == e0.opt_subs                             # no room lost for them


def test_option_budget_rules_are_a_dated_bullet():
    c = json.loads((ROOT / "rules" / "option_budget.json").read_text())
    assert c["reserve_fixed"] is True and c["valid_from"] == "2026-12-19"
    assert E.option_budget_cfg()["reserve_fixed"] is True


# ------------------------------------------------------------------ 3.91: Dhan answers ten chains and refuses the 11th
def test_never_more_than_nine_chain_calls_in_any_two_minutes():
    ch = DC.DhanChains(_chain_engine(), _Client([]), log=lambda m: None)
    c = {**DC.DEFAULTS}
    assert c["max_calls"] == 9 and c["window_s"] == 120 and c["gap_s"] >= 13.4
    now = 1_000_000.0
    for i in range(8):
        ch.sent.append(now - 110 + i)                            # 8 calls in the last 110 s
    assert ch.room_in(now, c) == 0.0                             # a ninth may go
    ch.sent.append(now - 1)
    w = ch.room_in(now, c)                                       # a tenth waits till the oldest is 2 minutes old
    assert 9.9 < w < 10.2
    assert ch.room_in(now + w, c) == 0.0


def test_the_measured_day_would_not_have_been_refused():
    """18 Dec 13:30:08-13:31:24: ten chains ~7 s apart answered, the eleventh refused. With the 3.91 pace no window
    of 120 s ever holds ten calls."""
    ch = DC.DhanChains(_chain_engine(), _Client([]), log=lambda m: None)
    c = {**DC.DEFAULTS}
    t, sent = 0.0, []
    while t < 3600:
        t += ch.room_in(t, c)
        ch.sent.append(t)
        sent.append(t)
        t += c["gap_s"]
    assert max(sum(1 for x in sent if s <= x < s + 120) for s in sent) <= 9
    assert len(sent) >= 240                                        # still ~250 chains an hour


def test_refused_calls_count_and_the_loop_waits_for_room(monkeypatch):
    e = _chain_engine()
    cl = _Client([DhanError("429", status=429)])
    ch = DC.DhanChains(e, cl, log=lambda m: None, index_map={"NSE_INDEX|Nifty 50": 13})
    with pytest.raises(DhanError):
        ch.fetch("NIFTY")
    assert len(ch.sent) == 1                                      # a refused call is in the count too
    now = time.time()
    ch.sent.extend([now - 1] * 9)
    monkeypatch.setattr(DC, "cfg", lambda: {**DC.DEFAULTS, "on": True})
    waits = []

    def wait(s):
        waits.append(s)
        ch.stop_ev.set()
        return True
    ch.stop_ev.wait = wait
    ch._loop()
    assert len(cl.calls) == 1 and waits and waits[0] > 0           # no call while the window is full
    assert ch.view()["last_2min"] >= 9


def test_the_most_overdue_relative_to_its_wish_goes_first(monkeypatch):
    ch = DC.DhanChains(_chain_engine(), _Client([]), log=lambda m: None)
    monkeypatch.setattr(ch, "wanted", lambda: {"NIFTY": 300.0, "SBIN": 2700.0, "TCS": 900.0})
    now = 1_000_000.0
    ch.last.update(NIFTY=now - 600, SBIN=now - 3600, TCS=now - 1000)
    assert ch.next_sym(now) == "NIFTY"                            # 2.0x late beats 1.33x and 1.11x
    ch.last["NIFTY"] = now - 100
    assert ch.next_sym(now) == "SBIN"
    ch.last.clear()
    assert ch.next_sym(now) == "NIFTY"                            # never asked: the index first


def test_rules_and_defaults_agree_on_the_window_cap():
    c = json.loads((ROOT / "rules" / "dhan_chain.json").read_text())
    for k in ("max_calls", "window_s", "gap_s", "index_every_s", "hot_every_s", "all_every_s", "cool_s"):
        assert float(c[k]) == float(DC.DEFAULTS[k]), k
    assert c["max_calls"] < 10 and c["window_s"] >= 120 and c["gap_s"] * 9 >= 120
