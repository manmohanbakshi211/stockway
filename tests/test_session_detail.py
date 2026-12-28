"""All market endpoints below are local doubles. No live login, quote, network or paper database."""
from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace as Obj

import pytest

from lab import sessionreview
from live import tape, session, session_detail as detail

DAY = "2026-12-21"


@pytest.fixture
def sink(tmp_path):
    rec = tape.Capture(tmp_path, DAY, print, dict(tape.cfg(), reserve_gib=0))
    detail.attach(rec)
    try:
        yield rec
    finally:
        rec.close()
        assert not detail.active() and not rec.error


def rows(rec):
    rec.close()
    return list(tape.records(rec.folder / "audit.swz"))


def test_success_and_retry_only_capture_approved_market_bodies(sink, monkeypatch):
    from live import upstox
    from lab import dhan
    from lab import market_limits as limits
    monkeypatch.setattr(limits, "upstox", limits.Ledger())
    api = upstox.UpstoxREST("local")
    monkeypatch.setattr(upstox.time, "sleep", lambda _: None)
    body = b'{"data": {"instrument_token":"NSE_FO|123","ltp": 100.5}}'
    responses = iter([Obj(status_code=429, content=b'{"message":"private"}'),
                      Obj(status_code=200, content=body, json=lambda: json.loads(body), raise_for_status=lambda: None)])
    monkeypatch.setattr(api.s, "get", lambda *a, **k: next(responses))
    with pytest.raises(limits.Paused, match="429"):
        api.get("/v3/market-quote/quotes")
    with pytest.raises(limits.Paused):
        api.get("/v3/market-quote/quotes")
    limits.upstox.state["pauses"]["upstox"]["until"] = 0
    assert api.get("/v3/market-quote/quotes")["ltp"] == 100.5
    d = dhan.Dhan("private", "private")
    monkeypatch.setattr(d, "_wait", lambda path: None)
    monkeypatch.setattr(d.s, "post", lambda *a, **k: Obj(status_code=200, content=body, text=body.decode(),
                                                           json=lambda: json.loads(body)))
    d.post("/optionchain", {"dhanClientId": "private"})
    saved = [x for _,_,kind,x in rows(sink) if kind == "http"]
    assert [r["status"] for r in saved] == [429, 200, 200]
    assert [detail.decode(x) for x in saved] == [None, body, body]
    assert not list(tape.records(sink.folder / "inputs.swz"))
    with pytest.raises(ValueError):
        detail.decode(dict(saved[1], size=0))


def test_credentials_routes_and_error_text_stay_out(sink):
    for name, path in [("upstox", "/v2/user/profile"), ("dhan", "/profile"), ("dhan", "/RenewToken"),
                       ("telegram", ""), ("nse", "/login")]:
        detail.response(name, Obj(status_code=200, content=b'{"name":"private"}'), path)
    for key in ("apiKey", "access_token", "dhanClientId", "password", "authorization", "Cookie", "secret"):
        detail.response("dhan", Obj(status_code=200, content=json.dumps({"nested": [{key:"private"}]}).encode()),
                        "/optionchain")
    detail.frame("kite", b'{"type":"order","data":"private"}')
    detail.frame("upstox", b"Bearer private")
    result = rows(sink)
    assert len(result) == 9 and all(x[3]["state"] == "withheld" for x in result)
    assert "private" not in str(result)


def test_context_and_depth_roundtrip(sink):
    parts = [("nse", "/api/fiidiiTradeReact", b'[{"netValue":12}]'),
             ("gift", "", b'{"last": 20100}'), ("news.rss", "", b"<rss><channel/></rss>"),
             ("world.chart", "", b'{"chart":{"result":[]}}'), ("world.calendar", "", b'[]')]
    for name, path, data in parts:
        detail.response(name, Obj(status_code=200, content=data), path)
    for name in ("index200","book200","book20","kite"):
        detail.frame(name, b"\x01\x02\x03")
    want = [p[2] for p in parts] + [b"\x01\x02\x03"]*4
    got = [detail.decode(x[3]) for x in rows(sink)]                # in market hours another test's app may still fetch a chart
    assert [x for x in got if x in want] == want


def test_native_broker_processes_preserve_decodable_frames(sink):
    from tests.test_2_71 import FakeUpstox, _wait, FP, pb
    from tests.test_dhan_main_385 import FakeDhanServer, DM
    from live import upstox
    a, b = FakeUpstox(), FakeDhanServer()
    left, right = [], []
    u = FP.ProcFeed("local", left.extend, ws_url=f"ws://127.0.0.1:{a.port}")
    d = DM.DhanMainFeed("1100", lambda: "local", right.extend, n_conn=1,
                        url_fmt=f"ws://127.0.0.1:{b.port}/?token={{token}}&clientId={{cid}}")
    u.subscribe(["NSE_FO|1"], "option_greeks")
    d.subscribe({"NSE_FO|1": ("NSE_FNO", 1, 21)})
    try:
        u.start()
        d.start()
        assert _wait(lambda: left and right)
    finally:
        u.stop()
        d.stop()
    frames = {v["source"]:detail.decode(v) for _,_,k,v in rows(sink) if k == "wire"}
    assert upstox.decode(frames["upstox"], pb)[1] == left
    assert DM.parse(frames["dhan"])[0]["ltp"] == right[0]["ltp"]


