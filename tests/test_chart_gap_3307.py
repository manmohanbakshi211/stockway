"""3.30.7 (5 Dec 2026: "30th ke baad ka chart nahi hai, charts recover nahi ho rhe"): Dhan's token had expired, so the
saved daily bars ended 30 Nov; the bars after them now come from the app's own 1-minute history."""
import datetime as dt
import json

from live.clock import IST


def _min_rows(days):
    rows = []
    for d in days:
        t0 = dt.datetime.combine(d, dt.time(9, 15), IST).timestamp()
        for m in range(375):
            rows.append([t0 + 60 * m, 100.0 + m * 0.01, 100.5 + m * 0.01, 99.5, 100.2 + m * 0.01, 1.0])
    return rows


def _mtf(tmp_path, one, monkeypatch):
    from radar.config import load_config
    from live.engine import LiveEngine
    from live import mtf as M
    e = LiveEngine(load_config, tmp_path)
    e.charts.history = lambda s: []
    e.charts.offline_rows = lambda s: one
    m = M.MTF(e)
    monkeypatch.setattr(m, "_dhan", lambda: None)                 # Dhan's token expired: no answer
    monkeypatch.setattr(m, "_yahoo", lambda s, b: [])             # no network in tests
    import types
    e.clock = types.SimpleNamespace(now=lambda: dt.datetime(2026, 12, 5, 0, 13, tzinfo=IST))
    return m, M


def test_daily_bars_after_the_saved_file_come_from_the_apps_history(tmp_path, monkeypatch):
    saved = [[dt.datetime.combine(dt.date(2026, 11, d), dt.time(9, 15), IST).timestamp(), 1, 2, 0.5, 1.5, 0]
             for d in (26, 27, 30)]
    (tmp_path / "charts").mkdir()
    (tmp_path / "charts" / "BANKNIFTY_D.json").write_text(json.dumps({"at": 0, "rows": saved}))
    one = _min_rows([dt.date(2026, 11, 30), dt.date(2026, 12, 1), dt.date(2026, 12, 2), dt.date(2026, 12, 3),
                     dt.date(2026, 12, 4)])
    m, M = _mtf(tmp_path, one, monkeypatch)
    rows = m.base_rows("BANKNIFTY", "D", 400)
    days = [dt.datetime.fromtimestamp(r[0], IST).date() for r in rows]
    assert days == [dt.date(2026, 11, 26), dt.date(2026, 11, 27), dt.date(2026, 11, 30), dt.date(2026, 12, 1),
                    dt.date(2026, 12, 2), dt.date(2026, 12, 3), dt.date(2026, 12, 4)]
    assert rows[2] == saved[2]                                    # the saved 30 Nov bar is kept, not replaced
    assert rows[-1][1] == 100.0 and rows[-1][4] == 100.2 + 374 * 0.01
    assert json.loads((tmp_path / "charts" / "BANKNIFTY_D.json").read_text())["rows"] == saved   # Dhan's file untouched


def test_intraday_bars_continue_after_the_last_saved_bar(tmp_path, monkeypatch):
    t_last = dt.datetime.combine(dt.date(2026, 12, 1), dt.time(15, 10), IST).timestamp()
    (tmp_path / "charts").mkdir()
    (tmp_path / "charts" / "NIFTY_5.json").write_text(json.dumps({"at": 0, "rows": [[t_last, 1, 2, 0.5, 1.5, 0]]}))
    one = _min_rows([dt.date(2026, 12, 1), dt.date(2026, 12, 2)])
    m, M = _mtf(tmp_path, one, monkeypatch)
    rows = m.base_rows("NIFTY", 5, 5)
    ts = [r[0] for r in rows]
    assert ts[0] == t_last and ts[1] == t_last + 300 and len(ts) == len(set(ts)) and ts == sorted(ts)
    assert dt.datetime.fromtimestamp(ts[-1], IST).date() == dt.date(2026, 12, 2) and len(rows) == 1 + 3 + 75   # 15:15, 15:20, 15:25, then 2 Dec


def test_a_day_nobody_recorded_comes_from_yahoo(tmp_path, monkeypatch):
    """4 Dec: no Upstox login, nothing recorded; the app's history ends 3 Dec; on 5 Dec (Saturday) Yahoo fills 4 Dec."""
    import types
    saved = [[dt.datetime.combine(dt.date(2026, 11, 30), dt.time(9, 15), IST).timestamp(), 1, 2, 0.5, 1.5, 0]]
    (tmp_path / "charts").mkdir()
    (tmp_path / "charts" / "BANKNIFTY_D.json").write_text(json.dumps({"at": 0, "rows": saved}))
    one = _min_rows([dt.date(2026, 12, 1), dt.date(2026, 12, 2), dt.date(2026, 12, 3)])
    m, M = _mtf(tmp_path, one, monkeypatch)
    m.e.clock = types.SimpleNamespace(now=lambda: dt.datetime(2026, 12, 5, 0, 13, tzinfo=IST))
    ydays = [dt.date(2026, 12, d) for d in (2, 3, 4)]
    monkeypatch.setattr(m, "_yahoo", lambda s, b: [[M._session_start(d), 7, 8, 6, 7.5, 0] for d in ydays])
    rows = m.base_rows("BANKNIFTY", "D", 400)
    days = [dt.datetime.fromtimestamp(r[0], IST).date() for r in rows]
    assert days[-4:] == [dt.date(2026, 12, 1), dt.date(2026, 12, 2), dt.date(2026, 12, 3), dt.date(2026, 12, 4)]
    assert rows[-2][1] == 100.0 and rows[-1][1] == 7                 # the app's own 3 Dec kept; only 4 Dec from Yahoo


def test_leftover_recording_is_saved(tmp_path):
    import sqlite3
    import types
    import pandas as pd
    from live.engine import LiveEngine
    rec = tmp_path / "recordings"
    rec.mkdir()
    t = dt.datetime.combine(dt.date(2026, 12, 3), dt.time(10, 0), IST).timestamp()
    from live.record import Recorder
    r = Recorder(tmp_path, "upstox", "2026-12-03")
    r.db.execute("INSERT INTO bars VALUES (?,?,?,?,?,?,?)", ("NIFTY", t, 1, 2, 0.5, 1.5, 0))
    r.db.execute("INSERT INTO minutes (ts, key, ltp) VALUES (?,?,?)", (t, "K", 1.0))
    r.db.commit()
    r.db.close()
    Recorder(tmp_path, "upstox", "2026-12-05").db.close()            # today's: left alone
    e = types.SimpleNamespace(data_dir=tmp_path, recorder=None, log=lambda m: None)
    assert LiveEngine._finalize_leftover_recordings(e, "2026-12-05") == 1
    assert not (rec / "upstox_2026-12-03.sqlite").exists() and (rec / "upstox_2026-12-05.sqlite").exists()
    b = pd.read_parquet(rec / "upstox_2026-12-03_bars.parquet")
    assert list(b["sym"]) == ["NIFTY"] and float(b["t"].iloc[0]) == t
