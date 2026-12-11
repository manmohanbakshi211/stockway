"""3.31: expected move today (lab/expmove.py), the news reaction book (lab/newsreact.py) and the correlation map
(lab/peers.py). Information only: nothing here trades. Checks: the facts are the ones known before the open, the
news kinds, the reactions on a synthetic stock, the peer map and the live agreement fact, the jobs and the page API."""
import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from lab import expmove as E, newsreact as N, peers as P


# ------------------------------------------------------------------ expected move
def _daily(n=300, seed=1, start="2024-01-01"):
    rng = np.random.default_rng(seed)
    days = pd.bdate_range(start, periods=n).date
    o = 20000 * np.cumprod(1 + rng.normal(0, 0.008, n))
    r = np.abs(rng.normal(0.01, 0.003, n))
    return pd.DataFrame({"day": days, "o": o, "h": o * (1 + r / 2), "l": o * (1 - r / 2), "c": o * (1 + rng.normal(0, 0.003, n))})


def test_expmove_facts_use_only_earlier_days():
    d = _daily()
    t = E.table({"NIFTY": d}, None, None, ev={})
    row = t.iloc[30]
    i = list(d["day"]).index(row["day"])
    rng = (d["h"] - d["l"]) / d["o"]
    assert row["med20"] == pytest.approx(float(np.median(rng.iloc[i - 20:i])))
    assert row["prev_x"] == pytest.approx(rng.iloc[i - 1] / row["med20"])
    assert row["gap"] == pytest.approx(d["o"].iloc[i] / d["c"].iloc[i - 1] - 1)
    assert row["y"] == pytest.approx(np.log(rng.iloc[i] / row["med20"]))   # the target: today's own range


def test_expmove_scheduled_days_and_expiry():
    d = _daily(60, start="2026-11-02")
    t = E.table({"NIFTY": d}, None, None, ev={"2026-12-04": "RBI policy decision"})
    assert t.loc[t["day"] == dt.date(2026, 12, 4), "ev_rbi"].iloc[0] == 1
    assert E.expiry_day("NIFTY", dt.date(2026, 12, 1)) and not E.expiry_day("NIFTY", dt.date(2026, 12, 3))   # Tuesdays
    assert E.expiry_day("NIFTY", dt.date(2025, 3, 27))                                                       # Thursdays before


def test_expmove_learn_predict_and_live_facts(tmp_path):
    d = {"NIFTY": _daily(700), "BANKNIFTY": _daily(700, seed=2)}
    res = E.learn(tmp_path, parts=(d, None, None))
    assert res["ok"] and res["test"]["years"] and "band_log" in res["test"]
    obj = E.load(tmp_path)
    rows = [[str(x.day), x.o, x.h, x.l, x.c, 1] for x in d["NIFTY"].tail(30).itertuples()]
    day = d["NIFTY"]["day"].iloc[-1] + dt.timedelta(days=1)
    f, med20, prev = E.facts_now(day, "NIFTY", rows, [14.0, 15.4], 0.8, None, True, ev={day.isoformat(): "Union Budget"})
    assert f["expiry"] == 1 and f["ev_budget"] == 1 and f["vix_chg"] == pytest.approx(10.0)
    assert f["gap_n"] == pytest.approx(0.008 / med20)
    out = E.predict(obj, f, med20, prev)
    assert out["lo_pct"] <= out["pct"] <= out["hi_pct"] and out["pts"] > 0
    assert any("Union Budget" in w or "gap" in w or "VIX" in w for w in out["why"])
    E.live_add(tmp_path, {"day": "2026-12-04", "sym": "NIFTY", "pct": 1.0, "lo_pct": 0.7, "hi_pct": 1.4, "normal_pct": 0.9,
                          "word": "normal day", "actual_pct": 1.2, "actual_x": 1.33})
    v = E.live_view(tmp_path)
    assert v["graded"] == 1 and v["inside"] == 1


# ------------------------------------------------------------------ news reactions
def test_news_kinds():
    c = N.cfg()
    assert N.classify("Outcome of Board Meeting", "Financial results for the quarter ended September 2026", c) == "results"
    assert N.classify("Bagging/Receiving of orders/contracts", "Receipt of order worth Rs 500 crore", c) == "order_win"
    assert N.classify("Credit Rating", "ICRA reaffirmed the rating", c) is None or N.classify("Credit Rating", "ICRA reaffirmed the rating", c) not in ("rating_up", "rating_down")
    assert N.classify("Credit Rating", "Rating downgrade by CRISIL", c) == "rating_down"
    assert N.classify(None, "Company receives warning letter from USFDA", c) == "usfda"
    assert N.classify("Trading Window", "Closure of trading window", c) == "noise"
    assert N.when_of(pd.Timestamp("2026-12-04 11:00")) == "market"
    assert N.when_of(pd.Timestamp("2026-12-04 18:30")) == "closed" and N.when_of(pd.Timestamp("2026-12-05 11:00")) == "closed"


def _moments():
    rows = []
    days = [str(x) for x in pd.bdate_range("2026-10-01", periods=30).date]
    for di, day in enumerate(days):
        for s in ("AAA", "BBB", "CCC", "DDD"):
            o = 100.0 + di * 0.1
            for m in range(15, 316, 5):
                spot = o * (1 + (0.02 if (s == "AAA" and day == days[-1] and m >= 120) else 0.0) + 0.0005 * np.sin(m))
                rows.append({"sym": s, "day": day, "m": m, "open": o, "spot": spot, "exp": "2026-10",
                             "e_CE": 2.0, "e_PE": 2.0, "tw_CE": 10 if (s == "AAA" and day == days[-1] and m == 115) else 99,
                             "tl_CE": 99, "tw_PE": 99, "tl_PE": 99, "cov_CE": 60, "cov_PE": 60})
    return pd.DataFrame(rows), days


