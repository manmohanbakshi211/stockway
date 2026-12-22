"""Offline regression cases for the 21 December feed and tape failures."""
import datetime as dt
import queue
import threading
from types import SimpleNamespace as Obj

import pytest

from lab import dhan, dhan_token, market_limits as limits, sessionreview
from live import dhancas, dhanmain, replay, session, state, tape
from live.engine import LiveEngine

DAY = "2026-12-22"


def test_auction_rate_warning_stops_all_reconnects_including_main_and_survives_reload(tmp_path, monkeypatch):
    clock = [100000.]
    monkeypatch.setattr(limits, "time", Obj(time=lambda: clock[0]))
    path = tmp_path / "calls.json"
    monkeypatch.setattr(limits, "dhan", limits.Ledger(path))
    made = []

    def factory(url, opened, message, error):
        made.append(1)
        def run(**kwargs):
            error(None, Obj(status_code=429, resp_headers={"retry-after": "240"}))
        return Obj(run_forever=run)

    now = dt.datetime(2026, 12, 22, 15, 29, tzinfo=dhancas.IST)
    r = dhancas.CASRecorder("local", lambda: "test", tmp_path, lambda: {("NSE_EQ", 1): "A"},
                            lambda: {"start":"15:28", "end":"15:45"}, log=lambda _:None,
                            ws_factory=factory, now_fn=lambda: now)
    r._session()
    assert len(made) == 1 and limits.dhan.active()["websocket"] == 240
    monkeypatch.setattr(limits, "dhan", limits.Ledger(path))
    f = dhanmain.DhanMainFeed("local", lambda: "test", None, spawn=False)
    f.cmd_q = queue.Queue()
    f._permit(0)
    assert f.cmd_q.get()[2] is None
    assert not limits.socket_token(lambda:"test", threading.Event())
    assert "test" not in path.read_text()
    clock[0] += 241
    f._permit(1)
    assert f.cmd_q.get() == ("permit", 1, "test", 0)
    assert limits.socket_delay("test") > 0
    assert limits.socket_error("test", Exception("Handshake status 429 Too Many Requests")) == "Dhan socket HTTP 429"
    assert limits.dhan.active()["websocket"] == 240


def test_refused_and_expired_tokens_do_not_spend_a_request(tmp_path, monkeypatch):
    monkeypatch.setattr(limits, "dhan", limits.Ledger())
    monkeypatch.setattr(dhan_token, "latest", lambda: "invalid")
    monkeypatch.setattr(dhan_token, "is_dead", lambda t: t == "invalid")
    monkeypatch.setattr(dhan_token, "expiry", lambda t: 1 if t == "past" else None)
    for tok in (None, "invalid", "past"):
        assert limits.socket_delay(tok) > 0
        client = dhan.Dhan("local", tok)
        monkeypatch.setattr(client, "_wait", lambda *a: pytest.fail("spent budget"))
        with pytest.raises(PermissionError):
            client.post("/optionchain", {})
    assert limits.socket_delay("valid") == 0


def test_a_bad_event_isolated_and_a_transient_writer_error_recovers(tmp_path, monkeypatch):
    t = tape.Capture(tmp_path, DAY, print)
    owner = Obj(_tape=t, data_dir=tmp_path)
    original = t._encode
    attempts = []
    def flaky(seq, ts, kind, obj):
        attempts.append(seq)
        if len(attempts) == 1 or kind == "news":
            raise RuntimeError("content must stay private")
        return original(seq, ts, kind, obj)
    monkeypatch.setattr(t, "_encode", flaky)
    t.put("daily", {"A": {}})
    t.put("news", [])
    t.put("applied", [{"key":"A", "ltp":10}])
    t.close(True)
    assert not t.error and t.drops == t.recovered == t.ticks == 1
    assert [r[2] for r in tape.records(t.folder/"inputs.swz")] == ["daily","applied"]
    assert "incomplete" in tape.summary(owner, DAY)
    owner._tape = None
    assert "incomplete" in tape.summary(owner, DAY)
    with pytest.raises(ValueError):
        sessionreview.verify(t.folder.parent)


