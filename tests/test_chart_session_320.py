"""3.20: the chart after an evening restart shows the session that just ended (the bars saved at the close, else the
day's recording) until the 1-minute history gets that day from Upstox the next day."""
import datetime as dt
import json
from types import SimpleNamespace

import pandas as pd

from live.chartdata import ChartData
from live.clock import IST

D1, D2 = dt.date(2026, 12, 1), dt.date(2026, 12, 2)


def _t(day, hh, mm):
    return dt.datetime.combine(day, dt.time(hh, mm), IST).timestamp()


def _engine(tmp_path, now, bars=None):
    st = SimpleNamespace(bars={s: SimpleNamespace(bars=rows) for s, rows in (bars or {}).items()})
    return SimpleNamespace(data_dir=tmp_path, clock=SimpleNamespace(now=lambda: now), metrics={s: {} for s in (bars or {})},
                           state=st, log=lambda *a: None, source="upstox")


def _history(tmp_path, sym, day):
    f = tmp_path / "history" / sym / "minutes.parquet"
    f.parent.mkdir(parents=True)
    ts = [_t(day, 9, 15) + 60 * i for i in range(375)]
    pd.DataFrame({"ts": ts, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 0}).to_parquet(f)


def test_bars_saved_at_close_come_back_after_a_restart(tmp_path):
    rows = [[_t(D2, 9, 15) + 60 * i, 200.0, 202.0, 199.0, 201.0, 5.0] for i in range(375)]
    cd = ChartData(_engine(tmp_path, dt.datetime.combine(D2, dt.time(15, 31), IST), {"NIFTY": rows}))
    assert cd.save_session_bars() == 375
    _history(tmp_path, "NIFTY", D1)
    after = ChartData(_engine(tmp_path, dt.datetime.combine(D2, dt.time(20, 40), IST)))      # evening restart
    out = after.offline_rows("NIFTY")
    days = sorted({dt.datetime.fromtimestamp(r[0], IST).date() for r in out})
    assert days == [D1, D2] and out[-1][1:5] == [200.0, 202.0, 199.0, 201.0]
    assert "saved at the close" in after.hist[("NIFTY", D2, "offline_src")]
    nxt = ChartData(_engine(tmp_path, dt.datetime.combine(D2 + dt.timedelta(days=1), dt.time(8, 0), IST)))
    _, src = nxt.last_session_bars("NIFTY", after=D2, upto=D2 + dt.timedelta(days=1))
    assert src is None                                     # once the history has the day, the saved bars step aside


def test_without_saved_bars_the_days_recording_fills_in(tmp_path):
    _history(tmp_path, "NIFTY", D1)
    rec = tmp_path / "recordings"
    rec.mkdir()
    ts = [_t(D2, 9, 1)] + [_t(D2, 9, 15) + 60 * i for i in range(376)]          # one pre-open and one after-close row
    px = [25500.0] + [25600.0 + (i % 7) for i in range(376)]
    pd.DataFrame({"ts": ts, "sym": "NIFTY", "data": [json.dumps({"sym": "NIFTY", "spot": p}) for p in px]}).to_parquet(
        rec / f"upstox_{D2.isoformat()}_metrics.parquet")
    cd = ChartData(_engine(tmp_path, dt.datetime.combine(D2, dt.time(21, 0), IST)))
    out = cd.offline_rows("NIFTY")
    today = [r for r in out if dt.datetime.fromtimestamp(r[0], IST).date() == D2]
    assert len(today) == 375 and today[0][4] == 25600.0
    assert today[1][1] == 25600.0 and today[1][4] == 25601.0 and today[1][2] == 25601.0   # open = the minute before
    assert "recording" in cd.hist[("NIFTY", D2, "offline_src")]


def test_nothing_newer_means_nothing_added(tmp_path):
    _history(tmp_path, "NIFTY", D2)
    cd = ChartData(_engine(tmp_path, dt.datetime.combine(D2, dt.time(21, 0), IST)))
    assert len(cd.offline_rows("NIFTY")) == 375 and ("NIFTY", D2, "offline_src") not in cd.hist


def test_recorded_minute_bars_fill_the_last_session(tmp_path):
    """3.29.2: the day's recorded 1-minute bars (real OHLCV) come before the one-price-a-minute fallback."""
    _history(tmp_path, "NIFTY", D1)
    rec = tmp_path / "recordings"
    rec.mkdir()
    ts = [_t(D2, 9, 15) + 60 * i for i in range(375)]
    pd.DataFrame({"sym": "NIFTY", "t": ts, "o": 25600.0, "h": 25610.0, "l": 25590.0, "c": 25605.0, "v": 0.0}).to_parquet(
        rec / f"upstox_{D2.isoformat()}_bars.parquet")
    cd = ChartData(_engine(tmp_path, dt.datetime.combine(D2, dt.time(21, 0), IST)))
    out = cd.offline_rows("NIFTY")
    today = [r for r in out if dt.datetime.fromtimestamp(r[0], IST).date() == D2]
    assert len(today) == 375 and today[0][1:5] == [25600.0, 25610.0, 25590.0, 25605.0]
    assert "recorded 1-minute bars" in cd.hist[("NIFTY", D2, "offline_src")]


def test_live_history_gets_yesterday_from_the_recording(tmp_path):
    """3.29.2 (3 Dec, 09:20: the chart had no 2 Dec candles): in the morning Upstox's history may stop the day before
    yesterday; the live chart adds yesterday's recorded bars."""
    D3 = D2 + dt.timedelta(days=1)
    rec = tmp_path / "recordings"
    rec.mkdir()
    ts = [_t(D2, 9, 15) + 60 * i for i in range(375)]
    pd.DataFrame({"sym": "NIFTY", "t": ts, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "v": 0.0}).to_parquet(
        rec / f"upstox_{D2.isoformat()}_bars.parquet")
    candles = [[dt.datetime.fromtimestamp(_t(D1, 9, 15) + 60 * i, IST).isoformat(), 9, 9, 9, 9, 0] for i in range(375)]

    class Rest:
        def get(self, url):
            return {"candles": [] if "intraday" in url else candles}
    e = _engine(tmp_path, dt.datetime.combine(D3, dt.time(9, 20), IST))
    e.rest, e.uni = Rest(), SimpleNamespace(underlyings={"NIFTY": SimpleNamespace(key="NSE_INDEX|Nifty 50")})
    cd = ChartData(e)
    rows = cd.history("NIFTY")
    days = sorted({dt.datetime.fromtimestamp(r[0], IST).date() for r in rows})
    assert days == [D1, D2] and rows[-1][1:5] == [1.0, 2.0, 0.5, 1.5]
    assert "recorded" in cd.hist[("NIFTY", D3, "hist_src")]
