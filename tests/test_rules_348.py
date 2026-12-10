"""3.48 (11 Dec 2026): the exchange's new rules as dated data. SEBI's Closing Auction Session (from 3 Aug 2026, revised 7 Dec
2026: stocks trade to 15:30, auction 15:30-15:40, F&O to 15:45, expiring index contracts stop at 15:30, settlement on the
VWAP of 15:00-15:30), the after-close recording while F&O still trades, the expiry desk settled on the day's rule, and
GIFT Nifty's new hours (from 2 Nov 2026)."""
import collections
import datetime as dt
import inspect
import threading
from types import SimpleNamespace as NS

import pandas as pd
import pytest

from live import session as S
from live.clock import IST


def _at(day, h, m, s=0):
    return dt.datetime(*map(int, day.split("-")), h, m, s, tzinfo=IST)


# ---------------------------------------------------------------- dated timings
@pytest.mark.parametrize("day,fo,exp_idx,cas,rule,rec", [
    ("2026-07-31", "15:30", "15:30", None, "close", "15:30"),
    ("2026-08-03", "15:40", "15:40", ["15:15", "15:35"], "cas_close", "15:40"),
    ("2026-12-04", "15:40", "15:40", ["15:15", "15:35"], "cas_close", "15:40"),
    ("2026-12-07", "15:45", "15:30", ["15:30", "15:40"], "vwap_1500_1530", "15:45"),
    ("2026-12-11", "15:45", "15:30", ["15:30", "15:40"], "vwap_1500_1530", "15:45"),
])
def test_eras_by_date(day, fo, exp_idx, cas, rule, rec):
    s = S.session(dt.date.fromisoformat(day))
    hm = lambda x: x.strftime("%H:%M")
    assert hm(s["close"]) == "15:30"                                  # alerts and paper trades stop here, as before
    assert hm(s["fo_close"]) == fo and hm(s["expiring_index_close"]) == exp_idx and s["settlement"] == rule
    assert (None if not s["cas"] else [hm(x) for x in s["cas"]]) == cas and hm(s["record_until"]) == rec


def test_special_session_keeps_its_own_close_and_the_gates_are_unchanged():
    s = S.session(dt.date(2026, 11, 8))                                # Diwali Muhurat 14:20-15:40
    assert s["kind"] == "special" and s["record_until"] == s["close"] == s["fo_close"]
    d = "2026-12-11"
    assert S.is_open(_at(d, 15, 30)) and not S.is_open(_at(d, 15, 31))
    assert S.paper_ok(_at(d, 15, 29)) and not S.paper_ok(_at(d, 15, 35))
    assert S.scanner_window(_at(d, 15, 29)) and not S.scanner_window(_at(d, 15, 30))
    v = S.view(_at(d, 10, 0))["today"]
    assert v["fo_close"] == "15:45" and v["expiring_index_close"] == "15:30" and v["cas"] == ["15:30", "15:40"]
    assert v["settlement"] == "vwap_1500_1530" and v["rules_from"] == "2026-12-07"


def test_eras_file_is_dated_data():
    eras = S.cfg()["eras"]
    assert [e["from"] for e in eras] == sorted(e["from"] for e in eras) and all(e.get("source") for e in eras)
    assert S.cfg()["after_close_recording"] is True


# ---------------------------------------------------------------- after-close recording
def _state(px):
    lock = threading.Lock()
    insts = {"K1": NS(key="K1", ltp=px, vol=10, oi=5, iv=12.0, bid=px - 0.5, ask=px + 0.5, tbq=1, tsq=2, cvd=0),
             "K0": NS(key="K0", ltp=None, vol=0, oi=0, iv=None, bid=None, ask=None, tbq=0, tsq=0, cvd=0)}
    return NS(lock=lock, insts=insts)


