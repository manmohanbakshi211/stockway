"""3.32: market temperature (live/temperature.py), how far it can go (lab/reach.py), the option buyer's map
(live/optmap.py) and the next-day opening map (lab/nextopen.py). Information only."""
import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from lab import nextopen as NO, reach as R
from live import temperature as T
from live.clock import IST


class _Bars:
    def __init__(self, closes):
        self.bars = [[i, c, c, c, c, 1] for i, c in enumerate(closes)]

    def closes(self, n=None):
        xs = [b[4] for b in self.bars]
        return xs[-n:] if n else xs


def _mk(n_up, n=40, vwap_up=None):
    ms, bars, daily = {}, {}, {}
    for i in range(n):
        up = i < n_up
        s = f"S{i}"
        ms[s] = {"sym": s, "chg_pct": 1.0 if up else -1.0, "vs_vwap_pct": 0.3 if (vwap_up if vwap_up is not None else up) else -0.3,
                 "is_index": False}
        bars[s] = _Bars([100 + (0.05 * k if up else -0.05 * k) for k in range(31)])
        daily[s] = {"d_ohlc": [[f"2026-11-{d:02d}", 100, 101, 99, 100, 1] for d in range(1, 26)]}
    ms["NIFTY"] = {"sym": "NIFTY", "is_index": True, "vs_vwap_pct": 0.3 if n_up > n / 2 else -0.3, "chg_pct": 0.5}
    return ms, bars, daily


def test_temperature_reads_the_side_and_the_heat():
    ms, bars, daily = _mk(34)
    r = T.compute(ms, {"breadth": {"at_high": 10, "at_low": 1}}, bars, daily, vix_chg=-4.0)
    assert r["temp"] > 35 and r["side"] == "green" and r["parts"]["breadth"] == 70
    assert r["act"] == pytest.approx(0.75, abs=0.05) and r["heat"] >= 75 and r["heat_word"] == "hot"
    ms, bars, daily = _mk(6)
    r = T.compute(ms, {}, bars, daily, vix_chg=6.0)
    assert r["temp"] < -35 and r["side"] == "red" and "Red" in r["text"]
    assert T.compute({"A": {"chg_pct": 1}}, {}, {}, {}, None) is None              # too few stocks: no reading
    assert T.heat_of(0.10, [0.171, 0.24, 0.323, 0.46]) < 15 and T.words(0, 5, T.cfg())["heat_word"] == "cold"


def _moments():
    rng = np.random.default_rng(2)
    rows = []
    days = [str(x) for x in pd.bdate_range("2026-01-01", periods=60).date]
    for day in days:
        for s in ("A", "B"):
            o = 100.0
            px = o * np.cumprod(1 + rng.normal(0, 0.001, 61))
            for i, m in enumerate(range(15, 316, 5)):
                rows.append({"sym": s, "day": day, "m": m, "open": o, "spot": px[i], "rng30": 0.004, "daymove": px[i] / o - 1,
                             "dayhi": px[:i + 1].max() / px[i] - 1, "daylo": px[:i + 1].min() / px[i] - 1,
                             "fx_up": abs(rng.normal(0, 0.004)), "fx_dn": -abs(rng.normal(0, 0.004)),
                             "day_hi": px.max(), "day_lo": px.min(), "exp": "2026-01"})
    return pd.DataFrame(rows)


def test_reach_tables_and_lookups(tmp_path):
    res = R.learn(tmp_path, mom=_moments())
    assert res["ok"] and res["check"]["reach_mean_abs_diff"] is not None
    v = R.view(tmp_path)
    near, far = R.odds(v, 30, 0.3, 0.05, "up"), R.odds(v, 30, 0.3, 0.9, "up")
    assert near is not None and far is not None and near >= far
    ex = R.day_extreme_in(v, 200, 0.0)
    assert ex and 0 <= ex["high_in"] <= 1 and ex["n"] > 0
    assert R.odds({"ok": False}, 30, 0.3, 0.2, "up") is None


