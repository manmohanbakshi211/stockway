"""3.64 judging (claude/fit_audit_1213.md items 1-2): the money grade next to "+20% first", the conviction model's
money challenger (shadow), and the one yardstick (live/yardstick.py)."""
import json
from pathlib import Path

import numpy as np

from live import learn, yardstick as YS
from live.record import money_of, scorecard

ROOT = Path(__file__).resolve().parents[1]


def test_money_grade_of_one_alert():
    assert money_of({"result": "hit", "o60": -5.0}) == 20.0           # +20% came first: +20 whatever came after
    assert money_of({"result": "miss", "o60": 30.0}) == -20.0
    assert money_of({"result": "flat", "o60": 4.5}) == 4.5
    assert money_of({"result": "hit", "o60": None, "o15": None}) is None   # no option: no money grade


class _St:
    """The scorecard reads outcomes through live.record.outcomes(store, ...): a tiny stand-in store."""


def test_scorecard_shows_all_graded_rates_and_money(monkeypatch):
    rows = [{"kind": "orb", "is_index": 0, "severity": 2, "result": r, "o15": 1.0, "o60": o, "r15": 0.1}
            for r, o in (("hit", 3.0), ("hit", -2.0), ("miss", 1.0), ("flat", 6.0), ("flat", -4.0))]
    monkeypatch.setattr("live.record.outcomes", lambda store, source, cols=None: rows)
    sc = scorecard(_St(), "upstox")[("orb", 0)]
    assert sc["hit_rate"] == 67                                         # 2 of 3 decided (old measure, unchanged)
    assert sc["worked_pct"] == 40 and sc["failed_pct"] == 20            # out of all 5 graded
    assert sc["money"] == round((20 + 20 - 20 + 6 - 4) / 5, 2) and sc["money_n"] == 5


def _bench(tmp_path):
    import sqlite3
    from live.bench import SQL
    c = sqlite3.connect(tmp_path / "bench.db")
    c.executescript(SQL)
    rows = [("2026-12-11", 1.0, "orb", "K1", 100.0, 0), ("2026-12-11", 2.0, "orb", "K1", 900.0, 0),   # same option: once
            ("2026-12-11", 3.0, "orb", "K2", -300.0, 0), ("2026-12-11", 4.0, "orb", "K3", 50.0, 1),
            ("2026-12-11", 5.0, "vwap_cross", "K4", -80.0, 0)]
    for day, ts, kind, key, net, ix in rows:
        c.execute("INSERT INTO bench_trades(ts, day, source, sym, kind, style, key1, net, exit_ts, is_index) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?)", (ts, day, "upstox", "S", kind, "buy", key, net, ts + 60, ix))
    c.execute("INSERT INTO bench_trades(ts, day, source, sym, kind, style, key1, net, exit_ts, is_index) "
              "VALUES (6, '2026-12-11', 'upstox', 'S', 'orb', 'sell', 'K9', 999, 70, 0)")          # another style: out
    c.commit()
    c.close()
    (tmp_path / "strict.json").write_text(json.dumps({"passing": ["orb||buy"], "setups": [
        {"setup": "orb||buy"}, {"setup": "vwap_cross||buy"}]}))


def test_yardstick_one_copy_a_day_with_the_strict_verdict(tmp_path):
    _bench(tmp_path)
    y = YS.by_kind(tmp_path, "upstox", {**YS.cfg(), "ttl": 0})
    assert y["orb"]["n"] == 3 and y["orb"]["net_sum"] == -150 and y["orb"]["verdict"] == "pass"
    assert y["orb|0"]["n"] == 2 and y["orb|1"]["n"] == 1
    assert y["vwap_cross"]["verdict"] == "fail" and y["_all"]["n"] == 4
    assert "one copy of each option a day" in YS.note()


def test_money_challenger_is_recorded_not_used(tmp_path):
    from tests.test_conviction import _alert, _rows
    r = learn.Ranker(tmp_path, "t")
    info = r.train(_rows(6, 120))
    mb = info.get("money_board")
    assert mb and mb["hold_n"] > 0 and {"money", "worked", "n"} <= set(mb["champion"]) and mb["winner"] in ("champion", "money model")
    assert (tmp_path / "ranker2_money_t.joblib").exists()
    f = learn.features(_alert(), {"chg_pct": 2.5}, [], None, 120, {})
    pm = r.predict_money(f)
    assert pm is not None and 0 <= pm <= 1
    assert r.predict(f) == learn.Ranker(tmp_path, "t").predict(f)          # the live chance is still the champion's


def test_rules_and_wiring():
    j = json.loads((ROOT / "rules" / "yardstick.json").read_text())
    assert j["on"] and j["style"] == "buy" and j["money_demote"]["min_n"] >= 1
    eng = (ROOT / "live" / "engine.py").read_text()
    assert "self.ranker.predict_money(feats)" in eng and '"model_money_p"' in eng and "_ys.by_kind(self.data_dir, src)" in eng
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    assert "function ysCell" in js and "money_board" in js and "money rule:" in js