def test_recorder_keeps_after_close_minutes_in_their_own_part(tmp_path):
    from live.record import Recorder, after_close_window
    day = "2026-12-11"
    w = after_close_window(day)
    assert w == (_at(day, 15, 31).timestamp(), _at(day, 15, 46).timestamp())
    assert after_close_window("2026-12-04")[1] == _at("2026-12-04", 15, 41).timestamp()
    assert after_close_window("2026-07-31") is None and after_close_window("2026-12-12") is None   # old rules / no session
    r = Recorder(tmp_path, "upstox", day)
    ts = lambda h, m: int(_at(day, h, m).timestamp())
    r.snapshot(ts(15, 30), _state(100.0), {}, lambda m: m)            # the day's last minute
    assert r.snapshot_after_close(ts(15, 30), _state(100.0)) == 0      # still the day: not after the close
    assert r.snapshot_after_close(ts(15, 35), _state(101.0)) == 1
    assert r.snapshot_after_close(ts(15, 45), _state(102.0)) == 1
    assert r.snapshot_after_close(ts(15, 50), _state(103.0)) == 0      # F&O has stopped
    r.snapshot(ts(15, 40), _state(999.0), {}, lambda m: m)            # the day's minutes never take an after-close price
    r.finalize(log=lambda m: None)
    mins = pd.read_parquet(tmp_path / "recordings" / f"upstox_{day}_minutes.parquet")
    ac = pd.read_parquet(tmp_path / "recordings" / f"upstox_{day}_after_close.parquet")
    assert mins["ts"].max() == ts(15, 30) and 999.0 not in set(mins["ltp"])
    assert sorted(ac["ltp"]) == [101.0, 102.0] and set(ac["key"]) == {"K1"}
    from live import vault
    parts = vault.days(tmp_path)[0]["parts"]
    assert "after_close" in parts and "minutes" in parts
    assert Recorder(tmp_path, "replay", day).ac_window is None and Recorder(tmp_path, "sim", day).ac_window is None


class _Clock:
    def __init__(self, start):
        self.t = start

    def now(self):
        t, self.t = self.t, self.t + dt.timedelta(minutes=1)
        return t

    def ts(self):
        return self.t.timestamp()


class _Evt(threading.Event):
    def wait(self, timeout=None):
        return False


def _loop_engine(source, start):
    from live.engine import LiveEngine
    e = LiveEngine.__new__(LiveEngine)
    calls = []
    e._perm_err, e.clock, e.source, e.status, e.feed, e.state = None, _Clock(start), source, {"state": "running"}, None, None
    e.stop_evt, e.timers, e.log = _Evt(), collections.defaultdict(float), lambda m: None
    e.cfg = lambda: {"live": {}}
    e.recorder = NS(closed=False, snapshot_after_close=lambda ts, st: calls.append(("rec", dt.datetime.fromtimestamp(ts, IST).strftime("%H:%M"))))
    e._end_of_day = lambda now, mins, finish=True: calls.append(("eod", now.strftime("%H:%M"), finish))
    e._end_of_day_finish = lambda now: calls.append(("finish", now.strftime("%H:%M")))
    e.set_status = lambda st, m: calls.append(("status", st))
    return e, calls


def test_loop_closes_the_day_at_1531_records_to_1545_then_finishes():
    e, calls = _loop_engine("upstox", _at("2026-12-11", 15, 31))
    e._loop()
    assert calls[0] == ("eod", "15:31", False) and calls[1] == ("status", "running")     # the day closes as before
    recs = [c[1] for c in calls if c[0] == "rec"]
    assert recs[0] == "15:31" and recs[-1] == "15:45" and len(recs) == 15
    assert calls[-1] == ("finish", "15:46") and sum(1 for c in calls if c[0] in ("eod", "finish")) == 2


def test_loop_old_rules_and_practice_close_at_once():
    e, calls = _loop_engine("upstox", _at("2026-07-31", 15, 31))       # before the CAS: nothing trades after 15:30
    e._loop()
    assert calls == [("eod", "15:31", True)]
    e, calls = _loop_engine("replay", _at("2026-12-11", 15, 31))       # a replay never records after the close
    e._loop()
    assert calls == [("eod", "15:31", True)]


def test_after_close_until_needs_an_open_recorder_and_the_window():
    e, _ = _loop_engine("upstox", _at("2026-12-11", 15, 31))
    d = "2026-12-11"
    assert e._after_close_until(_at(d, 15, 35)) == _at(d, 15, 45)
    assert e._after_close_until(_at(d, 15, 46)) is None and e._after_close_until(_at(d, 15, 20)) is None
    e.recorder.closed = True
    assert e._after_close_until(_at(d, 15, 35)) is None