def test_next_open_map():
    rng = np.random.default_rng(3)
    rows = []
    days = [str(x) for x in pd.bdate_range("2026-01-01", periods=200).date]
    c_n, c_a = 100.0, 100.0
    for day in days:
        g = rng.normal(0, 0.005)
        o_n, o_a = c_n * (1 + g), c_a * (1 + 1.5 * g + rng.normal(0, 0.001))
        c_n, c_a = o_n * (1 + rng.normal(0, 0.004)), o_a * (1 + rng.normal(0, 0.004))
        for s, o, c in (("NIFTY", o_n, c_n), ("AAA", o_a, c_a)):
            rows += [{"sym": s, "day": day, "m": 15, "open": o, "spot": o}, {"sym": s, "day": day, "m": 300, "open": o, "spot": c}]
    d = NO.daily(pd.DataFrame(rows))
    t = NO.table(d, pd.DataFrame({"day": sorted(set(d["day"]))}))
    b = NO.betas_now(t)["AAA"]
    assert b["beta"] == pytest.approx(1.5 * 120 / 150, rel=0.1)              # shrunk towards zero: n / (n + 30)
    mp = NO.map_now({"betas": {"AAA": b}}, 1.0, {}, {"AAA": "results"}, lambda s: "Banks")
    assert mp["up"][0]["sym"] == "AAA" and mp["up"][0]["gap_pct"] == pytest.approx(100 * b["beta"] * 0.01, abs=0.01)
    assert mp["news"][0]["news"] == "results" and mp["sectors"] == []           # one stock: no sector row


def test_option_buyers_map_and_target_odds(tmp_path):
    from live import optmap as OM
    R.learn(tmp_path, mom=_moments())
    day = dt.date(2026, 12, 4)
    now = dt.datetime.combine(day, dt.time(11, 0), tzinfo=IST)
    e = type("E", (), {})()
    e.data_dir = tmp_path
    e.clock = type("C", (), {"now": staticmethod(lambda: now)})()
    e.metrics = {"AAA": {"spot": 100.0, "day_o": 99.0, "day_h": 101.5, "day_l": 98.9, "opt": {}}}
    e.daily = {"AAA": {"d_ohlc": [[f"2026-11-{d:02d}", 100, 101, 99, 100, 1] for d in range(1, 26)],
                       "prev": {"h": 101.0, "l": 98.0}}}
    e.state = type("S", (), {"bars": {"AAA": _Bars([99 + 0.03 * k for k in range(31)])}})()
    e.gex = {}
    e.temperature = {"temp": 40, "heat": 10, "heat_word": "cold", "text": "x"}
    e.card_extras = lambda *a, **k: {"levels": {"resistance": [{"price": 100.5, "names": ["R1"], "strength": 1}],
                                                "support": [{"price": 99.0, "names": ["Pivot"], "strength": 1}]}}
    e._zones_of = lambda s: {"ib": {"h": 100.6, "l": 99.4, "done": True, "up_half": 101.2, "up_1x": 101.8,
                                    "dn_half": 98.8, "dn_1x": 98.2}, "inside_ib": True}
    m = OM.build(e, "AAA", now)
    assert m["up"][0]["reach_1h"] is not None and m["up"][0]["ease"] in ("easy", "possible", "hard")
    assert any("no-trade" in x for x in m["no_trade"]) and any("cold" in x for x in m["no_trade"])
    assert any("yesterday's high" in x for x in m["traps"])                  # 101.5 above 101 then back to 100
    assert m["day"]["says"]
    a = {"sym": "AAA", "price": 100.0, "direction": "up", "data": {"levels": {"target": 100.6, "stop": 99.6}}}
    r = OM.target_odds(e, a, now)
    assert r["target_1h"] is not None and r["stop_1h"] is not None and r["end_in"] is not None


def test_jobs_rules_and_page():
    from lab import proc
    assert "reach" in proc.JOBS and "nextopen" in proc.JOBS
    c = json.loads(T.CFG_FILE.read_text())
    assert c["act_cuts"] == sorted(c["act_cuts"]) and c["weights"]
    from webapp import live_api
    assert hasattr(live_api, "temperature_view") and hasattr(live_api, "moves_map")
