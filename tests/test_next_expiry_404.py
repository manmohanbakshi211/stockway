"""4.04 The next expiry recorded next to the nearest one: which days, which options, one call a minute, what is written,
the comparison, and that nothing of it reaches a price, an alert or an account."""
import datetime as dt
import inspect
import json
import types

import pandas as pd
import pytest

from lab import market_limits as limits
from live import nextexp as N, universe as U
from tests.test_dhan_extra_389 import FakeClient

IST = N.IST
NEAR, NEXT = dt.date(2027, 1, 25), dt.date(2027, 2, 23)


def _uni(n=3, no_next=()):
    unds, tok = {}, 100
    for i in range(n):
        s = f"S{i:03d}"
        u = U.Underlying(symbol=s, name=s, key=f"NSE_EQ|{s}", is_index=False, lot=1)
        for e in (NEAR,) if s in no_next else (NEAR, NEXT):
            u.chains[e] = {}
            for k in (90.0, 100.0, 110.0):
                u.chains[e][k] = {}
                for side in ("CE", "PE"):
                    tok += 1
                    u.chains[e][k][side] = types.SimpleNamespace(key=f"NSE_FO|{tok}")
        u.expiries = sorted(u.chains)
        unds[s] = u
    return types.SimpleNamespace(underlyings=unds, stocks=list(unds.values()))


def _rec(tmp_path, monkeypatch, uni=None, **c):
    uni = uni or _uni()
    monkeypatch.setattr(N, "cfg", lambda: {**N.DEFAULTS, "on": True, "valid_from": "2026-12-30", **c})
    st = {u.key: types.SimpleNamespace(ltp=101.0) for u in uni.stocks}
    e = types.SimpleNamespace(uni=uni, state=st, trading_open=True)
    cl = FakeClient()
    return N.NextExpiry(e, cl, tmp_path, log=lambda m: None), cl, e


at = lambda d, h, m, s=5: dt.datetime(2027, 1, d, h, m, s, tzinfo=IST)


def test_the_days_that_count_start_ten_days_before_the_expiry():
    c = {**N.DEFAULTS, "on": True, "valid_from": "2026-12-30"}
    on = lambda d: N.window(_uni(), d, c)["on"]
    assert not on(dt.date(2027, 1, 14)) and on(dt.date(2027, 1, 15)) and on(NEAR)
    assert N.window(_uni(), dt.date(2027, 1, 4), c)["first"] == dt.date(2027, 1, 15)
    assert not N.window(_uni(), dt.date(2027, 1, 20), {**c, "on": False})["on"]
    assert not on(dt.date(2027, 1, 26))                                   # the day after: February is the nearest now


def test_both_expiries_at_the_money_and_a_stock_whole_or_not_at_all():
    uni = _uni(4, no_next=("S002",))
    st = {u.key: types.SimpleNamespace(ltp=104.0) for u in uni.stocks}
    st["NSE_EQ|S003"].ltp = None                                         # no price yet
    w = N.wanted(uni, st, dt.date(2027, 1, 18), 1000)
    assert {r["sym"] for r in w} == {"S000", "S001"} and {r["strike"] for r in w} == {100.0} and len(w) == 8
    assert {(r["expiry"], r["next"]) for r in w} == {("2027-01-25", False), ("2027-02-23", True)}
    assert len(N.wanted(uni, st, dt.date(2027, 1, 18), 7)) == 4


def test_one_call_a_minute_on_a_day_that_counts(tmp_path, monkeypatch):
    r, cl, e = _rec(tmp_path, monkeypatch)
    assert r.tick(at(18, 9, 15, 30)) == 0 and not cl.calls               # the first minute is left alone
    assert r.tick(at(18, 9, 17)) == 12 and r.tick(at(18, 9, 17, 40)) == 0 and r.tick(at(18, 9, 18)) == 12
    assert [p for p, _ in cl.calls] == ["/marketfeed/quote"] * 2 and len(cl.calls[0][1]["NSE_FNO"]) == 12
    e.trading_open = False
    assert r.tick(at(18, 11, 0)) == 0 and len(cl.calls) == 2


def test_other_days_get_one_test_call(tmp_path, monkeypatch):
    r, cl, e = _rec(tmp_path, monkeypatch)
    assert r.tick(at(5, 9, 40)) == 0 and r.tick(at(5, 10, 0)) == 12 and r.tick(at(5, 10, 1)) == 0 and r.tick(at(5, 14, 0)) == 0
    assert len(cl.calls) == 1
    assert r.tick(at(6, 10, 3)) == 12                                    # and one the next day
    monkeypatch.setattr(N, "cfg", lambda: {**N.DEFAULTS, "on": False})
    assert r.tick(at(7, 10, 0)) == 0


