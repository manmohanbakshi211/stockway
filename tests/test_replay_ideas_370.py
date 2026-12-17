"""3.70 stacks (live/stacks.py) and the AI's ideas in the Replay Lab (lab/replaylab.py)."""
import datetime as dt
import json
from pathlib import Path

import pytest

from lab import replaylab as RL
from live import stacks as S

ROOT = Path(__file__).resolve().parents[1]
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ACC = ["five_conviction", "five_zones", "five_index", "five_inplay", "five_breakout"]


def _f(**k):
    base = {"hm": "10:30", "own": -100.0, "trail": 300.0, "half": 100.0, "gap": 0.2, "dir": 1, "door": None, "delta": None,
            "regime": None, "size": None, "greek": []}
    return {**base, **k}


def test_grammar_refuses_what_it_does_not_know():
    assert not S.validate({"skip": [[["vwap", ">", 1]]]}, ACC)[0]
    assert not S.validate({"skip": [[["time", "<", "9:45"]]]}, ACC)[0]                 # HH:MM only
    assert not S.validate({"skip": [[["time", "<", "16:00"]]]}, ACC)[0]                # outside the session
    assert not S.validate({"exit": "own"}, ACC)[0]                                      # changes nothing
    assert not S.validate({"exit": "sell"}, ACC)[0]
    assert not S.validate({"trail": [[["door", "==", "up"]]]}, ACC)[0]
    assert not S.validate({"exit": "trail", "accounts": ["main"]}, ACC)[0]              # only the five
    assert not S.validate({"exit": "trail", "pattern": {"gap": ["sideways"]}}, ACC)[0]
    assert not S.validate({"skip": [[["gap_abs", ">=", 1]]] * 4}, ACC)[0]               # at most 3 groups
    assert not S.validate({"skip": [[["gap_abs", ">=", 1]] * 4]}, ACC)[0]               # at most 3 conditions
    assert not S.validate({"skip": [[["gap_abs", ">=", "nan"]]]}, ACC)[0]
    ok, why, clean = S.validate({"name": "x", "skip": [[["greek", "has", "iv_dear"]]], "exit": "trail", "junk": 1}, ACC)
    assert ok and set(clean) == {"skip", "exit", "trail", "accounts", "pattern"}       # only the grammar's keys


def test_a_stack_skips_trails_and_keeps_to_its_accounts_and_days():
    spec = S.validate({"skip": [[["gap_abs", ">=", 0.6], ["time", "<", "09:45"]]], "trail": [[["door", "==", "trend_with"]]],
                       "exit": "half", "accounts": ["five_index"], "pattern": {"size": ["big"]}}, ACC)[2]
    big = {"size": "big"}
    assert S.value(_f(gap=-0.8, hm="09:30"), "five_index", spec, big) == 0.0             # skipped: big gap, early
    assert S.value(_f(gap=-0.8, hm="09:50"), "five_index", spec, big) == 100.0           # after 09:45: the exit (half)
    assert S.value(_f(door="trend_with"), "five_index", spec, big) == 300.0              # trailed
    assert S.value(_f(door="trend_with"), "five_zones", spec, big) == -100.0             # another account: own exit
    assert S.value(_f(door="trend_with"), "five_index", spec, {"size": "small"}) == -100.0   # another kind of day
    assert S.value(_f(door="trend_with"), "five_index", spec, None) == -100.0            # day unknown: own exit
    unknown = S.validate({"skip": [[["gap_abs", ">=", 0.0]], [["door", "!=", "range"]]], "exit": "own"}, ACC)[2]
    assert S.value(_f(gap=None), "five_zones", unknown) == -100.0                         # unknown is never true
    d = S.day_value([{"acct": "five_index", "f": _f(door="trend_with")}, {"acct": "five_zones", "f": _f()}], spec, big)
    assert d == {"_all": 200, "five_index": 300, "five_zones": -100}


