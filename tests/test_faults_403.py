"""4.03: four faults ChatGPT found on 28 / 29 Dec 2026, each reproduced here first: headline words inside other words, the lot of
the wrong expiry, the GPT account's sweep without yesterday's levels, and "taken today: 0" after a restart. And the tick replay
of 29 Dec, which failed on a trade Mandeep had closed by hand."""
import datetime as dt
from types import SimpleNamespace as NS

import pytest

from live import buyer_trial, session, universe as U
from live.clock import IST
from live.notify import tone


@pytest.mark.parametrize("title,want", [
    ("HDFC Bank to hold board meeting on January 9", 0), ("Adani Enterprises board meeting", 0), ("Tata Group to meet investors", 0),
    ("Bandhan Bank Q3 update", 0), ("Urban Company names chief executive", 0), ("Power commission generally meets monthly", 0),
    ("Apollo opens surgery centre", 0), ("RBI bans XYZ from new loans", -1), ("Regulator banned the broker", -1), ("Bank stocks rise", 1),
    ("Sensex up 300 points", 1), ("Nifty down 1%", -1), ("Shares surged after order win", 1), ("TCS misses estimates", -1),
    ("Brokers cut target price", -1), ("Stock dropped 4%", -1), ("Heavy losses at the lender", -1), ("CFO resigns", -1),
    ("Weakness in metals", -1), ("Stronger demand", 1), ("L&T bags order", 1), ("Profit gains", 1), ("Rights issue against property", 0)])
def test_a_word_counts_only_where_a_word_starts(title, want):
    assert tone(title) == want


def _rows():
    ms = lambda d: int(dt.datetime.fromisoformat(d + "T15:30:00+05:30").timestamp() * 1000)
    eq = {"segment": "NSE_EQ", "instrument_key": "NSE_EQ|A", "name": "Apollo"}
    fo = [("2027-01-25", 75), ("2026-12-29", 125)]                   # the later expiry is listed first, as on 29 Dec
    return [eq] + [{"segment": "NSE_FO", "underlying_symbol": "APOLLOHOSP", "underlying_key": "NSE_EQ|A", "underlying_type": "EQUITY",
                    "instrument_type": k, "strike_price": 7000, "expiry": ms(d), "lot_size": lot, "instrument_key": f"NSE_FO|{d}{k}"}
                   for d, lot in fo for k in ("CE", "PE")]


def test_the_stocks_lot_is_the_nearest_contracts_lot():
    u = U.build(_rows(), dt.date(2026, 12, 29)).underlyings["APOLLOHOSP"]
    assert u.lot == 125 and {str(e): c[7000.0]["CE"].lot for e, c in u.chains.items()} == {"2026-12-29": 125, "2027-01-25": 75}
    assert U.build(_rows(), dt.date(2026, 12, 30)).underlyings["APOLLOHOSP"].lot == 75


def test_dated_lots_correct_the_seven_recorded_ones_and_nothing_else():
    assert U.contract_lot("APOLLOHOSP", dt.date(2026, 12, 29), 75) == 125 and U.contract_lot("HDFCBANK", "2026-12-29", 750) == 650
    assert U.contract_lot("APOLLOHOSP", "2027-01-25", 75) == 75 and U.contract_lot("SBIN", "2026-12-29", 750) == 750


def _signal(prev):
    """A put: yesterday's high taken at 09:15, back under it since."""
    bars = [(101, 103, 100.5, 101, 2)] + [(101 - i * .4, 101.2 - i * .4, 100.5 - i * .4, 100.6 - i * .4, 2) for i in range(5)]
    ta = dict(grade="B", checks=[dict(id=k, ok=True) for k in ("trend15", "flow", "vwap", "volume")])
    a = dict(id=1, ts=1800, sym="X", kind="day_low", price=99, direction="down", option=dict(side="PE", key="k", lot=2),
             data=dict(ta=ta, levels=dict(stop=102, target=90), trial_context=dict(index=False, **({"prev": prev} if prev else {}))))
    c = {**buyer_trial.config(), "setups": {"reversal": ["as_daily_sweep"]}, "trap": [], "opening_minutes": 15}
    return buyer_trial.evaluate(a, bars, 0, {}, c)


