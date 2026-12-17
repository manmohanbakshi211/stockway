"""3.73 entry shadow (Mandeep, 15 Dec 2026, 14:32, on the shadow table: "or entry ?"): the five accounts' trades bought
another way (later, on a 1-minute close past the level, on a retest, with a lower limit), recorded only."""
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pytest

from live import exitshadow as X

ROOT = Path(__file__).resolve().parents[1]
IST = X.IST


def _t(h, m, s=0):
    return dt.datetime(2026, 12, 14, h, m, s, tzinfo=IST).timestamp()


def _world(path):
    """1-minute bars from 09:30 following `path` [(minute offset, close)], the option = 10 + (S - 100) x 0.5."""
    t, c = [], []
    for (m0, p0), (m1, p1) in zip(path, path[1:]):
        for i in range(m0, m1):
            t.append(_t(9, 30) + 60 * i)
            c.append(p0 + (p1 - p0) * (i - m0) / (m1 - m0))
    t, c = np.array(t, float), np.array(c, float)
    bars = (t, c + 0.05, c - 0.05, c)
    opt = 10 + (c - 100) * 0.5
    ask = (t + 60, opt * 1.01)
    bid = (t + 60, opt * 0.99)
    return bars, bid, ask


def test_each_way_buys_only_on_what_it_could_see():
    bars, bid, ask = _world([(0, 100), (3, 100.6), (6, 99.98), (9, 100.4), (60, 104)])   # break, retest, go
    e_ts = _t(9, 30, 20)
    late = X._entry_at("late", {"min": 2}, bars, ask, 1, 100.0, 10.1, e_ts, _t(15, 15))
    assert late[0] == e_ts + 120 and late[1] == pytest.approx(ask[1][np.searchsorted(ask[0], e_ts + 120, "right") - 1])
    conf = X._entry_at("confirm", {"within_min": 5}, bars, ask, 1, 100.0, 10.1, e_ts, _t(15, 15))
    assert conf and conf[0] >= _t(9, 31)                                   # a closed candle, never the one still running
    rt = X._entry_at("retest", {"within_min": 15, "touch_pct": 0.05, "fail_pct": 0.1}, bars, ask, 1, 100.0, 10.1,
                     e_ts, _t(15, 15))
    assert rt and _t(9, 36) <= rt[0] <= _t(9, 40)                           # bought after it came back to 100 and held
    flat = X._entry_at("retest", {"within_min": 15}, *_world([(0, 100), (60, 103)])[::2], 1, 100.0, 10.1, e_ts, _t(15, 15))
    assert flat is None                                                     # it never came back: the break bar is no retest


def test_a_failed_break_is_not_bought_on_the_retest():
    bars, bid, ask = _world([(0, 100.3), (2, 100.5), (6, 99.5), (60, 98)])   # breaks 100, falls back through it
    rt = X._entry_at("retest", {"within_min": 15, "touch_pct": 0.05, "fail_pct": 0.1}, bars, ask, 1, 100.0, 10.2,
                     _t(9, 30, 20), _t(15, 15))
    assert rt is None
    bars2, _, ask2 = _world([(0, 99.9), (10, 99.8), (60, 99.7)])
    assert X._entry_at("confirm", {"within_min": 5}, bars2, ask2, 1, 100.0, 10.0, _t(9, 30, 20), _t(15, 15)) is None


def test_the_limit_fills_only_when_the_ask_reaches_it():
    bars, bid, ask = _world([(0, 100), (5, 98), (60, 99)])                  # the option falls about 9% in 5 minutes
    got = X._entry_at("dip", {"pct": 5, "within_min": 10}, bars, ask, 1, 100.0, 10.1, _t(9, 30, 10), _t(15, 15))
    assert got and got[1] == pytest.approx(10.1 * 0.95)
    bars, bid, ask = _world([(0, 100), (60, 100.5)])
    assert X._entry_at("dip", {"pct": 5, "within_min": 10}, bars, ask, 1, 100.0, 10.1, _t(9, 30, 10), _t(15, 15)) is None


