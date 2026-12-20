"""Offline checks. No brokerage login, socket or real request is used."""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as Obj

import pytest

from lab import market_limits as limits, dhan, dhan_budget, upstox_hist
from live import upstox


@pytest.fixture
def clock(tmp_path, monkeypatch):
    now = [1_800_000_000.]
    def sleep(seconds):
        now[0] += seconds
    monkeypatch.setattr(limits, "time", Obj(time=lambda: now[0], sleep=sleep))
    monkeypatch.setattr(limits, "dhan", limits.Ledger(tmp_path / "dhan_calls.json"))
    monkeypatch.setattr(limits, "upstox", limits.Ledger(tmp_path / "upstox_calls.json"))
    return now


def test_dhan_old_counter_daily_reserve_and_rollover(clock, monkeypatch):
    path = limits.dhan.path
    path.write_text(json.dumps({limits.today(): 91999}))
    dhan_budget.spend(background=True)
    with pytest.raises(limits.Paused):
        dhan_budget.spend(background=True)
    dhan_budget.spend(6000)
    with pytest.raises(limits.Paused):
        dhan_budget.spend()
    assert json.loads(path.read_text())[limits.today()] == 98000
    monkeypatch.setattr(limits, "today", lambda: "2100-01-01")
    dhan_budget.spend()
    assert dhan_budget.used() == 1


def test_processes_share_the_last_daily_slot(tmp_path):
    path = tmp_path / "dhan_calls.json"
    path.write_text(json.dumps({limits.today(): 97999}))
    probe = """
from lab import market_limits as ml
import sys
ml.setup(sys.argv[1])
try:
    ml.reserve_dhan('/charts/intraday', False)
except ml.Paused:
    sys.exit(3)
"""
    workers = [subprocess.Popen([sys.executable, "-c", probe, str(path)], cwd=Path(__file__).resolve().parents[1])
               for _ in range(4)]
    assert sorted(w.wait(timeout=15) for w in workers) == [0, 3, 3, 3]


def test_chain_and_quote_timing_survives_restart(clock, monkeypatch):
    times = []
    for i in range(12):
        if i == 4:
            monkeypatch.setattr(limits, "dhan", limits.Ledger(limits.dhan.path))
        dhan_budget.spend(path="/optionchain")
        times.append(clock[0])
    assert min(b - a for a, b in zip(times, times[1:])) >= 14
    assert max(sum(t <= x < t + 120 for x in times) for t in times) <= 9
    dhan_budget.spend(path="/marketfeed/quote")
    at = clock[0]
    dhan_budget.spend(path="/charts/intraday")
    assert clock[0] - at >= 1 / 4.6
    dhan_budget.spend(path="/marketfeed/ltp")
    assert clock[0] - at >= 1.1


@pytest.mark.parametrize("status,payload", [(429, {}), (200, {"data": {"805": "Too many requests"}}),
                                            (400, {"errorCode": "DH-904"})])
def test_busy_no_retries_shared_pause_and_recovery(clock, monkeypatch, status, payload):
    monkeypatch.setattr(dhan_budget, "wait", lambda **kw: None)
    a, b = [dhan.Dhan("test", "test") for _ in range(2)]
    calls = []
    def request(*args, **kw):
        calls.append(args[0])
        return Obj(status_code=status, headers={"Retry-After": "360"}, json=lambda: payload)
    a.s.post = b.s.post = request
    for c in (a, b):
        with pytest.raises(dhan.DhanError) as ex:
            c.post("/optionchain", {})
        assert ex.value.status == 429
    assert len(calls) == 1 and dhan_budget.used() == 1
    assert limits.dhan.active()["chain"] == 360
    dhan_budget.spend(path="/marketfeed/quote")
    clock[0] += 361
    dhan_budget.spend(path="/optionchain")
    assert not limits.dhan.active()


def test_dhan_size_and_bad_counter_never_send(clock):
    client = dhan.Dhan("test", "test")
    client.s.post = lambda *a, **kw: pytest.fail("unexpected network call")
    with pytest.raises(dhan.DhanError):
        client.post("/marketfeed/quote", {"a": list(range(800)), "b": list(range(201))})
    limits.dhan.path.write_text("corrupt")
    with pytest.raises(ValueError):
        client.post("/charts/intraday", {})
    assert limits.dhan.path.read_text() == "corrupt"


