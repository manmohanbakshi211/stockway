"""3.16 Day Router: the direction read's sources (lab/disha_facts.py), the direction forecaster (lab/disha.py), the
router's rules (live/router.py) on paper (live/books.py), and its Lab test (lab/router_lab.py). No network."""
import datetime as dt
import inspect
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from lab import disha as DS
from lab import disha_facts as DF
from live import books as B
from live import router as RT
from live.store import Store
from tests.test_books import MAIN, Inst, _ms, _t
from tests.test_seller_315 import _und

ROOT = Path(__file__).resolve().parents[1]
EXP = "2026-12-01"

PART_CSV = '''""Participant wise Open Interest (no. of contracts) in Equity Derivatives as on Nov 27, 2026"",,,,,,,,,,,,,,
Client Type,Future Index Long,Future Index Short,Future Stock Long,Future Stock Short\t,Option Index Call Long,Option Index Put Long,Option Index Call Short,Option Index Put Short,Option Stock Call Long,Option Stock Put Long,Option Stock Call Short,Option Stock Put Short,Total Long Contracts\t,Total Short Contracts
Client,160847,71429,3062983,223012,4218622,2683398,4005583,3308391,1502459,578884,839239,745575,12207193,9193229
DII,54691,43696,306446,4280765,8720,48252,2133,2423,4450,40429,263427,14329,462988,4606773
FII,36644,129516,3397359,2555574,738171,840936,902148,526515,161820,188240,208898,145808,5363170,4468459
Pro,25501,33042,657871,365308,1324996,1171628,1380645,906885,726158,761357,1083323,663198,4667511,4432401
TOTAL,277683,277683,7424659,7424659,6290510,4744213,6290510,4744213,2394887,1568910,2394887,1568910,22700862,22700862
'''


class _R:
    def __init__(self, code, text="", js=None):
        self.status_code, self.text, self._js = code, text, js

    def json(self):
        return self._js


# ------------------------------------------------------------------ sources
def test_participants_parse_and_facts(tmp_path):
    p = DF.parse_participants(PART_CSV)
    assert set(p) >= {"Client", "DII", "FII", "Pro"} and p["FII"]["Future Index Long"] == 36644.0
    assert p["Client"]["Future Stock Short"] == 223012.0                    # header with a trailing tab, stripped
    assert DF.parse_participants("<html>not a csv</html>") is None
    calls = []

    def get(url):
        calls.append(url)
        return _R(200, PART_CSV) if "27112026" in url or "26112026" in url else _R(404)
    (tmp_path / "history").mkdir()
    (tmp_path / "history" / "eod").mkdir()
    r = DF.download_participants(tmp_path, log=lambda m: None, today=dt.date(2026, 11, 28), get=get, pause_s=0)
    assert r["new"] == 2 and r["missing"] > 0 and all("nsearchives.nseindia.com" in u for u in calls)
    again = DF.download_participants(tmp_path, log=lambda m: None, today=dt.date(2026, 11, 28), get=get, pause_s=0)
    assert again["new"] == 0                                                 # resumable: saved and holidays remembered
    t = DF.participants_daily(tmp_path)
    assert list(t["date"]) == ["2026-11-26", "2026-11-27"]
    assert t["pt_fii_fut_long"].iloc[-1] == pytest.approx(36644 / (36644 + 129516) * 100)
    assert t["pt_fii_fut_long_chg"].iloc[-1] == pytest.approx(0.0)


def test_yahoo_parse_and_global_frames(tmp_path):
    js = {"chart": {"result": [{"meta": {"gmtoffset": -18000}, "timestamp": [1764253800, 1764340200, 1764599400, 1764685800],
                                "indicators": {"quote": [{"close": [99.0, 100.0, 102.0, None]}]}}]}}
    d = DF.parse_yahoo(js)
    assert len(d) == 3 and d["close"].tolist() == [99.0, 100.0, 102.0]
    assert DF.parse_yahoo({}).empty
    seen = []

    def get(url):
        seen.append(url)
        return _R(200, js=js)
    (tmp_path / "history" / "eod").mkdir(parents=True)
    r = DF.download_global(tmp_path, log=lambda m: None, get=get, today=dt.date(2026, 12, 2), pause_s=0)
    assert len(r["updated"]) == len(DF.cfg()["global"]["tickers"]) and all("query1.finance.yahoo.com" in u for u in seen)
    fr = {list(f.columns)[1]: f for f in DF.global_frames(tmp_path)}
    assert "g_spx" in fr and fr["g_spx"]["g_spx"].iloc[-1] == pytest.approx(2.0)


