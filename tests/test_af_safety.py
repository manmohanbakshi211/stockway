"""Synthetic prices only. Exercise normal books, restart recovery and the nightly audit stream."""
import datetime as dt
from copy import deepcopy

import pytest

from lab import afshadow, sessionreview
from live import books, paper, tape
from live.clock import IST
from live.state import MarketState
from live.store import Store

REAL_BOOKS = REAL_WINDOW = True
NOW = dt.datetime(2026, 12, 23, 10, tzinfo=IST)
DAY = NOW.date().isoformat()
A, F = "five_conviction", "selected_alerts"
OPT = dict(key="XYZCE", label="XYZ 1000 CE", side="CE", lot=100)


def quote(state, now, bid=20, ask=20.05, spot=1000):
    batch = [dict(key="XYZCE", ltp=bid, bid=bid, ask=ask)]
    if spot:
        batch.append(dict(key="XYZ", ltp=spot))
    state.apply(batch, now.timestamp())


def entry(book, state, now):
    return book.open_manual(state, now, sym="XYZ", opt=OPT, direction=1, und_key="XYZ")["opened"]


@pytest.mark.parametrize("name", [A, F])
@pytest.mark.parametrize("origin", ["upstox", "replay"])
def test_frozen_timer_and_recovery(tmp_path, name, origin):
    book = paper.PaperBook(Store(tmp_path/"paper.db"), origin+"#"+name, {"max_hold_min": 1, "kinds": "all"})
    state = MarketState()
    quote(state, NOW)
    tid = book.try_open(dict(sym="XYZ", kind="orb", severity=3, option=OPT, und_key="XYZ"), state, NOW)
    assert tid
    later = NOW + dt.timedelta(minutes=8)
    state.apply([dict(key="XYZCE", ask=34, ltp=34), dict(key="XYZ", ltp=1100)], later.timestamp())
    book.update(state, later, fast=True)
    book.update(state, later)
    assert book.open_trades()[0]["peak"] == 20.05
    assert not book.close_manual(tid, state, later)
    quote(state, later, 16.8, 16.9)
    book.update(state, later, fast=True)
    assert not book.open_trades()
    assert book.summary(state)["closed"][0]["exit"] == 16.8


def test_only_correct_side_refreshes_entries(tmp_path):
    state = MarketState()
    book = paper.PaperBook(Store(tmp_path/"paper.db"), "upstox#"+A)
    quote(state, NOW)
    later = NOW + dt.timedelta(seconds=11)
    state.apply([dict(key="XYZCE", bid=20, ltp=20), dict(key="OTHER", ask=20)], later.timestamp())
    with pytest.raises(ValueError, match="fresh option ask"):
        entry(book, state, later)
    quote(state, later, ask=0)
    with pytest.raises(ValueError, match="fresh option ask"):
        entry(book, state, later)
    quote(state, later)
    assert entry(book, state, later)


@pytest.mark.parametrize("restarted", [True, False])
def test_missing_price_at_close_never_invents_fill(tmp_path, restarted):
    store = Store(tmp_path/"paper.db")
    book = paper.PaperBook(store, "upstox#"+F)
    state = MarketState()
    quote(state, NOW)
    entry(book, state, NOW)
    if restarted:
        paper.PaperBook(store, book.source).settle_stale(NOW+dt.timedelta(days=1))
    else:
        book.update(state, NOW.replace(hour=15, minute=30), force_close=True)
    row = store.trades()[0]
    assert row["status"] == "void" and row["exit"] is None and row["net"] is None
    assert not book.open_trades()


def test_fresh_bid_can_still_stop_with_old_spot(tmp_path):
    book = paper.PaperBook(Store(tmp_path/"paper.db"), "upstox#"+A)
    state = MarketState()
    quote(state, NOW)
    entry(book, state, NOW)
    later = NOW + dt.timedelta(seconds=45)
    quote(state, later, bid=12, ask=12.1, spot=None)
    assert book.update(state, later)[0]["reason"] == "stop loss"


def test_real_routing_has_no_stale_entry_bypass(tmp_path):
    from tests.test_portfolio import signal
    group = books.Books("upstox", Store(tmp_path/"p.db"), {"capital": 500000}, entry_only=A)
    group.opening = lambda *args: "big"
    a, _ = signal(now=NOW)
    state = MarketState()
    quote(state, NOW-dt.timedelta(seconds=12))
    out = group.consider(a, state, NOW)
    assert all("fresh option ask" in out[key] for key in (A,F)), out
    quote(state, NOW)
    out = group.consider(a, state, NOW)
    assert out[A] == out[F] == "taken", out


