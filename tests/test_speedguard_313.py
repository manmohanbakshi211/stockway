"""3.13: speed guard (live/speedguard.py): every live part against its budget; warnings when slow for a while, a
message when quick again; the alert pipeline and the 5-minute scan timed part by part."""
import datetime as dt
import json
import time
import types

import pytest

from live import speedguard as G


@pytest.fixture(autouse=True)
def _no_screen_calls():
    """Other tests' screen calls (webapp/perf.py) must not count here."""
    from webapp import perf
    kept = list(perf._recent)
    perf._recent.clear()
    yield
    perf._recent.clear()
    perf._recent.extend(kept)


def _engine(**status):
    e = types.SimpleNamespace(status=dict(status), feed=types.SimpleNamespace(lag_ms=200), _loop_hist=[0.2] * 50,
                              logs=[], data_dir=None)
    e.log = e.logs.append
    return e


def test_budgets_are_loaded_and_cover_the_live_path():
    c = G.cfg()
    ids = {b["id"] for b in c["budgets"]}
    assert {"feed_lag", "feed_apply", "paper_watch", "loop", "scan", "bar_to_trade", "alert_drain", "page", "screens",
            "ixflow", "footprint_save"} <= ids
    assert all(float(b["budget_ms"]) > 0 and b.get("name") for b in c["budgets"])


def test_slow_needs_three_checks_in_a_row_then_one_message_and_back_to_normal():
    e = _engine(paper_watch_ms=20)
    g = G.Guard(e)
    sent = []
    now = dt.datetime(2026, 11, 30, 10, 0)
    g.check(now, lambda k, t: sent.append((k, t)))
    assert not sent and not g.view()["slow_now"]
    e.status["paper_watch_ms"] = 400                     # over its 100 ms budget
    g.check(now, lambda k, t: sent.append((k, t)))
    g.check(now, lambda k, t: sent.append((k, t)))
    assert not sent                                      # two checks: not yet
    g.check(now, lambda k, t: sent.append((k, t)))
    assert len(sent) == 1 and sent[0][0] == "speed:paper_watch" and "Paper exit checks (every 0.25 s) 400 ms (budget 100 ms)" in sent[0][1]
    assert g.view()["slow_now"] == ["Paper exit checks (every 0.25 s)"]
    g.check(now, lambda k, t: sent.append((k, t)))      # still slow: no repeat within notify_every_min
    assert len(sent) == 1
    e.status["paper_watch_ms"] = 15
    g.check(now, lambda k, t: sent.append((k, t)))
    assert len(sent) == 2 and sent[1][1].startswith("✅") and not g.view()["slow_now"]
    row = next(r for r in g.view()["rows"] if r["id"] == "paper_watch")
    assert row["max"] == 400 and row["slow_checks"] == 4 and row["checks"] == 6


def test_readings_from_the_engine():
    e = _engine(scan_ms=6200, scan_parts={"at": time.time(), "slot": 6, "parts": [["Trend Rider", 5000], ["Strategy Lab rules", 1000]]},
                alert_drain={"at": time.time(), "n": 12, "ms": 2500, "parts": [["Test bench", 1500, 12, 400]]},
                bar_to_trade={"at": time.time(), "ms": 9100, "n": 12}, snapshot_ms=120, ixflow_ms=40.5, fp_save_ms=3000)
    e._apply_win = [0.004, 1000, 1.5]
    r = G.readings(e)
    assert r["scan"][0] == 6200 and "Trend Rider 5.0 s" in r["scan"][1]
    assert r["alert_drain"][0] == 2500 and "Test bench 1.5 s" in r["alert_drain"][1]
    assert r["bar_to_trade"][0] == 9100 and r["ixflow"][0] == 40.5 and r["footprint_save"][0] == 3000
    assert r["feed_apply"][0] == pytest.approx(4.0) and e._apply_win == [0.0, 0, 0.0]          # read and reset
    assert r["loop"][0] == pytest.approx(200) and r["feed_lag"][0] == 200
    old = _engine(scan_ms=6200, scan_parts={"at": time.time() - 3600, "parts": []})
    assert G.readings(old)["scan"][0] is None                                               # an hour-old scan is not "now"


def test_summary_line_and_save(tmp_path):
    e = _engine(paper_watch_ms=20)
    g = G.Guard(e)
    assert g.summary_line() == ""
    g.check(dt.datetime(2026, 11, 30, 10, 0))
    assert g.summary_line() == "Speed: every part within its budget today."
    e.status["snapshot_ms"] = 2000
    g.check(dt.datetime(2026, 11, 30, 10, 1))
    assert "Live page refresh 1x (max 2.0 s, budget 500 ms)" in g.summary_line()
    f = g.save(tmp_path)
    assert f.name == "2026-11-30.json" and json.loads(f.read_text())["day"] == "2026-11-30"


def test_screen_calls_recent():
    from webapp import perf
    perf._recent.clear()
    t = time.time()
    perf._recent.extend([(t, 120.0, "GET /api/live/chart"), (t, 2400.0, "GET /api/live/candles"), (t - 900, 9000.0, "GET /x")])
    old_start = perf.START
    perf.START = t - 10 * 60
    try:
        r = perf.recent(300)
    finally:
        perf.START = old_start
    assert r["n"] == 2 and r["max_ms"] == 2400 and r["slowest"] == "GET /api/live/candles"


