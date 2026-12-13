"""3.61 (Mandeep, 13 Dec 2026, 05:25: "Okay go"; claude/reels_1213.md second batch): the clustering regime read
(live/regime.py, own k-means, walk-forward on recorded days) and two more exit-shadow challengers: the delta gate (the
last closed footprint candle against the trade) and the regime trail. Shadow only."""
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from live import exitshadow as X, regime as RG
from test_shadow_360 import DAY, _five_trade_setup, _ts, _write_days

ROOT = Path(__file__).resolve().parents[1]


def test_window_facts():
    t = np.linspace(100, 101, 30)
    eff, act, chop, d = RG.window_facts(t - 0.01, t + 0.02, t - 0.02, t)
    assert eff > 0.9 and chop < 0.4 and d == 1
    z = 100 + 0.3 * np.tile([1, -1], 15)
    eff2, _, chop2, _ = RG.window_facts(z, z + 0.05, z - 0.05, z[::-1])
    assert eff2 < 0.2 and chop2 > chop
    flat = np.full(30, 100.0)
    assert RG.window_facts(flat, flat, flat, flat) is None                 # frozen: not a market state


def test_kmeans_and_names():
    rng = np.random.default_rng(0)
    blobs = [np.array([0.0, 0.0]), np.array([5.0, 5.0]), np.array([0.0, 8.0])]
    X_ = np.vstack([b + rng.normal(0, 0.3, (60, 2)) for b in blobs])
    cen, inertia = RG.kmeans(X_, 3, starts=3, seed=1)
    got = sorted(tuple(np.round(cc).astype(int)) for cc in cen)
    assert got == [(0, 0), (0, 8), (5, 5)] and inertia < 60
    raw = np.array([[0.15, -2.0, 0.5], [0.10, -2.6, 0.55], [0.35, -2.4, 0.4]])
    assert RG.name_clusters(raw) == ["choppy", "dead", "trending"]


def test_model_ignores_a_few_odd_windows():
    rng = np.random.default_rng(2)
    a = np.column_stack([rng.uniform(0.05, 0.2, 300), rng.normal(-2.3, 0.1, 300), rng.uniform(0.45, 0.6, 300)])
    b = np.column_stack([rng.uniform(0.3, 0.5, 300), rng.normal(-2.2, 0.1, 300), rng.uniform(0.3, 0.42, 300)])
    odd = np.array([[0.99, -9.0, 0.01]] * 3)
    m = RG.Model(np.vstack([a, b, odd]), {**RG.cfg(), "k": 2})            # two real groups
    assert sorted(m.names) == ["dead", "trending"] and m.label([0.4, -2.2, 0.35]) == "trending"
    assert all(c["efficiency"] < 0.9 for c in m.centres())                  # no centre pulled to the odd windows


def _rec_days(tmp_path, days):
    rec = tmp_path / "recordings"
    rec.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(5)
    for day in days:
        t915 = _ts(day, 9, 15)
        rows = []
        for sym, drift in (("UP1", 0.02), ("CH1", 0.0)):
            p = 100.0
            for i in range(375):
                p += drift + rng.normal(0, 0.05)
                rows.append((sym, t915 + 60 * i, p, p + 0.06, p - 0.06, p + rng.normal(0, 0.01), 1000.0))
        pd.DataFrame(rows, columns=["sym", "t", "o", "h", "l", "c", "v"]).to_parquet(rec / f"upstox_{day}_bars.parquet")


def test_build_is_walk_forward(tmp_path, monkeypatch):
    days = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]
    _rec_days(tmp_path, days)
    seen = []
    real = RG.Model.__init__

    def spy(self, X_raw, c):
        seen.append(len(X_raw))
        real(self, X_raw, c)
    monkeypatch.setattr(RG.Model, "__init__", spy)
    out = RG.build(tmp_path, "upstox", log=lambda m: None)
    files = sorted(f.name for f in (tmp_path / "regime").glob("*.json"))
    assert files == ["upstox_2026-12-10.json", "upstox_2026-12-11.json"]  # 3 days of training before the first read
    assert len(seen) == 2 and seen[0] < seen[1]                              # day 5 trained on 4 days, day 4 on 3
    r = json.loads((tmp_path / "regime" / "upstox_2026-12-11.json").read_text())
    up = [x for x in r if x["sym"] == "UP1"][0]
    assert up["windows"] and set(up["reads"]) == {"10:15", "11:15"} and "graded" in up["reads"]["10:15"]
    assert out["days"] == 2 and set(out["checks"]) == {"10:15", "11:15"}
    assert RG.windows_for(tmp_path, "upstox", "2026-12-11")["UP1"][0][1] in ("trending", "choppy", "dead")