# ---------------------------------------------------------------- settlement
def test_settlement_from_the_stocks_vwap_and_its_fallbacks(monkeypatch):
    from lab import idxflow
    from live import settlement as ST
    day = dt.date(2026, 12, 15)                                        # a Tuesday under the 7 Dec rules
    a = dt.datetime.combine(day, dt.time(15, 0), IST).timestamp()
    rows = lambda px, vol=100: [[a + 60 * k, px, px, px, px, vol] for k in range(-5, 35)]   # 14:55-15:34
    monkeypatch.setattr(idxflow, "members", lambda index, day=None: {"AAA": 0.6, "BBB": 0.4})
    U = lambda k: NS(key=k)
    insts = {"I": NS(ltp=25100.0, cp=25000.0), "A": NS(cp=100.0), "B": NS(cp=50.0)}
    bars = {"AAA": NS(bars=rows(101.0)), "BBB": NS(bars=rows(49.0)), "NIFTY": NS(bars=rows(25080.0, 0))}
    eng = NS(uni=NS(underlyings={"NIFTY": U("I"), "AAA": U("A"), "BBB": U("B")}), state=NS(get=insts.get, bars=bars))
    r = ST.estimate(eng, "NIFTY", day)
    assert r["price"] == pytest.approx(25000 * (0.6 * 1.01 + 0.4 * 0.98)) and "VWAP of its stocks" in r["how"]
    bars["BBB"] = NS(bars=[])                                          # 60% of the weight priced: the index's own average
    r2 = ST.estimate(eng, "NIFTY", day)
    assert r2["price"] == 25080.0 and "average of the index" in r2["how"]
    assert ST.vwap([[a, 1, 2, 0, 1, 10], [a + 60, 1, 4, 2, 3, 30], [a + 1800, 9, 9, 9, 9, 99]], a, a + 1800) == pytest.approx(
        (1 * 10 + 3 * 30) / 40)                                        # 15:30's bar is outside
    r3 = ST.estimate(eng, "NIFTY", dt.date(2026, 12, 1))               # the CAS rule (3 Aug - 6 Dec): the index close
    assert r3["price"] == 25100.0 and r3["rule"] == "cas_close"


def test_expiry_desk_settles_todays_trades_at_the_days_rule():
    from lab.expiry_desk import ExpiryDesk
    kv = {}
    d = ExpiryDesk.__new__(ExpiryDesk)
    d.e = NS(source="upstox", store=NS(get=lambda k, dflt=None: kv.get(k, dflt), put=kv.__setitem__), log=lambda m: None)
    leg = lambda k, side, q, px: {"strike": k, "side": side, "q": q, "key": None, "entry": px, "last": px}
    kv[d._key()] = [{"sym": "NIFTY", "expiry": "2026-12-15", "status": "open", "lot": 65, "lots": 1,
                     "legs": [leg(25000, "CE", -1, 50.0), leg(25000, "PE", -1, 50.0)]},
                    {"sym": "NIFTY", "expiry": "2026-12-22", "status": "open", "lot": 65, "lots": 1, "legs": [leg(25000, "CE", -1, 80.0)]}]
    n = d.settle_today(_at("2026-12-15", 15, 31), lambda sym: {"price": 25020.0, "how": "VWAP of its stocks 15:00-15:30"})
    t0, t1 = kv[d._key()]
    assert n == 1 and t0["status"] == "closed" and t0["settle"] == 25020.0 and "VWAP" in t0["reason"]
    assert t0["gross"] == pytest.approx((50 - 20 + 50) * 65) and t1["status"] == "open"
    assert d.settle_today(_at("2026-12-15", 15, 31), lambda sym: {"price": None}) == 0   # nothing to price: left as before
    from live.engine import LiveEngine
    assert "self.expiry.settle_today" in inspect.getsource(LiveEngine._end_of_day)


# ---------------------------------------------------------------- global hours
def test_gift_nifty_hours_are_dated():
    from live import marketclock as M
    utc = dt.timezone.utc
    assert M.state("GIFT", dt.datetime(2026, 10, 30, 0, 20, tzinfo=utc))["open"] is False   # 05:50 IST, old hours
    assert M.state("GIFT", dt.datetime(2026, 12, 11, 0, 20, tzinfo=utc))["open"] is True    # 05:50 IST, from 2 Nov
    assert M.state("GIFT", dt.datetime(2026, 12, 11, 10, 40, tzinfo=utc))["open"] is True   # 16:10 IST
    assert M.state("GIFT", dt.datetime(2026, 10, 30, 10, 40, tzinfo=utc))["label"] == "Break"
    s = M.cfg()["sessions"]
    assert "overnight" in s["US"]["note"] and s["US"]["open"] == "09:30"          # the cards keep the regular hours
