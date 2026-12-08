"""3.44 The exit ladder (lab/ladder.py), rub-off facts (lab/rubboff.py) and the 5-year cache's ways fingerprint."""
import datetime as dt
import json

import numpy as np

from lab import fusionlab as FL, ladder as LD, levelplay as LP, multiverse as MV, rubboff as RB
from live.clock import IST

G = [[15, 0.6], [25, 0.75], [45, 0.85]]


def _paths(n=300, L=200, seed=1):
    rng = np.random.default_rng(seed)
    st = rng.normal(0, 2.5, (n, L))
    st[:, 0] = 0
    return np.cumsum(st, axis=1).astype(np.float32), rng.integers(30, L - 1, n)


def test_the_control_ladder_is_the_premium_trail_exactly():
    R, j = _paths()
    a = MV.outcomes(R, j, [("trail", 10, 0.55, 25, None)])[:, 0]
    te, th = LD.exit_index(["ladder", 25, [[10, 0.55]], None, []], R, j)
    g, half = LD.gross(R, te, th)
    assert np.allclose(a, g) and not half.any()
    c = FL.cfg()
    assert c["ladder_exits"][0] == ["ladder", 25, [[10, 0.55]], None, []] and ["trail", 10, 0.55, 25, None] in c["exits"]


def test_the_grammar():
    assert LP.valid_exit(["ladder", 25, G, None, []]) == "ladder"
    assert LP.valid_exit(["ladder", None, [[20, 0.5]], 90, ["climax:2.2", "div:0.9", "chart:swing", "nomove:20",
                                                             "half:25", "persist:2"]]) == "ladder"
    for bad in (["ladder", 25, [[25, 0.6], [15, 0.7]], None, []],      # starts must rise
                ["ladder", 25, [], None, []], ["ladder", 25, G, None, ["moon:1"]], ["ladder", 25, G, None, ["climax:9"]],
                ["ladder", 25, G, None, ["chart:moon"]], ["ladder", 25, G, None, ["half:25", "half:30"]],
                ["ladder", 80, G, None, []], ["ladder", 25, [[15, 1.2]], None, []], ["ladder", 25, G, None, "x"]):
        assert LP.valid_exit(bad) is None
    w = LD.words(["ladder", 30, [[15, 0.6], [40, 0.82]], None, ["chart:swing", "nomove:20", "half:25"]])
    assert "keep 60%" in w and "chart stop" in w and "half sold at +25%" in w and "until 15:15" in w
    assert all(LP.valid_exit(x) == "ladder" for x in FL.cfg()["ladder_exits"])


def _one(path):
    R = np.array([path], np.float32)
    return R, np.array([len(path) - 1])


def test_the_ladder_gives_back_less_as_the_gain_grows():
    up = list(np.linspace(0, 60, 31)) + list(np.linspace(60, 0, 31))   # to +60%, then all the way back
    R, j = _one(up)
    te, _ = LD.exit_index(["ladder", 25, G, None, []], R, j)
    assert 50 <= R[0, te[0]] <= 52                                     # out near 85% of +60
    te2, _ = LD.exit_index(["ladder", 25, [[10, 0.55]], None, []], R, j)
    assert R[0, te2[0]] < R[0, te[0]]                                   # the flat trail gives back more


def test_climax_jump_lifts_the_floor():
    p = [0.0] + [0.5 * k for k in range(1, 21)]                          # +0.5% a minute to +10%
    p += [24.0, 23.0, 18.0, 16.0, 14.0, 12.0]                           # a +14% jump in one minute, then it fades
    R, j = _one(p)
    te, _ = LD.exit_index(["ladder", 25, G, None, ["climax:2.2"]], R, j)
    assert te[0] == 24 and R[0, 24] == 16                               # floor = 10 + 14/2 = 17, broken at 16
    te0, _ = LD.exit_index(["ladder", 25, G, None, []], R, j)
    assert te0[0] == 25                                                 # the ladder alone: 60% of 24 = 14.4, at 14
    te_p, _ = LD.exit_index(["ladder", 25, G, None, ["climax:2.2", "persist:2"]], R, j)
    assert te_p[0] == 25                                                # two minutes below the floor


