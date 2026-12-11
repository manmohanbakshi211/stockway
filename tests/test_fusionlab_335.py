"""3.35: Fusion Lab (lab/fusionlab.py). A synthetic set of recorded days where one fact really pays: the engine must
find it on the training days, confirm it on the later days, keep the four fact families, and make it a live pick."""
import datetime as dt
import json
import sqlite3

import numpy as np
import pandas as pd
import pytest

from lab import fusionlab as FL, multiverse as MV
from live.clock import IST

DAYS = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-09", "2026-11-11", "2026-11-12",
        "2026-11-13", "2026-11-16"]


def _world(tmp_path, monkeypatch):
    monkeypatch.setattr(MV, "MIN_REC_BYTES", 0)
    rng = np.random.default_rng(5)
    (tmp_path / "recordings").mkdir()
    con = sqlite3.connect(tmp_path / "bench.db")
    con.execute("CREATE TABLE bench_signals (sig TEXT, source TEXT, day TEXT, ts REAL, sym TEXT, kind TEXT, variant TEXT, "
                "direction TEXT, ctx TEXT, tag TEXT)")
    con.execute("CREATE TABLE bench_trades (sig TEXT, source TEXT, day TEXT, style TEXT, key1 TEXT, entry REAL, lot INTEGER)")
    lv = sqlite3.connect(tmp_path / "live.db")
    lv.execute("CREATE TABLE alerts (id INTEGER, ts REAL, day TEXT, source TEXT, sym TEXT, kind TEXT, direction TEXT, data TEXT)")
    for day in DAYS:
        t0 = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(10, 0), IST).timestamp()
        mins, mets = [], []
        for i in range(40):
            sym, sig, key = f"S{i}", f"{day}-{i}", f"K{day}{i}"
            good = i % 2 == 0                               # the fact that pays: nifty_al high
            ts = t0 + i * 120
            con.execute("INSERT INTO bench_signals VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (sig, "upstox", day, ts, sym, "sharp_move", "", "up",
                         json.dumps({"nifty_al": 0.9 if good else -0.9, "noise": float(rng.normal())}), json.dumps({"sev": 2})))
            con.execute("INSERT INTO bench_trades VALUES (?,?,?,?,?,?,?)", (sig, "upstox", day, "buy", key, 10.0, 100))
            lv.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?,?,?)", (i, ts, day, "upstox", sym, "sharp_move", "up",
                                                                       json.dumps({"model_p": 60 if good else 30})))
            for m in range(0, 330):
                px = 10.0 * (1 + (0.004 if good else -0.004) * m / 10) + float(rng.normal(0, 0.02))
                mins.append({"ts": ts + m * 60, "key": key, "ltp": px, "bid": px - 0.05, "ask": px + 0.05})
            mets.append({"ts": ts - 30, "sym": sym, "data": json.dumps({"rel_vol": 2.0 if good else 0.5, "chg_pct": 0.5,
                                                                        "vs_vwap_pct": 0.2})})
        pd.DataFrame(mins).to_parquet(tmp_path / "recordings" / f"upstox_{day}_minutes.parquet")
        pd.DataFrame(mets).to_parquet(tmp_path / "recordings" / f"upstox_{day}_metrics.parquet")
        pd.DataFrame([{"ts": t0 - 600, "title": "S0 bags order worth Rs 500 crore", "syms": json.dumps(["S0"])}]).to_parquet(
            tmp_path / "recordings" / f"upstox_{day}_news.parquet")
    con.commit(); lv.commit(); con.close(); lv.close()


def test_finds_the_fact_that_pays_and_judges_it_on_unseen_days(tmp_path, monkeypatch):
    _world(tmp_path, monkeypatch)
    c = FL.cfg()
    c.update(min_days=8, min_support=10, min_train_trades=10, min_train_days=3, pair_atoms=10, top_k=10)
    res = FL.run(tmp_path, log=lambda m: None, c=c, ideas=[{"atoms": ["nifty_al high (>0.9)", "a_model_p high (>60)"], "why": "x"}])
    assert res["ok"] and res["signals"] == 400 and len(res["test_days"]) == 4
    fam = res["families"]
    assert fam["signal facts"] >= 1 and fam["market / chart (m_)"] >= 1 and fam["alert reads (a_)"] >= 1
    top = res["top"][0]
    assert any(a.get("fact") in ("nifty_al", "m_rel_vol", "a_model_p") and a["op"] == ">" for a in top["combo"])
    assert top["train"]["avg"] > 2 and top["test"]["avg"] > 2 and top["pass"]
    assert res["passes"] >= 1 and res["live_picks"] and res["live_picks"][0]["filter"]["all"]
    assert set(top["by_day"]) <= set(DAYS)
    assert FL.view(tmp_path)["ok"] and FL.runs(tmp_path)[-1]["combos"] == res["combos"]


