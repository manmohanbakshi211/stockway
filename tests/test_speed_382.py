"""3.82 (Mandeep: "kahi bhi kuch slow na chale live mein"; the speed files of 14-17 Dec: screens 1.9-2.6 s at their
slowest, 60-75 slow checks a day, while the same calls take 3-150 ms alone): the async screens (timeframes, Fortune,
candles, MindGame, market read, footprint, lens) now make their JSON in the worker thread, the Fortune chart's
next-candle view runs there too and reads on the screens' reader (not the writer's lock), and a screen call still
running after 1 s gets a look at what every thread is doing, kept with the slow call and saved in the day's speed file.
Same bytes as before; nothing the user sees or trades changes."""
import datetime as dt
import inspect
import math
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from live import speedguard as G
from webapp import live_api as LA
from webapp import perf

ROOT = Path(__file__).resolve().parents[1]


def _client(fn):
    app = FastAPI()

    @app.get("/x")
    async def x():
        return await LA._run_json(fn)
    return TestClient(app, raise_server_exceptions=False)


def test_async_screens_make_the_same_bytes_in_the_worker_thread():
    seen = {}
    payload = {"f": 0.1 + 0.2, "nan": math.nan, "d": dt.date(2026, 12, 18), "t": (1, 2.123456789), 5: "five",
               "u": "₹ ok", "nested": [{"a": None, "b": True}]}

    def fn():
        seen["thread"] = threading.current_thread().name
        return dict(payload)
    got = _client(fn).get("/x")
    old = JSONResponse(jsonable_encoder(LA.clean(payload))).body          # what `return clean(...)` gave before
    assert got.content == old and got.headers["content-type"] == "application/json"
    assert seen["thread"] != threading.main_thread().name


def test_an_error_inside_still_answers_as_before():
    def nf():
        raise HTTPException(404, "No price history for this symbol yet")
    r = _client(nf).get("/x")
    assert r.status_code == 404 and r.json()["detail"].startswith("No price history")

    def odd():
        return {"s": {1, 2}}                                                # plain JSON can't take a set: FastAPI's way
    assert _client(odd).get("/x").json() == {"s": [1, 2]}


def test_the_async_screens_use_it_and_fortune_reads_off_the_loop():
    for fn in ("live_footprint", "live_fortune", "live_mtf", "live_market_read", "live_mind", "live_candles",
               "live_mtf_overlay", "live_lens", "live_lens_market"):
        body = inspect.getsource(getattr(LA, fn))
        assert "_run_json(" in body and "clean(await _run_blocking" not in body, fn
    fo = inspect.getsource(LA.live_fortune)
    assert fo.index("def work()") < fo.index("next_candle().view")         # the next-candle view runs in the worker
    from live import candlecast, nextcandle
    for f in (nextcandle.NextCandle.live_stats, nextcandle.NextCandle.recent, nextcandle.NextCandle.graded):
        s = inspect.getsource(f)
        assert "_read_rows(self.e.store, " in s and "store.lock" not in s
    assert "_read_rows(self.e.store, q, args)" in inspect.getsource(candlecast)
    for mod in (nextcandle, candlecast):                                    # the reader when the store has one
        seen = []
        st = type("S", (), {"_read": lambda self, q, a=(): seen.append(q) or [(1,)]})()
        assert mod._read_rows(st, "SELECT 1") == [(1,)] and seen == ["SELECT 1"]


def test_the_reader_gives_the_same_rows_as_the_writer(tmp_path):
    from live.store import Store
    s = Store(tmp_path / "live.db")
    with s.lock:
        s.db.execute("CREATE TABLE IF NOT EXISTS nc (start REAL, k INTEGER, pred TEXT)")
        s.db.executemany("INSERT INTO nc VALUES (?,?,?)", [(1.0, 1, '{"a":1}'), (2.0, 2, '{"a":2}')])
        s.db.commit()
        w = [tuple(r) for r in s.db.execute("SELECT start, k, pred FROM nc ORDER BY start DESC").fetchall()]
    r = s._read("SELECT start, k, pred FROM nc ORDER BY start DESC")
    assert [tuple(x) for x in r] == w
    (a, b, c), = [x for x in r if x[1] == 2]                                 # unpacks like the writer's rows
    assert (a, b) == (2.0, 2)


