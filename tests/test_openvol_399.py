"""3.99 V · Opening Volume: its list, its stop, its sales in parts and the day's booking, on a made-up market."""
import datetime as dt
import json
from types import SimpleNamespace as NS

import pandas as pd
import pytest

from live import books, openvol as ov, session
from live.clock import IST
from live.store import Store

REAL_BOOKS = REAL_WINDOW = True
A, DAY = "five_conviction", "2026-12-28"
START = int(session.bounds(DAY)[0])
C = ov.cfg()


def at(hm, sec=2):
    h, m = map(int, hm.split(":"))
    return dt.datetime(2026, 12, 28, h, m, sec, tzinfo=IST)


def candles(vol, up=True, breaks="09:50", n=375, base=1000.0):
    """30 quiet candles, then a break of their range at `breaks`."""
    d, b0 = (1 if up else -1), (int(breaks[:2]) - 9) * 60 + int(breaks[3:]) - 15
    rows = []
    for i in range(n):
        px = base + d * (min(i, 29) * 0.1 + (5 if i >= b0 else 0))
        rows.append([START + 60 * i, px, px + 0.5, px - 0.5, px, vol if i < 30 else vol / 5])
    return rows


class Market:
    def __init__(self, tmp_path, stocks):
        self.state, self.now, self.data = {}, at("09:16"), {}
        self.g = g = books.Books("upstox", Store(tmp_path / "s.db"), {"capital": 500000}, entry_only=A, data_dir=tmp_path)
        self.v = g.openvol
        self.v.base = {"day": DAY, "days": ["2026-12-24"], "syms": {}}
        for sym, (ratio, up, brk, prem, lot) in stocks.items():
            self.data[sym] = candles(1000 * ratio, up, brk)
            self.v.base["syms"][sym] = [30 * 1000.0, 2.5]
            self.quote(sym, prem)
            self.data[sym + ":opt"] = {"key": sym + "O", "label": sym + (" CE" if up else " PE"), "side": "CE" if up else "PE", "lot": lot}
        g.bars = lambda s: [b for b in self.data.get(s, []) if b[0] <= self.now.timestamp()]
        g.option = lambda s, d: self.data[s + ":opt"]
        g.stock = lambda s: NS(key=s, is_index=False)
        self.book = g.books["openvol"]

    def quote(self, sym, bid, ask=None):
        ts = self.now.timestamp()
        self.state[sym + "O"] = NS(ltp=bid, bid=bid, ask=ask or round(bid * 1.005, 2), _qt=ts, ltt=int(ts * 1000))

    def tick(self, hm, sec=2, **bids):
        self.now = at(hm, sec)
        ts = int(self.now.timestamp() * 1000)
        for s in [k for k in self.data if ":" not in k]:
            self.quote(s, bids.get(s, self.state[s + "O"].bid))
            self.state[s] = NS(ltp=self.g.bars(s)[-1][4], ltt=ts)
        self.v.flush(self.state, self.now)
        self.g.update_fast(self.state, self.now)
        self.g.update(self.state, self.now)

    def rows(self, status=None):
        return self.g.store.trades(status=status, source="upstox#openvol", limit=500)


def test_only_paper_money_and_its_own_account(tmp_path):
    m = Market(tmp_path, {"XYZ": (5, True, "09:50", 20, 500)})
    assert set(m.g.books) == {A, "selected_alerts", "gpt", "openvol"} and books.active_names("upstox")["openvol"] == C["name"]
    m.tick("09:51")
    assert {t["source"] for t in m.g.store.trades()} == {"upstox#openvol"}
    alert = {"kind": "orb", "sym": "XYZ", "direction": "up", "severity": 3, "option": m.data["XYZ:opt"], "day": DAY, "source": "upstox", "data": {}}
    assert "openvol" not in m.g.consider(alert, m.state, m.now)
    text = (ov.RULES.parents[1] / "live" / "openvol.py").read_text()
    assert not any(w in text for w in ("place_order", "/order", "requests.", "import upstox"))


