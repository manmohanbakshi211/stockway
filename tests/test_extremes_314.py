"""3.14 the 11:00 check (lab/extremes.py): odds that today's low / high is already in, information only."""
import datetime as dt
import inspect
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from lab import extremes as X

ROOT = Path(__file__).resolve().parents[1]
IST = X.IST


def _day(day: dt.date, path):
    """1-minute bars 09:15-15:29 following `path(minute_index) -> price`."""
    rows = []
    t0 = dt.datetime.combine(day, dt.time(9, 15), IST).timestamp()
    for i in range(375):
        p0, p1 = path(i), path(i + 1)
        rows.append({"ts": int(t0 + 60 * i), "open": p0, "high": max(p0, p1) + 0.5, "low": min(p0, p1) - 0.5, "close": p1})
    return rows


def _up_morning(i):              # dips to 99 at 09:20, then up to ~101 by 11:00 (+0.6%), drifts up after
    if i <= 5:
        return 100 - i * 0.2
    return 99 + min(i - 5, 100) * 0.02 + max(0, i - 105) * 0.001


def _arrays(rows):
    mins = np.array([dt.datetime.fromtimestamp(r["ts"], IST).hour * 60 + dt.datetime.fromtimestamp(r["ts"], IST).minute for r in rows])
    return mins, *(np.array([r[k] for r in rows], float) for k in ("open", "high", "low", "close"))


def test_day_facts_up_morning_low_held():
    rows = _day(dt.date(2026, 7, 17), _up_morning)
    x = X.day_facts(*_arrays(rows), 660, 915, 0.02)
    assert x["move"] > 0.5
    assert x["low_in"] is True and x["high_in"] is False and x["close_above"] is True
    assert x["lo"] == pytest.approx(98.5, abs=0.01)
    assert x["r+1"] > 0                                   # the with-the-move trade was not stopped
    assert x["risk+1"] > 0


def test_day_facts_needs_the_0915_bar():
    rows = _day(dt.date(2026, 7, 17), _up_morning)[3:]
    assert X.day_facts(*_arrays(rows), 660, 915, 0.02) is None


def test_table_cumulative_buckets():
    days = [{"move": m, "low_in": m > 0, "high_in": m < 0, "close_above": True, "r+1": 0.5, "r-1": -1.0, "risk+1": 1, "risk-1": 1}
            for m in (-1.2, -0.6, -0.1, 0.0, 0.4, 0.6, 0.8, 1.1)]
    t = X.table(days, [0.3, 0.5, 0.7, 1.0])
    assert t["all"]["n"] == 8 and t["quiet"]["n"] == 2
    assert t["up_0.5"]["n"] == 3 and t["up_0.5"]["low_in"] == 100.0 and t["up_0.5"]["trade_r"] == 0.5
    assert t["dn_0.5"]["n"] == 2 and t["dn_0.5"]["high_in"] == 100.0 and t["dn_0.5"]["trade_stopped"] == 100.0
    assert t["up_1.0"]["n"] == 1


@pytest.fixture
def hist(tmp_path):
    rows = []
    d = dt.date(2025, 1, 6)
    rng = np.random.default_rng(3)
    k = 0
    while k < 80:
        if d.weekday() < 5:
            if k % 2 == 0:
                rows += _day(d, _up_morning)
            else:
                drift = rng.normal(0, 0.0003)              # quiet days: well under 0.3% by 11:00
                rows += _day(d, lambda i, s=drift: 100 + s * i)
            k += 1
        d += dt.timedelta(days=1)
    f = tmp_path / "history" / "NIFTY" / "minutes.parquet"
    f.parent.mkdir(parents=True)
    pd.DataFrame(rows).to_parquet(f)
    return tmp_path


def test_study_writes_odds_and_halves(hist):
    r = X.study(hist, log=lambda *a: None, syms=["NIFTY"])
    assert r["syms"] == ["NIFTY"]
    s = json.loads((hist / "lab" / "extremes.json").read_text())
    n = s["syms"]["NIFTY"]
    assert n["days"] == 80
    t = n["checkpoints"]["11:00"]["all"]
    assert t["up_0.5"]["n"] == 40 and t["up_0.5"]["low_in"] == 100.0
    assert set(n["checkpoints"]["11:00"]) == {"all", "first_half", "second_half"}
    assert X.status(hist)["syms"]["NIFTY"]["days"] == 80