def test_asof_join_uses_only_earlier_days_and_drops_stale():
    t = pd.DataFrame({"date": ["2026-11-27", "2026-11-30", "2026-12-20"], "sym": ["NIFTY"] * 3})
    fr = pd.DataFrame({"date": ["2026-11-26", "2026-11-27", "2026-11-30"], "x": [1.0, 2.0, 3.0]})
    o = DF.asof_join(t, fr, max_age=6)
    assert o["x"].tolist()[:2] == [1.0, 2.0]                               # never the same day's number
    assert np.isnan(o["x"].iloc[2])                                         # 20 days old: unknown, not old news
    fs = pd.DataFrame({"date": ["2026-11-26", "2026-11-26"], "sym": ["NIFTY", "BANKNIFTY"], "y": [5.0, 7.0]})
    o2 = DF.asof_join(pd.DataFrame({"date": ["2026-11-27", "2026-11-27"], "sym": ["BANKNIFTY", "NIFTY"]}), fs, 6)
    assert o2["y"].tolist() == [7.0, 5.0]                                    # by index


def test_bhav_day_facts():
    day = dt.date(2026, 11, 27)
    rows = [{"kind": "FUT", "expiry": dt.date(2026, 12, 29), "strike": 0.0, "side": "XX", "close": 26130.0, "oi": 1100, "chg_oi": 100, "underlying": 26000.0}]
    for k, ce, pe in ((25800, 100, 400), (26000, 300, 300), (26200, 500, 100)):
        rows += [{"kind": "OPT", "expiry": dt.date(2026, 12, 2), "strike": float(k), "side": "CE", "close": 1, "oi": ce, "chg_oi": 0, "underlying": 26000.0},
                 {"kind": "OPT", "expiry": dt.date(2026, 12, 2), "strike": float(k), "side": "PE", "close": 1, "oi": pe, "chg_oi": 0, "underlying": 26000.0}]
    r = DF.bhav_day(pd.DataFrame(rows), day, 26000.0, 3.0)
    assert r["bh_basis"] == pytest.approx(0.5) and r["bh_fut_oi_chg"] == pytest.approx(10.0)
    assert r["bh_pcr"] == pytest.approx(800 / 900)
    assert DF.max_pain(np.array([25800.0, 26000.0, 26200.0]), np.array([100, 300, 500]), np.array([400, 300, 100])) == 26000.0
    assert r["bh_maxpain_dist"] == pytest.approx(0.0)


def test_live_members_maps_the_live_names():
    x = {"cover": 0.9, "breadth": 0.4, "breadth_open": -0.2, "updown_day": 0.1, "rvol_day": 1.3}
    assert DF.live_members(x) == {"ix_breadth": 0.4, "ix_breadth_open": -0.2, "ix_updown_cum": 0.1, "ix_rvol_cum": 1.3}
    assert DF.live_members({**x, "cover": 0.2}) == {} and DF.live_members(None) == {}


# ------------------------------------------------------------------ direction forecaster
def _bars(n_days=260, seed=1):
    """A synthetic index bar table: 2 indexes, 5-minute rows to 14:45, a call / put buy row and a sell row at 10:15."""
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2024-01-01", periods=n_days)
    rows = []
    for sym in ("NIFTY", "BANKNIFTY"):
        for d in days:
            g = rng.normal(0, 0.3)
            path = g + np.cumsum(rng.normal(0, 0.08, 66))
            for i, tod in enumerate(range(5, 335, 5)):
                base = {"sym": sym, "date": d.date(), "tod": float(tod), "gap": g, "day_ret": float(path[i]),
                        "day_range": float(abs(path[: i + 1]).max() + 0.1), "vix": 14.0, "rsi": 50 + 10 * float(path[i] - g),
                        "ret_b1": float(path[i] - (path[i - 1] if i else g))}
                rows.append({**base, "dir": 0, "pnl_trail": np.nan})
                if tod in (60, 90, 120):
                    rest = float(path[-1] - path[i])
                    rows.append({**base, "dir": 1, "pnl_trail": 500.0 if rest > 0 else -400.0})
                    rows.append({**base, "dir": -1, "pnl_trail": 500.0 if rest < 0 else -400.0})
    return pd.DataFrame(rows)


