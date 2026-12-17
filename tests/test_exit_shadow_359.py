"""3.59 exit shadow (Mandeep, 12 Dec 2026, 03:35: "Pending wala complete karo"): the five accounts' closed trades with
half booked by their own exit and half trailed like the main account (and all trailed), replayed on the day's
recording after the close. Recorded only: no account and no trade changes."""
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from live import exitshadow as X
from live.paper import costs
from live.store import Store

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-12-14"
IST = X.IST


def _t(h, m, s=0):
    return dt.datetime(2026, 12, 14, h, m, s, tzinfo=IST).timestamp()


def test_split_like_the_old_split_account():
    hc = {"book_frac": 0.5, "one_lot": "trail"}
    assert [X.split(n, hc) for n in (1, 2, 3, 5)] == [(0, 1), (1, 1), (1, 2), (2, 3)]
    assert X.split(4, {"book_frac": 0.0}) == (0, 4) and X.split(1, {"book_frac": 0.5, "one_lot": "book"}) == (1, 0)


def _bars(path):
    """09:15 onward, 1-minute bars of S1: flat at 100 to 10:00, up to 110 by 11:00, back down to 104 by 12:00."""
    rows = []
    for i in range(0, 6 * 60):
        t = _t(9, 15) + 60 * i
        m = t / 60 - _t(9, 15) / 60
        p = 100 if m < 45 else (100 + (m - 45) / 60 * 10 if m < 105 else max(104, 110 - (m - 105) / 60 * 6))
        rows.append(("S1", t, p, p + 0.2, p - 0.2, p, 1000))
    return pd.DataFrame(rows, columns=["sym", "t", "o", "h", "l", "c", "v"])


def _opt(bars):
    """The option: 10 + (S1 - 100) x 0.5, bid 1% under."""
    rows = [(t + 60, "O1", 10 + (c - 100) * 0.5, (10 + (c - 100) * 0.5) * 0.99, (10 + (c - 100) * 0.5) * 1.01)
            for t, c in zip(bars.t, bars.c)]
    return pd.DataFrame(rows, columns=["ts", "key", "ltp", "bid", "ask"])


def test_trail_leg_exits_on_the_trailing_stop():
    b = _bars(None)
    o = _opt(b)
    B = (b.t.to_numpy(float), b.h.to_numpy(float), b.l.to_numpy(float), b.c.to_numpy(float))
    O = (o.ts.to_numpy(float), o.bid.to_numpy(float))
    leg = X.trail_leg(B, O, 100.0, 1, 1.5, 10.1, _t(9, 50), _t(15, 15))   # ATR 1: stop 98.5, then best - 2.5
    assert leg["reason"] == "stop"
    hm = dt.datetime.fromtimestamp(leg["exit_ts"], IST).strftime("%H:%M")
    assert "11:20" <= hm <= "11:35"                       # 110.2 best -> stop 107.7, hit on the way down
    assert leg["exit"] == pytest.approx(10 + (107.6 - 100) * 0.5 * 0.99 * 1.0, rel=0.03)


def test_trade_at_the_open_has_only_the_premium_stop_until_armed():
    t = np.array([_t(9, 15) + 60 * i for i in range(30)], float)
    c = np.full(30, 100.0)
    B = (t, c + 0.1, c - 0.1, c)
    O = (t + 60, np.array([10.0, 9.0, 5.5] + [5.0] * 27))   # the option falls 45% in the first 3 minutes
    leg = X.trail_leg(B, O, 100.0, 1, 1.5, 10.0, _t(9, 15, 10), _t(15, 15), arm_ts=_t(9, 20))
    assert leg["reason"] == "premium stop" and leg["exit"] == 5.5


