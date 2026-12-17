"""2.14: paper account, short positions, close-all, aggressive mode, GIFT Nifty parsing, watchlist."""
import datetime as dt

import pytest

from live.clock import IST
from live.paper import PaperBook
from live.store import Store


class Inst:
    def __init__(self, ltp, bid=None, ask=None):
        self.ltp, self.bid, self.ask = ltp, bid or ltp, ask or ltp


def _now(h, m):
    return dt.datetime(2026, 11, 2, h, m, tzinfo=IST)            # a Monday


OPT = {"key": "OPT", "label": "ABC 100 CE 23 Nov", "side": "CE", "lot": 100}


def test_short_position_pnl_and_exit(tmp_path):
    st = Store(tmp_path / "t.db")
    pb = PaperBook(st, "upstox", {"capital": 200000})
    state = {"OPT": Inst(10.0), "UND": Inst(500.0)}
    r = pb.open_manual(state, _now(10, 0), sym="ABC", opt=OPT, direction=-1, lots=2, und_key="UND")
    t = st.trades()[0]
    assert r["opened"] and t["dir"] == -1 and t["target"] < t["entry"] < t["stop"] and t["und_entry"] == 500.0
    state["OPT"] = Inst(7.0)                                       # option fell: a short gains
    s = pb.summary(state)
    assert s["open"][0]["unreal"] == pytest.approx(600.0)          # (10 - 7) x 200
    acct = s["account"]
    assert acct["used"] > 0 and acct["equity"] == pytest.approx(200000 + 600.0)
    out = pb.open_manual(state, _now(10, 5), sym="ABC", opt=OPT, direction=1)   # Buy closes the short
    assert out["closed"] and out["closed"]["net"] > 0 and st.trades()[0]["status"] == "closed"


def test_close_all_and_market_hours(tmp_path):
    st = Store(tmp_path / "t.db")
    pb = PaperBook(st, "upstox", {"capital": 200000})
    state = {"OPT": Inst(10.0), "OPT2": Inst(20.0)}
    pb.open_manual(state, _now(10, 0), sym="ABC", opt=OPT, direction=1)
    pb.open_manual(state, _now(10, 0), sym="XYZ", opt={**OPT, "key": "OPT2", "label": "XYZ"}, direction=1)
    assert len(pb.open_trades()) == 2
    done = pb.close_all(state, _now(10, 10))
    assert len(done) == 2 and not pb.open_trades()
    with pytest.raises(ValueError):
        pb.open_manual(state, _now(8, 50), sym="ABC", opt=OPT, direction=1)


def test_aggressive_mode_takes_blocked_ideas(tmp_path):
    st = Store(tmp_path / "t.db")
    alert = {"id": 1, "sym": "ABC", "kind": "pattern_triangle", "severity": 2, "direction": "up", "title": "t", "option": OPT,
             "data": {"risk": {"verdict": "BLOCK", "reasons": ["Reward:risk low"], "can_override": True}}}
    state = {"OPT": Inst(10.0)}
    calm = PaperBook(st, "upstox", {"capital": 200000})
    assert calm.try_open(alert, state, _now(10, 0)) is None
    agg = PaperBook(st, "upstox", {"capital": 200000, "aggressive": True})
    assert agg.try_open(alert, state, _now(9, 10)) is None           # never on pre-open prices
    tid = agg.try_open(alert, state, _now(10, 0))
    assert tid and st.trades()[0]["manual"] == 3 and st.trades()[0]["mode"] == "aggressive"


# 3.78: the fill-gap bullet (rules/quotes.json "fill_gap"). 17 Dec 2026, APLAPOLLO: the option's last price jumped to
# 37.30 while its bid / ask sat at 32.10 / 32.30 — the quote had not caught up. The paper account took the jump as its
# best price, armed the trailing stop, and exited at the bid in the same second: −Rs 924 x 3 accounts, a loss the
# market never made. While the quote mid and the last price are more than pct apart, a new open skips it and an open
# trade's trail / target / profit checks skip the minute (the stop loss and the chart stops keep working).
def _now18(h, m):
    return dt.datetime(2026, 12, 18, h, m, tzinfo=IST)          # a Friday session, on/after the bullet's valid_from


class Lagg:                                                    # the option instrument, with a last price off the quote
    def __init__(self, ltp, bid, ask):
        self.ltp, self.bid, self.ask = ltp, bid, ask


def test_fill_gap_bullet_is_dated_and_reads_the_rules():
    from live.state import fill_gap_for
    assert fill_gap_for("2026-12-18") == 10.0 and fill_gap_for("2026-12-21") == 10.0
    assert fill_gap_for("2026-12-11") is None                   # before valid_from: the day replays as it was traded


def test_a_lagging_quote_does_not_open_a_trade(tmp_path):
    st = Store(tmp_path / "t.db")
    pb = PaperBook(st, "upstox", {"capital": 200000, "kinds": "all", "lots": 1, "max_open": 6})
    opt = {"key": "APL", "label": "APLAPOLLO 3265 CE", "side": "CE", "lot": 100}
    alert = {"id": 5, "sym": "APLAPOLLO", "kind": "orb", "severity": 3, "direction": "up", "title": "up", "option": opt}
    state = {"APL": Lagg(ltp=100.0, bid=85.0, ask=90.0)}        # mid 87.5, 14% under the last price: a lagging quote
    assert pb.try_open(alert, dict(state), _now18(10, 0)) is None
    assert pb.skipped.get("quote far from the last price, waiting for a fresh one") == 1
    state2 = {"APL": Lagg(ltp=100.0, bid=98.0, ask=102.0)}      # mid 100, the quote is fresh
    assert pb.try_open(alert, state2, _now18(10, 0)) is not None          # a fresh quote still opens the trade