def test_every_written_stack_is_in_the_grammar():
    c = S.cfg()
    ids = [s["id"] for s in c["stacks"]]
    assert len(ids) == len(set(ids)) >= 5 and c["seen_through"] >= "2026-12-13"
    for s in c["stacks"]:
        ok, why, _ = S.validate(s, ACC)
        assert ok, (s["id"], why)
        assert s.get("name") and s.get("why")


def test_luck_is_exact_for_few_days_and_corrected_for_many_ways():
    one = S.luck([100, 200, 300], tests=1)
    assert one["p"] == pytest.approx(1 / 8) and one["p_adj"] == pytest.approx(1 / 8)   # only all-plus is as good
    assert S.luck([100, 200, 300], tests=10)["p_adj"] == 1.0                             # capped
    assert S.luck([100, -100], tests=1)["p"] == pytest.approx(0.75)
    big = S.luck([50] * 20, tests=2)
    assert big["days"] == 20 and big["p"] < 0.001 and S.luck([], 1) == {"days": 0}


def test_facts_are_only_what_was_known_at_the_entry():
    from live import exitshadow as XS
    day = "2026-12-14"
    ts = lambda h, m: dt.datetime(2026, 12, 14, h, m, tzinfo=IST).timestamp()
    r = {"entry_ts": ts(9, 40), "sym": "S1", "entry": 100.0}
    rd = {"read": "trend", "dir": 1, "gap_pct": 0.7}
    regwin = {"S1": [[ts(9, 45), "trending", 1]]}                                         # ends after the entry
    deltas = {"S1": [(ts(9, 30), 500.0), (ts(9, 35), -900.0)]}                           # 09:35 closes at 09:40
    f = XS._facts(r, 1, rd, ts(9, 45), deltas, regwin, {"S1": {"size": "big"}}, ts(9, 30), None, {}, {}, -50.0, 80.0,
                  2, 25, 100.0, 104.0)
    assert f["hm"] == "09:40" and f["door"] is None and f["regime"] is None and f["size"] == "big"
    assert f["delta"] == -900 and f["gap"] == 0.7 and f["greek"] is None
    from live.paper import costs
    assert f["half"] == pytest.approx(-25.0 + (104 - 100) * 25 - costs(100.0, 104.0, 25), abs=0.01)   # 1 lot booked, 1 trailed
    r2 = {**r, "entry_ts": ts(10, 0)}
    f2 = XS._facts(r2, -1, rd, ts(9, 45), deltas, regwin, {}, ts(9, 30), None, {}, {}, 10.0, 20.0, 1, 25, 100.0, 101.0)
    assert f2["door"] == "trend_against" and f2["regime"] == "against" and f2["delta"] == 900 and f2["size"] is None
    assert f2["half"] == pytest.approx(25 - costs(100.0, 101.0, 25), abs=0.01)            # one lot: trailed whole


def _day(d, unseen, key, actual, trades, size="big"):
    return {"day": d, "unseen": unseen, "pattern": {"key": key, "size": size}, "alerts": 10, "accounts": {},
            "branches": {"_all": {"trades": len(trades), "actual": actual, "all_trail": sum(t["f"]["trail"] for t in trades)}},
            "trades": trades}


def _tr(own, trail, acct="five_index", **k):
    return {"acct": acct, "sym": "S1", "f": _f(own=own, trail=trail, **k)}


