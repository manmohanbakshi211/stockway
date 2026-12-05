"""3.31: big move ahead (lab/bigmove.py + live/bigmove.py). The chance that the at-the-money option moves 20% either
way in the next hour, learnt from the 1-minute option history; kept on every alert in shadow (no account trades on it).
Checks: the expiry calendar, the labels, one fact function for backtest and live, the live reading's guards, the
account filter, the Lab job."""
import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from lab import bigmove as B
from live import bigmove as L
from live.clock import IST


def test_monthly_expiry_moves_from_thursday_to_tuesday():
    assert B.monthly_expiry(dt.date(2025, 3, 10)) == dt.date(2025, 3, 27)        # last Thursday
    assert B.monthly_expiry(dt.date(2025, 9, 1)) == dt.date(2025, 9, 30)         # last Tuesday from Sep 2025
    assert B.monthly_expiry(dt.date(2026, 11, 23)) == dt.date(2026, 11, 24)
    assert B.monthly_expiry(dt.date(2026, 11, 25)) == dt.date(2026, 12, 29)      # after the month's expiry: next month
    assert B.dte("NIFTY", dt.date(2026, 11, 17), "2026-11-23") == 6.0           # an index's weekly file names its expiry
    assert B.dte("RELIANCE", dt.date(2026, 11, 17), "2026-11") == 7.0


def _day(spot_path, ce_path, pe_path, day="2026-11-17", strike=100.0):
    """A synthetic day: rolling ATM rows (off 0) of one strike for both sides, 375 minutes."""
    t0 = int(pd.Timestamp(day + " 09:15").tz_localize("Asia/Kolkata").timestamp())
    rows = []
    for m in range(375):
        for side, px in (("CE", ce_path[m]), ("PE", pe_path[m])):
            for off in range(-3, 4):                       # enough rows a day (the extractor wants 2000+)
                k = strike + off
                rows.append({"ts": t0 + 60 * m, "off": off, "side": side, "open": px, "high": px * 1.001,
                             "low": px * 0.999, "close": px, "volume": 10.0, "strike": k, "spot": spot_path[m],
                             "iv": 20.0, "oi": 1000.0})
    return pd.DataFrame(rows)


def test_extract_labels_a_call_that_doubles_and_a_put_that_halves(tmp_path):
    spot = np.full(375, 100.0)
    spot[40:] = 103.0                                      # the stock jumps at 09:55
    ce = np.full(375, 5.0); ce[40:] = 7.0                 # +40% for the call
    pe = np.full(375, 5.0); pe[40:] = 3.0                 # -40% for the put
    f = tmp_path / "raw_2026-11.parquet"
    _day(spot, ce, pe).to_parquet(f)
    d = B.extract_file(f, B.cfg())
    r = d[d.m == 30].iloc[0]                               # 09:45: ten minutes before the jump
    assert r.tw_CE == 10 and r.tl_CE == 99 and r.tl_PE == 10 and r.tw_PE == 99
    assert r.e2_CE == pytest.approx(5.0)                   # bought at the next minute's open
    lab = B.labels(d.assign(sym="S1"))
    row = lab[lab.m == 30].iloc[0]
    assert row.win_CE == 1 and row.loss_PE == 1 and row.y_any == 1 and row.flat == 0
    late = lab[lab.m == 300].iloc[0]                       # 14:15: nothing moves after
    assert late.y_any == 0 and late.flat == 1