def _setup(tmp_path, with_rec=True):
    st = Store(tmp_path / "live.db")
    a_chart = st.add_alert({"ts": _t(9, 49), "day": DAY, "sym": "S1", "kind": "orb", "direction": "up", "severity": "info",
                            "title": "t", "detail": "d", "data": {"chart": {"atr": 1.0}}})
    a_none = st.add_alert({"ts": _t(9, 15), "day": DAY, "sym": "S1", "kind": "sharp_move", "direction": "up",
                           "severity": "info", "title": "t", "detail": "d", "data": {}})
    base = {"day": DAY, "sym": "S1", "kind": "orb", "opt_key": "O1", "label": "S1 100 CE", "side": "CE", "lot": 100,
            "status": "closed", "dir": 1, "target": 1000, "stop": 6, "last": 10, "und_key": "UND", "manual": 0}
    ids = {}
    ids["three"] = st.add_trade({**base, "source": "upstox#five_index", "alert_id": a_chart, "lots": 3, "qty": 300,
                                 "entry": 10.1, "entry_ts": _t(9, 50), "exit_ts": _t(10, 10), "exit": 10.5,
                                 "und_entry": 100.0, "net": 50.0, "costs": 70.0})
    ids["one"] = st.add_trade({**base, "source": "upstox#five_breakout", "alert_id": a_none, "lots": 1, "qty": 100,
                               "entry": 10.1, "entry_ts": _t(9, 15, 30), "exit_ts": _t(9, 40), "exit": 9.9,
                               "und_entry": 100.0, "net": -60.0, "costs": 40.0})
    st.add_trade({**base, "source": "upstox#five_index", "alert_id": a_chart, "lots": 2, "qty": 200, "manual": 1,
                  "entry": 10.1, "entry_ts": _t(9, 50), "exit_ts": _t(10, 0), "exit": 10.2, "und_entry": 100.0,
                  "net": 10.0, "costs": 50.0})                                     # your own trade: not in the shadow
    st.add_trade({**base, "source": "upstox", "alert_id": a_chart, "lots": 1, "qty": 100, "entry": 10.1,
                  "entry_ts": _t(9, 50), "exit_ts": _t(15, 15), "exit": 12.0, "und_entry": 100.0, "net": 150.0,
                  "costs": 40.0})                                                  # the main account: not listed
    if with_rec:
        (tmp_path / "recordings").mkdir()
        b = _bars(None)
        b.to_parquet(tmp_path / "recordings" / f"upstox_{DAY}_bars.parquet")
        _opt(b).assign(vol=0, oi=0).to_parquet(tmp_path / "recordings" / f"upstox_{DAY}_minutes.parquet")
    return ids


def test_build_puts_both_challengers_next_to_the_real_result(tmp_path):
    ids = _setup(tmp_path)
    out = X.build(tmp_path, "upstox", log=lambda m: None)
    dayfile = json.loads((tmp_path / "exit_shadow" / f"upstox_{DAY}.json").read_text())
    rows = {r["id"]: r for r in dayfile["rows"]}                   # 3.78: the day file keeps its fingerprint
    assert dayfile["fp"] == X._cache_fp(tmp_path / "live.db", "upstox", DAY, X.cfg())
    assert set(rows) == {ids["three"], ids["one"]}                 # the main account and your own trade are not in it
    r3 = rows[ids["three"]]
    x = r3["trail_px"]
    tr2 = (x - 10.1) * 200 - costs(10.1, x, 200)
    tr3 = (x - 10.1) * 300 - costs(10.1, x, 300)
    assert r3["half_trail"] == pytest.approx(50.0 * 1 / 3 + tr2, abs=1.5)   # 1 lot booked (its real result), 2 trailed
    assert r3["all_trail"] == pytest.approx(tr3, abs=1.5) and r3["trail_reason"] == "stop"
    r1 = rows[ids["one"]]                                          # one lot: trailed whole; its ATR from 09:20 (5 bars)
    assert r1["half_trail"] == r1["all_trail"] and r1["atr_from"] == "09:20"
    acc = {a["acct"]: a for a in out["accounts"]}
    assert acc["five_index"]["trades"] == 1 and acc["five_index"]["actual"] == 50.0
    assert out["total"]["trades"] == 2 and X.summary(tmp_path)["total"]["actual"] == -10.0
    assert acc["five_index"]["better_days"]["all_trail"] == (1 if r3["all_trail"] > 50 else 0)


