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


def _alert(i, key="O1", sym="S1", kind="sharp_move", mp=60, side="CE", risk="BLOCK", stop=496.0, rr=1.5):
    return {"id": i, "sym": sym, "kind": kind, "severity": 1, "direction": "up" if side == "CE" else "down", "title": "t",
            "und_key": "UND", "day": DAY, "option": {"key": key, "label": f"{sym} 100 {side}", "side": side, "lot": 100},
            "data": {"model_p": mp, "risk": {"verdict": risk, "lots": 1}, "levels": {"stop": stop, "rr": rr}}}


@pytest.fixture
def books(tmp_path):
    st = Store(tmp_path / "t.db")
    return st, B.Books("upstox", st, dict(MAIN), None, log=lambda m: None)


def _trade(st, src="upstox#best_buy"):
    return st.trades(source=src)[0]


def test_rules_file_has_best_buy():
    bs = json.loads(Path("rules/paper_books.json").read_text())["books"]
    b = bs["best_buy"]
    assert b["pick"]["min_model_p"] == 50 and b["pick"]["own_risk"] and b["pick"]["first_per_sym"]
    assert "unusual_options" in b["pick"]["skip_kinds"] and "trend_rider" in b["pick"]["skip_kinds"]
    assert b["exit_list"] == [None, 30, 400, 10, 0.55]                       # 3.30.1: -30% only as the cap
    assert b["chart_rr"] == {"far_pct": 20, "min_rr": 2, "delta": 0.5, "level_stop": True, "tf_min": 5}
    assert b["paper"]["reversal"] == {"tf_min": 5, "arm_pct": 10} and b["paper"]["max_trades_day"] == 15
    c = bs["best_buy_pct"]                                                    # the fixed -20% stop, to compare
    assert c["exit_list"] == [None, 20, 400, 10, 0.55] and c["chart_rr"]["level_stop"] is False


def test_picks_model_50_minus_losing_types(books):
    st, bs = books
    assert "best_buy" in bs.books
    assert bs.pick("best_buy", _alert(1, mp=49)) == "conviction model 49% below 50%"
    assert bs.pick("best_buy", _alert(1, kind="trend_rider")) == "alert type skipped by this account"
    assert bs.pick("best_buy", _alert(1)) is None


def test_takes_it_with_its_own_sizing_even_when_the_risk_check_blocks(books):
    st, bs = books
    # chart stop 496 under 500: 4 points x delta 0.5 / Rs10 = 20% away on the option -> needs 2x reward
    out = bs.consider(_alert(1, rr=2.4), _state(_t(10, 0), O1=10.0), _t(10, 0))
    assert out["best_buy"] == "taken" and out["best_buy_pct"] == "taken"
    t = _trade(st)
    assert t["trail"] == "10,0.55" and t["stop"] == pytest.approx(7.0) and t["hold_max"] == 400
    assert json.loads(t["plan"]) == {"style": "lvl", "ustop": 496.0, "tf": 5}
    assert t["lots"] == 50                                # 3.30.4: rr 2.4 -> 10% of 5L = Rs50K at Rs1,000 a lot
    tp = _trade(st, "upstox#best_buy_pct")
    assert tp["stop"] == pytest.approx(8.0) and not tp["plan"]                # fixed -20%, no level stop
    assert bs.consider(_alert(2, rr=2.4), _state(_t(10, 5), O1=10.0), _t(10, 5))["best_buy"] == "already traded this stock today"


def test_far_chart_stop_needs_twice_the_reward(books):
    st, bs = books
    out = bs.consider(_alert(1, rr=1.5), _state(_t(10, 0), O1=10.0), _t(10, 0))
    assert out["best_buy"] == "chart stop 20% away on the option needs 2x reward, the chart gives 1.5x"
    out = bs.consider(_alert(2, sym="S2", key="O2", stop=498.0, rr=1.0), _state(_t(10, 0), O2=10.0), _t(10, 0))
    assert out["best_buy"] == "taken"                     # 10% away: no reward rule
    out = bs.consider(_alert(3, sym="S3", key="O3", stop=501.0), _state(_t(10, 0), O3=10.0), _t(10, 0))
    assert out["best_buy"] == "no chart stop on the right side of the price"


def test_chart_stop_needs_a_close_not_a_sweep(books):
    st, bs = books
    bs.consider(_alert(1, rr=2.4), _state(_t(10, 0), O1=10.0), _t(10, 0))
    bk = bs.books["best_buy"]
    for (h, m), o1, und in (((10, 1), 9.5, 499), ((10, 6), 9.0, 495), ((10, 7), 9.4, 499)):   # dips to 495, closes 499
        bk.update(_state(_t(h, m), und=und, O1=o1), _t(h, m))
    bk.update(_state(_t(10, 10, 5), und=499, O1=9.4), _t(10, 10, 5))                         # 10:05 candle closed 499
    assert _trade(st)["status"] == "open"
    for (h, m, s_), o1, und in (((10, 12, 0), 8.8, 497), ((10, 14, 30), 8.6, 495.5), ((10, 15, 3), 8.6, 495.5)):
        bk.update(_state(_t(h, m, s_), und=und, O1=o1), _t(h, m, s_))
    t = _trade(st)
    assert t["status"] == "closed" and t["reason"] == "chart stop (5-min close)"