def _footprint(tmp_path, sym, deltas):
    """A footprint day where each 5-minute candle from 09:15 has the given delta sign (buys or sells)."""
    from live import footprint as FP
    bk = FP.Book()
    bk.set_keys({"K_" + sym: (sym, sym)})
    t915 = _ts(DAY, 9, 15)
    for ci, dsign in enumerate(deltas):
        for m in range(5):
            minute = int(t915 + 300 * ci + 60 * m)
            bk.add("K_" + sym, minute, 106.0 + 0.01 * m, 100.0, 1 if dsign > 0 else -1)
            bk.add("K_" + sym, minute, 106.0, 10.0, -1 if dsign > 0 else 1)
    bk.save(tmp_path)


def test_delta_gate_and_regime_trail(tmp_path):
    _write_days(tmp_path)
    early, late = _five_trade_setup(tmp_path)             # CE trades at 09:20 and 10:00 on S1
    _footprint(tmp_path, "S1", [-1] * 9 + [1] * 12)        # candles to 09:59 sold, from 10:00 bought
    (tmp_path / "regime").mkdir()
    (tmp_path / "regime" / f"upstox_{DAY}.json").write_text(json.dumps(
        [{"sym": "S1", "day": DAY, "windows": [[_ts(DAY, 9, 45), "trending", 1]], "reads": {}}]))
    X.build(tmp_path, "upstox", log=lambda m: None)
    rows = {r["id"]: r for r in json.loads((tmp_path / "exit_shadow" / f"upstox_{DAY}.json").read_text())}
    e, l_ = rows[early], rows[late]
    assert e["delta_with"] == 0.0 and e["notes"]["delta_with"].startswith("skipped (delta -")   # 09:15 candle sold
    assert l_["delta_with"] == 0.0 and l_["notes"]["delta_with"].startswith("skipped (delta -")  # 09:55 candle sold
    assert e["regime_exit"] == e["actual"] and e["notes"]["regime_exit"] == "own exit (no regime read)"
    assert l_["regime_exit"] == l_["all_trail"] and l_["notes"]["regime_exit"] == "trail (trending)"


def test_delta_gate_takes_a_trade_the_flow_agrees_with(tmp_path):
    _write_days(tmp_path)
    early, late = _five_trade_setup(tmp_path)
    _footprint(tmp_path, "S1", [1] * 21)
    X.build(tmp_path, "upstox", log=lambda m: None)
    rows = {r["id"]: r for r in json.loads((tmp_path / "exit_shadow" / f"upstox_{DAY}.json").read_text())}
    assert rows[late]["delta_with"] == rows[late]["actual"] and rows[late]["notes"]["delta_with"].startswith("taken (delta +")
    assert rows[late]["notes"]["regime_exit"] == "own exit (no regime read)"


def test_rules_and_wiring():
    r = json.loads((ROOT / "rules" / "regime.json").read_text())
    x = json.loads((ROOT / "rules" / "exit_shadow.json").read_text())
    assert r["k"] == 3 and r["window_min"] == 30 and r["min_train_days"] == 3
    assert x["challengers"]["delta_with"]["kind"] == "delta" and x["challengers"]["regime_exit"]["kind"] == "regime"
    import inspect
    assert '("Regime", _rg.build)' in inspect.getsource(X.build_all)
    assert '"regime": RG.summary(dd)' in (ROOT / "webapp" / "live_api.py").read_text()
    assert "Market regime of the last half hour" in (ROOT / "webapp" / "static" / "live.js").read_text()
    from live import selfcheck
    c = [y for y in selfcheck.static_checks() if y["id"] == "exit_shadow"]
    assert c and c[0]["ok"] and "regime k=3" in c[0]["detail"]
    src = inspect.getsource(RG)
    assert "sklearn" not in src and "def kmeans" in src                      # own k-means, no library model