def start(review, i=1, name=A, sector="banks", flow=True, trend=1, ts=100, side="CE"):
    sym = str(i)
    checks = [dict(id="flow", ok=flow), dict(id="volume", ok=True)]
    data = dict(ta=dict(checks=checks), trial_context=dict(sector=sector, trend=trend), level=99 if side=="CE" else 101)
    review.feed(ts, "analysis", {sym: dict(ret_5m=trend, vs_vwap_pct=trend)})
    review.feed(ts, "alert", dict(id=i, ts=ts, sym=sym, option={"key": sym}, data=data))
    trade = dict(id=i, alert_id=i, entry=100, entry_ts=ts, stop=75, lot=100, lots=5,
                 sym=sym, opt_key=sym, side=side, dir=1, und_entry=100, mode="route:B:big",
                 acct_capital=500000, kind="orb", source="upstox#"+name, day=DAY)
    review.feed(ts, "trade", trade)
    return trade


def mark(review, ts, bid, spot, i=1):
    review.feed(ts, "exit_check", dict(trade=i, bid=bid, underlying=spot, last=999))


def close(review, i=1, ts=150, bid=90):
    net = round((bid - 100)*500 - paper.costs(100, bid, 500), 2)
    review.feed(ts, "change", [i, dict(status="closed", exit=bid, exit_ts=ts, net=net)])


def test_bid_peak_and_adaptive_trail():
    review = afshadow.Review(DAY)
    start(review)
    mark(review, 101, 120, 101)
    mark(review, 105, 120, 101)
    mark(review, 109, 119, 102)
    mark(review, 112, 109, 102)   # trend leaves room
    assert "early_net" not in review.active[1]
    mark(review, 113, 108, 100)
    close(review)
    r = review.report()["trades"][0]
    assert r["trigger"] == "protect reversal" and r["shadow_price"] == 108
    assert r["combined_lots"] == r["size_lots"] == 1
    assert r["actual"] < r["size"] < 0 < r["combined"] < r["exit_only"]


def test_failure_needs_sustained_break_and_resets():
    review = afshadow.Review(DAY)
    start(review, side="PE", trend=-1)
    for ts, px in [(101,102), (105,102), (108,100), (111,102), (116,102), (120,103)]:
        mark(review, ts, 95, px)
    assert "early_net" not in review.active[1]
    mark(review, 121, 94, 103)
    close(review)
    assert review.report()["trades"][0]["trigger"] == "failed breakout"


def test_cash_side_sector_and_selection_are_separate():
    r = afshadow.Review(DAY)
    start(r)
    start(r, 2)
    start(r, 3, sector="energy")
    start(r, 4, sector="IT")
    start(r, 5, name=F, flow=False)
    start(r, 6, name=F, trend=0)
    start(r, 7, name=F)
    for i in range(1, 8):
        close(r, i)
    rows = r.report()["trades"]
    assert [v["skip"] for v in rows] == [None, "sector concentration", None, "direction risk",
                                          "volume or order flow", "F momentum or VWAP", None]
    assert rows[1]["combined"] == 0 and rows[1]["actual"] < 0
    assert rows[6]["combined_lots"] == 1


def test_no_reuse_of_unrealised_pnl_and_no_promotion():
    r = afshadow.Review(DAY)
    start(r)
    mark(r, 101, 120, 101)
    mark(r, 102, 104, 100)
    start(r, 2, ts=104)
    assert r.active[2]["row"]["combined_lots"] == 1
    close(r)
    close(r, 2)
    test = r.report()
    assert test["promotion"] is False
    rep = dict(complete=True, live={A+"/orb": dict(trades=2)}, fidelity=dict(analysis=dict(af_shadow=test, full=dict(exact=42)), **{"pass": True}))
    bad = deepcopy(rep)
    bad["fidelity"]["pass"] = False
    agg = afshadow.forward({DAY:rep, "2026-12-24":bad})
    assert agg["accounts"]["A"]["pairs"] == 2 and not agg["accounts"]["A"]["review_due"]
    assert len(agg["held"]) == 1 and not agg["promotion"]


def test_old_dates_and_quote_holes_are_not_scored():
    assert not afshadow.Review("2026-12-22").enabled
    r = afshadow.Review(DAY)
    start(r)
    assert r.report()["held"] == "open trade"
    r.feed(105, "exit_check", ["upstox#"+A, 1, "waiting for fresh option bid", False])
    close(r)
    assert r.report()["held"] == "quote gap"


