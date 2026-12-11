"""3.57 (Mandeep, 11 Dec 2026, 17:18: "haan sahi kardo", to cutting the 5-year readers 3.47 missed): research reads of
data/history start at the first live recorded day (rules/history_window.json research_from)."""
import datetime as dt
import inspect
import json
from pathlib import Path

import pandas as pd

from lab import histwin as H

ROOT = Path(__file__).resolve().parents[1]
REAL_WINDOW = True
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _ts(d, hh=9, mm=15):
    return dt.datetime.combine(d, dt.time(hh, mm), IST).timestamp()


def test_window_is_the_first_recorded_day():
    j = json.loads((ROOT / "rules" / "history_window.json").read_text())
    assert j["research_from"] == "2026-11-04" and H.since() == dt.date(2026, 11, 4)
    assert H.since_ts() == _ts(dt.date(2026, 11, 4), 0, 0)


def test_minutes_and_frames_are_cut(tmp_path):
    days = [dt.date(2022, 1, 3), dt.date(2026, 11, 3), dt.date(2026, 11, 4), dt.date(2026, 12, 11)]
    df = pd.DataFrame({"ts": [_ts(d) for d in days], "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10})
    f = tmp_path / "minutes.parquet"
    df.to_parquet(f, index=False)
    m = H.minutes(f)
    assert len(m) == 2 and m["ts"].min() == _ts(dt.date(2026, 11, 4))
    m2 = H.minutes(f, columns=["open", "close"])
    assert list(m2.columns) == ["open", "close"] and len(m2) == 2
    d = pd.DataFrame({"date": ["2021-05-03", "2026-11-03", "2026-11-04", "2026-12-10"], "x": [1, 2, 3, 4]})
    assert list(H.frame(d, "date")["x"]) == [3, 4]
    d2 = pd.DataFrame({"date": [dt.date(2020, 1, 1), dt.date(2026, 12, 1)], "x": [1, 2]})
    assert list(H.frame(d2, "date")["x"]) == [2]
    assert H.frame(pd.DataFrame({"y": [1]}), "date").shape == (1, 1)     # no date column: unchanged


def test_scenario_library_reads_the_window_only(tmp_path):
    from live import analog
    hist = tmp_path / "history" / "NIFTY"
    hist.mkdir(parents=True)
    rows = []
    for d in (dt.date(2023, 5, 2), dt.date(2026, 11, 5)):
        for i in range(375):
            rows.append({"ts": _ts(d) + 60 * i, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0 + i * 0.01, "volume": 1})
    pd.DataFrame(rows).to_parquet(hist / "minutes.parquet", index=False)

    class E:
        data_dir = tmp_path
    lib = analog.Scenarios(E()).lib("NIFTY")
    assert lib is not None and [str(x) for x in lib.days] == ["2026-11-05"]


def test_downloads_start_at_the_window():
    src = inspect.getsource(__import__("live.analog", fromlist=["x"]).Scenarios.ensure_history)
    assert "dt.date(2022, 1, 1)" not in src and "start = _hw.since()" in src and '"INDIAVIX", _hw.since(), end' in src
    df = inspect.getsource(__import__("lab.disha_facts", fromlist=["x"]))
    assert df.count("_hw.since())") >= 2                                  # participants and global downloads


def test_every_research_reader_uses_the_window():
    import importlib
    for m in ("live.analog", "live.candlecast", "lab.levelbook", "lab.extremes", "live.opengap", "live.timemachine",
              "lab.disha_facts", "lab.expmove", "lab.nextopen", "lab.bigmove"):
        assert "histwin" in inspect.getsource(importlib.import_module(m)), m


def test_big_move_option_files_of_the_window_months(tmp_path):
    from lab import bigmove
    d = tmp_path / "history" / "RELIANCE"
    d.mkdir(parents=True)
    for n in ("raw_2023-04.parquet", "raw_2026-10.parquet", "raw_2026-11.parquet", "raw_2026-12-30.parquet"):
        (d / n).write_bytes(b"")
    fs = bigmove.sources(tmp_path)["RELIANCE"]
    assert [f.name for f in fs] == ["raw_2026-11.parquet", "raw_2026-12-30.parquet"]
