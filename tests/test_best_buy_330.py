"""3.30: the Best buy account (one fusion of what worked, Mandeep 3 Dec 2026: "1 single best option buying account ...
trail exit or agar peak se reversal ho toh confirmation ... minimum 55% of profit ... jo best time frame ho").

Entry: model_p >= 50, minus the alert types that lost, one per stock a day, its own sizing (not the main risk check).
Exit: stop -20%, +10% arms a 55% floor of the best gain, and a 5-minute candle of the underlying closing past the
previous one's low (call) / high (put) once armed. Paper only."""
import datetime as dt
import json
from pathlib import Path

import pytest

from live import books as B
from live.clock import IST
from live.paper import PaperBook
from live.store import Store

DAY = "2026-11-09"


def _t(h, m, s=0):
    return dt.datetime.fromisoformat(f"{DAY}T{h:02d}:{m:02d}:{s:02d}").replace(tzinfo=IST)


class Inst:
    def __init__(self, ltp, bid=None, ask=None):
        self.ltp, self.bid, self.ask, self.ltt, self.t = ltp, bid if bid is not None else ltp, ask if ask is not None else ltp, None, None


def _state(at, und=500.0, **px):
    ms = int((at - dt.timedelta(seconds=20)).timestamp() * 1000)
    s = {k: Inst(v) for k, v in px.items()}
    s["UND"] = Inst(und)
    for v in s.values():
        v.ltt = ms
    return s


MAIN = {"capital": 500000, "risk_pct": 1.0, "max_daily_loss_pct": 3.0, "target_pct": 30, "stop_pct": 20,
        "max_hold_min": 60, "exit_time": "15:15", "no_entry_after": "14:45", "min_severity": 2, "max_open": 5,
        "max_trades_day": 10, "max_lots": 5, "kinds": ["orb"]}
OPT = {"key": "O1", "label": "S1 100 CE", "side": "CE", "lot": 100}


def _alert(i, key="O1", sym="S1", kind="sharp_move", mp=60, side="CE", risk="BLOCK"):
    return {"id": i, "sym": sym, "kind": kind, "severity": 1, "direction": "up" if side == "CE" else "down", "title": "t",
            "und_key": "UND", "day": DAY, "option": {"key": key, "label": f"{sym} 100 {side}", "side": side, "lot": 100},
            "data": {"model_p": mp, "risk": {"verdict": risk, "lots": 1}}}


@pytest.fixture
def books(tmp_path):
    st = Store(tmp_path / "t.db")
    return st, B.Books("upstox", st, dict(MAIN), None, log=lambda m: None)


def _trade(st, src="upstox#best_buy"):
    return st.trades(source=src)[0]


def test_rules_file_has_best_buy():
    b = json.loads(Path("rules/paper_books.json").read_text())["books"]["best_buy"]
    assert b["pick"]["min_model_p"] == 50 and b["pick"]["own_risk"] and b["pick"]["first_per_sym"]
    assert "unusual_options" in b["pick"]["skip_kinds"] and "trend_rider" in b["pick"]["skip_kinds"]
    assert b["exit_list"] == [None, 20, 400, 10, 0.55]
    assert b["paper"]["reversal"] == {"tf_min": 5, "arm_pct": 10} and b["paper"]["max_trades_day"] == 15


def test_picks_model_50_minus_losing_types(books):
    st, bs = books
    assert "best_buy" in bs.books
    assert bs.pick("best_buy", _alert(1, mp=49)) == "conviction model 49% below 50%"
    assert bs.pick("best_buy", _alert(1, kind="trend_rider")) == "alert type skipped by this account"
    assert bs.pick("best_buy", _alert(1)) is None


def test_takes_it_with_its_own_sizing_even_when_the_risk_check_blocks(books):
    st, bs = books
    out = bs.consider(_alert(1), _state(_t(10, 0), O1=10.0), _t(10, 0))
    assert out["best_buy"] == "taken"
    t = _trade(st)
    assert t["trail"] == "10,0.55" and t["stop"] == pytest.approx(8.0) and t["hold_max"] == 400
    # capital 5L x 1.2% = Rs6,000 at risk over a 20% stop on Rs1,000 a lot -> 5 lots (max_lots 5)
    assert t["lots"] == 5
    assert bs.consider(_alert(2), _state(_t(10, 5), O1=10.0), _t(10, 5))["best_buy"] == "already traded this stock today"