def test_full_day_checks_detect_an_invisible_greek_change(tmp_path, sink):
    from live.clock import IST
    sink.detailed = True
    detail.frame("dhan", b"\x02" + bytes(15))
    start, close = map(int, session.bounds(DAY))
    sink.pulses = [start, start+120]
    opt = {"rows":[{"strike":100, "CE":{"delta": .51}}]}
    e = Obj(_tape=sink, metrics={"A":{"spot":100,"opt":opt}}, record_view=lambda m: {"spot":m["spot"]})
    replay = Obj(_session_worker=True, metrics=e.metrics, record_view=e.record_view, _analysis_checks=[], _detail_checks=[])
    for ts in range(start, close, 60):
        now = dt.datetime.fromtimestamp(ts, IST)
        sink.put("applied", [{"key":"A","ltp":100}], ts)
        sink.put("scan", {"ended":False}, ts)
        tape.analysis(e, now)
        if ts == start+60:
            opt["rows"][0]["CE"]["delta"] = .52
        tape.analysis(replay, now)
    sink.put("scan", {"ended":True}, close)
    sink.close(True)
    result = sessionreview.compare_analysis(tmp_path, DAY, replay._analysis_checks, replay._detail_checks)
    assert result["exact"] == 375 and result["full"]["exact"] == 374
    assert result["full"]["first_difference"] == start+60
    assert sessionreview.verify(sink.folder.parent)[1]["responses"]["dhan:saved"] == 1
    work = tmp_path / "scratch"
    sessionreview.stage(tmp_path, work, DAY)
    staged = work / "data" / tape.ACTIVE / DAY / "worker"
    assert {p.name for p in staged.iterdir()} == {"inputs.swz", "pulse.json"}
    assert json.loads((staged/"pulse.json").read_text()) == sink.pulses
    (sink.folder/"pulse.json").write_text("[]")
    with pytest.raises(ValueError):
        sessionreview.verify(sink.folder.parent)
    assert not any(k in ("wire", "detail") for _,_,k,_ in tape.records(sink.folder/"inputs.swz"))


def test_batch_exact_bytes_times_and_truncation(sink):
    from tests.test_dhan_main_385 import ticker
    packets = [(1797824700+i/1000, ticker(13, 25250+i, 1797824700)) for i in range(500)]
    detail.dhan_frames(packets)
    row = rows(sink)[0][3]
    assert row["packets"] == 500
    raw = detail.decode(row)
    assert list(detail.unpack(raw)) == packets
    assert sink.responses["dhan:saved"] == 500
    with pytest.raises(ValueError):
        list(detail.unpack(raw[:-1]))


def test_fast_paper_exit_values_and_no_new_trades(tmp_path, sink):
    from tests.test_2_71 import _book, _open, Inst
    store, book, _ = _book(tmp_path)
    store._tape = sink
    tid, quotes, state, now = _open(store, book)
    target = store.trades()[0]["target"]
    book.update(state, now, fast=True)
    quotes["O1"] = Inst(target+1, target+.9, target+1.1)
    book.update(state, now, fast=True)
    book.update(state, now, fast=True)
    checks = [r[3] for r in rows(sink) if r[2] == "exit_check"]
    assert [v["reason"] for v in checks] == ["hold", "target"]
    assert checks[1]["quote"] == target+.9 and checks[1]["trade"] == tid
    assert len(store.trades()) == 1


def test_shadow_and_rejected_detector_path(sink):
    from live import engine
    now = dt.datetime.now(dt.timezone.utc)
    e = Obj(_tape=sink, _data_hold=lambda a: True, trading_open=True)
    engine.LiveEngine._emit(e, {"kind":"orb", "sym":"ABC"}, now, {})
    e.trading_open = False
    engine.LiveEngine._emit_safe(e, {"kind":"orb", "sym":"DEF"}, now, {})
    assert [row[3]["outcome"] for row in rows(sink)] == ["data hold", "market closed"]


def test_market_pulse_reproduces_irregular_live_intervals(sink):
    sink.detailed = True
    ticks = iter([True, False, True, False])
    live = Obj(_tape=sink, _every=lambda *a, **k: next(ticks))
    at = dt.datetime(2026, 12, 21, 10, 0, tzinfo=dt.timezone.utc)
    times = [at + dt.timedelta(seconds=n) for n in (0, 4.9, 6.2, 11)]
    live_calls = [tape.market_pulse(live, now) for now in times]
    worker = Obj(_session_worker=True, feed=Obj(pulse_times=set(sink.pulses)))
    assert [tape.market_pulse(worker, now) for now in times] == live_calls == [True, False, True, False]