def test_stacks_count_only_on_unseen_days_they_were_not_written_after():
    c = {**RL.cfg(), "min_days": 1, "min_pattern_days": 1, "luck_min_days": 2}
    days = {
        "2026-12-12": _day("2026-12-12", False, "big · up", -100, [_tr(-100, 400)]),
        "2026-12-14": _day("2026-12-14", True, "big · up", -50, [_tr(-50, 250), _tr(0, -200, acct="five_zones")]),
        "2026-12-15": _day("2026-12-15", True, "big · up", 30, [_tr(30, 130)]),
        "2026-12-16": _day("2026-12-16", True, "small · flat", 20, [_tr(20, -80)], size="small"),
    }
    written = {"id": "s_big", "name": "Big day trail", "by": "written", "seen_through": "2026-12-14",
               "spec": S.validate({"exit": "trail", "accounts": ["five_index"], "pattern": {"size": ["big"]}}, ACC)[2]}
    ai = {"id": "ai_0001", "name": "AI trail", "by": "AI", "seen": ["2026-12-12", "2026-12-14", "2026-12-15"],
          "spec": S.validate({"exit": "trail"}, ACC)[2]}
    s = RL.summarise(days, c, [written, ai])
    rows = {r["day"]: r for r in s["rows"]}
    assert rows["2026-12-15"]["by_stack"] == {"s_big": 130, "ai_0001": 130}
    assert rows["2026-12-16"]["by_stack"] == {"s_big": 20, "ai_0001": -80}              # not a big day: own exit
    assert rows["2026-12-14"]["pick"] != "s_big" and rows["2026-12-15"]["pick"] != "ai_0001"   # never on a seen day
    assert rows["2026-12-15"]["pick"] == "s_big"                       # best on 12 and 14 Dec (all trail lost on zones)
    I = {r["id"]: r for r in s["ideas"]}
    assert I["s_big"]["fair_days"] == 2 and I["s_big"]["fair"] == 150 and I["s_big"]["fair_own"] == 50
    assert I["s_big"]["insample_days"] == 2 and I["s_big"]["insample"] == 650
    assert I["ai_0001"]["fair_days"] == 1 and I["ai_0001"]["fair"] == -80 and "waiting" in I["ai_0001"]["verdict"]
    assert I["all_trail"]["fair_days"] == 3 and I["all_trail"]["by"] == "exit shadow"
    assert I["s_big"]["luck"]["days"] == 2 and I["s_big"]["verdict"].startswith("beats the own exits")
    assert s["names"]["ai_0001"] == "AI: AI trail" and s["names"]["s_big"] == "Stack: Big day trail"


class FakeAI:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def ask(self, prompt, n, task=None):
        self.calls.append((prompt, task))
        return self.answer


def _store_day(data, d, trades):
    (data / RL.DIR).mkdir(parents=True, exist_ok=True)
    (data / RL.DIR / f"{d}.json").write_text(json.dumps(_day(d, True, "big · up", -100, trades)))


def test_the_ai_sees_only_replayed_days_and_its_stacks_are_checked(tmp_path):
    _store_day(tmp_path, "2026-12-14", [_tr(-100, 300), _tr(50, -20, acct="five_zones", gap=-0.9, hm="09:20")])
    ans = json.dumps({"stacks": [
        {"name": "Late trail", "why": "gaps settle", "skip": [[["time", "<", "10:00"], ["gap_abs", ">=", 0.4]]], "exit": "trail"},
        {"name": "uses vwap", "skip": [[["vwap", ">", 1]]]},
        {"name": "same as written", "skip": [[["gap_abs", ">=", 0.6], ["time", "<", "09:45"]], [["greek_fails", ">=", 1]]],
         "exit": "trail"},
        {"name": "Late trail again", "skip": [[["time", "<", "10:00"], ["gap_abs", ">=", 0.4]]], "exit": "trail"}]})
    ai = FakeAI("Here you go: " + ans)
    q = RL.ask_ideas(tmp_path, ai, n=5, log=lambda m: None, today="2026-12-14")
    assert q == {"queued": 1, "rejected": 3} and ai.calls[0][1] == "replay_ideas"
    p = ai.calls[0][0]
    assert "2026-12-14" in p and "paper only" in p and "THE GRAMMAR" in p and "Trail, with the gap and Greek gates" in p
    st = RL.load_ideas(tmp_path)
    idea = st["ideas"][0]
    assert idea["id"] == "ai_0001" and idea["seen"] == ["2026-12-14"] and idea["spec"]["exit"] == "trail"
    assert {x["why"] for x in st["asks"][-1]["rejected"]} >= {"skip: unknown fact 'vwap'", "the same rules as a stack already tested"}
    assert RL.ask_ideas(tmp_path, ai, n=5, log=lambda m: None)["why"].startswith("no new replayed day")
    assert len(ai.calls) == 1                                                            # no second call on the same days
    _store_day(tmp_path, "2026-12-15", [_tr(20, 60)])
    ai.answer = json.dumps({"stacks": [{"name": "Breakout only", "exit": "trail", "accounts": ["five_breakout"]}]})
    assert RL.ask_ideas(tmp_path, ai, n=5, log=lambda m: None)["queued"] == 1 and len(ai.calls) == 2
    assert RL.load_ideas(tmp_path)["ideas"][-1]["id"] == "ai_0002"
    ai.answer = None
    _store_day(tmp_path, "2026-12-16", [_tr(20, 60)])
    assert RL.ask_ideas(tmp_path, ai, n=5, log=lambda m: None)["why"] == "no answer from the AI"
    assert len(RL.load_ideas(tmp_path)["asks"]) == 2                                     # asked again next night
    s = RL.build_summary(tmp_path)
    assert s["ai"]["ideas"] == 2 and any(r["id"] == "ai_0002" for r in s["ideas"])
    assert RL.ask_ideas(tmp_path, ai, n=0)["why"].startswith("switched off")