def _book(tmp_path, side="CE"):
    st = Store(tmp_path / "b.db")
    pb = PaperBook(st, "upstox#rv", dict(MAIN, kinds="all", reversal={"tf_min": 5, "arm_pct": 10}), log=lambda m: None)
    opt = dict(OPT, side=side, label=f"S1 100 {side}")
    pb._open(_state(_t(10, 0), O1=10.0), _t(10, 0), sym="S1", kind="orb", opt=opt, entry=10.0, ltp=10.0, lots=1,
             direction=1, manual=0, und_key="UND", exit=[None, 20, 400, 10, 0.55])
    return st, pb


def _walk(pb, steps):
    for (h, m, s), o1, und in steps:
        pb.update(_state(_t(h, m, s), und=und, O1=o1), _t(h, m, s))


def test_reversal_needs_the_trade_armed_first(tmp_path):
    st, pb = _book(tmp_path)
    # 10:00-10:05 partial, 10:05-10:10 full candle (low 500), 10:10-10:15 closes 495 < 500: not armed (+5% only)
    _walk(pb, [((10, 1, 0), 10.3, 502), ((10, 6, 0), 10.4, 500), ((10, 9, 0), 10.5, 503), ((10, 11, 0), 10.5, 497),
               ((10, 14, 30), 10.5, 495), ((10, 15, 5), 10.5, 495)])
    assert _trade(st, "upstox#rv")["status"] == "open"


def test_reversal_confirmed_on_a_5_minute_close_after_arming(tmp_path):
    st, pb = _book(tmp_path)
    _walk(pb, [((10, 1, 0), 10.5, 502),                 # partial candle 10:00-10:05
               ((10, 6, 0), 11.5, 505), ((10, 9, 0), 11.6, 508),     # 10:05-10:10: armed (+16%), low 505
               ((10, 11, 0), 11.4, 507), ((10, 14, 0), 11.2, 504)])  # 10:10-10:15 still open; floor 55% of 16% = 8.8%
    assert _trade(st, "upstox#rv")["status"] == "open"
    _walk(pb, [((10, 15, 2), 11.2, 504)])                 # the 10:10 candle closed at 504 < 505: reversal
    t = _trade(st, "upstox#rv")
    assert t["status"] == "closed" and t["reason"] == "reversal confirmed (5-min close)" and t["net"] > 0


def test_reversal_for_a_put_is_a_close_above_the_high(tmp_path):
    st, pb = _book(tmp_path, side="PE")
    _walk(pb, [((10, 1, 0), 10.5, 498), ((10, 6, 0), 11.5, 495), ((10, 9, 0), 11.6, 492),
               ((10, 11, 0), 11.4, 494), ((10, 14, 0), 11.3, 496), ((10, 15, 2), 11.3, 496)])
    t = _trade(st, "upstox#rv")
    assert t["status"] == "closed" and t["reason"] == "reversal confirmed (5-min close)"


def test_floor_keeps_55_percent_of_the_best_gain(tmp_path):
    st, pb = _book(tmp_path)
    _walk(pb, [((10, 1, 0), 12.0, 500), ((10, 2, 0), 11.2, 500)])   # best +20%, now +12% (> 11%): stays
    assert _trade(st, "upstox#rv")["status"] == "open"
    _walk(pb, [((10, 3, 0), 11.0, 500)])                           # +10% <= 55% of 20%: out
    t = _trade(st, "upstox#rv")
    assert t["status"] == "closed" and t["reason"] == "trailing stop"


def test_stop_at_minus_20(tmp_path):
    st, pb = _book(tmp_path)
    _walk(pb, [((10, 1, 0), 8.0, 500)])
    assert _trade(st, "upstox#rv")["reason"] == "stop loss"
