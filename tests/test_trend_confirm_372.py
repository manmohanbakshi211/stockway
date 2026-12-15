"""3.72 (Mandeep, 15 Dec 2026: "iska kya solutions hai, solve this"): a trend-day call has to agree with the price
(lab/daytype.py confirm), trades taken only because a call is paused are recorded (live/books.py), and a feed silence is
said when it starts and when it ends, with the paper trades that were open (live/health.py)."""
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lab import daytype as D
from live import health as H
from live.clock import IST

ROOT = Path(__file__).resolve().parents[1]


def _ts(h, m, day=dt.date(2026, 12, 16)):
    return dt.datetime.combine(day, dt.time(h, m), IST).timestamp()


def _bars(path, day=dt.date(2026, 12, 16)):
    """[(h, m, price)] -> 1-minute rows, straight lines between the points."""
    rows = []
    for (h0, m0, p0), (h1, m1, p1) in zip(path, path[1:]):
        a, b = _ts(h0, m0, day), _ts(h1, m1, day)
        n = int((b - a) // 60)
        for i in range(n):
            px = p0 + (p1 - p0) * i / n
            rows.append([a + 60 * i, px, px + 1, px - 1, px, 0])
    return rows


@pytest.fixture
def live(monkeypatch):
    D.NOW.clear()
    D._CONF.update(at=0.0, cfg=None, memo={}, said={})
    said = []
    rows = {"NIFTY": _bars([(9, 15, 25990), (10, 15, 25834), (13, 15, 25980), (13, 40, 25971)])}
    monkeypatch.setattr(D, "BARS", lambda s: rows.get(s))
    monkeypatch.setattr(D, "LOG", said.append)
    D.set_now("NIFTY", "2026-12-16", {"hhmm": "12:15", "trend_call": True, "dir_hint": -1, "probs": {"trend": 42}})
    yield said, rows
    D.NOW.clear()
    D._CONF.update(at=0.0, cfg=None, memo={}, said={})


def test_15_dec_afternoon_the_down_call_is_paused_when_nifty_climbs_back(live):
    said, _ = live
    assert D.trend_now("NIFTY", _ts(10, 40))["dir"] == -1             # lower half of the range: the call holds
    assert D.trend_now("NIFTY", _ts(13, 13)) is None                    # 25,9xx near the high: paused
    assert D.trend_raw("NIFTY", _ts(13, 13))["dir"] == -1               # the old read is still there for the record
    cf = D.confirm("NIFTY", D.trend_raw("NIFTY", _ts(13, 13)), _ts(13, 13))
    assert cf["ok"] is False and cf["pos"] > 0.5 and "range" in cf["why"]
    assert any("is paused" in s for s in said)
    D.trend_now("NIFTY", _ts(13, 13) + 1)
    assert sum("is paused" in s for s in said) == 1                       # said once


def test_an_up_call_needs_the_upper_half(live):
    D.set_now("NIFTY", "2026-12-16", {"hhmm": "12:15", "trend_call": True, "dir_hint": 1, "probs": {"trend": 50}})
    assert D.trend_now("NIFTY", _ts(10, 40)) is None
    assert D.trend_now("NIFTY", _ts(13, 30))["dir"] == 1


def test_old_days_and_no_price_keep_the_old_behaviour(live, monkeypatch):
    _, rows = live
    day = dt.date(2026, 12, 15)                                           # before valid_from: as before 3.72
    D.set_now("NIFTY", "2026-12-15", {"hhmm": "12:15", "trend_call": True, "dir_hint": -1, "probs": {"trend": 42}})
    rows["NIFTY"] = _bars([(9, 15, 25990), (10, 15, 25834), (13, 15, 25980)], day)
    assert D.trend_now("NIFTY", _ts(13, 13, day))["dir"] == -1
    D.set_now("NIFTY", "2026-12-16", {"hhmm": "12:15", "trend_call": True, "dir_hint": -1, "probs": {"trend": 42}})
    monkeypatch.setattr(D, "BARS", None)                                 # Lab, tests, anything without live bars
    D._CONF["memo"].clear()
    assert D.trend_now("NIFTY", _ts(13, 13))["dir"] == -1
    monkeypatch.setattr(D, "BARS", lambda s: _bars([(9, 15, 25990), (10, 15, 25834), (11, 0, 25980)]))
    D._CONF["memo"].clear()
    assert D.trend_now("NIFTY", _ts(13, 13))["dir"] == -1                # the last bar is 2 h old: no confirmation


def test_the_rule_is_dated_data():
    c = json.loads((ROOT / "rules" / "daytype.json").read_text())["confirm"]
    assert c["valid_from"] == "2026-12-16" and 0 < c["half"] <= 0.5 and c["stale_s"] >= 120 and "15 Dec" in c["why"]


class _Store(dict):
    def get(self, k, d=None):
        return dict.get(self, k, d)

    def put(self, k, v):
        self[k] = v


def test_a_trade_taken_because_the_call_is_paused_is_recorded(live):
    from live.books import Books
    b = Books.__new__(Books)
    b.store, logs = _Store(), []
    b.log = logs.append
    now = dt.datetime.fromtimestamp(_ts(13, 13), IST)
    b._note_paused("five_zones", {"sym": "LT", "direction": "up"}, now, 77)
    rows = b.store["trendgate:2026-12-16"]
    assert rows[0]["trade"] == 77 and rows[0]["read_dir"] == -1 and rows[0]["index"] == "NIFTY" and rows[0]["pos"] > 0.5
    b._note_paused("five_zones", {"sym": "LT", "direction": "down"}, now, 78)        # with the call: nothing to note
    assert len(b.store["trendgate:2026-12-16"]) == 1 and any("paused" in s for s in logs)


def test_the_feed_silence_is_said_with_the_open_trades(tmp_path):
    sent = []
    st = _Store()
    e = SimpleNamespace(store=st, running=True, state=SimpleNamespace(last_tick=None), log=lambda m: None,
                        telegram=SimpleNamespace(send=sent.append))
    e.store.trades = lambda status=None, limit=500, source=None: [{"id": 5, "source": "upstox", "sym": "BSE"}]
    h = H.Health(e)
    t0 = dt.datetime(2026, 12, 15, 11, 58, tzinfo=IST).timestamp()
    e.state.last_tick = t0
    c = dict(H.DEFAULTS)
    h._feed_silence(None, t0 + 90, c, True, True)                        # silent, not yet 2 minutes: nothing said
    assert h.silent_from == t0 and not sent
    h._feed_silence(None, t0 + 150, c, True, True)
    assert len(sent) == 1 and "no prices from the feed since 11:58" in sent[0] and "1 paper trade is open" in sent[0]
    h._feed_silence(None, t0 + 400, c, True, True)
    assert len(sent) == 1                                                 # not repeated every check
    e.state.last_tick = t0 + 27 * 60
    h._feed_silence(None, t0 + 27 * 60 + 5, c, True, True)
    assert "prices are back at 12:25 after 27 min" in sent[-1] and "1 paper trade was open" in sent[-1]
    g = st["health:silent:2026-12-15"][0]
    assert g["open_trades"] == [{"id": 5, "source": "upstox", "sym": "BSE"}] and g["mins"] == 27.1