def test_list_needs_the_first_half_hour_and_ranks_by_unusual_volume(tmp_path):
    m = Market(tmp_path, {"LOW": (0.8, True, "09:50", 20, 500), "MID": (2, True, "15:00", 20, 500), "TOP": (6, False, "15:00", 20, 500)})
    m.tick("09:44")
    assert m.v.picks(m.now) is None and "09:45" in m.v.why
    m.tick("09:45")
    p = m.v.picks(m.now)
    assert [(r["sym"], r["rank"], r["ratio"], r["side"]) for r in p] == [("TOP", 1, 6.0, -1), ("MID", 2, 2.0, 1)]
    m.data["LOW"] = candles(9000)                         # the list of the day stays
    again = books.Books("upstox", m.g.store, {"capital": 500000}, entry_only=A)
    assert [r["sym"] for r in again.openvol.picks(m.now)] == ["TOP", "MID"]
    early = books.Books("upstox", m.g.store, {"capital": 500000}, entry_only=A)
    assert early.openvol.picks(at("09:40")) is None        # a replay that starts at 09:40 does not know it yet


def test_after_a_late_start_the_list_waits_for_the_opening_candles(tmp_path):
    """24 Dec 2026, login at 09:25: at 09:45 the stocks from P to Z still lacked 09:15-09:24. Their volume and range were
    too small, and the list was wrong."""
    m = Market(tmp_path, {"AAA": (2, True, "15:00", 20, 500), "ZZZ": (6, True, "10:00", 20, 500), "GONE": (3, True, "15:00", 20, 500)})
    full = {s: m.data[s] for s in ("ZZZ", "GONE")}
    for s in full:
        m.data[s] = full[s][10:]
    m.tick("09:45")
    assert m.v.picks(m.now) is None and m.v.why == "waiting for the opening candles of 2 of 3 stocks" and not m.rows()
    m.data["ZZZ"] = full["ZZZ"]                            # one stock never gets them
    m.tick("09:57")
    assert m.v.picks(m.now) is None
    m.tick("10:30")
    assert [(r["sym"], r["ratio"]) for r in m.v.picks(m.now)] == [("ZZZ", 6.0), ("AAA", 2.0)]
    assert not m.rows() and "came before the list" in m.v._state(m.now)["no"]["ZZZ"][1]


def test_buys_four_lots_after_the_break_with_the_stop_at_60_percent(tmp_path):
    m = Market(tmp_path, {"XYZ": (5, True, "09:50", 20, 500)})
    m.tick("09:50")
    assert not m.rows()                                    # the candle of 09:50 is still open
    m.tick("09:51")
    t, = m.rows()
    assert (t["lots"], t["qty"], t["entry"], t["side"], t["mode"]) == (4, 2000, 20.1, "CE", "ov:1:5.0")
    p = ov.plan(20.1, 500, m.state["XYZ"].ltp, 2.5, C)
    assert t["stop"] == p["stop"] and p["loss"] <= 0.6 * p["profit"] + 25     # the stop is rounded to a paisa
    assert -ov.net_of(20.1, t["stop"], 2000) <= 0.6 * p["profit"] + 25
    m.tick("09:52")
    assert len(m.rows()) == 1                              # one trade per stock and day


def test_no_trade_when_wide_late_poor_or_too_tight(tmp_path):
    m = Market(tmp_path, {"XYZ": (5, True, "09:50", 20, 500)})
    m.now = at("09:51")
    r = {"sym": "XYZ", "rank": 1, "ratio": 5.0, "side": 1, "range": 2.5}
    m.state["XYZ"] = NS(ltp=1008, ltt=int(m.now.timestamp() * 1000))
    m.quote("XYZ", 20, 21)
    assert "too far apart" in m.v._buy(m.book, r, m.state, m.now)
    m.quote("XYZ", 20)
    m.state["XYZO"]._qt -= 120
    assert m.v._buy(m.book, r, m.state, m.now).startswith("waiting")
    m.quote("XYZ", 20)
    assert "too close" in m.v._buy(m.book, dict(r, range=0.3), m.state, m.now)
    m.data["XYZ:opt"]["lot"] = 9000
    assert "free money" in m.v._buy(m.book, r, m.state, m.now)
    (tmp_path / "b").mkdir()
    late = Market(tmp_path / "b", {"XYZ": (5, True, "09:50", 20, 500)})
    late.tick("10:05")
    assert not late.rows() and "came before" in late.v._state(late.now)["no"]["XYZ"][1]