def test_the_daily_sweep_can_fire_once_it_knows_yesterday():
    assert _signal(None) == "no confirmed setup"                       # until 4.02
    got = _signal({"h": 102, "l": 95, "c": 100})
    assert got["setup"] == "reversal" and got["side"] == -1
    assert _signal({"h": 110, "l": 95, "c": 100}) == "no confirmed setup"        # yesterday's high was never touched


@pytest.mark.parametrize("day,has", [("2026-12-29", False), ("2026-12-30", True)])
def test_yesterday_is_handed_over_from_its_date_on_so_older_days_replay_as_they_were(monkeypatch, day, has):
    from lab import daytype
    monkeypatch.setattr(daytype, "ctx_index", lambda s: "NIFTY")
    monkeypatch.setattr(daytype, "trend_now", lambda *a: None)
    now = dt.datetime.fromisoformat(day + "T10:00:00").replace(tzinfo=IST)
    e = NS(source="upstox", _trial_grades={"A"}, nazar=None, context=None, clock=NS(ts=now.timestamp),
           state=NS(fresh_quote=lambda k: True), daily={"X": {"prev": {"h": 110.0, "l": 100.0, "c": 0}}})
    a = {"sym": "X", "option": {"key": "k"}, "data": {"ta": {"grade": "A"}}}
    buyer_trial.capture(e, a, now)
    assert a["data"]["trial_context"].get("prev") == ({"h": 110.0, "l": 100.0} if has else None)


def test_taken_today_is_still_right_after_a_restart(tmp_path):
    from tests.test_books import DAY, GOOD, _alert, _books, _state, _t
    st, bs = _books(tmp_path)
    now = _t(DAY, 10, 0)
    bs.consider(_alert(track=GOOD), _state(O1=10.0), now)
    before = bs.summary("best", _state(O1=10.0), now)
    assert before["today_taken"] == 1 and before["today_from"] == "10:00"
    bs.today.clear()                                                   # what a restart does
    s = bs.summary("best", _state(O1=10.0), now)
    assert s["today_taken"] == 1 and s["today_seen"] == 0 and s["today_from"] is None
    tomorrow = bs.summary("best", _state(O1=10.0), now + dt.timedelta(days=1))
    assert tomorrow["today_taken"] == 0


def _day(own_reason="closed by you"):
    """29 Dec 2026 as it was: three trades the same, the fourth closed by his click; the replay still held it when the part ended."""
    t = lambda src, sym, ts, net, reason: {"source": f"{src}#selected_alerts", "sym": sym, "dir": 1, "side": "PE", "opt_key": sym,
                                           "entry_ts": ts, "net": net, "reason": reason, "status": "closed"}
    rows = [("MIDCP", 1000.0, -4408.0, "stop loss"), ("BANK", 2000.0, -3502.0, "stop loss"), ("DIVIS", 3000.0, -3481.0, "stop loss")]
    live = [t("upstox", *r) for r in rows] + [t("upstox", "BANKPUT", 4000.0, 17400.0, own_reason)]
    return live, [t("replay", *r) for r in rows] + [t("replay", "BANKPUT", 4000.0, None, None)]


def test_a_trade_he_closed_himself_counts_in_the_match_but_not_in_the_money():
    from lab import replaylab as RL
    f = RL.fidelity(*_day())
    assert f["matched"] == 4 and f["by_hand"] == 1 and f["pnl_gap"] == 0 and f["pass"]
    assert f["five_accounts_live_net"] == f["five_accounts_replay_net"] == -11391
    g = RL.fidelity(*_day("trailing stop"))                            # the app's own exit missing in the replay still fails
    assert g["by_hand"] == 0 and g["pnl_gap"] == 17400 and not g["pass"]
    live, replay = _day()
    assert not RL.fidelity(live, replay[:-1])["both_ways_pct"] == 100  # and it has to be bought again


def test_the_same_for_a_trade_that_was_open_at_a_restart():
    from lab import tickreplay as TR
    row = {"source": "upstox#selected_alerts", "opt_key": "K", "entry_ts": 1.0, "exit_ts": 500.0, "exit": 9.0}
    assert TR.score_held([{"held": [{**row, "reason": "closed by you"}]}], [{"held": []}], 120) == {"live": 0, "same_time": 0, "same_price": 0}
    assert TR.score_held([{"held": [{**row, "reason": "stop loss"}]}], [{"held": []}], 120)["live"] == 1
