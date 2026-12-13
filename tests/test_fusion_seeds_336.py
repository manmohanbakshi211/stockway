"""3.36: combos written before the test (rules/fusion.json "seeds"). Each names its facts and its one exit up front, is
judged once on the unseen days (Bonferroni over the seeds), and waits, not vanishes, while a fact is not recorded."""
import json
import re

import numpy as np

from lab import fusionlab as FL
from tests.test_fusionlab_335 import _world


def _c(seeds):
    c = FL.cfg()
    c.update(min_days=8, min_support=10, min_train_trades=10, min_train_days=3, pair_atoms=10, top_k=10, live_picks=20,
             seeds=seeds)
    return c


def test_written_combos_are_judged_once_on_their_own_exit(tmp_path, monkeypatch):
    _world(tmp_path, monkeypatch)
    seeds = [{"id": "pays", "name": "Volume + model", "atoms": ["m_rel_vol yes", "a_model_p yes"], "delay": 0,
              "exit": ["trail", 10, 0.55, 25, None], "why": "x"},
             {"id": "noise", "name": "Noise", "atoms": ["noise high", "type Sharp move"], "delay": 2,
              "exit": ["tsh", None, None, None, 60], "why": "y"},
             {"id": "later", "name": "Moment facts", "atoms": ["t_temp_al high", "t_end_in low"], "delay": 0,
              "exit": ["trail", 20, 0.5, 30, 120], "why": "z"},
             {"id": "off", "name": "Off", "atoms": ["m_rel_vol yes"], "on": False}]
    res = FL.run(tmp_path, log=lambda m: None, c=_c(seeds), ideas=[])
    by = {r["id"]: r for r in res["seeds"]}
    assert set(by) == {"pays", "noise", "later"}                              # "on": false is skipped
    p = by["pays"]
    assert p["status"] == "passed" and p["pass"] and p["exit"] == ["trail", 10, 0.55, 25, None] and p["delay"] == 0
    assert p["train"]["avg"] > 2 and p["test"]["avg"] > 2 and p["test"]["days"] == 4 and p["live_ready"]
    assert set(p["by_day"]) <= set(res["days"])
    n = by["noise"]
    assert not n["pass"] and n["status"] in ("failed", "not proven") and n["delay"] == 2
    w = by["later"]
    assert w["status"] == "waiting" and "t_temp_al high" in w["note"] and "combo" not in w
    assert any(pk.get("filter") == {"all": p["combo"]} for pk in res["live_picks"])
    assert FL.view(tmp_path)["seeds"][0]["id"] == "pays"


def test_flags_and_votes_get_yes_no_and_against_atoms():
    c = {"quantiles": [0.25, 0.75], "min_support": 3, "max_atoms": None}
    facts = [{"warn": -1.0, "flag": 1.0, "vote": 1.0}, {"warn": 0.0, "flag": 0.0, "vote": 0.0},
             {"warn": 0.0, "flag": 1.0, "vote": -1.0}, {"warn": -1.0, "flag": 0.0, "vote": 1.0}]
    A = {a["name"]: a for a in FL.atoms(facts, [[] for _ in facts], c)}
    assert set(A) == {"warn against", "warn no", "flag yes", "flag no", "vote yes", "vote against"}
    m = lambda n: FL.atom_mask(A[n], facts, [[] for _ in facts]).tolist()
    assert m("warn no") == [False, True, True, False] and m("warn against") == [True, False, False, True]
    assert m("flag yes") == [True, False, True, False] and m("flag no") == [False, True, False, True]
    assert m("vote against") == [False, False, True, False]
    assert FL.stem("a_model_p high (>0.62)") == "a_model_p high"
    assert FL.idea_atoms({"atoms": ["flag yes", "vote yes (x)"]}, list(A.values())) == [A["flag yes"], A["vote yes"]]