def test_upstox_windows_shared_even_across_restarts(clock, monkeypatch):
    a = upstox.UpstoxREST("test")
    b = upstox.UpstoxREST("test")
    h = upstox_hist.UpstoxHistory("test")
    assert a.limiter is b.limiter
    for _ in range(15):
        a.limiter.wait()
    for _ in range(10):
        h.lim.wait()
    at = clock[0]
    monkeypatch.setattr(limits, "upstox", limits.Ledger(limits.upstox.path))
    b.limiter.wait()
    assert clock[0] - at >= 1
    for n, window in ((180, 60), (850, 1800)):
        limits.upstox.path.write_text(json.dumps({"live": [clock[0]] * n}))
        at = clock[0]
        b.limiter.wait()
        assert clock[0] - at >= window


def test_upstox_history_warning_stops_live_retry(clock, monkeypatch):
    a = upstox.UpstoxREST("test")
    h = upstox_hist.UpstoxHistory("test")
    calls = []
    def get(*args, **kwargs):
        calls.append(args[0])
        return Obj(status_code=429, headers={"Retry-After": "300"})
    h.s.get = a.s.get = get
    with pytest.raises(limits.Paused):
        h.get("/v3/historical-candle/test")
    monkeypatch.setattr(limits, "upstox", limits.Ledger(limits.upstox.path))
    with pytest.raises(limits.Paused):
        a.get("/v2/option/chain")
    assert len(calls) == 1


def test_mixed_mode_limit_before_any_send():
    from live.feedproc import ProcFeed
    for client in (ProcFeed, upstox.UpstoxFeed):
        f = client("test", lambda rows: None)
        for mode, cap in limits.MODES.items():
            keys = [mode + str(i) for i in range(cap)]
            f.subscribe(keys, mode)
            f.subscribe(keys[:1], mode)
            with pytest.raises(limits.Paused):
                f.subscribe(["extra"], mode)
            assert f.subs[mode] == set(keys)


def test_rotation_drops_before_adding_and_keeps_pins():
    from tests.test_red_fixes_390 import _budget_engine
    e, _ = _budget_engine(dt.date(2026, 12, 21), {"PIN"})
    e.source = "upstox"
    current = {"PIN", *(str(i) for i in range(59))}
    e.opt_subs = current.copy()
    def subscribe(keys, mode):
        current.update(keys)
        assert len(current) <= 60
    e.feed = Obj(subscribe=subscribe, unsubscribe=current.difference_update)
    e._recenter()
    assert "PIN" in current and current == e.opt_subs
    current.update(str(i) for i in range(60 - len(current)))
    e.opt_subs = current.copy()
    e._keep_live("PAPER")
    assert {"PIN", "PAPER"} <= current == e.opt_subs


def test_dhan_requested_mapped_and_received_are_distinct():
    from live.feeds import FeedRouter
    r = FeedRouter(Obj(subs={"full": {"A", "B"}}), lambda rows: None,
                   dhan=Obj(subs={"A": (), "C": ()}))
    r.dhan_extra = {"C"}
    import time
    r.d_px = {"A": (90, time.time()), "C": (100, 1), "old": (11, 1)}
    coverage = r.dhan_coverage()
    assert (coverage["requested"], coverage["mapped"], coverage["received"], coverage["recent"]) == (3, 2, 2, 1)


def test_dhan_capacity_never_counts_rejected_keys(monkeypatch):
    from live import dhanmain
    log = []
    monkeypatch.setattr(dhanmain.errlog, "note", lambda source, text: log.append((source, text)))
    f = dhanmain.DhanMainFeed("test", lambda: None, None, n_conn=1, cap=1)
    f.subscribe({"A": ("NSE_EQ", 1, 21), "B": ("NSE_EQ", 2, 21)})
    assert set(f.subs) == {"A"} and len(log) == 1 and "capacity" in log[0][1]
    f.unsubscribe(["A"])
    f.subscribe({"B": ("NSE_EQ", 2, 21)})
    assert set(f.subs) == {"B"}


def test_failed_quote_seed_rechecks_live_tick(tmp_path):
    from live.dhanrecord import DhanRecord
    state = {}
    calls = []
    def post(path, body, tries):
        calls.append(body)
        raise dhan.DhanError("busy", status=429)
    rec = DhanRecord(Obj(state=state), Obj(post=post), tmp_path)
    rec.want_seed(["NSE_FO|1", "NSE_FO|2"])
    with pytest.raises(dhan.DhanError):
        rec.seed_once()
    state["NSE_FO|1"] = Obj(ltp=10)
    with pytest.raises(dhan.DhanError):
        rec.seed_once()
    assert calls == [{"NSE_FNO": [1, 2]}, {"NSE_FNO": [2]}]