def test_no_ideas_before_a_replayed_day(tmp_path):
    ai = FakeAI("{}")
    assert RL.ask_ideas(tmp_path, ai, n=5)["why"] == "no replayed day with trades yet" and not ai.calls


def test_a_day_replayed_before_its_trades_were_kept_runs_again(tmp_path, monkeypatch):
    from live import replay as RP
    (tmp_path / RL.DIR).mkdir()
    (tmp_path / RL.DIR / "2026-12-11.json").write_text(json.dumps({"day": "2026-12-11", "branches": {}}))   # 3.69 file
    (tmp_path / RL.DIR / "2026-12-12.json").write_text(json.dumps(
        {"day": "2026-12-12", "branches": {}, "trades": [], "fidelity": {},
         "version": str(RL.cfg().get("redo_before_version") or "3.77")}))   # done: fidelity key + the current redo version (3.81: read, not fixed)
    monkeypatch.setattr(RP, "days", lambda d, today=None: [{"day": "2026-12-11"}, {"day": "2026-12-12"}])
    assert RL.pending(tmp_path, today=dt.date(2026, 12, 14)) == ["2026-12-11"]


def test_trades_are_kept_with_the_same_branches(monkeypatch):
    from live import exitshadow as XS
    got = {}

    def fake(db, data_dir, source, day, c=None, rec_source=None, with_facts=False):
        got.update(with_facts=with_facts)
        return [{"acct": "five_index", "sym": "NIFTY", "actual": -100.0, "all_trail": 300.0, "f": _f(own=-100.0, trail=300.0)},
                {"acct": "five_zones", "skipped": "x"}]
    monkeypatch.setattr(XS, "day_rows", fake)
    trades, br = RL.trades_of(Path("x.db"), "data", "2026-12-11")
    assert got["with_facts"] and len(trades) == 1 and trades[0]["f"]["trail"] == 300.0
    assert br["_all"]["actual"] == -100 and br["_all"]["all_trail"] == 300 and br["_all"]["trades"] == 1


def test_wiring_370():
    eng = (ROOT / "live" / "engine.py").read_text()
    i_ask, i_run = eng.index("_rl70.ask_ideas(self.data_dir, self.ai, log=log)"), eng.index('_p69.run("replay_lab"')
    assert i_ask < i_run                                                                 # asked before tonight's replays
    assert json.loads((ROOT / "rules" / "ai_models.json").read_text())["tasks"]["replay_ideas"] == "deep"
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    assert "Every way against the own exits" in js and "v.ideas" in js
    assert '"ai_ideas", "luck_min_days", "luck_p"' in (ROOT / "webapp" / "live_api.py").read_text()
    c = RL.cfg()
    assert c["ai_ideas"] > 0 and c["luck_min_days"] >= 3 and 0 < c["luck_p"] <= 0.1
    assert "never real orders" in (ROOT / "lab" / "replaylab.py").read_text() and "Paper only" in S.__doc__