def test_the_five_written_combos_are_well_formed():
    c = FL.cfg()
    exits = [list(e) for e in c["exits"]]
    seeds = c["seeds"][:6]
    assert [s["id"] for s in seeds] == ["model_nifty", "vol_cheap", "ghanshyam_morning", "breadth_nochase", "room_to_run", "cheap_expiry_week"]
    from lab import levelplay as LP
    for s in c["seeds"][6:10]:                            # 3.44: written seeds with their own entry and an exit ladder
        assert s["id"] in ("bb_v2_ladder", "bb_v2_handoff", "rub_armed_break", "rub_armed_now") and s["why"] and s["name"]
        assert LP.valid_entry(s["entry"]) and LP.valid_exit(s["exit"]) and 1 <= len(s["atoms"]) <= 2
        assert all(re.match(r"^[a-z0-9_]+ [<>] -?[0-9.]+$", a) for a in s["atoms"])
    for s in seeds:
        assert (s["exit"] in exits or s["exit"] in [list(x) for x in c.get("level_exits") or []]) and s["delay"] in c["delays"] and s["why"] and s["name"]
        assert len(s["atoms"]) == 2 and all(a.rsplit(" ", 1)[1] in ("high", "low", "yes", "no", "against")
                                            or re.match(r"^[a-z0-9_]+ [<>] -?[0-9.]+$", a) for a in s["atoms"])
        assert not any(a.startswith("news_") for a in s["atoms"])                       # facts the live account sees
    json.dumps(seeds)
    assert np.isfinite(c["max_atoms"])


def test_transcript_votes_from_one_minute_bars():
    t0 = 1796269500.0                                    # 09:15 IST
    rows = [[t0 + 60 * i, 100 + 0.05 * i, 100.1 + 0.05 * i, 99.95 + 0.05 * i, 100.05 + 0.05 * i, 1000] for i in range(200)]
    t = t0 + 60 * 200
    up = FL.vote_facts(rows, "up", t, {"h": 101, "l": 98, "c": 99.5})
    dn = FL.vote_facts(rows, "down", t, {"h": 101, "l": 98, "c": 99.5})
    assert up["v_ema_stack_5_10"] == 1 and dn["v_ema_stack_5_10"] == -1
    assert up["v_gh_with_morning"] == 1 and dn["v_gh_with_morning"] == -1
    assert "v_gh_pause" not in up and "v_as_retest" not in up                  # need a breakout level: left out
    assert "v_as_pivot_zone" in up and up["v_as_supertrend"] == 1             # 40 closed 5-minute bars, yesterday given
    later = FL.vote_facts(rows + [[t, 500, 500, 500, 500, 1]], "up", t, None)
    assert later == FL.vote_facts(rows, "up", t, None)                        # a bar not closed at t is never used
    assert FL.vote_facts(rows[:5], "up", t) == {}


def test_written_thresholds_and_broken_quote_days(tmp_path, monkeypatch):
    import pandas as pd
    _world(tmp_path, monkeypatch)
    f = tmp_path / "recordings" / "upstox_2026-11-16_minutes.parquet"            # one day with broken quotes
    m = pd.read_parquet(f)
    m["bid"] = m["ltp"] * 0.8
    m.to_parquet(f)
    seeds = [{"id": "w", "name": "Written", "atoms": ["a_model_p > 50", "m_rel_vol yes"], "delay": 0,
              "exit": ["trail", 10, 0.55, 25, None], "why": "x"},
             {"id": "u", "name": "Unknown fact", "atoms": ["zz_fact > 1", "m_rel_vol yes"], "why": "y"}]
    c = _c(seeds)
    c["max_day_spread"] = 0.06
    res = FL.run(tmp_path, log=lambda m: None, c=c, ideas=[])
    assert [b["day"] for b in res["bad_days"]] == ["2026-11-16"] and "2026-11-16" not in res["days"]
    by = {r["id"]: r for r in res["seeds"]}
    assert by["w"]["combo"][0] == {"name": "a_model_p > 50", "fact": "a_model_p", "op": ">", "v": 50.0}
    assert by["w"]["pass"] and by["u"]["status"] == "waiting" and "zz_fact > 1" in by["u"]["note"]
    assert FL._day_spread(tmp_path, "2026-11-02", "upstox") < 0.06


def test_the_368_seeds_use_the_new_families():
    """3.68: seven seeds written before any result, on the d_ / g_ / f_ families, each with a premium exit."""
    c = FL.cfg()
    exits = [list(e) for e in c["exits"]]
    new = c["seeds"][10:]
    assert [s["id"] for s in new] == ["greek_pass", "no_early_gap", "gates_stack", "delta_with", "gates_delta",
                                      "big_open_door", "regime_with"]
    for s in new:
        assert s["exit"] in exits and s["delay"] in c["delays"] and s["why"].startswith("3.68") and 1 <= len(s["atoms"]) <= 3
        assert all(a.split(" ")[0].startswith(("d_", "g_", "f_")) and a.rsplit(" ", 1)[1] in ("high", "low", "yes", "no")
                   for a in s["atoms"])

