"""3.38: entries and exits at each kind of chart level, and the AI's entry / exit scenarios (checked against a fixed
grammar, shown the training days only, tested like every written way)."""
import json

import numpy as np

from lab import fusionlab as FL, levelplay as LP, multiverse as MV
from tests.test_levelplay_337 import _world

PREV = {"AAA": {"h": 101.5, "l": 99.2, "c": 100.4}}


def test_levels_of_every_kind_at_the_signal():
    D, bars, W = _world()
    U = LP.prepare(D, bars, PREV, W)
    lk = {k: v[0] for k, v in U["lk"].items()}
    assert set(lk) == set(LP.LEVEL_KINDS)
    assert list(lk["prev_day"]) == [101.5, 99.2, 100.4]
    assert abs(lk["pivot"][0] - (101.5 + 99.2 + 100.4) / 3) < 1e-9 and abs(lk["pivot"][1] - (2 * lk["pivot"][0] - 99.2)) < 1e-9
    assert list(lk["round"]) == [95, 100, 105, 110] and lk["swing"][0] < 99.1
    assert lk["orb"][0] > lk["orb"][1] and lk["day"][0] >= 100.8


def test_entries_at_a_level():
    D, bars, W = _world()
    U = LP.prepare(D, bars, PREV, W)
    st = D["strikes"]["atm"]
    go = lambda en: LP.entry_index(en, U, st["ask"], st["entry"][:, 0], D["j_end"])[0][0]
    assert 1 <= go(["level", "day", "break", 0, 30]) <= 3          # the day's high just above: a close beyond it
    assert go(["level", "prev_day", "break", 0, 30]) == -1         # yesterday's high is 3 ATR away: not "near"
    assert go(["level", "vwap", "bounce", 0.15, 30]) == -1         # a straight run never comes back to VWAP


def test_exits_at_a_level():
    D, bars, W = _world()
    U = LP.prepare(D, bars, PREV, W)
    e = np.array([0])
    te = lambda ex: LP.level_exit_index(ex, U, e, D["j_end"], MV.M)[0]
    assert te(["swing", "lvl:prev_day", None, None]) == 26           # 101.5 reached ~10:56
    assert te(["lvl:pivot", "lvl:pivot", None, None]) == 27          # R1 101.53, just after
    assert te(["lvl:round", "lvl:round", None, None]) == 85          # 105 never; the 100 stop on the 11:55 close
    from lab.rules import costs
    c = {"delays": [0], "entries": [["now"]], "exits": [["tsh", None, None, None, 60]],
         "level_exits": [["swing", "lvl:prev_day", None, None]]}
    X, V = LP.ways_matrix(D, LP.ways(c), U, costs("2026-11-18"))
    assert V.all() and X[0, 1] > 5                                   # sold at yesterday's high: a clear gain


def test_the_grammar_refuses_anything_else():
    assert LP.valid_entry(["level", "pivot", "bounce", 0.1, 30]) and LP.valid_entry(["trail", 5, 15])
    for bad in (["level", "moon", "bounce", 0.1, 30], ["level", "pivot", "sideways", 0.1, 30], ["late", 99], ["now", 1],
                "now", [], ["import os"]):
        assert not LP.valid_entry(bad)
    assert LP.valid_exit(["lvl:pivot", "lvl:pivot", None, None]) == "level"
    assert LP.valid_exit(["tsh", 30, None, 20, 60]) == "prem" and LP.valid_exit(["trail", 20, 0.5, 30, None]) == "prem"
    for bad in (["lvl:moon", None, None, None], [None, None, None, None], ["tsh", 30, 1, 20, 60], ["x"], None,
                ["swing", "next", "chand:9", None]):
        assert LP.valid_exit(bad) is None


def test_ai_scenarios_join_the_ways_and_are_marked():
    c = FL.cfg()
    ideas = [{"entry": ["level", "vwap", "break", 0, 20], "exit": ["lvl:vwap", "lvl:pivot", None, 90], "why": "a"},
             {"entry": ["level", "moon", "break", 0, 20], "why": "refused"},
             {"exit": ["tsh", 40, None, 15, 45], "why": "b"},
             {"atoms": ["x yes", "y yes"], "why": "a combo, not a scenario"}]
    c2 = FL.with_ai_ways(c, ideas)
    assert c2["ai_entries"] == [["level", "vwap", "break", 0, 20]]
    assert ["tsh", 40, None, 15, 45] in c2["exits"] and ["lvl:vwap", "lvl:pivot", None, 90] in c2["level_exits"]
    ws = LP.ways(c2)
    nl = len(c.get("ladder_exits") or [])                    # 3.44: the exit ladders are ways too
    assert len(ws) == (len(c["entries"]) + 1) * (len(c["exits"]) + len(c["level_exits"]) + nl + 2)
    assert sum(w["ai"] for w in ws) == len(ws) - len(c["entries"]) * (len(c["exits"]) + len(c["level_exits"]) + nl)
    assert LP.max_wait(c2) >= 31
    many = [{"entry": ["late", k]} for k in range(1, 11)]
    assert len(FL.with_ai_ways({**c, "ai_ways": 3}, many)["ai_entries"]) == 3


def test_the_ai_sees_training_days_only_and_bad_scenarios_are_dropped(tmp_path):
    view = {"ok": True, "top": [], "atom_names": ["a_model_p high"],
            "ways_table": {"ways": [{"entry": ["now"], "exit": ["tsh", 20, None, 20, 60]}],
                           "every signal": [{"train": -1.5, "test": 777.7}]}}
    (tmp_path / "fusion.json").write_text(json.dumps(view))
    seen = {}

    class AI:
        def ask(self, prompt, n, task=None):
            seen["p"] = prompt
            return json.dumps({"ideas": [], "scenarios": [
                {"entry": ["level", "orb", "break", 0, 20], "exit": ["swing", "lvl:prev_day", None, None], "why": "ok"},
                {"entry": ["level", "orb", "break", 0, 20], "exit": ["rm", "-rf", None, None], "why": "bad exit"},
                {"why": "nothing"}]})
    r = FL.ask_ideas(tmp_path, AI())
    assert r["queued"] == 1 and "777.7" not in seen["p"] and "-1.5" in seen["p"] and "Grammar" in seen["p"]
    kept = FL.load_ideas(tmp_path)
    assert kept[0]["entry"] == ["level", "orb", "break", 0, 20] and kept[0]["scenario"]


def test_the_entry_spread_is_a_research_fact_and_no_day_is_dropped_by_default():
    c = FL.cfg()
    assert c.get("max_day_spread") is None                           # 3.39: 23 Nov 2026 was a real sell-off, kept
    assert not FL.live_ready({"all": [{"fact": "q_spread", "op": "<", "v": 1.0}]})
    assert FL._families([{"name": "q_spread low", "fact": "q_spread", "op": "<", "v": 1}])["option quote (q_)"] == 1
