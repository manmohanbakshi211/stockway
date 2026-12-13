"""3.62 closing prices that match the exchange (live/closes.py)."""
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from live import closes as CL

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NK = "NSE_INDEX|Nifty 50"


def _ts(day, hh, mm):
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hh, mm), IST).timestamp()


class _State:
    def __init__(self, insts):
        self.insts = insts

    def get(self, key):
        return self.insts.get(key)


def _engine(tmp_path, insts, bars=None, metrics=None):
    return SimpleNamespace(uni=SimpleNamespace(underlyings={"NIFTY": SimpleNamespace(key=NK),
                                                            "SIEMENS": SimpleNamespace(key="NSE_EQ|S")}),
                           state=_State(insts), data_dir=tmp_path, source="upstox",
                           charts=SimpleNamespace(today_bars=lambda s: list((bars or {}).get(s) or [])),
                           metrics=metrics or {})


def test_apply_last_close_moves_close_and_widens_range():
    rows = [[1, 10, 11, 9, 10.5, 5], [2, 10.5, 10.8, 10.2, 10.6, 3]]
    out = CL.apply_last_close(rows, 10.0)
    assert out[0] == rows[0] and out[1][4] == 10.0 and out[1][3] == 10.0 and out[1][2] == 10.8
    assert CL.apply_last_close(rows, None) is rows and CL.apply_last_close([], 5) == []


def test_official_wins_over_provisional(tmp_path):
    CL.save_day(tmp_path, "2026-12-11", provisional={"NIFTY": 25921.8, "SIEMENS": 100.0})
    assert CL.close_for(tmp_path, "2026-12-11", "NIFTY") == 25921.8
    assert "auction" in CL.source_for(tmp_path, "2026-12-11", "NIFTY")
    CL.save_day(tmp_path, "2026-12-11", official={"NIFTY": 25921.75})
    d = CL.load_day(tmp_path, "2026-12-11")
    assert d["provisional"]["SIEMENS"] == 100.0 and d["official"]["NIFTY"] == 25921.75
    assert CL.close_for(tmp_path, "2026-12-11", "NIFTY") == 25921.75
    assert CL.close_for(tmp_path, "2026-12-11", "SIEMENS") == 100.0
    assert CL.close_for(tmp_path, "2026-12-10", "NIFTY") is None


def test_snapshot_only_after_the_auction(tmp_path):
    day = "2026-12-14"
    bars = {"NIFTY": [[_ts(day, 15, 28), 1, 1, 1, 25942.0, 0], [_ts(day, 15, 29), 1, 1, 1, 25942.55, 0]]}
    insts = {NK: SimpleNamespace(ltp=25921.8, cp=25800.0, t=_ts(day, 15, 45)),
             "NSE_EQ|S": SimpleNamespace(ltp=99.1, cp=98.0, t=_ts(day, 15, 45))}
    e = _engine(tmp_path, insts, bars)
    early = dt.datetime.combine(dt.date(2026, 12, 14), dt.time(15, 31), IST)
    assert CL.snapshot(e, day, early) == 0 and not CL.load_day(tmp_path, day)
    late = dt.datetime.combine(dt.date(2026, 12, 14), dt.time(15, 46), IST)
    assert CL.snapshot(e, day, late) == 2
    d = CL.load_day(tmp_path, day)
    assert d["provisional"] == {"NIFTY": 25921.8, "SIEMENS": 99.1} and d["app"] == {"NIFTY": 25942.55}
    s = CL.summary(tmp_path)["last"]
    assert s["day"] == day and s["n"] == 1 and s["index"]["NIFTY"]["diff"] == pytest.approx(-20.75)


def test_official_from_the_next_sessions_previous_close(tmp_path):
    mon = dt.date(2026, 12, 14)                                   # Monday: the last session is Friday 11 Dec
    insts = {NK: SimpleNamespace(ltp=26000.0, cp=25921.8, t=_ts("2026-12-14", 9, 16)),
             "NSE_EQ|S": SimpleNamespace(ltp=99.0, cp=97.5, t=_ts("2026-12-11", 15, 45))}   # stale: not this session
    assert CL.capture_official(_engine(tmp_path, insts), mon) == 1
    assert CL.load_day(tmp_path, "2026-12-11")["official"] == {"NIFTY": 25921.8}
    now = dt.datetime.combine(mon, dt.time(9, 15), IST)
    assert not CL.due_official(now, set(), True)
    assert CL.due_official(now.replace(minute=17), set(), True)
    assert not CL.due_official(now.replace(minute=17), {("closes_official", "2026-12-14")}, True)
    assert not CL.due_official(now.replace(minute=17), set(), False)


