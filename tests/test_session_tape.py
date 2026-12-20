"""A recorded scanner day is separate from its answers. Tests use disposable local data only."""
import datetime as dt
import json
from types import SimpleNamespace
import pytest
from lab import sessionreview as sr, replaylab as lab
from live import tape, state, session, replay

DAYS = ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"]


def capture(root, day, gap=False):
    t = tape.Capture(root, day, print)
    st = state.MarketState()
    st._tape = t
    at, close = map(int, session.bounds(day))
    t.put("context", {"nse": {"fii_dii": {"net": 100}, "access_token": "private"}})
    t.put("initial_news", [])
    for i, ts in enumerate(range(at, close, 60)):
        if gap and i == 7:
            continue
        v = {"key": "NSE_EQ|AAA", "ltp": 1000.0+i, "ltt": ts*1000, "bid": 999+i, "password": "private"}
        tape.emit(st, "dhan", [v], ts)
        st.apply([v], ts)
        v["ltp"] = 0.
        t.put("scan", {"open": i != 1, "ended": False}, ts)
        t.put("analysis", {"AAA": {"spot": 1000.+i}}, ts)
    t.put("trade", {"source": "upstox#demo", "net": 15, "secret": "private"})
    t.put("scan", None, close)
    t.put("scan", None, close+60)
    t.close(True)
    assert not t.error
    return t


def test_raw_inputs_separate_and_replay_uses_actual_ticks(tmp_path):
    day = DAYS[0]
    cap = capture(tmp_path, day)
    part, meta = sr.verify(cap.folder.parent)
    assert meta["scans"] == 375 and meta["ticks"] == 375
    inputs = list(tape.records(part / "inputs.swz"))
    audit = list(tape.records(part / "audit.swz"))
    assert all(r[2] in tape.INPUT for r in inputs)
    assert "private" not in str(inputs+audit)
    assert [x[3]["net"] for x in audit if x[2] == "trade"] == [15]
    assert [x[3][0]["ltp"] for x in audit if x[2] == "dhan"][0] == 1000
    work = tmp_path / "scratch"
    sr.stage(tmp_path, work, day)
    assert not list(work.rglob("audit.swz"))
    d = dt.date.fromisoformat(day)
    rec = SimpleNamespace(d=d, day=day, bars={}, close_ts=session.bounds(day)[1])
    e = SimpleNamespace(data_dir=work/"data", state=state.MarketState(), context=SimpleNamespace(),
                        news=SimpleNamespace())
    feed = replay.SessionFeed(rec, replay.ReplayClock(d), SimpleNamespace(underlyings={}),
                              lambda rows: e.state.apply(rows, feed.clock.ts()), engine=e)
    feed.start()
    assert feed.advance() and feed.market_open and e.state.get("NSE_EQ|AAA").ltp == 1000
    assert e.context.fii_dii["net"] == 100
    assert feed.advance() and not feed.market_open and e.state.get("NSE_EQ|AAA").ltp == 1001
    while feed.advance():
        pass
    assert feed.scans == 375 and e.state.tick_count == 375 and feed.done
    missing = sr.compare_analysis(tmp_path, day, [])
    assert missing["live"] == 375 and missing["first_difference"] is not None


def test_holes_corruption_and_restart_are_never_certified(tmp_path):
    t = capture(tmp_path, DAYS[0], True)
    with pytest.raises(ValueError):
        sr.verify(t.folder.parent)
    t = capture(tmp_path, DAYS[1])
    (t.folder/"inputs.swz").write_bytes(b"bad")
    with pytest.raises(ValueError):
        sr.verify(t.folder.parent)
    t = capture(tmp_path, DAYS[2])
    (t.folder.parent/"999-incomplete").mkdir()
    with pytest.raises(ValueError):
        sr.verify(t.folder.parent)


def test_research_uses_four_days_without_counting_a_day_twice(tmp_path, monkeypatch):
    for day in DAYS:
        capture(tmp_path, day)
    calls = []
    def replay_day(root, day, c, *args):
        assert c["session_worker"] and c["scan_replay"]
        calls.append(day)
        return dict(scan_steps=375, unseen=True, fidelity={"pass": False, "directional_alerts": {"exact": 0}},
                    live_paper=[], session_setups={})
    monkeypatch.setattr(lab, "run_day", replay_day)
    now = dt.datetime(2026, 12, 26, 19, tzinfo=lab.IST)
    for _ in range(2):
        sr.run(tmp_path, now, dt.datetime(2099, 1, 1, tzinfo=lab.IST), lambda: False, print)
    assert calls == DAYS[::-1]
    assert json.loads((tmp_path/sr.LEARNING/"latest.json").read_text())["window"] == DAYS
    assert len(list((tmp_path/tape.ACTIVE).iterdir())) == 3
    dest = tmp_path/tape.READY/DAYS[0]
    part, info = sr.verify(dest)
    assert info["ticks"] == 375 and (dest/"review.json").exists()
    assert sr.verify_export(dest) >= 4
    assert all(tape.digest(dest/k) == v for k,v in json.loads((dest/"checksums.json").read_text()).items())
    assert len(list((tmp_path/sr.LEARNING).glob("*/*.json"))) == 4
    (dest/"review.json").write_text("{}")
    with pytest.raises(ValueError):
        sr.verify_export(dest)