@pytest.fixture
def clean_perf():
    kept = list(perf._slow)
    perf._slow.clear()
    perf._inflight.clear()
    yield
    perf._slow.clear()
    perf._slow.extend(kept)
    perf._inflight.clear()


def test_a_call_past_one_second_gets_a_look_at_every_thread(clean_perf):
    c = {**perf.LOOK_DEFAULTS, "after_ms": 1000, "every_ms": 500, "max_looks": 2}
    tok = perf.begin("GET", "/api/live/paper")
    quick = perf.begin("GET", "/api/live/snapshot")
    assert perf.begin("POST", "/api/live/paper/open") is None and perf.begin("GET", "/static/x.js") is None
    stop = threading.Event()

    def busy():                                                             # a thread doing app work while the call waits
        while not stop.is_set():
            sum(range(2000))
    th = threading.Thread(target=busy, name="engine-test", daemon=True)
    th.start()
    try:
        perf._inflight[tok]["t0"] -= 1.2                                     # this call has run 1.2 s
        assert perf.look_once(c) == 1                                       # the quick one is not looked at
        assert perf.look_once(c) == 0                                       # not again before every_ms
        perf._inflight[tok]["last"] -= 0.6
        assert perf.look_once(c) == 1
        perf._inflight[tok]["last"] -= 0.6
        assert perf.look_once(c) == 0                                       # max_looks
    finally:
        stop.set()
    look = perf.end(tok)
    perf.end(quick)
    assert len(look["looks"]) == 2 and look["with"] == 0
    lk = look["looks"][0]
    assert lk["at_ms"] >= 1000 and lk["calls"] == 2 and lk["busy"] >= 1
    assert all(isinstance(x, str) and ":" in x for x in lk["threads"])      # names and lines only
    perf.record("GET", "/api/live/paper", "book=five_index", 2400, 200, look)
    perf.record("GET", "/api/live/snapshot", "", 30, 200, None)
    sc = perf.slow_calls()
    assert len(sc) == 1 and sc[0]["path"] == "/api/live/paper?book=five_index" and sc[0]["looks"] == look["looks"]
    assert perf.slow_calls(time.time() + 10) == []


def test_the_day_file_keeps_the_slow_calls_with_their_looks(clean_perf, tmp_path, monkeypatch):
    import types
    monkeypatch.setattr(perf, "START", time.time() - 1000)                  # not "just after start"
    e = types.SimpleNamespace(status={}, feed=types.SimpleNamespace(lag_ms=200), _loop_hist=[0.2] * 50, logs=[],
                              data_dir=None)
    e.log = e.logs.append
    g = G.Guard(e)
    from live.clock import IST
    now = dt.datetime.now(IST)
    g.check(now)
    perf.record("GET", "/api/live/mtf/NIFTY", "", 2100, 200, {"with": 3, "looks": [{"at_ms": 1004, "busy": 2, "calls": 4,
                                                                                    "threads": ["scan: live/x.py:f:1"]}]})
    v = g.view()
    assert v["slow_calls"] and v["slow_calls"][0]["path"] == "/api/live/mtf/NIFTY"
    assert v["slow_calls"][0]["looks"][0]["threads"] == ["scan: live/x.py:f:1"]
    f = g.save(tmp_path)
    if f is not None:
        import json
        assert json.loads(f.read_text())["slow_calls"][0]["ms"] == 2100


def test_the_rules_file_turns_it_on():
    c = perf.look_cfg()
    assert c["on"] is True and c["after_ms"] == 1000 and c["max_looks"] >= 1
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    assert "busyAt(x)" in js