def test_disha_table_label_and_walk():
    c = {**DS.cfg(), "facts": ["ret_b1", "day_ret", "gap", "vix", "rsi"], "min_days": 50}
    t, cols, rep = DS.table(_bars(), c, 60)
    assert rep == {} and {"mv_open", "rel_range", "is_bank"} <= set(cols)
    one = t.iloc[5]
    assert one["y"] == int(one["rest"] > 0) and one["rest"] == pytest.approx(one["r_end"] - one["day_ret"])
    assert {"pnl_up", "pnl_dn"} <= set(t.columns)
    w = DS.walk(t, cols, "logit", {"C": 0.05}, c)
    assert w["n"] > 100 and 0 <= w["acc"] <= 100 and len(w["halves"]) == 2 and w["conf_n"] == int(w["n"] * 0.3)
    assert DS.trusted({"n": 50}, c) is False
    good = {"n": 400, "acc": 58, "acc_conf": 60, "skill": 1.0, "halves": [{"acc": 57, "acc_conf": 59}, {"acc": 58, "acc_conf": 61}]}
    assert DS.trusted(good, c) is True
    assert DS.trusted({**good, "halves": [{"acc": 50, "acc_conf": 50}, good["halves"][1]]}, c) is False


def test_disha_learn_predict_now_and_grade(tmp_path, monkeypatch):
    c = {**DS.cfg(), "facts": ["ret_b1", "day_ret", "gap", "vix", "rsi"], "min_days": 50,
         "source_sets": {"bars": [], "all": ["bhav", "participants", "global", "members"]}}
    res = DS.learn(tmp_path, log=lambda m: None, df=_bars(), c=c)
    ck = res["checkpoints"]["60"]
    assert ck["champion"]["set"] == "bars" and any(r.get("note") for r in ck["runs"])     # no source data: noted, skipped
    assert (tmp_path / DS.MODEL).exists() and (tmp_path / DS.OUT).exists()
    q = DS.predict_at([tmp_path], "NIFTY", {"ret_b1": 0.05, "day_ret": 0.4, "gap": 0.1, "vix": 14.0, "rsi": 55.0, "day_range": 0.6}, 60)
    assert 0 <= q["p_up"] <= 100 and q["side"] in ("up", "down") and q["hhmm"] == "10:15" and q["trusted"] is False
    DS.set_now("NIFTY", "2026-12-01", q)
    assert DS.now_read("NIFTY", "2026-12-01")["p_up"] == q["p_up"] and DS.now_read("NIFTY", "2026-12-02") is None
    row = DS.grade({"side": "up", "r_at": 0.2}, 0.5)
    assert row["right"] is True and row["rest"] == pytest.approx(0.3)
    assert DS.grade({"side": "up", "r_at": 0.2}, 0.1)["right"] is False


# ------------------------------------------------------------------ the router's rules
def test_decide_plays():
    c = RT.cfg()
    rd = lambda **k: {"p_trend": 30.0, "p_quiet": 20.0, "p_up": 50.0, "conf": 0.0, **k}
    d = RT.decide(c, "NIFTY", 60, rd(), expiry=True, last=False)
    assert d["play"] == "expiry_sell" and d["stop_pct"] == 50
    assert RT.decide(c, "NIFTY", 60, rd(p_trend=60.0), expiry=True, last=False) is None      # likely trend: no sell
    assert RT.decide(c, "BANKNIFTY", 60, rd(), expiry=True, last=False) is None              # not its index
    assert RT.decide(c, "NIFTY", 90, rd(), expiry=True, last=False) is None                  # only at 10:15
    assert RT.decide(c, "NIFTY", 60, rd(p_quiet=80.0), expiry=False, last=False) is None      # quiet sell is off (lost)
    qv = RT.variant("router_quiet")
    assert RT.decide(qv, "NIFTY", 60, rd(p_quiet=80.0), expiry=False, last=False)["play"] == "quiet_sell"
    d = RT.decide(c, "NIFTY", 60, rd(p_up=60.0, conf=20.0), expiry=False, last=False)
    assert d["play"] == "dir_buy" and d["side"] == "up" and d["lots"] == 1 and d["exit"] == "trail"   # on trial: 1 lot
    d = RT.decide(c, "NIFTY", 60, rd(p_up=30.0, conf=40.0, ds_trusted=True), expiry=False, last=False)
    assert d["side"] == "down" and "lots" not in d                                                   # trusted: budget
    assert RT.decide(c, "NIFTY", 60, rd(p_up=52.0, conf=4.0), expiry=False, last=False) is None      # wait
    w = RT.decide(c, "NIFTY", 120, rd(p_up=52.0, conf=4.0), expiry=False, last=True)
    assert w["play"] == "weak_buy" and w["lots"] == 1                                                # every day trades
    assert RT.decide(RT.variant("router_no_weak") if "router_no_weak" in c["variants"] else RT.variant("sells_only"),
                     "NIFTY", 120, rd(p_up=52.0, conf=4.0), expiry=False, last=True) is None
    assert RT.decide(c, "NIFTY", 120, {}, expiry=False, last=True) is None                           # no read at all


