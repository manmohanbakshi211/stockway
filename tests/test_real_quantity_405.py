"""4.05 The second result of a paper trade: the five prices, the walk through them, what is written, what the page gets, and
that the accounts trade exactly as before."""
import datetime as dt
import json
import struct
import types

import pandas as pd
import pytest

from live import dhanfeed as DF, fillcheck as F, nextexp as N, paper
from live.store import Store
from tests.test_dhanfeed_383 import full
from tests.test_openvol_399 import DAY, Market

REAL_BOOKS = REAL_WINDOW = True
IST = N.IST


def raw(bids, asks):
    v = []
    for k in range(5):
        (bp, bq), (ap, aq) = (bids + [(0, 0)] * 5)[k], (asks + [(0, 0)] * 5)[k]
        v += [bq, aq, 1 if bq else 0, 1 if aq else 0, bp, ap]
    return F.FIVE.pack(*v)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(F, "cfg", lambda: {**F.DEFAULTS, "on": True, "valid_from": "2026-12-01", "judge": {"openvol": "Both."}})
    F.LEVELS.clear()
    F.stop()
    yield
    F.LEVELS.clear()
    F.stop()


def test_the_feed_hands_over_the_five_prices_of_an_option():
    p = DF.parse(full(144259, 101.2))[0]
    assert len(p["five"]) == 100 and F.sides(p["five"]) == {"buy": [(101.35, 900)], "sell": [(101.05, 750)]}
    assert (p["bid"], p["ask"]) == struct.unpack("<ff", struct.pack("<ff", 101.05, 101.35))


def test_the_main_feed_keeps_the_last_packet_and_the_ticks_stay_as_they_were():
    from live import dhanmain as DM
    f = DM.DhanMainFeed("1100", lambda: "TOKEN-abc", None, lambda m: None, spawn=False)
    f.subscribe({"NSE_FO|5": ("NSE_FNO", 5, 21), "NSE_EQ|X": ("NSE_FNO", 6, 21)})
    t = f.to_ticks(DM.parse(full(5, 101.2) + full(6, 99.0)), 1000.0)
    assert [x["key"] for x in t] == ["NSE_FO|5", "NSE_EQ|X"] and all("five" not in x for x in t)
    assert list(F.LEVELS) == ["NSE_FO|5"] and F.LEVELS["NSE_FO|5"][0] == 1000.0


def test_the_walk():
    asks = [(10.0, 100), (10.1, 50), (10.3, 500)]
    assert F.walk(asks, 100, "buy") == (10.0, 0)
    avg, beyond = F.walk(asks, 400, "buy")
    assert avg == pytest.approx((1000 + 505 + 2575) / 400) and beyond == 0
    avg, beyond = F.walk(asks, 100, "buy", used=100)                       # the first price went to the part before
    assert avg == pytest.approx((505 + 515) / 100) and beyond == 0
    avg, beyond = F.walk([(10.0, 100)], 200, "sell", 1.0)
    assert avg == pytest.approx((1000 + 990) / 200) and beyond == 100
    assert F.walk([], 10, "buy") is None


def _book(tmp_path, source="upstox"):
    return paper.PaperBook(Store(tmp_path / "p.db"), source, {"capital": 500000}, log=lambda m: None)


def _trade(b, at, px, lots=4, lot=100):
    t = {"source": b.source, "day": at.date().isoformat(), "sym": "X", "kind": "orb", "opt_key": "NSE_FO|1", "label": "X CE", "side": "CE",
         "lot": lot, "lots": lots, "entry_ts": at.timestamp(), "entry": px, "target": 99.0, "stop": 1.0, "peak": px, "last": px,
         "status": "open", "manual": 0, "dir": 1}
    tid = b.store.add_trade(t)
    F.note(b.source, "NSE_FO|1", "buy", lot * lots, lot, px, at.timestamp(), t["day"])
    return dict(t, id=tid)