def test_from_recording_and_backfill(tmp_path):
    day = "2026-12-11"
    rec = tmp_path / "recordings"
    rec.mkdir()
    pd.DataFrame({"ts": [_ts(day, 15, 31), _ts(day, 15, 40), _ts(day, 15, 45), _ts(day, 15, 45)],
                  "key": [NK, NK, NK, "NSE_FO|1"], "ltp": [25941.95, 25921.8, 25921.8, 5.0]}
                 ).to_parquet(rec / f"upstox_{day}_after_close.parquet")
    pd.DataFrame({"sym": ["NIFTY", "NIFTY", "NIFTY"], "t": [_ts(day, 15, 28), _ts(day, 15, 29), _ts(day, 15, 30)],
                  "c": [25940.0, 25942.55, 25941.95]}).to_parquet(rec / f"upstox_{day}_bars.parquet")
    r = CL.from_recording(tmp_path, "upstox", day, {NK: "NIFTY"})
    assert r == {"provisional": {"NIFTY": 25921.8}, "app": {"NIFTY": 25942.55}}
    assert CL.from_recording(tmp_path, "upstox", "2026-12-10", {NK: "NIFTY"}) == {}
    e = _engine(tmp_path, {})
    assert CL.backfill(e) == 1 and CL.close_for(tmp_path, day, "NIFTY") == 25921.8
    assert CL.backfill(e) == 0                                   # done once
    rows = [[_ts("2026-12-10", 15, 29), 1, 2, 1, 1.5, 0], [_ts(day, 15, 28), 1, 25950, 25930, 25940, 0],
            [_ts(day, 15, 29), 25940, 25945, 25938, 25942.55, 0]]
    out = CL.apply_days(rows, tmp_path, "NIFTY")
    assert out[0] == rows[0] and out[1] == rows[1] and out[2][4] == 25921.8 and out[2][3] == 25921.8


def test_patch_metrics_moves_price_and_change(tmp_path):
    CL.save_day(tmp_path, "2026-12-14", provisional={"NIFTY": 101.0})
    m = {"NIFTY": {"spot": 100.0, "cp": 100.0, "chg_pct": 0.0, "day_h": 100.5, "day_l": 99.0}, "X": {"spot": 5}}
    e = _engine(tmp_path, {}, metrics=m)
    assert CL.patch_metrics(e, "2026-12-14") == 1
    assert m["NIFTY"]["spot"] == 101.0 and m["NIFTY"]["chg_pct"] == 1.0 and m["NIFTY"]["day_h"] == 101.0
    assert m["X"]["spot"] == 5


def test_self_check_and_rules():
    from live import selfcheck
    c = [x for x in selfcheck.static_checks() if x["id"] == "closes"]
    assert c and c[0]["ok"] is True, c
    j = json.loads((Path(__file__).resolve().parents[1] / "rules" / "closes.json").read_text())
    assert j["on"] and j["provisional_from"] >= "15:40" and j["valid_from"]


REAL = Path("/mnt/user-data/uploads/Documents/banknifty_radar/data/recordings/upstox_2026-12-11_after_close.parquet")


@pytest.mark.skipif(not REAL.exists(), reason="11 Dec recording not staged here")
def test_real_11_dec_nifty_close(tmp_path):
    rec = tmp_path / "recordings"
    rec.mkdir()
    (rec / REAL.name).write_bytes(REAL.read_bytes())
    r = CL.from_recording(tmp_path, "upstox", "2026-12-11", {NK: "NIFTY", "NSE_INDEX|Nifty Bank": "BANKNIFTY"})
    assert r["provisional"]["NIFTY"] == pytest.approx(25921.8) and r["provisional"]["BANKNIFTY"] == pytest.approx(64552.9)