def test_premium_cap_still_stops_at_minus_30(books):
    st, bs = books
    bs.consider(_alert(1, rr=2.4), _state(_t(10, 0), O1=10.0), _t(10, 0))
    bs.books["best_buy"].update(_state(_t(10, 1), und=499, O1=6.9), _t(10, 1))
    assert _trade(st)["reason"] == "stop loss"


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


def test_reentry_variants_330_2():
    bs = json.loads(Path("rules/paper_books.json").read_text())["books"]
    bb, re_, f40 = bs["best_buy"], bs["best_buy_re"], bs["best_buy40"]
    assert re_["pick"]["first_per_sym"] is False and re_["pick"]["min_model_p"] == 50
    assert f40["pick"]["first_per_sym"] is False and f40["pick"]["min_model_p"] == 40
    for x in (re_, f40):                                  # everything else is Best buy's
        assert x["chart_rr"] == bb["chart_rr"] and x["exit_list"] == bb["exit_list"] and x["paper"] == bb["paper"]
        assert x["pick"]["skip_kinds"] == bb["pick"]["skip_kinds"] and x["pick"]["own_risk"] is True


def test_reentry_account_takes_the_stock_again_after_its_trade_closed(books):
    st, bs = books
    bs.consider(_alert(1, rr=2.4), _state(_t(10, 0), O1=10.0), _t(10, 0))
    assert bs.consider(_alert(2, rr=2.4), _state(_t(10, 1), O1=10.0), _t(10, 1))["best_buy_re"] != "taken"   # still open
    bs.books["best_buy_re"].update(_state(_t(10, 2), und=499, O1=6.9), _t(10, 2))                            # stopped out
    out = bs.consider(_alert(3, rr=2.4), _state(_t(10, 3), O1=10.0), _t(10, 3))
    assert out["best_buy_re"] == "taken" and out["best_buy"] == "already traded this stock today"


def test_size_min_lots_and_trade_cap_330_3(tmp_path):
    st = Store(tmp_path / "s.db")
    c = dict(MAIN, kinds="all", risk_pct=0.1, stop_pct=30, max_lots=50)
    assert PaperBook(st, "upstox#a", c, log=lambda m: None).size(10.0, 100) == 1          # Rs500 budget: 1 lot
    assert PaperBook(st, "upstox#b", dict(c, min_lots=3), log=lambda m: None).size(10.0, 100) == 3
    big = dict(c, min_lots=3, max_trade_pct=10)                                         # Rs50K cap
    assert PaperBook(st, "upstox#c", big, log=lambda m: None).size(250.0, 100) == 2     # Rs25K a lot: 2 fit, not 3
    assert PaperBook(st, "upstox#d", big, log=lambda m: None).size(800.0, 100) == 1     # Rs80K a lot: still 1, not skipped
    bs = json.loads(Path("rules/paper_books.json").read_text())["books"]
    for k in ("best_buy", "best_buy_pct", "best_buy_re", "best_buy40"):
        p = bs[k]["paper"]
        assert (p["min_lots"], p["max_trade_pct"], p["max_daily_loss_pct"], p["max_lots"]) == (3, 15, 6, 50)
        assert bs[k]["conf_size"]["tiers"] == [[2.5, 15], [2.0, 10], [0, 5]] and bs[k]["conf_size"]["after"] == "12:00"


class _Bk:
    cfg = {"capital": 500000, "min_lots": 3, "max_trade_pct": 15, "max_lots": 50}


CS = {"tiers": [[2.5, 15], [2.0, 10], [0, 5]], "after": "12:00", "after_mult": 0.5, "expiry_after_mult": 0.5, "min_lots_from_pct": 10}


def _ca(rr, expiry="2026-11-12"):
    a = _alert(1, rr=rr)
    a["option"]["expiry"] = expiry
    return a


def test_lots_by_confidence_330_4():
    st = _state(_t(10, 0), O1=10.0)                                   # Rs1,000 a lot
    assert B.Books._conf_lots(_Bk, _ca(3.0), st, _t(10, 0), CS) == 50   # 15% = Rs75K -> 75, max_lots 50
    assert B.Books._conf_lots(_Bk, _ca(2.2), st, _t(10, 0), CS) == 50   # 10% = Rs50K
    assert B.Books._conf_lots(_Bk, _ca(1.2), st, _t(10, 0), CS) == 25   # 5% = Rs25K
    assert B.Books._conf_lots(_Bk, _ca(2.2), st, _t(13, 0), CS) == 25   # after 12:00: half
    assert B.Books._conf_lots(_Bk, _ca(2.2, expiry=DAY), st, _t(13, 0), CS) == 12   # expiring today after 12:00: a quarter
    big = _state(_t(10, 0), O1=300.0)                                  # Rs30K a lot
    assert B.Books._conf_lots(_Bk, _ca(2.2), big, _t(10, 0), CS) == 2   # 10%: 1 fits, min 3 within the 15% cap -> 2
    assert B.Books._conf_lots(_Bk, _ca(1.2), big, _t(10, 0), CS) == 1   # 5%: none fit -> 1, never skipped
    assert B.Books._conf_lots(_Bk, _ca(2.2), {}, _t(10, 0), CS) is None   # no live price