def test_rules_variants_exit_and_meter():
    c = json.loads((ROOT / "rules" / "router.json").read_text())
    assert c["checkpoints"] == [60, 90, 120] and c["target_pct"] == 3.0 and c["plays"]["quiet_sell"]["on"] is False
    assert {"router", "sells_only", "router_full_size"} <= set(c["variants"])
    assert RT.variant("sells_only")["plays"]["dir_buy"]["on"] is False and RT.cfg()["plays"]["dir_buy"]["on"] is True
    assert RT.exit_list("trail") == [None, 20, 150, 20, 0.5] and RT.exit_list("runner") == [50, 25, 120]
    assert RT.due(12, 60) and RT.due(13, 60) and not RT.due(11, 60) and not RT.due(14, 60)
    m = RT.meter({"start": 500000.0, "now": 5000.0})
    assert m["pct"] == 1.0 and m["target_rs"] == 15000 and m["gap_rs"] == 10000 and m["reached"] is False
    assert RT.meter(None) is None


def _state(ce=60.0, pe=55.0, spot=26020.0, sym="NIFTY"):
    return {f"{sym}26000CE": Inst(ce, _ms(EXP, 10, 14)), f"{sym}26000PE": Inst(pe, _ms(EXP, 10, 14)),
            f"IDX|{sym}": Inst(spot, _ms(EXP, 10, 14))}


def _signal(read, now, slot=12, sym="NIFTY", monkeypatch=None):
    monkeypatch.setattr(RT, "reads", lambda s, d: dict(read))
    return RT.signal(_und(sym), _state(sym=sym), 26020.0, now, slot, set())


def test_signal_and_accounts_on_paper(tmp_path, monkeypatch):
    st = Store(tmp_path / "t.db")
    bs = B.Books("upstox", st, dict(MAIN), None, log=lambda m: None)
    assert {"router", "router_sells"} <= set(bs.books) and bs.has_router()
    now = _t(EXP, 10, 15)                                                     # Nifty's expiry day, the 10:15 bar
    a = _signal({"p_trend": 30.0, "p_quiet": 20.0, "p_up": 50.0, "conf": 0.0}, now, monkeypatch=monkeypatch)
    assert a["kind"] == "router" and a["severity"] == 1 and a["data"]["router"]["base_play"]["play"] == "expiry_sell"
    a["und_key"] = "IDX|NIFTY"
    out = bs.offer_router(a, _state(), now)
    assert out["router"].startswith("sold") and out["router_sells"].startswith("sold")
    tr = st.trades(source="upstox#router")
    assert sorted(t["side"] for t in tr) == ["CE", "PE"] and {t["kind"] for t in tr} == {"router"} and all(t["dir"] == -1 for t in tr)
    assert st.trades(source="upstox") == []                                    # the main account never sees it
    again = bs.offer_router(a, _state(), now)                                 # one play per index per day
    assert "router" not in again and len(st.trades(source="upstox#router")) == 2


def test_direction_buy_one_lot_on_trial_and_sells_only_skips(tmp_path, monkeypatch):
    st = Store(tmp_path / "t.db")
    bs = B.Books("upstox", st, dict(MAIN), None, log=lambda m: None)
    now = _t("2026-11-30", 10, 45)                                            # not an expiry day
    a = _signal({"p_trend": 50.0, "p_quiet": 10.0, "p_up": 64.0, "conf": 28.0}, now, slot=18, monkeypatch=monkeypatch)
    assert a["data"]["router"]["at"] == 90 and a["data"]["router"]["base_play"]["play"] == "dir_buy"
    a["und_key"] = "IDX|NIFTY"
    out = bs.offer_router(a, _state(), now)
    assert out["router"].startswith("bought") and "CE" in out["router"] and out["router"].endswith("× 1")
    assert out["router_sells"] == "waiting for a clearer read"
    t = st.trades(source="upstox#router")[0]
    assert t["dir"] == 1 and t["side"] == "CE" and t["lots"] == 1 and t["kind"] == "router"
    assert st.trades(source="upstox#router_sells") == []