def test_one_lot_makes_the_rest_free_of_loss_then_two_then_the_last_trails(tmp_path):
    m = Market(tmp_path, {"XYZ": (5, True, "09:50", 20, 100)})
    m.tick("09:51")
    m.tick("09:55", XYZ=23.0)
    assert len(m.rows()) == 1                              # +14.4%: not yet
    m.tick("09:56", XYZ=23.2)
    one, = m.rows("closed")
    t, = m.rows("open")
    assert (one["lots"], t["lots"], one["reason"]) == (1, 3, "1 lot: the rest is free of loss")
    whole = one["net"] + ov.net_of(t["entry"], t["stop"], 300, 1)
    assert 0 <= whole < 5                                  # stopped there, the whole trade ends at zero after charges
    big = t["target"] + 0.5
    for i, hm in enumerate(("10:00", "10:01", "10:02", "10:03")):      # the stock is still running: nothing is sold
        for b in m.data["XYZ"]:
            if b[0] == START + 60 * (45 + i - 1):
                b[4] += 4 * (i + 1)
        m.tick(hm, XYZ=big)
    assert m.rows("open")[0]["lots"] == 3
    for hm in ("10:08", "10:09", "10:10"):                 # five minutes without progress
        m.tick(hm, XYZ=big)
    assert [t["lots"] for t in m.rows("open")] == [1] and any("slowed" in t["reason"] for t in m.rows("closed"))
    m.tick("10:12", XYZ=big + 6)
    last, = m.rows("open")
    assert last["stop"] == pytest.approx(last["entry"] + 0.5 * (big + 6 - last["entry"]), abs=0.02)
    m.tick("10:13", XYZ=last["stop"] - 0.1)
    assert not m.rows("open")
    out = m.rows("closed")
    assert sorted(t["lots"] for t in out) == [1, 1, 2] and all(t["net"] > 0 for t in out)
    whole = sum(t["gross"] for t in out) - sum(t["costs"] for t in out)
    assert whole == pytest.approx(sum(t["net"] for t in out), abs=0.05)
    s = m.book.summary(m.state)
    assert s["n"] == 1 and s["win_rate"] == 100 and s["parts"] == 3


def test_charges_of_parts_add_up_to_one_buy_and_three_sells():
    qty, e, x = 100, 20.0, 25.0
    parts = ov.fees(e, x, qty, 2) + ov.fees(e, x, 2 * qty, 1) + ov.fees(e, x, qty, 1)
    assert parts == pytest.approx(ov.fees(e, x, 4 * qty, 4))
    assert ov.net_of(e, ov.price_for(-1234, e, qty, 2), qty, 2) == pytest.approx(-1234)


def test_stop_sells_all_and_the_end_of_day_leaves_nothing_open(tmp_path):
    m = Market(tmp_path, {"XYZ": (5, True, "09:50", 20, 100), "PUTS": (4, False, "09:52", 30, 100)})
    m.tick("09:51"); m.tick("09:53")
    assert {t["side"] for t in m.rows("open")} == {"CE", "PE"}
    stop = next(t["stop"] for t in m.rows("open") if t["sym"] == "XYZ")
    m.tick("09:54", XYZ=stop)
    t, = m.rows("closed")
    assert t["lots"] == 4 and t["reason"] == "stop loss" and t["net"] < 0
    m.tick("15:15")
    assert not m.rows("open") and {t["reason"] for t in m.rows()} == {"stop loss", "end of day"}