def test_live_facts_match_the_backtest_facts():
    rng = np.random.default_rng(3)
    spot = 100 * np.cumprod(1 + rng.normal(0, 0.001, 375))
    g = _day(spot, np.full(375, 5.0), np.full(375, 5.0))
    g["dt"] = pd.to_datetime(g["ts"], unit="s") + pd.Timedelta(hours=5, minutes=30)
    g["m"] = ((g["dt"] - pd.Timestamp("2026-11-17 09:15")).dt.total_seconds() // 60).astype(int)
    rows = B._day_rows(g, B.cfg())
    back = {r["m"]: r for r in rows}
    for t in (15, 95, 200):
        live = L.raw_at(spot, t)
        for k in ("r5", "r10", "r30", "rng10", "rng30", "dayhi", "daylo", "daymove"):
            assert live[k] == pytest.approx(back[t][k], rel=1e-6, abs=1e-9), (t, k)


def test_med_dr_uses_finished_days_only():
    rows = [[f"2026-11-{d:02d}", 100, 102, 99, 101, 1] for d in range(2, 12)]
    md, pc = L.med_dr(rows + [["2026-11-17", 100, 150, 50, 140, 1]], dt.date(2026, 11, 17))
    assert md == pytest.approx(0.03) and pc == 101


class _Bars:
    def __init__(self, rows):
        self.bars = rows


class _State:
    def __init__(self, bars):
        self.bars = bars

    def get(self, key):
        return None


class _U:
    def __init__(self, s):
        self.symbol = s


def _engine(tmp_path, with_chain=True):
    day = dt.date(2026, 11, 17)
    t0 = dt.datetime.combine(day, dt.time(9, 15), tzinfo=IST).timestamp()
    rng = np.random.default_rng(5)
    bars, daily = {}, {}
    for s in ["NIFTY"] + [f"S{i}" for i in range(25)]:
        px = 100 * np.cumprod(1 + rng.normal(0, 0.001, 60))
        bars[s] = _Bars([[int(t0 + 60 * m), p, p, p, p, 1] for m, p in enumerate(px)])
        daily[s] = {"d_ohlc": [[f"2026-11-{d:02d}", 100, 102, 99, 101, 1] for d in range(2, 14)]}
    e = type("E", (), {})()
    e.data_dir = tmp_path
    e.state = _State(bars)
    e.daily = daily
    e.uni = type("U", (), {"stocks": [_U(f"S{i}") for i in range(25)]})()
    e.full_chains = {"S1": {"expiry": "2026-11-24", "rows": [
        {"strike": 100.0, "CE": {"ltp": 2.0, "iv": 25.0, "key": "c"}, "PE": {"ltp": 2.1, "iv": 26.0, "key": "p"}}]}} if with_chain else {}
    return e, dt.datetime.combine(day, dt.time(10, 15), tzinfo=IST)


def _tiny_model(tmp_path):
    from sklearn.ensemble import HistGradientBoostingClassifier
    rng = np.random.default_rng(1)
    X = pd.DataFrame(rng.normal(size=(400, len(B.FEATS))), columns=B.FEATS)
    ms = {y: HistGradientBoostingClassifier(max_iter=5).fit(X, rng.integers(0, 2, 400)) for y in ("y_any", "win_CE", "win_PE")}
    import joblib
    joblib.dump({"models": ms, "feats": B.FEATS, "cuts": {"0.33": 0.3, "0.8": 0.7}, "train_to": "2026-06-10"},
                tmp_path / B.MODEL)


def test_live_reading_and_its_guards(tmp_path):
    e, now = _engine(tmp_path)
    bm = L.BigMove(e)
    assert bm.score("S1", now) is None                    # no model learnt yet: no reading, no error
    _tiny_model(tmp_path)
    r = bm.score("S1", now)
    assert r and 0 <= r["p"] <= 100 and 0 <= r["ce"] <= 100 and r["band"] in ("low", "normal", "high") and r["m"] == 59
    assert bm.score("S2", now) is None                    # no option chain for it
    early = now.replace(hour=9, minute=20)
    assert bm.score("S1", early) is None                  # before 09:30


def test_account_filter_on_the_reading():
    from live import books as BK
    from live.store import Store
    import tempfile, os
    with tempfile.TemporaryDirectory() as td:
        bs = BK.Books("upstox", Store(os.path.join(td, "t.db")), {"capital": 500000, "kinds": ["orb"]}, None, log=lambda m: None)
        bs.specs["tmp_bm"] = {"pick": {"min_bigmove": 60}}
        a = {"sym": "S1", "kind": "sharp_move", "severity": 2, "direction": "up", "day": "2026-11-17",
             "option": {"key": "O1"}, "data": {}}
        assert bs.pick("tmp_bm", a) == "no big-move reading"
        a["data"]["bigmove"] = {"p": 41}
        assert bs.pick("tmp_bm", a) == "big-move chance 41% below 60%"
        a["data"]["bigmove"] = {"p": 75}
        assert bs.pick("tmp_bm", a) is None


def test_lab_job_and_rules():
    from lab import proc
    assert "bigmove" in proc.JOBS
    c = json.loads(B.CFG_FILE.read_text())
    assert c["horizon_min"] == 60 and c["move_pct"] == 20 and c["test_days"] >= 60
    assert len(B.FEATS) == len(set(B.FEATS))
    v = B.view("/nonexistent")
    assert v["ok"] is False
