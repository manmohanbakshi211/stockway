"""Dated Replay Lab uses only isolated ledgers and synthetic quotes in these checks."""
import datetime as dt
import json
from types import SimpleNamespace as NS

import pytest

from lab import daytype, replay_audit, replaylab
from live import books, buyer_trial, engine, session
from live.clock import IST
from live.paper import PaperBook, PaperSettings
from live.store import Store

REAL_WINDOW = REAL_BOOKS = True
DAY = "2026-12-21"
NOW = dt.datetime(2026, 12, 21, 10, 0, 20, tzinfo=IST)
A, F, GPT = "five_conviction", "selected_alerts", "gpt"


@pytest.fixture
def start(tmp_path, monkeypatch):
    for key in ("BARS", "LOG"):
        monkeypatch.setattr(daytype, key, getattr(daytype, key, None), raising=False)
    monkeypatch.setattr(daytype, "trend_now", lambda *a: None)

    def make(src, lab=False, day=DAY):
        e = engine.LiveEngine.__new__(engine.LiveEngine)
        e.source, e.data_dir = src, tmp_path
        e.store = Store(tmp_path / (src + day + str(lab) + ".db"))
        e.clock = NS(now=lambda: NOW, ts=NOW.timestamp)
        e.log, e._keep_live = print, lambda *a: None
        e.risk_for, e._zones_of = None, lambda sym: None
        e.context, e.metrics = None, {}
        if lab:
            e._lab_replay_day = day
        e._paper_start({"paper": {"capital": 500000}}, day)
        return e
    return make


def test_only_offline_lab_opts_in(start):
    assert books.replay_accounts("2026-12-18") == ()
    assert books.replay_accounts(DAY) == (A, F, GPT)
    for src in ("sim", "replay"):
        e = start(src)
        assert isinstance(e.paper, PaperBook) and not e.books.ranked
        assert set(e.books.books) == set(books.cfg()["five"]["ids"])
        assert not e._trial_grades
    with pytest.raises(ValueError):
        start("sim", True)
    e = start("replay", True)
    assert isinstance(e.paper, PaperSettings) and not e.paper.allow_entries
    assert e.display_paper() is e.books.books[A]
    assert set(e.books.books) == {A, F, GPT}
    assert e.books.ranked and e._trial_grades
    assert e.books.consider(dict(source="upstox", day=DAY, direction="up", option={"key": "X"}), {}, NOW) == {}
    assert not e.store.trades()


def test_opening_history_and_size_switch_are_point_in_time(tmp_path, start):
    facts = tmp_path / "open_facts"
    facts.mkdir()
    for d in (15, 16, 17, 18, 21, 22):
        (facts / f"upstox_2026-12-{d}.json").write_text(json.dumps(
            {"syms": {"XYZ": {"r15": 1 if d < 21 else 999, "future": 42}}}))
    replaylab.copy_openings(tmp_path, DAY, tmp_path)
    copies = list(facts.glob("replay_*.json"))
    assert len(copies) == 4 and all(json.loads(p.read_text()) == {"syms": {"XYZ": {"r15": 1}}} for p in copies)
    t0 = session.bounds(DAY)[0]
    bars = [[t0 + 60*i, 1000, 1013, 1000, 1000, 10] for i in range(15)]

    def run(src):
        e = start(src, src == "replay")
        e.charts = NS(today_bars=lambda sym: bars)
        assert e.books.opening("XYZ", NOW) == "big"
        opt = dict(key="XYZCE", side="CE", lot=100, label="XYZ call", delta=.5)
        data = dict(ta=dict(grade="A"), levels=dict(stop=998, rr=3), plan_R=dict(chand=3))
        alert = dict(id=1, day=DAY, source=src, sym="XYZ", severity=3, kind="orb", und_key="XYZ",
                     direction="up", is_index=False, option=opt, data=data)
        ts = NOW.timestamp()*1000
        state = {"XYZ": NS(ltp=1000, ltt=ts), "XYZCE": NS(ltp=20, bid=19.95, ask=20, ltt=ts)}
        assert e.books.consider(alert, state, NOW) == {A: "taken", F: "taken"}
        state["XYZ"].ltp = 996
        for name in (A, F):
            e.books.books[name].update(state, NOW + dt.timedelta(seconds=6))
        rows = e.store.trades()
        assert {r["source"] for r in rows} == {src+"#"+A, src+"#"+F}
        assert all(r["reason"] == "chart stop" and r["mode"].endswith(":big") for r in rows)
        return sorted(tuple(r[k] for k in ("mode", "lots", "entry", "exit", "reason", "net")) for r in rows)
    assert run("upstox") == run("replay")