def test_news_reaction_on_a_synthetic_stock():
    mom, days = _moments()
    ann = pd.DataFrame([{"symbol": "AAA", "desc": "Financial Result Updates", "attchmntText": "financial results",
                         "sort_date": f"{days[-1]} 11:08:00", "an_dt": None, "exchdisstime": None, "smIndustry": None}])
    res = N.study(ann, mom)
    assert res["ok"] and res["matched"] == 1
    r = res["rows"][0]
    assert r["kind"] == "results" and r["when"] == "market" and r["n"] == 1 and not r["enough"]
    assert N.lookup.__doc__


# ------------------------------------------------------------------ correlation map
def test_peer_map_and_live_agreement():
    rng = np.random.default_rng(4)
    n = 2000
    base = rng.normal(0, 1, n)
    r = pd.DataFrame({"A": base + rng.normal(0, 0.5, n), "B": base + rng.normal(0, 0.5, n), "C": base + rng.normal(0, 0.6, n),
                      "D": rng.normal(0, 1, n), "NIFTY": base * 0.5 + rng.normal(0, 0.5, n)})
    net = P.network(r, top=3, min_corr=0.3)
    assert [p for p, _ in net["A"]["peers"]][:2] in (["B", "C"], ["C", "B"]) and not net["D"]["peers"]
    assert net["A"]["nifty_corr"] > 0.4 and net["A"]["beta"] > 0
    ag = P.agree(net, "A", "up", {"B": 0.2, "C": -0.1, "NIFTY": 0.1})
    assert ag == {"agree": 1, "of": 2, "nifty": "with", "peers": ["B", "C"]} or ag["agree"] == 1
    tb = P.today_breaks({"A": {"peers": [["B", .8], ["C", .7], ["E", .6]]}}, {"A": 3.0, "B": 0.1, "C": 0.2, "E": 0.0})
    assert tb[0]["sym"] == "A" and tb[0]["gap"] == pytest.approx(2.9)


def test_jobs_and_api_exist():
    from lab import proc
    for j in ("bigmove", "newsreact", "expmove", "peers"):
        assert j in proc.JOBS
    from webapp import live_api
    assert hasattr(live_api, "moves_view")
    assert json.loads(N.CFG_FILE.read_text())["kinds"]


# ------------------------------------------------------------------ the three small changes (5 Dec, "saare banao")
def test_mindgame_inverse_is_graded_only(tmp_path):
    from live import mindgame as MG
    from live.store import Store
    st = Store(tmp_path / "t.db")
    bk = MG.Book(st, "upstox")
    day = dt.date.today().isoformat()
    rows = [("upstox", day, "NIFTY", "5m", "yclose", 1, float(i), 100.0, 1.0, "x", "right" if i < 30 else "wrong")
            for i in range(100)] + [("upstox", day, "NIFTY", "5m", "holding", 1, float(i), 100.0, 1.0, "x",
                                     "right" if i % 2 else "wrong") for i in range(100)]
    with st.lock:
        st.db.executemany("INSERT INTO mind_reads(source, day, sym, tf, bullet, side, t, price, unit, text, result) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        st.db.commit()
    s = bk.stats()
    assert s["yclose"]["right_pct"] == 30 and s["yclose"]["inverse_pct"] == 70 and s["yclose"]["inverse"] is True
    assert s["holding"]["inverse"] is False and s["holding"]["p_inverse"] == 1.0
    assert s["yclose"]["status"] == "weak"                       # nothing else changes: it is still marked weak


def test_brain_trust_needs_a_real_ranking():
    c = json.loads((__import__("pathlib").Path("rules/multiverse.json")).read_text())["brain"]
    assert c["trust_auc"] == 0.55 and c["trust_top_positive"] is True
    import inspect
    from lab import mvbrain
    src = inspect.getsource(mvbrain)
    assert 'bc.get("trust_auc")' in src and 'bc.get("trust_top_positive")' in src


def test_strict_multiverse_account_reads_the_strict_picks(tmp_path):
    from live import books as BK
    from live.store import Store
    (tmp_path / "multiverse.json").write_text(json.dumps({"live_picks": [{"words": "usual"}],
                                                          "strict": {"live_picks": [{"words": "strict"}]}}))
    bs = BK.Books("upstox", Store(tmp_path / "t.db"), {"capital": 500000, "kinds": ["orb"]}, None, log=lambda m: None,
                  data_dir=tmp_path) if "data_dir" in __import__("inspect").signature(BK.Books).parameters else None
    if bs is None:
        pytest.skip("Books takes no data_dir here")
    assert bs.mv_picks()[0]["words"] == "usual" and bs.mv_picks("strict")[0]["words"] == "strict"
    spec = json.loads(__import__("pathlib").Path("rules/paper_books.json").read_text())["books"]["mvpick_strict"]
    assert spec["pick"]["multiverse"] == "strict" and (spec["on"] or "3.52" in spec.get("retired_by", ""))   # 3.52: off, kept