def test_the_day_books_20000_keeps_it_and_then_buys_only_the_strongest(tmp_path):
    m = Market(tmp_path, {"AAA": (9, True, "09:50", 20, 3000), "BBB": (8, True, "09:50", 25, 200), "LATE": (2, True, "10:20", 10, 100),
                          "BEST": (7, True, "10:20", 10, 100)})
    m.tick("09:51")
    assert {t["sym"] for t in m.rows("open")} == {"AAA", "BBB"}
    m.tick("09:55", AAA=22.5)
    booked = sum(t["net"] for t in m.rows("closed"))
    assert m.v.locked(m.now) and booked >= 20000 and [t["sym"] for t in m.rows("open")]
    left = sum(t["lots"] for t in m.rows("open") if t["sym"] == "AAA")
    assert 0 <= left < 4
    m.tick("10:21")
    assert "BEST" in {t["sym"] for t in m.rows()} and "LATE" not in {t["sym"] for t in m.rows()}
    assert "strongest" in m.v._state(m.now)["no"]["LATE"][1]
    m.tick("10:30", AAA=20.5, BBB=22.0)                    # falling back to it: everything out
    assert not m.rows("open")
    assert m.v.view(m.now)["locked"] >= 20000


def test_an_option_without_a_bid_never_sells_and_never_hides_the_day(tmp_path):
    m = Market(tmp_path, {"AAA": (9, True, "09:50", 20, 3000), "BBB": (8, True, "09:50", 25, 200)})
    m.tick("09:51")
    m.now = at("09:55")
    m.quote("AAA", 23.5)
    m.state["BBBO"].bid = 0
    m.book.update(m.state, m.now)
    assert m.v.locked(m.now) and all(t["sym"] == "AAA" for t in m.rows("closed"))


def test_usual_volume_uses_complete_days_and_adjusts_a_split(tmp_path, monkeypatch):
    rec = tmp_path / "recordings"
    rec.mkdir()
    days = ["2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"]
    for i, d in enumerate(days):
        t0 = int(session.bounds(d)[0])
        rows = [dict(sym=s, t=t0 + 60 * k, o=100.0, h=101.0, l=99.0, c=100.0, v=v) for s, v in (("SPLIT", 10), ("PLAIN", 40))
                for k in range(20 if d == "2026-12-21" else 0, 375)]
        pd.DataFrame(rows).to_parquet(rec / f"upstox_{d}_bars.parquet")
    (tmp_path / "corp_actions.json").write_text(json.dumps({"rows": [
        {"sym": "SPLIT", "ex_date": "2026-12-28", "factor": 0.2}, {"sym": "SPLIT", "ex_date": "2026-12-28", "factor": 0.25}]}))
    b = ov.baseline(tmp_path, "upstox", DAY, C)
    assert b["days"] == ["2026-12-18", "2026-12-22", "2026-12-23", "2026-12-24"]        # 21 Dec started at 09:35
    assert b["syms"]["PLAIN"] == [1200.0, 2.0] and b["syms"]["SPLIT"][0] == pytest.approx(300 * 20)
    assert ov.baseline(tmp_path, "upstox", "2026-12-24", C)["syms"] == {}               # only three days before it


def test_the_running_app_makes_the_averages_once_and_keeps_them(tmp_path, monkeypatch):
    m = Market(tmp_path, {"XYZ": (5, True, "09:50", 20, 500)})
    made = dict(m.v.base)
    m.v.base, calls = None, []
    monkeypatch.setattr(ov, "baseline", lambda *a: calls.append(a) or made)
    m.tick("09:20")
    m.v._making[1].join(10)
    m.tick("09:21")
    assert m.v.base == made and len(calls) == 1
    assert json.loads((tmp_path / ov.DIR / f"upstox_{DAY}.json").read_text()) == made
    again = books.Books("upstox", m.g.store, {"capital": 500000}, entry_only=A, data_dir=tmp_path).openvol
    again.minute = 0
    assert again._base_for(DAY) == made and len(calls) == 1
    m.v.base = None
    (tmp_path / ov.DIR / f"upstox_{DAY}.json").unlink()
    monkeypatch.setattr(ov, "baseline", lambda *a: {"day": DAY, "days": ["2026-12-24"], "syms": {}})
    m.v._making = None
    m.tick("09:46")
    m.v._making[1].join(10)
    assert "complete recorded days" in m.v.view(m.now)["status"] and not m.rows()       # said on the page, no trades


def test_a_voided_fill_counts_nowhere(tmp_path):
    m = Market(tmp_path, {"XYZ": (5, True, "09:50", 20, 100)})
    m.tick("09:51")
    m.g.store.update_trade(m.rows()[0]["id"], status="void")
    s = m.book.summary(m.state)
    assert s["n"] == 0 and s["win_rate"] is None