def test_both_results_side_by_side_and_after_a_restart(tmp_path):
    F.start(tmp_path)
    b, t0 = _book(tmp_path), dt.datetime(2026, 12, 30, 10, 0, tzinfo=IST)
    F.LEVELS["NSE_FO|1"] = (t0.timestamp() - 3, raw([(9.9, 100)], [(10.0, 100), (10.2, 900)]))
    t = _trade(b, t0, 10.0)
    t1 = t0 + dt.timedelta(minutes=20)
    F.LEVELS["NSE_FO|1"] = (t1.timestamp(), raw([(12.0, 200), (11.8, 200)], [(12.1, 900)]))
    b._close(t, 12.0, t1, "target")
    s = b.summary()
    q, row = s["real_quantity"], s["closed"][0]
    # bought at (100 x 10.0 + 300 x 10.2) / 400 = 10.15, sold at 11.9: 0.15 + 0.10 a unit, 400 units
    assert row["net"] - row["real_net"] == pytest.approx(100.0) and q["cost"] == pytest.approx(100.0)
    assert (q["n"], q["measured"], q["beyond"], q["judge"]) == (1, 1, 0, None) and q["paper"] == row["net"] and q["real"] == row["real_net"]
    F.start(tmp_path)                                                      # a restart reads the day's file
    assert b.summary()["real_quantity"] == q
    lines = [json.loads(x) for x in (tmp_path / "real_quantity" / "2026-12-30.jsonl").read_text().splitlines()]
    assert [(x["side"], x["best"], x["best_qty"]) for x in lines] == [("buy", 10.0, 100), ("sell", 12.0, 200)]


def test_two_equal_parts_sold_at_one_moment(tmp_path):
    F.start(tmp_path)
    b, t0 = _book(tmp_path), dt.datetime(2026, 12, 30, 10, 0, tzinfo=IST)
    F.LEVELS["NSE_FO|1"] = (t0.timestamp(), raw([(12.0, 100), (11.0, 100)], [(10.0, 900)]))
    ts = t0.timestamp()
    F.note(b.source, "NSE_FO|1", "buy", 200, 100, 10.0, ts, "2026-12-30")
    F.note(b.source, "NSE_FO|1", "sell", 100, 100, 12.0, ts, "2026-12-30")
    F.note(b.source, "NSE_FO|1", "sell", 100, 100, 12.0, ts, "2026-12-30")
    part = {"source": b.source, "opt_key": "NSE_FO|1", "entry_ts": ts, "exit_ts": ts, "entry": 10.0, "exit": 12.0, "lot": 100, "lots": 1, "dir": 1}
    assert F.cost(part) == {"cost": 50.0, "beyond": 0}                    # one at 12, one at 11: 50 each on average, 100 together


def test_what_is_not_known_is_said_and_the_paper_price_stands(tmp_path):
    F.start(tmp_path)
    b, t0 = _book(tmp_path), dt.datetime(2026, 12, 30, 10, 0, tzinfo=IST)
    for got, why in ((None, "no five prices"), ((t0.timestamp() - 300, raw([(9.9, 9)], [(10.0, 9)])), "the five prices are too old"),
                     ((t0.timestamp(), raw([(14.9, 9)], [(15.0, 9)])), "the five prices are far from the paper price"),
                     ((t0.timestamp(), raw([(9.9, 9)], [])), "nobody on the other side")):
        F.LEVELS.clear()
        if got:
            F.LEVELS["NSE_FO|1"] = got
        _trade(b, t0, 10.0)
        assert json.loads((tmp_path / "real_quantity" / "2026-12-30.jsonl").read_text().splitlines()[-1])["why"] == why
    F.start(tmp_path / "other")
    t = _trade(b, t0, 10.0)
    b._close(t, 12.0, t0 + dt.timedelta(minutes=1), "target")
    q = b.summary()["real_quantity"]
    assert q["measured"] == 0 and q["real"] == q["paper"] and "real_net" not in b.summary()["closed"][0]


def test_a_practice_run_and_a_switched_off_record_write_nothing(tmp_path, monkeypatch):
    F.start(tmp_path)
    t0 = dt.datetime(2026, 12, 30, 10, 0, tzinfo=IST).timestamp()
    for s in ("replay", "sim", "replay#openvol"):
        F.note(s, "NSE_FO|1", "buy", 100, 100, 10.0, t0, "2026-12-30")
    monkeypatch.setattr(F, "cfg", lambda: {**F.DEFAULTS, "on": False})
    F.note("upstox", "NSE_FO|1", "buy", 100, 100, 10.0, t0, "2026-12-30")
    assert not (tmp_path / "real_quantity").exists()