def test_divergence_tightens_the_keep():
    opt = [0, 10, 20, 30, 40, 38, 37, 36, 35, 34, 33, 20]
    ah = [100, 101, 102, 103, 104, 104.5, 104.6, 104.7, 104.8, 104.9, 105, 103]
    R, j = _one(opt)
    chart = {"AH": np.array([ah], float), "AC": np.array([ah], float), "atr": np.array([1.0]),
             "chart_te": np.array([len(opt) - 1])}
    te, _ = LD.exit_index(["ladder", 25, G, None, ["div:0.9"]], R, j, chart)
    assert te[0] == 7                                                   # 36 <= 0.9 x 40 once the chart went on alone
    te0, _ = LD.exit_index(["ladder", 25, G, None, []], R, j, chart)
    assert te0[0] == 11                                                 # 75% of 40 = 30 only at the last minute


def test_half_and_the_extra_order():
    p = [0, 10, 26, 40, 20, 5]
    R, j = _one(p)
    te, th = LD.exit_index(["ladder", 25, G, None, ["half:25"]], R, j)
    g, half = LD.gross(R, te, th)
    assert th[0] == 2 and half[0] and abs(g[0] - 0.5 * (26 + R[0, te[0]])) < 1e-6
    from lab.rules import costs
    assert LD.extra_order_pct(np.array([10000.0]), costs("2026-12-08"))[0] > 0


def test_nomove_and_the_chart_hand_off():
    opt = [0, -2, -3, -4, -5, -6, -6, -7, -8, -9, -10, -12]
    ah = [100.0] * 12
    R, j = _one(opt)
    chart = {"AH": np.array([ah]), "AC": np.array([ah]), "atr": np.array([1.0]), "chart_te": np.array([11])}
    te, _ = LD.exit_index(["ladder", 25, G, None, ["nomove:5"]], R, j, chart)
    assert te[0] == 5
    moved = {**chart, "AH": np.array([[100.0] + [100.5] * 11])}
    te, _ = LD.exit_index(["ladder", 25, G, None, ["nomove:5"]], R, j, moved)
    assert te[0] == 11                                                  # the chart went 0.5 ATR our way: kept
    opt2 = [0, 5, 10, 16, 20, 22, 21, 20, 19, 18, 17, 16]
    R2, j2 = _one(opt2)
    early = {**chart, "chart_te": np.array([2])}
    te, _ = LD.exit_index(["ladder", 25, G, None, ["chart:swing"]], R2, j2, early)
    assert te[0] == 2                                                   # chart stop before +15%: out
    late = {**chart, "chart_te": np.array([6])}
    te, _ = LD.exit_index(["ladder", 25, G, None, ["chart:swing"]], R2, j2, late)
    assert te[0] == 11                                                  # after +15% the option's ladder decides


def test_ladders_are_ways_in_the_lab_and_the_ai_can_propose_them():
    from tests.test_levelplay_337 import _world
    from lab.rules import costs
    D, bars, W = _world()
    U = LP.prepare(D, bars, {}, W)
    c = {"delays": [0], "entries": [["now"]], "exits": [["trail", 10, 0.55, 25, None]], "level_exits": [],
         "ladder_exits": [["ladder", 25, [[10, 0.55]], None, []], ["ladder", 30, [[15, 0.6]], None, ["chart:sigbar", "div:0.9"]]]}
    ws = LP.ways(c)
    assert [w["exit_kind"] for w in ws] == ["prem", "ladder", "ladder"] and not ws[1]["live"]
    X, V = LP.ways_matrix(D, ws, U, costs("2026-11-18"))
    assert V.all() and abs(X[0, 0] - X[0, 1]) < 1e-4                  # the control equals the trail on a real path
    X2, V2 = LP.ways_matrix(D, ws, None, costs("2026-11-18"))
    assert V2[0, 1] and not V2[0, 2]                                    # no chart: a chart ladder did not trade
    c2 = FL.with_ai_ways(FL.cfg(), [{"exit": ["ladder", 20, [[12, 0.6]], None, ["half:30"]], "why": "x"}])
    assert ["ladder", 20, [[12, 0.6]], None, ["half:30"]] in c2["ladder_exits"]
    assert "Exit ladders" in FL._scenario_prompt({"ways_table": {}}, FL.cfg())