def _open_trail_trade(st, now):
    """An open paper trade, entry 32.65, its trailing stop armed at +10% keeping 0.55 (the APLAPOLLO trade)."""
    st.add_trade({"day": now.date().isoformat(), "source": "upstox", "sym": "APLAPOLLO", "kind": "orb", "opt_key": "APL",
                  "label": "APLAPOLLO 3265 CE", "side": "CE", "lot": 100, "lots": 1, "qty": 100, "entry_ts": now.timestamp() - 300,
                  "entry": 32.65, "target": 42.45, "stop": 26.12, "peak": 32.65, "last": 32.65, "status": "open", "dir": 1,
                  "trail": "10,0.55", "manual": 0})
    return st.trades()[0]["id"]


def test_a_lagging_quote_does_not_arm_the_trail_or_exit(tmp_path):
    st = Store(tmp_path / "t.db")
    now = _now18(10, 0)
    tid = _open_trail_trade(st, now)
    pb = PaperBook(st, "upstox", {"capital": 200000, "kinds": "all", "lots": 1, "max_open": 6})
    state = {"APL": Lagg(ltp=37.30, bid=32.10, ask=32.30)}     # the price jumped but the quote did not: a lagging print
    pb.update(state, now, force_close=False, fast=False)
    t = next(x for x in st.trades() if x["id"] == tid)
    assert t["status"] == "open" and t.get("reason") != "trailing stop"     # no instant fake exit
    assert t["peak"] == 32.65                                              # the lagging print did not move the best price


def test_the_stop_loss_keeps_working_on_a_lagging_quote(tmp_path):
    st = Store(tmp_path / "t.db")
    now = _now18(10, 0)
    tid = _open_trail_trade(st, now)
    pb = PaperBook(st, "upstox", {"capital": 200000, "kinds": "all", "lots": 1, "max_open": 6})
    state = {"APL": Lagg(ltp=37.30, bid=25.0, ask=25.5)}        # lagging quote, but the bid is through the stop
    pb.update(state, now, force_close=False, fast=False)
    t = next(x for x in st.trades() if x["id"] == tid)
    assert t["status"] == "closed" and t["reason"] == "stop loss"         # the stop loss never waits for a fresh quote


# 3.78 fix-up: for the "lvl" plans, _reversal IS the chart stop ("chart stop (5-min close): a 5-min close past
# plan.ustop"), and it builds the underlying's 5-min candles on every call - so it must run even on a lagged minute.
# The option quote lags while the underlying's candle closes past the level: the trade still exits with the chart stop.
class Und:
    def __init__(self, ltp):
        self.ltp = ltp


def test_the_lvl_chart_stop_keeps_working_on_a_lagging_quote(tmp_path):
    import json
    st = Store(tmp_path / "t.db")
    now1 = _now18(10, 0)
    st.add_trade({"day": now1.date().isoformat(), "source": "upstox", "sym": "APLAPOLLO", "kind": "orb", "opt_key": "APL",
                  "label": "APLAPOLLO 3265 CE", "side": "CE", "lot": 100, "lots": 1, "qty": 100,
                  "entry_ts": now1.timestamp() - 300, "entry": 32.65, "target": 42.45, "stop": 26.12,
                  "peak": 34.0, "last": 34.0, "status": "open", "dir": 1, "und_key": "UND",
                  "plan": json.dumps({"style": "lvl", "ustop": 95.0, "tf": 5}), "manual": 0})
    pb = PaperBook(st, "upstox", {"capital": 200000, "kinds": "all", "lots": 1, "max_open": 6})
    state = {"APL": Lagg(ltp=37.30, bid=32.10, ask=32.30), "UND": Und(100.0)}   # option lagging, underlying above the level
    pb.update(state, now1, force_close=False, fast=False)
    assert next(x for x in st.trades())["status"] == "open"
    state["UND"] = Und(94.0)                                                   # the underlying runs below the level
    pb.update(state, _now18(10, 6), force_close=False, fast=False)             # the new 5-min candle opens; the old one closed at 100
    assert next(x for x in st.trades())["status"] == "open"
    pb.update(state, _now18(10, 11), force_close=False, fast=False)           # the 10:05-10:10 candle closes at 94, past ustop
    t = next(x for x in st.trades())
    assert t["status"] == "closed" and t["reason"] == "chart stop (5-min close)"  # the chart stop never waits for a fresh quote


def test_gift_nifty_parse():
    from live.giftnifty import parse
    d = {"data": [{"INSTRUMENT": "Index Futures", "SYMBOL": "NIFTY", "EXPIRYDATE": "29-Dec-2026", "LASTPRICE": 23219.5, "PERCHANGE": 0},
                  {"INSTRUMENT": "Index Futures", "SYMBOL": "NIFTY", "EXPIRYDATE": "23-Nov-2026", "LASTPRICE": 23115.5, "CHANGE": 30.0, "PERCHANGE": 0.13},
                  {"INSTRUMENT": "Index Futures", "SYMBOL": "BANKNIFTY", "EXPIRYDATE": "23-Nov-2026", "LASTPRICE": 55000}]}
    r = parse(d)
    assert r["spot"] == 23115.5 and r["chg_pct"] == 0.13 and r["expiry"] == "23-Nov-2026"
    assert parse({"data": []}) is None


def test_watchlist_manual(tmp_path):
    from live import watchlist
    st = Store(tmp_path / "t.db")
    assert watchlist.change(st, add="reliance") == ["RELIANCE"]
    assert watchlist.change(st, add="TCS") == ["TCS", "RELIANCE"]
    assert watchlist.change(st, add="TCS") == ["TCS", "RELIANCE"]
    assert watchlist.change(st, remove="RELIANCE") == ["TCS"]