def test_ranked_replay_waits_and_records_each_final_answer(start, monkeypatch):
    monkeypatch.setattr(buyer_trial.provotes, "compute", lambda *a, **k: {"as_retest": 1})
    t0 = session.bounds(DAY)[0]
    ts = NOW.timestamp()

    def run(src):
        e = start(src, src == "replay")
        e.charts = NS(today_bars=lambda sym: [[t0+60*i, 100, 101, 99, 100, 100] for i in range(45)])
        e.state = NS(fresh_quote=lambda key: True)
        state = {}
        for i, sym in enumerate(("OK", "STALE"), 1):
            ta = {"grade": "A", "checks": [{"id": k, "ok": True} for k in ("vwap", "trend15", "flow", "volume")]}
            a = dict(sym=sym, kind="day_high", und_key=sym, direction="up", price=100,
                     id=i, severity=3, day=DAY, source=src, ts=ts,
                     option=dict(key=sym+"C", label=sym+" CE", lot=100, side="CE"),
                     data=dict(ta=ta, levels=dict(stop=98, target=106)))
            buyer_trial.capture(e, a, NOW)
            assert a["data"]["trial_context"]["observed"] == ts
            state[sym] = NS(ltp=100, ltt=int(ts*1000))
            state[sym+"C"] = NS(ltp=50, ask=50, bid=49.9, ltt=int(ts*1000), _qt=ts+39 if i == 1 else ts)
            assert e.books.ranked.offer(a, e.charts, NOW) is None
        assert len(e.books.ranked.pending) == 2
        e.books.ranked.flush(state, NOW)
        assert not e.store.trades()
        e.books.load({"capital": 500000})
        e.books.ranked.flush(state, NOW+dt.timedelta(seconds=40))
        trade, = e.store.trades()
        assert trade["source"] == src+"#gpt" and trade["sym"] == "OK"
        rows = e.store.decisions(DAY)
        assert len(rows) == 2 and all(r["book"] == GPT and r["source"] == src for r in rows)
        assert {r["sym"]: r["why"] for r in rows} == {"OK": "taken", "STALE": "no fresh quote after alert"}
        return trade["entry_ts"], trade["entry"], trade["lots"], trade["stop"]
    assert run("upstox") == run("replay")


def test_policy_requires_the_actual_books_and_both_logs():
    names = books.replay_accounts(DAY)
    meta = dict(day=DAY, books=names, ranked=True, main=False)
    ev = {"reasons": {(1, name): "out of window" for name in names}}
    def valid(info, evidence=ev, rows=None):
        return replay_audit.account_match(DAY, names, {"account_policy": info}, ev, evidence, [], rows or [])
    assert valid(meta)
    assert not valid(dict(meta, ranked=False))
    assert not valid(dict(meta, main=True))
    assert not valid(dict(meta, books=[A, F]))
    assert not valid(meta, {"reasons": {(1, A): "taken"}})
    assert not valid(meta, rows=[{"source": "upstox#gpt"}])
    assert not valid(meta, rows=[{"source": "replay#five_index"}])


@pytest.mark.parametrize("morning,with_gpt", [(True, True), (False, True), (True, False)])
def test_dated_worker_compares_only_the_new_books(tmp_path, monkeypatch, morning, with_gpt):
    names = books.replay_accounts(DAY)
    t = dict(side="CE", sym="XYZ", dir=1, entry_ts=NOW.timestamp(), status="closed", net=7)
    live = [dict(t, source="upstox#"+bid) for bid in names]
    paper = [dict(t, source="replay#"+bid) for bid in names]
    ev = {"reasons": {(1, bid): "taken" for bid in names}}
    work = tmp_path / replaylab.DIR / "work" / DAY
    (work / "data").mkdir(parents=True)
    def worker(cmd, **kw):
        assert "--dated-accounts" in cmd
        store = Store(work/"data"/"live.db")
        a = dict(day=DAY, source="replay", ts=NOW.timestamp(), sym="XYZ", kind="orb", direction="up",
                 severity=3, title="Test", detail="", price=100, option={"key":"X"}, data={})
        a["id"] = store.add_alert(a)
        store.add_decisions(a, [(bid, "taken") for bid in names if with_gpt or bid != GPT])
        meta = dict(day=DAY, books=list(names), ranked=True, main=False)
        (work/(DAY+".json")).write_text(json.dumps(dict(status="closed", paper=paper, account_policy=meta)))
        return NS(poll=lambda: 0)
    monkeypatch.setattr(replaylab.subprocess, "Popen", worker)
    monkeypatch.setattr(replaylab, "prepare", lambda *a: dict(live_paper=live, _evidence=ev, unseen=morning))
    monkeypatch.setattr(replaylab, "day_pattern", lambda *a, **kw: {})
    monkeypatch.setattr(replay_audit, "coverage", lambda *a: {"missing": 0})
    result = replaylab.run_day(tmp_path, DAY, dict(replaylab.cfg(), keep_work=True))
    assert result["fidelity"]["pass"] == (morning and with_gpt)
    assert result["fidelity"]["matched"] == 3
    assert not result["branches"] and not result["trades"]
    summary = replaylab.build_summary(tmp_path)
    assert summary["days"] == 0 and summary["fidelity_only"][0]["day"] == DAY
    assert summary["fidelity"]["dated"]["eligible"] == int(morning and with_gpt)