def test_a_fault_in_the_record_never_reaches_the_paper_book(tmp_path, monkeypatch):
    from live import errlog
    said = []
    monkeypatch.setattr(errlog, "note", lambda *a, **k: said.append(a[0]))
    F.start(tmp_path)
    monkeypatch.setattr(F, "sides", lambda r: 1 / 0)
    F.LEVELS["NSE_FO|1"] = (1.0, b"")
    F.note("upstox", "NSE_FO|1", "buy", 100, 100, 10.0, 1.0, "2026-12-30")
    assert said == ["Real quantity record"] and F.view()["error"]


def test_account_v_trades_the_same_with_and_without_it(tmp_path):
    def day(folder, on):
        F.stop()
        if on:
            F.start(folder)
        m = Market(folder, {"XYZ": (5, True, "09:50", 20, 500), "ABC": (3, False, "10:05", 12, 250)})
        for hm, px in (("09:51", 20), ("09:55", 21), ("10:06", 23.5), ("10:30", 24), ("11:00", 30), ("11:20", 27), ("15:15", 26)):
            for s in ("XYZO", "ABCO"):
                F.LEVELS[s] = (m.now.timestamp() + 3600 * 24, b"")                   # overwritten below
            m.now = m.now.replace(hour=int(hm[:2]), minute=int(hm[3:]))
            for s, p in (("XYZO", px), ("ABCO", px * .6)):
                F.LEVELS[s] = (m.now.timestamp(), raw([(p, 500), (p * .99, 5000)], [(round(p * 1.005, 2), 500), (p * 1.02, 5000)]))
            m.tick(hm, XYZ=px, ABC=px * .6)
        return m
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    off, on = day(tmp_path / "a", False), day(tmp_path / "b", True)
    strip = lambda rows: [{k: v for k, v in r.items()} for r in rows]
    assert strip(off.rows()) == strip(on.rows()) and len(on.rows("closed")) >= 2
    q = on.book.summary(on.state)["real_quantity"]
    assert q["measured"] == q["n"] and q["cost"] > 0 and q["judge"] == "Both."
    parts = [r for r in on.book.summary(on.state)["closed"] if r["sym"] == "XYZ"]
    assert len({r["entry_ts"] for r in parts}) == 1 and all(r.get("real_net") is not None for r in parts)   # a part uses the whole order's buy


def test_the_next_expiry_record_keeps_the_five_prices_and_compares_four_lots(tmp_path, monkeypatch):
    res = {"data": {"NSE_FNO": {"7": {"depth": {"buy": [{"price": 9.9, "quantity": 100}, {"price": 9.8, "quantity": 900}],
                                                "sell": [{"price": 10.1, "quantity": 100}, {"price": 0, "quantity": 0}]}}}}}
    assert N.five(res, {("NSE_FNO", "7"): "NSE_FO|7"}) == {"NSE_FO|7": ([9.9, 100.0, 9.8, 900.0], [10.1, 100.0])}
    row = lambda nxt, bids, asks: {"sym": "A", "next": nxt, "lot": 100, "bid": bids[0], "ask": asks[0], "spot": 1000.0, "bids": bids, "asks": asks}
    d = pd.DataFrame([row(False, [9.9, 100, 9.7, 900], [10.1, 100, 10.3, 900]), row(True, [29.9, 900.0], [30.1, 100.0])])
    c = N.compare(d, 2.0)
    assert c["near"]["lots"] == 4 and c["near"]["lots_share"] == 100.0 and c["near"]["lots_pct"] == pytest.approx(0.1, abs=1e-3)
    assert c["next"]["lots_share"] == 0.0 and c["next"]["lots_pct"] is None            # 100 of 400 there: not guessed


def test_the_rules_and_the_self_check():
    c = json.loads(F.CFG_FILE.read_text())
    assert c["on"] and c["valid_from"] == "2026-12-30" and "openvol" in c["judge"] and c["lots_shown"] == 4
    from live import selfcheck
    assert next(x for x in selfcheck.static_checks() if x["id"] == "real_quantity")["ok"]