def test_a_failed_call_is_shown_and_tried_again_the_next_minute(tmp_path, monkeypatch):
    from live import errlog
    r, cl, e = _rec(tmp_path, monkeypatch)
    noted = []
    monkeypatch.setattr(errlog, "note", lambda *a, **k: noted.append(a[:2]))
    good, cl.post = cl.post, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Dhan is busy"))
    with pytest.raises(RuntimeError):
        r.tick(at(5, 10, 0))
    r._fail("Dhan is busy")
    assert r.view()["error"] == "Dhan is busy" and noted == [("Dhan next expiry", "Dhan is busy")]
    cl.post = good
    assert r.tick(at(5, 10, 1)) == 12 and r.view()["error"] is None


def test_a_call_the_app_held_back_itself_is_no_error(tmp_path, monkeypatch):
    r, cl, e = _rec(tmp_path, monkeypatch)
    failed = []
    monkeypatch.setattr(r, "_fail", lambda ex: failed.append(str(ex)))
    monkeypatch.setattr(r.stop_ev, "wait", lambda s: r.stop_ev.set())
    for sent in (False, True):
        r.stop_ev.clear()
        ex = RuntimeError(f"busy {sent}")
        ex.status, ex.sent = 429, sent
        monkeypatch.setattr(r, "tick", lambda now, ex=ex: (_ for _ in ()).throw(ex))
        r._loop()
    assert failed == ["busy True"]


def test_the_day_becomes_one_file_and_a_restart_loses_nothing(tmp_path, monkeypatch):
    r, cl, e = _rec(tmp_path, monkeypatch)
    for m in range(17, 21):
        r.tick(at(18, 9, m))
    r.stop()
    r2 = N.NextExpiry(e, cl, tmp_path, log=lambda m: None)
    for m in range(21, 23):
        r2.tick(at(18, 9, m))
    r2.tick(at(18, 15, 31, 30))
    f = tmp_path / "nextexp" / "2027-01-18.parquet"
    d = pd.read_parquet(f)
    assert len(d) == 6 * 12 and d.ts.nunique() == 6 and list(d.columns) == N.COLS and not (tmp_path / "nextexp" / "2027-01-18").exists()
    day = json.loads((tmp_path / "nextexp.json").read_text())["days"]["2027-01-18"]
    assert day["minutes"] == 6 and day["days_left"] == 7 and day["near"]["quotes"] == day["next"]["quotes"] == 36
    assert N.finish(tmp_path, "2027-01-18", log=lambda m: None) == day    # again: the same
    r3 = N.NextExpiry(e, cl, tmp_path, log=lambda m: None)                # closed before the end of the 19th, opened on the 20th
    r3.tick(at(19, 9, 17)); r3.stop()
    N.NextExpiry(e, cl, tmp_path, log=lambda m: None).tick(at(20, 8, 0))
    assert (tmp_path / "nextexp" / "2027-01-19.parquet").exists()


def test_the_comparison_counts_the_move_that_pays_the_spread():
    row = lambda nxt, bid, ask, sym="A": {"sym": sym, "next": nxt, "bid": bid, "ask": ask, "spot": 1000.0}
    d = pd.DataFrame([row(False, 9.7, 10.3), row(True, 29.7, 30.3), row(False, None, 10.0, "B"), row(True, 0, 30.0, "B")])
    c = N.compare(d, 2.0)
    assert c["near"] == {"asked": 2, "quotes": 1, "stocks": 1, "spread_pct": 6.0, "under": 0.0, "stocks_under": 0, "move_pct": 0.12, "premium_pct": 1.0}
    assert c["next"]["spread_pct"] == 2.0 and c["next"]["move_pct"] == 0.12     # a third of the spread in %, the same in the stock's move
    assert N.compare(d[d.sym == "B"], 2.0) == {"near": {"asked": 1, "quotes": 0}, "next": {"asked": 1, "quotes": 0}}


def test_record_only_and_inside_dhans_limits():
    src = inspect.getsource(N)
    for word in ("_on_ticks", "state.apply", "import requests", "alerts", "paper."):
        assert word not in src
    c = json.loads(N.CFG_FILE.read_text())
    assert c["on"] and c["valid_from"] == "2026-12-30" and c["every_s"] >= 60 and c["days_before"] == 10
    big = _uni(260)
    st = {u.key: types.SimpleNamespace(ltp=101.0) for u in big.stocks}
    assert len(N.wanted(big, st, dt.date(2027, 1, 18), limits.DHAN["quote_batch"])) == 1000      # never a batch Dhan refuses
    assert len(N.wanted(_uni(219), {u.key: st[u.key] for u in _uni(219).stocks}, dt.date(2027, 1, 18), 1000)) == 876
    from live import engine
    e = inspect.getsource(engine.LiveEngine._start_dhan_extra)
    assert "is_practice(self.source)" in e and "NextExpiry(" in e and "background" in e
    assert '"nextexp"' in inspect.getsource(engine.LiveEngine._stop_dhan_extra)