def test_dates_replay_registry_and_a_broken_rules_file(tmp_path, monkeypatch):
    assert books.replay_accounts("2026-12-24") == (A, "selected_alerts", "gpt")
    assert books.replay_accounts(DAY) == (A, "selected_alerts", "gpt", "openvol")
    old = books.Books("replay", Store(tmp_path / "r.db"), {"capital": 500000}, entry_only=A, replay_day="2026-12-24")
    assert "openvol" not in old.books
    new = books.Books("replay", Store(tmp_path / "n.db"), {"capital": 500000}, entry_only=A, replay_day=DAY)
    assert "openvol" in new.books
    monkeypatch.setattr(ov, "cfg", lambda: (_ for _ in ()).throw(ValueError("broken")))
    logs = []
    g = books.Books("upstox", Store(tmp_path / "x.db"), {"capital": 500000}, None, logs.append, entry_only=A)
    assert set(g.books) == {A, "selected_alerts", "gpt"} and any("broken" in x for x in logs)
    assert "openvol" not in books.active_names("upstox")


def test_a_replay_part_starts_with_the_trade_as_it_was(tmp_path):
    from lab import tapeparts
    m = Market(tmp_path, {"XYZ": (5, True, "09:50", 20, 100), "SOLD": (4, True, "09:50", 20, 100)})
    m.tick("09:51")
    m.tick("09:56", SOLD=23.5)                             # one part sold before the restart at 10:00
    m.tick("10:05", XYZ=23.5)                              # one after it
    m.tick("15:15")
    assert len(m.rows("closed")) == 4
    n = tapeparts.seed(m.g.store.db, DAY, at("10:00", 0).timestamp())
    rows = [dict(r) for r in m.g.store.db.execute("SELECT sym, lots, qty, status, source FROM paper ORDER BY sym, status")] \
        if hasattr(m.g.store.db.execute("SELECT 1").fetchone(), "keys") else \
        [dict(zip(("sym", "lots", "qty", "status", "source"), r)) for r in
         m.g.store.db.execute("SELECT sym, lots, qty, status, source FROM paper ORDER BY sym, status")]
    assert n["reopened"] == 2 and {r["source"] for r in rows} == {"replay#openvol"}
    assert [(r["sym"], r["lots"], r["qty"], r["status"]) for r in rows] == [
        ("SOLD", 1, 100, "closed"), ("SOLD", 3, 300, "open"), ("XYZ", 4, 400, "open")]
    kv = json.loads(m.g.store.db.execute("SELECT v FROM kv WHERE k='openvol:replay'").fetchone()[0])
    assert [r["sym"] for r in kv["picks"]["v"]] == ["XYZ", "SOLD"]


def test_recording_and_replay_share_the_usual_volumes():
    from live import tape
    from live.replay import SessionFeed
    base = {"day": DAY, "days": [], "syms": {"XYZ": [1.0, 2.0]}}
    e = NS(books=NS(openvol=NS(base=base)))
    assert tape.OUTSIDE["opening_volume"](e) is base and tape.OUTSIDE["opening_volume"](NS(books=None)) is None
    e.books.openvol.base = None
    e.context, e.world, e.gift = NS(), NS(), None
    feed = SessionFeed.__new__(SessionFeed)
    feed.e, feed.last_seq, feed.part, feed.waiting, feed.clock = e, 0, None, [], NS(set=lambda *a: None, ts=lambda: 0.0)
    feed._apply(1, 0.0, "context", {"opening_volume": base})
    assert e.books.openvol.base == base


def test_a_replay_needs_no_answers_from_an_account_without_alerts():
    from lab.replay_audit import account_match
    names = (A, "selected_alerts", "gpt", "openvol")
    ev = {"reasons": {(1, b): "x" for b in names[:3]}}
    meta = {"account_policy": {"day": DAY, "ranked": True, "main": False, "books": list(names)}}
    assert account_match(DAY, names, meta, ev, ev, [], [], silent={"openvol"})
    assert not account_match(DAY, names, meta, ev, ev, [], [])