def test_entries_give_the_filter_and_the_trailed_result():
    bars, bid, ask = _world([(0, 100.3), (2, 100.5), (6, 99.5), (60, 98)])
    ents = {"late2": {"kind": "late", "min": 2}, "retest": {"kind": "retest", "within_min": 15}}
    r = {"entry": 10.2, "entry_ts": _t(9, 30, 20)}
    out = X._entries(ents, r, 1, bars, bid, ask, 100.0, 1.0, _t(15, 15), "chand", -500.0, 2, 100)
    assert out["retest"] == {"in": False, "own": 0.0, "trail": 0.0}        # the failed break: no trade, nothing lost
    assert out["late2"]["in"] and out["late2"]["own"] == -500.0 and out["late2"]["trail"] < 0


def test_aggregate_counts_ways_and_better_days():
    rows = [{"day": "2026-12-14", "acct": "five_breakout", "actual": -500.0, "all_trail": -300.0,
             "en": {"retest": {"in": False, "own": 0.0, "trail": 0.0}}},
            {"day": "2026-12-15", "acct": "five_breakout", "actual": 400.0, "all_trail": 600.0,
             "en": {"retest": {"in": True, "own": 400.0, "trail": 650.0}}},
            {"day": "2026-12-15", "acct": "five_breakout", "skipped": "not in the recording", "actual": 1.0}]
    agg = X.aggregate_entries(rows, {"entries": {"retest": {"kind": "retest"}}, "accounts": ["five_breakout"]})
    a = agg["accounts"][0]
    assert a["trades"] == 2 and a["days"] == 2 and a["actual"] == -100.0 and a["all_trail"] == 300.0
    w = a["ways"]["retest"]
    assert w == {"taken": 1, "own": 400.0, "trail": 650.0, "better_own": 1, "better_trail": 2}
    assert agg["total"]["ways"]["retest"]["own"] == 400.0
    assert X.aggregate_entries(rows, {"entries": {}}) == {}


def test_rules_and_page():
    c = json.loads((ROOT / "rules" / "exit_shadow.json").read_text())
    e = c["entries"]
    assert set(e) == {"late2", "late5", "confirm1", "retest", "dip5"}
    assert {v["kind"] for v in e.values()} == {"late", "confirm", "retest", "dip"} and "or entry" in c["about"]
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    assert "function entryShadow" in js and "${entryShadow(x, bk)}" in js
    assert '"entry_ways": ents' in (ROOT / "webapp" / "live_api.py").read_text()


def test_a_day_made_before_the_entry_shadow_is_made_again(tmp_path):
    from tests.test_exit_shadow_359 import DAY, _setup
    ids = _setup(tmp_path)
    (tmp_path / "exit_shadow").mkdir()
    old = [{"id": 1, "acct": "five_index", "sym": "S1", "lots": 3, "actual": 50.0, "half_trail": 1.0, "day": DAY}]
    (tmp_path / "exit_shadow" / f"upstox_{DAY}.json").write_text(json.dumps(old))
    out = X.build(tmp_path, "upstox", log=lambda m: None, today="2026-12-20")
    rows = X.day_cache_rows(tmp_path / "exit_shadow" / f"upstox_{DAY}.json")   # 3.78: the reader handles both shapes
    assert all("en" in r for r in rows if not r.get("skipped")) and out["entries"]["total"]["trades"] == 2
    # 3.78: the old plain-list cache never matches the day's fingerprint, so the day is remade and the file takes
    # the new shape, built from the day's real trades (the old id-1 row is gone)
    j = json.loads((tmp_path / "exit_shadow" / f"upstox_{DAY}.json").read_text())
    assert isinstance(j, dict) and j["fp"] and sorted(r["id"] for r in j["rows"]) == sorted([ids["three"], ids["one"]])