def test_audit_failure_does_not_change_scanner_fidelity(monkeypatch,tmp_path):
    monkeypatch.setattr(sessionreview, "manifest", lambda *_: (tmp_path, {}))
    monkeypatch.setattr(tape, "records", lambda path: iter([(1, 100, "trade", {}), (2, 101, "analysis", {})]))
    out = sessionreview.compare_analysis(tmp_path, DAY, [tape.signature(101, {})])
    assert out["exact"] == 1 and out["af_shadow"]["held"]


def test_round_trip_capture_real_book_to_shadow(tmp_path):
    from tests.test_portfolio import signal
    store = Store(tmp_path/"source.db")
    rec = tape.Capture(tmp_path, DAY, print)
    group = books.Books("upstox", store, {"capital": 500000}, entry_only=A)
    group.opening = lambda *args: "big"
    state = MarketState()
    store._tape = rec
    try:
        quote(state, NOW)
        a, _ = signal(now=NOW)
        a.update(ts=NOW.timestamp(), title="Breakout", detail="test", source="upstox", price=1000)
        a["data"].update(level=995, ta=dict(grade="A", checks=[dict(id=k,ok=True) for k in ("flow","volume")]))
        rec.put("analysis", {"XYZ":dict(ret_5m=1, vs_vwap_pct=1)}, NOW.timestamp())
        a["id"] = store.add_alert(a)
        out = group.consider(a,state,NOW)
        assert out[A] == out[F] == "taken", out
        for offset, bid, spot in [(1,25,1001), (3,21,1001), (5,20,1000)]:
            now = NOW+dt.timedelta(seconds=offset)
            quote(state, now, bid, bid+.1, spot)
            group.update(state, now, force_close=offset==5)
    finally:
        store._tape = None
        rec.close(True)
    review = afshadow.Review(DAY)
    for _, ts, kind, data in tape.records(rec.folder/"audit.swz"):
        review.feed(ts,kind,data)
    report = review.report()
    assert not report.get("held"), report
    assert len(report["trades"]) == 2
    assert all(row["shadow_price"] == 21 and row["actual"] < 0 < row["exit_only"] for row in report["trades"])
    assert all(t["exit"] == 20 for t in store.trades())


def test_day_and_premium_caps_include_fees():
    c = afshadow.config()
    t = start(afshadow.Review(DAY))
    assert afshadow.budget(t, [], -8000, c)[0] == 0
    assert afshadow.budget(dict(t, stop=60), [], 0, c)[0] == 0
    assert afshadow.budget(dict(t, lots=1, stop=99), [], 0, c)[0] == 1


def test_practice_health_never_sends_or_suppresses_live_notices():
    from live.health import Health
    from types import SimpleNamespace
    sent = []
    e = SimpleNamespace(source="replay", telegram=SimpleNamespace(send=sent.append))
    h = Health(e)
    for e.source in ("sim", "replay"):
        assert not h.notify("battery", "offline")
    assert not sent
    e.source = "upstox"
    assert h.notify("battery", "online") and sent == ["online"]


def test_stale_or_missing_ticks_do_not_confirm_breakout_failure():
    r = afshadow.Review(DAY)
    start(r)
    mark(r, 101, 95, 98)
    mark(r, 120, 94, 98)
    assert "early_net" not in r.active[1]
    assert r.active[1]["since"] == 120


def test_fill_clock_is_dated_and_scoped():
    for src in ("upstox#"+A, "upstox#"+F):
        assert not paper._guarded(src, "2026-12-22")
        assert paper._guarded(src, DAY)
    assert not paper._guarded("upstox#gpt",DAY)
    assert not paper._guarded("sim#"+A,DAY)


def test_quiet_contract_and_global_outage_are_distinct(tmp_path):
    from types import SimpleNamespace
    import threading
    book = paper.PaperBook(Store(tmp_path/"quotes.db"), "upstox#"+A)
    state = MarketState()
    quote(state, NOW)
    entry(book, state, NOW)
    audit = []
    book.store._tape = SimpleNamespace(error=None, closing=threading.Event(), put=lambda *a: audit.append(a))
    later = NOW+dt.timedelta(seconds=20)
    state.apply([{"key":"OTHER", "ltp":123}],later.timestamp())
    book.update(state,later)
    book.update(state,later,fast=True)
    book.update(state,later+dt.timedelta(seconds=11),fast=True)
    assert [event[1][-1] for event in audit] == [False, True]
    review = afshadow.Review(DAY)
    start(review)
    review.feed(105, "exit_check", audit[0][1])
    close(review)
    assert not review.report()["held"]
    assert review.report()["accounts"]["A"]["quote_waits"] == 1