def test_read_live(hist):
    X.study(hist, log=lambda *a: None, syms=["NIFTY"])
    day = dt.date(2026, 7, 17)
    rows = _day(day, _up_morning)
    bars = [[r["ts"], r["open"], r["high"], r["low"], r["close"], 0] for r in rows]
    at = lambda h, m: dt.datetime.combine(day, dt.time(h, m), IST)
    assert X.read(hist, "NIFTY", bars, 100.0, at(9, 50)) is None          # before the first checkpoint
    x = X.read(hist, "NIFTY", bars, 100.0, at(11, 5))
    assert x["at"] == "11:00" and x["kind"] == "low_in" and x["odds"] == 100.0 and x["n"] == 40
    assert x["level"] == pytest.approx(98.5, abs=0.01) and "already in" in x["words"]
    # the price at 11:00 is the 10:59 bar's close: later bars do not change the read
    assert X.read(hist, "NIFTY", bars[:106], 100.0, at(11, 5))["move"] == x["move"]
    naive = X.read(hist, "NIFTY", bars, 100.0, at(11, 5).replace(tzinfo=None))
    assert naive["move"] == x["move"]
    assert X.read(hist, "NIFTY", bars[5:], 100.0, at(11, 5)) is None     # the morning's bars are missing
    assert X.read(hist, "BANKNIFTY", bars, 100.0, at(11, 5)) is None     # no study for it


def test_read_quiet(hist):
    X.study(hist, log=lambda *a: None, syms=["NIFTY"])
    day = dt.date(2026, 7, 17)
    rows = _day(day, lambda i: 100 + 0.0005 * i)
    bars = [[r["ts"], r["open"], r["high"], r["low"], r["close"], 0] for r in rows]
    x = X.read(hist, "NIFTY", bars, 100.0, dt.datetime.combine(day, dt.time(11, 30), IST))
    assert x["kind"] == "quiet" and "no read" in x["words"]


def test_morning_with_against_quiet():
    day = dt.date(2026, 7, 17)
    rows = _day(day, _up_morning)
    bars = [[r["ts"], r["open"], r["high"], r["low"], r["close"], 0] for r in rows]
    now = dt.datetime.combine(day, dt.time(11, 30), IST)
    assert X.morning(bars, 100.0, now, 14.0, "up")["rel"] == "with"
    assert X.morning(bars, 100.0, now, 14.0, "down")["rel"] == "against"
    assert X.morning(bars, 100.0, now, 80.0, "up")["rel"] == "quiet"     # a volatile name: 0.6% is a quiet morning
    assert X.morning(bars, 100.0, now, None, "up") is None
    assert X.morning(bars, 100.0, now, 14.0, "flat") is None
    assert X.morning(bars, 100.0, dt.datetime.combine(day, dt.time(9, 40), IST), 14.0, "up") is None


def test_rules_file_and_broken_file_fallback(tmp_path, monkeypatch):
    c = json.loads((ROOT / "rules" / "extremes.json").read_text())
    assert c["syms"] and c["checkpoints"]["11:00"] == 660 and 0.5 in c["thresholds"]
    bad = tmp_path / "extremes.json"
    bad.write_text("{broken")
    monkeypatch.setattr(X, "RULES", bad)
    X._C.update(m=None, v=None)
    assert X.cfg()["checkpoints"] == X.DEFAULT["checkpoints"]
    X._C.update(m=None, v=None)


def test_wired_in_engine_and_lab_only():
    from lab import proc
    from live import engine
    assert "extremes" in proc.JOBS
    src = inspect.getsource(engine.LiveEngine)
    assert "self._extremes_tick(now)" in src and 'm["xread"] = xr' in src
    assert 'a["data"]["morning"] = mo' in src
    assert 'proc.run("extremes", self.data_dir' in src
    # information only: nothing that scores, sizes, checks risk or trades reads it
    for mod in ("live/paper.py", "live/riskgate.py", "live/books.py", "live/pro.py", "live/pro2.py", "live/strict.py"):
        t = (ROOT / mod).read_text()
        assert "xread" not in t and '"morning"' not in t, mod
    assert "morning" not in inspect.getsource(__import__("live.record", fromlist=["signal_score"]).signal_score)


def test_page_shows_it():
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    assert "function xLine(" in js and "function xPanel(" in js and "xPanel(m.xread)" in js and "xChip" in js


def test_selfcheck_lists_it():
    from live import selfcheck
    rows = {r["id"]: r for r in selfcheck.static_checks()}
    assert rows["day_extremes"]["ok"] is True