def test_reserve_failure_and_practice_isolation(tmp_path):
    t = tape.Capture(tmp_path, DAYS[0], print, dict(tape.cfg(), reserve_gib=10**10))
    t.close(True)
    assert t.error and not (t.folder/"manifest.json").exists()
    for src in ("replay", "sim"):
        e = SimpleNamespace(source=src)
        tape.start(e, DAYS[0], {})
        assert not hasattr(e, "_tape")


def test_summary_excludes_void_and_main():
    r = dict(source="upstox#test", kind="orb", net=7., reason="stop")
    summary = sr.summarize([r, dict(r, net=-3.), dict(r, source="upstox"), dict(r, status="void")])
    assert summary["test/orb"] == dict(trades=2, wins=1, losses=1, worst=-3., net=4., exits={"stop": 2})


def test_shadow_hooks_capture_router_analysis_and_paper(tmp_path):
    from live.store import Store
    from live.feeds import FeedRouter
    from live.engine import LiveEngine
    day = DAYS[0]
    now = dt.datetime(2026, 12, 21, 9, 16, tzinfo=lab.IST)
    db = Store(tmp_path/"sandbox.db")
    st = state.MarketState()
    router = FeedRouter(SimpleNamespace(connected=True), lambda rows: st.apply(rows, now.timestamp()))
    e = SimpleNamespace(store=db, state=st, feed=router, data_dir=tmp_path, clock=SimpleNamespace(now=lambda: now),
                        source="upstox", world=SimpleNamespace(rows={"a": {"last": 11}}),
                        gift=SimpleNamespace(row={"spot": 20}), log=print, context=SimpleNamespace(fii_dii={"net": 5}),
                        news=SimpleNamespace(items=[]), metrics={}, record_view=LiveEngine.record_view)
    tape.start(e, day, dict(paper={"capital":500000}, api_key="private"))
    router._tape = e._tape
    router._on_primary([{"key":"AAA", "ltp":123}])
    tape.capture_scan(e, now)
    tape.analysis(e, now)
    trade = db.add_trade(dict(source="upstox#test", day=day, sym="AAA", entry=10.1, lots=1))
    db.update_trade(trade, net=13., status="closed")
    e._tape.close()
    rows = list(tape.records(e._tape.folder/"inputs.swz"))
    answers = list(tape.records(e._tape.folder/"audit.swz"))
    assert {r[2] for r in rows} >= {"context","applied","scan"}
    assert {r[2] for r in answers} >= {"upstox","analysis","trade","change","health"}
    assert "private" not in str(rows+answers)
    assert st.get("AAA").ltp == 123


def test_queue_budget_marks_incomplete_instead_of_blocking(tmp_path):
    t = tape.Capture(tmp_path, DAYS[0], print, dict(tape.cfg(), queue_units=1))
    t.put("applied", [{"key":"a"}, {"key":"b"}])
    t.close(True)
    assert t.drops == 1 and not json.loads((t.folder/"manifest.json").read_text())["usable"]


def test_rolling_summary_keeps_live_and_replay_evidence_apart():
    live = sr.summarize([dict(source="upstox#demo", net=17, kind="orb")])
    reports = {day: dict(live=live, fidelity={"pass": False}) for day in DAYS}
    reports[DAYS[0]]["fidelity"]["pass"] = True
    data = sr.rolling(DAYS, reports)
    assert data["replay_passed"] == [DAYS[0]] and data["replay_unverified"] == DAYS[1:]
    assert data["live_setups"]["demo/orb"]["net"] == 68



def test_offline_guard_uses_market_seconds_for_check_and_age():
    from live.dataguard import DataGuard
    at, _ = session.bounds(DAYS[0])
    clock = replay.ReplayClock(dt.date.fromisoformat(DAYS[0]), 30)
    st = state.MarketState()
    st.apply([dict(key="AAA", ltp=100)], at)
    e = SimpleNamespace(clock=clock, state=st, source="replay", _session_worker=True)
    guard = DataGuard(e)
    guard.check()
    assert guard.last_run == at and guard.fresh("AAA", 5)
    clock.set(at+30)
    guard.check()
    assert guard.last_run == at+30 and not guard.fresh("AAA", 5)


def test_exact_fill_includes_size_and_exit():
    r = dict(source="upstox#A", lots=5, exit=10., entry=9., opt_key="X")
    twin = dict(r, source="replay#A")
    assert sr.compare_fills([r], [twin])["exact"] == 1
    for bad in (dict(twin, lots=6), dict(twin, exit=11.), dict(twin, opt_key="Y")):
        assert sr.compare_fills([r], [bad])["exact"] == 0
