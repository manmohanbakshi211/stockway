"""3.66 gun pieces in one home each (claude/fit_audit_1213.md items 8-11): the true range and ATR variants in
live/ta.py give exactly the numbers each caller computed before; the calendar gives the session window and the
previous session; closes.prev_closes is the one previous close for every gap."""
import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from live import candles, closes as CL, doors, effort, fortune, linesmith, openfacts as OF, session as S, ta

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _bars(n=80, seed=3):
    r = np.random.default_rng(seed)
    c = 100 + np.cumsum(r.normal(0, 0.5, n))
    h = c + r.uniform(0, 0.6, n)
    l = c - r.uniform(0, 0.6, n)
    return h, l, c


# the code each module had before 3.66, kept here to prove the numbers did not move
def _old_candles(h, l, c, n=14):
    pc = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.vstack([h - l, np.abs(h - pc), np.abs(l - pc)]), axis=0)
    return candles._roll(tr, n, np.nanmean)


def _old_effort(h, l, c, n=14):
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    out = np.full(len(tr), np.nan)
    for i in range(len(tr)):
        if i >= 2:
            out[i] = tr[max(0, i - n + 1):i + 1].mean()
    return out


def _old_linesmith(h, l, c, n=14):
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    return float(np.mean(tr[-n:]))


def _old_fortune(h, l, cl, n=14):
    pc = np.r_[cl[0], cl[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    out = np.full(len(cl), np.nan)
    for i in range(1, len(cl)):
        w = tr[max(0, i - n):i]
        out[i] = float(w.mean()) if len(w) else np.nan
    return out


def _old_ta(h, l, c, n=10):
    pc = np.concatenate([[c[0]], c[:-1]]) if len(c) else c
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    return ta.rma(tr, n)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_every_atr_gives_the_same_numbers_as_before(seed):
    h, l, c = _bars(seed=seed)
    eq = lambda a, b: np.array_equal(np.asarray(a), np.asarray(b), equal_nan=True)
    assert eq(candles.atr(h, l, c), _old_candles(h, l, c))
    assert eq(effort._atr(h, l, c), _old_effort(h, l, c))
    assert linesmith._atr(h, l, c) == _old_linesmith(h, l, c)
    arr = np.c_[np.zeros(len(c)), np.zeros(len(c)), h, l, c]
    assert eq(fortune.atr_before(arr), _old_fortune(h, l, c))
    assert eq(ta.atr(h, l, c), _old_ta(h, l, c)) and eq(ta.atr(h, l, c, 14), _old_ta(h, l, c, 14))
    assert len(ta.atr([], [], [])) == 0 and np.isnan(linesmith._atr(h[:1], l[:1], c[:1]))


def test_calendar_window_and_previous_session():
    o, cl = S.bounds("2026-12-14")
    assert dt.datetime.fromtimestamp(o, IST).strftime("%H:%M") == "09:15"
    assert dt.datetime.fromtimestamp(cl, IST).strftime("%H:%M") == "15:30"
    so, sc = S.bounds("2026-11-08")                                      # the Muhurat session keeps its own hours
    assert dt.datetime.fromtimestamp(so, IST).strftime("%H:%M") == "14:20"
    assert dt.datetime.fromtimestamp(sc, IST).strftime("%H:%M") == "15:40"
    assert S.prev_session(dt.date(2026, 12, 14)) == dt.date(2026, 12, 11)  # Monday -> Friday
    assert doors.prev_session is S.prev_session


def _metrics(tmp_path, day, rows):
    rec = tmp_path / "recordings"
    rec.mkdir(exist_ok=True)
    t0 = S.bounds(day)[0]
    pd.DataFrame({"ts": [int(t0 + 60)] * len(rows), "sym": [r[0] for r in rows],
                  "data": [json.dumps({"spot": r[1], "chg_pct": r[2]}) for r in rows]}
                 ).to_parquet(rec / f"upstox_{day}_metrics.parquet")


def test_one_previous_close_official_then_auction_then_feed(tmp_path):
    CL.save_day(tmp_path, "2026-12-11", provisional={"A": 100.0, "B": 50.0}, official={"A": 100.5})
    _metrics(tmp_path, "2026-12-14", [("A", 102.0, 1.0), ("B", 51.0, 2.0), ("C", 202.0, 1.0)])
    pc = CL.prev_closes(tmp_path, "upstox", "2026-12-14")
    assert pc["A"] == (100.5, "official close") and pc["B"] == (50.0, "auction close")
    assert pc["C"] == (200.0, "feed's previous close")


def test_opening_facts_use_it_without_the_previous_recording(tmp_path):
    day = "2026-12-14"
    _metrics(tmp_path, day, [("S1", 101.0, 1.0)])                       # previous session not recorded
    t0 = S.bounds(day)[0]
    rows = [("S1", t0 + 60 * i, 101.0 if i == 0 else 100.5, 101.2, 100.0, 100.5) for i in range(375)]
    pd.DataFrame(rows, columns=["sym", "t", "o", "h", "l", "c"]).to_parquet(tmp_path / "recordings" / f"upstox_{day}_bars.parquet")
    f = OF.day_facts(tmp_path, "upstox", day)["syms"]["S1"]
    assert f["pc"] == 100.0 and f["gap"] == pytest.approx(1.0) and f["pc_from"] == "feed's previous close" and f["filled"]