def test_engine_times_the_alert_pipeline_and_the_scan():
    import inspect
    from live.chartdata import ChartData
    from live.engine import LiveEngine
    src = inspect.getsource(LiveEngine._emit)
    for part in ("Facts and evidence", "Trade plan and levels", "Risk check", "Multiverse verdict", "Strict test verdict",
                 "Main paper trade", "Other paper accounts", "Test bench", "Signals agree"):
        assert f'self._ep("{part}"' in src
    assert '"alert_drain"' in inspect.getsource(LiveEngine._scan_drain)
    assert '"bar_to_trade"' in inspect.getsource(LiveEngine._scan_drain)
    assert '"scan_parts"' in inspect.getsource(ChartData.scan)
    assert "_apply_win" in inspect.getsource(LiveEngine._on_ticks)
    fake = types.SimpleNamespace(_emit_prof={})
    t = LiveEngine._ep(fake, "x", time.perf_counter() - 0.01)
    LiveEngine._ep(fake, "x", t - 0.03)
    assert fake._emit_prof["x"][1] == 2 and fake._emit_prof["x"][2] >= 0.03


def test_practice_never_notifies_or_saves(tmp_path):
    from live.engine import LiveEngine
    sent = []
    g = types.SimpleNamespace(check=lambda now, notify: sent.append(notify), save=lambda d: sent.append("saved"))
    fake = types.SimpleNamespace(source="replay", health=types.SimpleNamespace(notify=lambda *a, **k: None), speed=g,
                                 data_dir=tmp_path, timers=__import__("collections").defaultdict(float), log=lambda m: None)
    fake._every = lambda name, s, clock_time=True: True
    LiveEngine._speed_check(fake, dt.datetime(2026, 11, 30, 10, 0))
    assert sent == [None]
    sent.clear()
    fake.source = "upstox"
    LiveEngine._speed_check(fake, dt.datetime(2026, 11, 30, 10, 0))
    assert callable(sent[0]) and sent[1] == "saved"


def test_nextcandle_backtest_same_result_as_before(tmp_path):
    """3.13: the backtest's pool scaling is worked out once per test day: every number the same as 3.12's code."""
    import importlib.util
    import subprocess
    import numpy as np
    from live import nextcandle as NC
    old_src = subprocess.run(["git", "show", "36841f1:live/nextcandle.py"], capture_output=True, text=True,
                             cwd=str(G.ROOT)).stdout
    f = tmp_path / "nextcandle_old.py"
    import re
    f.write_text(re.sub(r"from \.(\w)", r"from live.\1", old_src.replace("from . import", "from live import")))
    spec = importlib.util.spec_from_file_location("nextcandle_old", f)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    rng = np.random.default_rng(7)
    days = [f"2026-10-{d:02d}" for d in range(1, 31)]
    meta, X, Y = [], [], []
    for d in days:
        for k in (2, 3):
            for i in range(6):
                meta.append({"day": d, "k": k, "done": True, "atr": 1.0 + rng.random(), "o": 100.0, "h": 101.0, "l": 99.0,
                             "c": 100 + rng.normal(), "start": 0.0, "n_sub": 3, "i": i})
                X.append(rng.normal(size=len(NC.FEATURES)))
                Y.append([rng.normal(), abs(rng.normal()), abs(rng.normal()), float(rng.random() > 0.5)])
    X[0][1] = 0.0
    t = {"meta": meta, "X": np.asarray(X), "Y": np.asarray(Y)}
    a = old.backtest(t, 2, 20, 0.3, 0.6)
    b = NC.backtest(t, 2, 20, 0.3, 0.6)
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)
    assert a.get("n", 0) > 0


def test_paper_cache_patched_not_thrown_away(tmp_path):
    from live.store import Store
    st = Store(tmp_path / "live.db")
    tid = st.add_trade({"source": "upstox", "day": "2026-11-30", "sym": "ABC", "status": "open", "peak": 10.0, "last": 10.0,
                        "entry": 10.0, "label": "x"})
    first = st.trades(status="open", source="upstox")
    v = st._pver
    st.update_trade(tid, peak=12.5, last=12.0)
    assert st._pver == v                                         # values only: the cache is patched
    again = st.trades(status="open", source="upstox")
    assert again[0]["peak"] == 12.5 and again[0]["last"] == 12.0 and first[0]["peak"] == 10.0
    fresh = [dict(r) for r in st._read("SELECT * FROM paper WHERE id=?", (tid,))]
    assert fresh[0]["peak"] == again[0]["peak"]                  # the same as reading the database
    st.update_trade(tid, status="closed", exit=12.0)
    assert st._pver == v + 1 and st.trades(status="open", source="upstox") == []


def test_alerts_have_an_index_for_the_pro_v2_check(tmp_path):
    from live.store import Store
    st = Store(tmp_path / "live.db")
    plan = st.db.execute("EXPLAIN QUERY PLAN SELECT 1 FROM alerts WHERE source=? AND sym=? AND direction=? AND ts>=? "
                         "AND ts<=? AND instr(data, 'x') > 0 LIMIT 1", ("upstox", "TCS", "up", 1, 2)).fetchall()
    assert any("alerts_src_sym_ts" in str(tuple(r)) for r in plan), [tuple(r) for r in plan]