def _bars(day0, path):
    return np.array([[day0 + 60 * m, p, p + 0.01, p - 0.01, p, 1000.0] for m, p in enumerate(path)])


def test_rub_off_facts():
    day0 = dt.datetime(2026, 12, 2, 9, 15, tzinfo=IST).timestamp()
    c = {"lead_min": 1.5, "sector_min": 0.7, "own_lo": 0.2, "own_hi": 0.8, "lookback_min": 45,
         "clusters": {"psu": {"leaders": ["LEAD"], "followers": ["F1", "F2", "F3"]}}}
    up = lambda pct: list(np.linspace(100, 100 * (1 + pct / 100), 60))
    bars = {"LEAD": _bars(day0, up(2.0)), "F1": _bars(day0, up(0.5)), "F2": _bars(day0, up(1.2)),
            "F3": _bars(day0, up(1.0)), "OTHER": _bars(day0, up(3.0))}
    prev = {s: {"c": 100.0} for s in bars}
    d = RB.Day(bars, prev, c)
    t = day0 + 60 * 60
    f = d.facts("F1", t, 1.0)
    assert f["rub_armed"] == 1.0 and abs(f["rub_lead"] - 2.0) < 0.05 and abs(f["rub_own"] - 0.5) < 0.05
    assert abs(f["rub_lag"] - 1.5) < 0.1 and f["rub_follower"] == 1.0 and f["rub_sector"] >= 1.0 and "rub_lead45" in f
    assert d.facts("F1", t, -1.0)["rub_armed"] == 0.0                   # for a put the sector went the wrong way
    assert d.facts("F2", t, 1.0)["rub_armed"] == 0.0                    # already moved 1.2%: not lagging
    lf = d.facts("LEAD", t, 1.0)
    assert lf["rub_follower"] == 0.0 and lf["rub_armed"] == 0.0 and "rub_lead" not in lf
    assert d.facts("OTHER", t, 1.0) == {}                               # not in a cluster
    early = d.facts("F1", day0 + 30, 1.0)
    assert early == {}                                                  # no closed bar yet
    real = RB.cfg()
    mem = RB.membership(real)
    assert mem["SBIN"] == ("psu_banks", "leader") and mem["PNB"] == ("psu_banks", "follower")
    assert len(mem) == sum(len(x["leaders"]) + len(x["followers"]) for x in real["clusters"].values())   # one place each
    assert FL.live_ready({"all": [{"fact": "rub_armed"}]}) is False


def test_the_5y_cache_is_read_again_when_the_ways_change(tmp_path):
    from lab import fusion5y as F5
    from tests.test_fusion5y_341 import _world, _c
    _world(tmp_path, n_days=14)
    c = _c()
    c["ladder_exits"] = []
    r = F5.extract(tmp_path, c, log=lambda m: None)
    assert r["made"] == r["files"] == 2 and not F5.needs_reading(tmp_path, c)
    c2 = dict(c, ladder_exits=[["ladder", 25, G, None, ["climax:2.2"]]])
    assert F5.ways_key(c2) != F5.ways_key(c) and F5.needs_reading(tmp_path, c2)
    assert len(F5.load_all(tmp_path, c2)) == 0                          # old-ways files are not judged
    r2 = F5.extract(tmp_path, c2, log=lambda m: None)
    assert r2["made"] == 2 and not F5.needs_reading(tmp_path, c2)
    d = F5.load_all(tmp_path, c2)
    E = len(LP.ways(c2))
    assert f"X{E - 1}" in d.columns and len(d)
    stopped = F5.run(tmp_path, log=lambda m: None, should_stop=lambda: True, c=dict(c2, ladder_exits=[]))
    assert stopped["ok"] is False and not (tmp_path / "fusion5y.json").exists()


def test_selfcheck_counts_the_ladders():
    import inspect
    from live import selfcheck, engine
    assert "ladder_exits" in inspect.getsource(selfcheck)
    assert "_f5.needs_reading(self.data_dir)" in inspect.getsource(engine.LiveEngine)