def test_no_recording_no_rows_and_nothing_changes(tmp_path):
    _setup(tmp_path, with_rec=False)
    before = Store(tmp_path / "live.db").trades(limit=50)
    out = X.build(tmp_path, "upstox", log=lambda m: None)
    assert out["total"]["trades"] == 0 and not list((tmp_path / "exit_shadow").glob("*.json"))
    assert Store(tmp_path / "live.db").trades(limit=50) == before


def test_a_voided_trade_drops_out_of_the_cached_day(tmp_path):
    """3.78: the cache is tied to a fingerprint of the counted set; when a trade becomes void the day is remade
    and the void drops out of every figure (a void is kept in the table, not counted)."""
    ids = _setup(tmp_path)
    fp = tmp_path / "exit_shadow" / f"upstox_{DAY}.json"
    out1 = X.build(tmp_path, "upstox", log=lambda m: None)
    assert out1["total"]["trades"] == 2 and fp.exists()
    out2 = X.build(tmp_path, "upstox", log=lambda m: None)          # nothing changed: the cache is kept
    assert out2["total"]["trades"] == 2 and json.loads(fp.read_text())["fp"] == X._cache_fp(tmp_path / "live.db", "upstox", DAY, X.cfg())
    st2 = Store(tmp_path / "live.db")                                # the fill was at a frozen quote (3.76)
    st2.update_trade(ids["one"], status="void", reason="void: filled at a frozen quote")
    out3 = X.build(tmp_path, "upstox", log=lambda m: None)
    rows = {r["id"] for r in json.loads(fp.read_text())["rows"]}
    assert ids["one"] not in rows and ids["three"] in rows           # the void dropped out, the day was remade
    assert out3["total"]["trades"] == 1 and out3["total"]["actual"] == 50.0
    assert X.summary(tmp_path)["total"]["actual"] == 50.0


def test_due_once_after_the_close_and_on_weekends():
    done = set()
    assert not X.due(dt.datetime(2026, 12, 9, 15, 0, tzinfo=IST), done)
    assert X.due(dt.datetime(2026, 12, 9, 15, 55, tzinfo=IST), done)
    assert X.due(dt.datetime(2026, 12, 12, 3, 35, tzinfo=IST), done)          # Saturday: catches up
    done.add(("exit_shadow", "2026-12-09"))
    assert not X.due(dt.datetime(2026, 12, 9, 16, 0, tzinfo=IST), done)


def test_rules_name_the_five_accounts():
    j = json.loads((ROOT / "rules" / "exit_shadow.json").read_text())
    books = json.loads((ROOT / "rules" / "paper_books.json").read_text())["books"]
    assert j["accounts"] == ["five_conviction", "five_zones", "five_index", "five_inplay", "five_breakout"]
    assert all(books[a].get("on") for a in j["accounts"]) and set(j["challengers"]) >= {"half_trail", "all_trail"}   # 3.60 adds more
    assert j["style"] == json.loads((ROOT / "rules" / "paper_exit.json").read_text())["style"]


def test_wired_into_the_app():
    import inspect
    from live import engine, selfcheck
    src = inspect.getsource(engine)
    assert "exitshadow" in src and '("exit_shadow", today)' in src
    assert "/api/live/paper/exit_shadow" in (ROOT / "webapp" / "live_api.py").read_text()
    assert "exit_shadow" in (ROOT / "webapp" / "static" / "live.js").read_text()
    c = [x for x in selfcheck.static_checks() if x.get("key", x.get("id")) == "exit_shadow"]
    assert c and c[0]["ok"]