def test_live_matching_and_fact_families():
    f = FL.metric_facts({"S1": {"rel_vol": 3.0, "vs_vwap_pct": -0.4, "ret_15m": 0.5}, "NIFTY": {"vs_vwap_pct": 0.2}}, "S1", "down")
    assert f["m_rel_vol"] == 3.0 and f["m_vs_vwap_pct_al"] == pytest.approx(0.4) and f["m_nifty_vs_vwap_pct_al"] == -0.2
    a = FL.alert_facts({"model_p": 55, "levels": {"rr": 2.5}, "peers": {"agree": 4, "of": 5}, "strict": {"x": 1},
                        "pro": {"votes": {"x_vwap_band": {"v": -1}, "x_pause": 1}}})
    assert a["a_model_p"] == 55 and a["a_peers_agree"] == 0.8 and a["a_strict"] == 1.0
    assert a["a_vote_vwap_band"] == -1 and a["a_vote_pause"] == 1
    fd = {"all": [{"fact": "a_model_p", "op": ">", "v": 50}, {"kind": "sharp_move"}]}
    assert FL.matches(fd, ["sharp_move"], a) and not FL.matches(fd, ["orb"], a)
    assert not FL.matches({"all": [{"fact": "m_rel_vol", "op": ">", "v": 1}]}, ["x"], {})
    assert FL.live_ready(fd) and not FL.live_ready({"all": [{"fact": "news_n", "op": ">", "v": 0}]})
    assert FL.idea_atoms({"atoms": ["a", "zz"]}, [{"name": "a"}]) is None


def test_too_few_days_is_said_plainly(tmp_path):
    r = FL.run(tmp_path, log=lambda m: None, days=["2026-11-02"])
    assert r["ok"] is False and "recorded days" in r["why"]


def test_moment_record_round_trip(tmp_path):
    import pandas as pd
    from live import moments as M
    t = dt.datetime(2026, 12, 4, 11, 0, tzinfo=IST).timestamp()
    df = pd.DataFrame([{"ts": t - 60, "sym": "_MARKET", "temp": 40, "heat": 70, "em_x": 1.2},
                       {"ts": t - 60, "sym": "AAA", "act": 0.5, "hi_in": 0.8, "lo_in": 0.2, "inplay": 3}])
    f = M.facts_at(df, "AAA", t, "down")
    assert f == {"t_temp_al": -40.0, "t_heat": 70.0, "t_em_x": 1.2, "t_act": 0.5, "t_end_in": 0.2, "t_inplay": 1.0}
    assert M.facts_at(df, "AAA", t + 3600, "up") == {}                       # older than 10 minutes: nothing


def test_fusion_account_reads_the_lab_passes(tmp_path):
    from live import books as BK
    from live.store import Store
    (tmp_path / "fusion.json").write_text(json.dumps({"ok": True, "live_picks": [{"filter": {"all": [{"kind": "orb"}]}, "exit": ["tsh", 20, None, 20, 60]}]}))
    bs = BK.Books("upstox", Store(tmp_path / "t.db"), {"capital": 500000, "kinds": ["orb"]}, None, log=lambda m: None, data_dir=tmp_path)
    assert bs.mv_picks("fusion")[0]["filter"]["all"][0]["kind"] == "orb"
    spec = json.loads(open("rules/paper_books.json").read())["books"]["fusion_pick"]
    assert spec["pick"]["multiverse"] == "fusion" and (spec["on"] or "3.52" in spec.get("retired_by", ""))   # 3.52: off, kept
    from lab import proc
    assert "fusion" in proc.JOBS