def test_no_play_yet_waits_for_the_next_checkpoint(monkeypatch):
    now = _t("2026-11-30", 10, 15)
    done = set()
    monkeypatch.setattr(RT, "reads", lambda s, d: {"p_trend": 40.0, "p_quiet": 10.0, "p_up": 51.0, "conf": 2.0})
    a = RT.signal(_und(), _state(), 26020.0, now, 12, done)
    assert a["data"]["router"]["base_play"] is None and "no play yet" in a["title"]
    assert RT.signal(_und(), _state(), 26020.0, now, 13, done) is None        # this checkpoint was looked at
    late = RT.signal(_und(), _state(), 26020.0, _t("2026-11-30", 11, 15), 24, done)
    assert late["data"]["router"]["last"] is True and late["data"]["router"]["base_play"]["play"] == "weak_buy"


# ------------------------------------------------------------------ Router Lab
def test_router_lab_simulate_one_play_per_index_and_sizing():
    from lab import router_lab as RL
    R = pd.DataFrame([
        {"date": "2026-01-06", "sym": "NIFTY", "tod": 60.0, "p_trend": 20.0, "p_quiet": 10.0, "p_up": 50.0, "conf": 0.0, "dte": 0.0,
         "margin": 200000.0, "pnl_ss50": 1000.0, "prem_up": 8000.0, "prem_dn": 8000.0, "up_trail": 100.0, "dn_trail": -100.0},
        {"date": "2026-01-06", "sym": "NIFTY", "tod": 90.0, "p_trend": 20.0, "p_quiet": 10.0, "p_up": 70.0, "conf": 40.0, "dte": 0.0,
         "margin": 200000.0, "pnl_ss50": 0.0, "prem_up": 8000.0, "prem_dn": 8000.0, "up_trail": 999.0, "dn_trail": -999.0},
        {"date": "2026-01-07", "sym": "NIFTY", "tod": 60.0, "p_trend": 20.0, "p_quiet": 10.0, "p_up": 70.0, "conf": 40.0, "dte": 3.0,
         "margin": 200000.0, "pnl_ss50": 0.0, "prem_up": 10000.0, "prem_dn": 10000.0, "up_trail": 300.0, "dn_trail": -300.0},
    ])
    r = RL.simulate(R, RT.cfg(), 500000.0)
    assert r["days"] == 2 and r["plays"]["expiry_sell"]["n"] == 1 and r["plays"]["expiry_sell"]["avg_lots"] == 2.0
    assert r["total"] == 2 * 1000 + 300                                       # day 1: 2 lots sold, then nothing; day 2: 1 lot
    full = RL.simulate(R, RT.variant("router_full_size"), 500000.0)
    assert full["plays"]["dir_buy"]["avg_lots"] == 15.0                        # 30% of 5 lakh / 10,000 a lot
    assert set(r) >= {"avg_day", "avg_pct", "green_pct", "target_days_pct", "max_dd", "halves", "by_year"}


def test_wired_paper_only_and_registered():
    from lab import proc
    from live import chartdata, engine, registry, selfcheck
    src = inspect.getsource(chartdata.ChartData._factory)
    assert "self._disha(sym, now, slot, f)" in src and "self._router(sym, m, now, slot, emit)" in src
    assert "bs.offer_router(a2, self.state, now)" in inspect.getsource(engine.LiveEngine._router_offer)
    assert {"disha_data", "disha", "router_lab"} <= set(proc.JOBS)
    assert registry.get("router").get("family") == "lab"
    for f in ("live/router.py", "lab/disha.py", "lab/disha_facts.py", "lab/router_lab.py"):
        s = (ROOT / f).read_text()
        for bad in ("place_order", "modify_order", "cancel_order", "upstox_token", "dhan_token", "user_settings"):
            assert bad not in s, (f, bad)
    chk = {c["id"]: c for c in selfcheck.static_checks()}
    assert chk["day_router"]["ok"] is True
    assert "practice" in inspect.getsource(chartdata.ChartData._disha)          # a sim / replay never writes the record


def test_study_tool_helper_and_cli():
    import importlib.util
    spec = importlib.util.spec_from_file_location("router_study", ROOT / "tools" / "router_study.py")
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    assert S.expected(np.array([100.0, 300.0]), np.array([-100.0, -300.0]), 0.75) == pytest.approx(100.0)
    assert S.main(["/nowhere"]) == 2 and S.main(["--help"]) == 0