def test_daily_does_not_share_mutable_symbol_maps_with_iv_enrichment():
    sent = []
    sink = Obj(error=None, closing=threading.Event(), put=lambda *a:sent.append(a))
    daily = {"ABC":{"avg_vol":3}}
    tape.emit(Obj(_tape=sink), "daily", daily)
    daily["ABC"]["iv_hist"] = [10]
    daily["XYZ"] = {}
    assert sent[0][1] == {"ABC":{"avg_vol":3}}


def test_full_market_clock_replays_chain_greeks_and_iv_without_refreshing_price(tmp_path):
    day = dt.date.fromisoformat(DAY)
    start, end = map(int, session.bounds(day))
    near, nxt = day, day + dt.timedelta(days=7)
    u = Obj(near_expiry=lambda now: near, expiries=[near,nxt], key="NSE_INDEX|Nifty 50")
    def engine():
        e = LiveEngine.__new__(LiveEngine)
        e.clock = replay.ReplayClock(day)
        e.uni = Obj(underlyings={"NIFTY":u})
        e.state = state.MarketState()
        e.full_chains, e.next_chains, e.chain_cache, e.metrics, e.gex = {}, {}, {}, {}, {}
        e.rest = Obj(option_chain=lambda key, exp:[dict(strike_price=100, underlying_spot_price=None,
                        call_options={"market_data":{"oi":1}}, put_options={"market_data":{"oi":2}})])
        e.recorder = None
        return e
    live = engine()
    t = tape.Capture(tmp_path, DAY, print)
    live._tape = live.state._tape = t
    live.state.apply([{"key":"A","ltp":10}], start)
    live.chain("NIFTY")
    live._next_expiry_chain("NIFTY")
    live.state.set_greeks({"A":{"delta":.42,"iv":.3,"ltp":90}})
    for ts in range(start, end, 60):
        live.state.apply([{"key":"B","ltp":ts}],ts)
        t.put("scan", {"open":True,"ended":False},ts)
        t.put("analysis", {},ts)
    t.put("scan", {"open":False,"ended":True},end)
    t.close(True)
    sessionreview.stage(tmp_path,tmp_path/"worker",DAY)
    e = engine()
    e.data_dir = tmp_path/"worker"/"data"
    e._session_worker = True
    e.rest = None
    feed = replay.SessionFeed(Obj(day=DAY,d=day,bars={},close_ts=end),e.clock,e.uni,e._on_ticks,engine=e)
    feed.start()
    while feed.advance():
        if not feed.done:
            assert e.state.get("B").ltp == e.clock.ts()
    assert feed.scans == 375 and feed.done
    assert e.full_chains == live.full_chains and e.next_chains == live.next_chains
    i = e.state.get("A")
    assert (i.delta,i.iv,i.ltp,i.t,i.ticks) == (.42,.3,10,start,1)


def test_worker_uses_scan_time_and_never_grades_or_saves_open_gap(monkeypatch):
    from live import temperature
    from live.clock import IST
    e = LiveEngine.__new__(LiveEngine)
    e.source, e._session_worker = "replay", True
    e._every = lambda *args: True
    e.opengap_now = lambda now: dict(src="GIFT Nifty", day=DAY, at=now.strftime("%H:%M"))
    e.metrics, e.market, e.daily = {}, {}, {}
    e.state = e.context = None
    e._vix = lambda: {}
    e.log = lambda msg: pytest.fail(msg)
    now = dt.datetime(2026, 12, 22, 9, 1, tzinfo=IST)
    monkeypatch.setattr(temperature,"compute", lambda *args:dict(temp=6, heat=15, at=999))
    e._temperature_tick(now)
    assert e.temperature["at"] == now.timestamp()
    e._opengap_tick(now)
    assert e._opengap_gift["at"] == "09:01"
    e.store = Obj(put=lambda *args:pytest.fail("practice write"))
    e.gift = Obj(get=lambda: {"spot":123})
    e._opengap_tick(now.replace(hour=15, minute=20))


def test_stale_handshake_does_not_invalidate_new_login(monkeypatch):
    monkeypatch.setattr(limits, "dhan", limits.Ledger())
    invalid = []
    monkeypatch.setattr(dhan_token,"latest",lambda:"new")
    monkeypatch.setattr(dhan_token,"mark_dead",invalid.append)
    limits.socket_failure("old",807)
    limits.socket_failure("new",403)
    assert not invalid and limits.dhan.active()["websocket"] > 0
    limits.socket_failure("new",401)
    assert invalid == ["new"]
