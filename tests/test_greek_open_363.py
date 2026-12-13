"""3.63: Greek check (live/greekcheck.py), opening facts (live/openfacts.py) and their exit-shadow challengers."""
import datetime as dt
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from live import exitshadow as X, greekcheck as GK, openfacts as OF
from live.record import OPT_STOP, OPT_TARGET
from live.store import Store

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ROOT = Path(__file__).resolve().parents[1]


def _ts(day, h, m, s=0):
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(h, m, s), IST).timestamp()


# ------------------------------------------------------------------ Greek check
def test_verdict_each_check_and_missing_facts():
    assert GK.verdict({"dte": 0})["fails"] == ["expiry_day"]
    assert GK.verdict({"dte": 3, "iv_hv": 1.2})["fails"] == ["iv_dear"]
    assert GK.verdict({"dte": 3, "iv_hv": 1.1, "iv_chg": -0.6})["fails"] == ["iv_falling"]
    assert GK.verdict({"dte": 3, "iv_hv": 0.9, "iv_chg": 0.2, "theta_pct": 40})["pass"]    # theta: recorded only
    assert GK.verdict({"theta_pct": 40}, {**GK.cfg(), "theta_max_pct": 10})["fails"] == ["theta_heavy"]
    assert GK.verdict({})["pass"]                                                        # nothing known: no fail
    assert GK.bucket(0) == "expiry day" and GK.bucket(5) == "1-7 days" and GK.bucket(18) == "8+ days"
    assert GK.bucket(None) == "unknown"


def test_theta_share_grows_into_expiry():
    ts = _ts("2026-12-14", 10, 0)
    far = GK.theta_pct_bs(26000, 26000, "2027-01-13", ts, 15, "CE")
    near = GK.theta_pct_bs(26000, 26000, "2026-12-15", ts, 15, "CE")
    exp = GK.theta_pct_bs(26000, 26000, "2026-12-14", ts, 15, "CE")
    assert 1 < far < 3 and near > 2 * far and exp == 100.0
    assert GK.theta_pct_bs(None, 26000, "2026-12-15", ts, 15, "CE") is None


def test_live_facts_use_the_feed_theta():
    m = {"spot": 100.0, "vol": {"iv_hv": 1.25}, "opt": {"iv_chg_15m": -0.8}}
    opt = {"expiry": "2026-12-14", "strike": 100, "side": "CE", "iv": 30, "ltp": 4.0}
    f = GK.live(m, opt, SimpleNamespace(ltp=4.0, theta=-1.0), dt.datetime(2026, 12, 14, 10, 0, tzinfo=IST))
    assert f["dte"] == 0 and f["theta_pct"] == 25.0 and f["iv_hv"] == 1.25 and f["iv_chg"] == -0.8
    assert f["fails"] == ["expiry_day", "iv_dear", "iv_falling"] and not f["pass"]
    g = GK.live({"spot": 100.0, "vol": 5}, opt, SimpleNamespace(ltp=4.0, theta=None), dt.datetime(2026, 12, 10, 10, 0, tzinfo=IST))
    assert g["dte"] == 4 and g["theta_pct"] and g["iv_hv"] is None and g["pass"]          # vol not a dict: skipped
    assert GK.live(m, {}, None, dt.datetime(2026, 12, 14, 10, 0, tzinfo=IST)) is None


def test_engine_records_the_check_with_the_option_idea():
    from live.engine import LiveEngine
    exp = dt.date(2026, 12, 15)
    o = SimpleNamespace(key="O1", lot=75)
    u = SimpleNamespace(near_expiry=lambda d: exp, chains={exp: {26000: {"CE": o, "PE": None}}})
    st = {"O1": SimpleNamespace(ltp=120.0, ask=121.0, iv=0.14, delta=0.5, theta=-12.0)}
    eng = SimpleNamespace(uni=SimpleNamespace(underlyings={"NIFTY": u}),
                          metrics={"NIFTY": {"spot": 26010.0, "vol": {"iv_hv": 0.9}, "opt": {"iv_chg_15m": 0.1}}},
                          state=SimpleNamespace(get=st.get),
                          clock=SimpleNamespace(now=lambda: dt.datetime(2026, 12, 14, 10, 0, tzinfo=IST)))
    res = LiveEngine._suggest(eng, "NIFTY", "up")
    assert res["key"] == "O1" and res["greek"]["dte"] == 1 and res["greek"]["theta_pct"] == 10.0 and res["greek"]["pass"]


def _greek_db(tmp_path, day="2026-12-14"):
    st = Store(tmp_path / "live.db")
    from live.record import OUTCOME_SQL
    st.db.executescript(OUTCOME_SQL)
    opt_exp = {"key": "O1", "side": "CE", "strike": 100, "expiry": day, "iv": 30, "ltp": 4.0}
    opt_far = {"key": "O2", "side": "CE", "strike": 100, "expiry": "2026-12-29", "iv": 30, "ltp": 4.0,
               "greek": {"dte": 15, "iv_hv": 1.3, "iv_chg": 0.1, "theta_pct": 3.0}}       # recorded at the alert
    rows = [(opt_exp, "hit", None, 70), (opt_exp, "miss", None, 40), (opt_far, "flat", 5.0, 60), (opt_far, "hit", None, None)]
    for n, (opt, res, o60, mp) in enumerate(rows):
        aid = st.add_alert({"ts": _ts(day, 10, n), "day": day, "sym": "S1", "kind": "orb", "direction": "up",
                            "severity": 1, "title": "t", "detail": "d", "price": 100.0, "option": opt,
                            "data": {"model_p": mp}})
        st.db.execute("INSERT INTO outcomes(alert_id, source, day, ts, sym, kind, direction, opt_key, o0, o60, result) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (aid, "upstox", day, _ts(day, 10, n), "S1", "orb", "up",
                                                         opt["key"], 4.0, o60, res))
    st.db.commit()
    (tmp_path / "recordings").mkdir()
    pd.DataFrame({"ts": [int(_ts(day, 9, 59))], "sym": ["S1"],
                  "data": [json.dumps({"iv_hv": 0.9, "iv_chg_15m": -1.0, "spot": 100.0})]}
                 ).to_parquet(tmp_path / "recordings" / f"upstox_{day}_metrics.parquet")


def test_alert_rows_and_build(tmp_path):
    _greek_db(tmp_path)
    rows = GK.alert_rows(tmp_path / "live.db", tmp_path, "upstox", "2026-12-14")
    assert [r["ret"] for r in rows] == [OPT_TARGET, -OPT_STOP, 5.0, OPT_TARGET]
    a, _, c, _ = rows
    assert a["facts_from"] == "rebuilt from the recording" and a["dte"] == 0 and a["iv_chg"] == -1.0
    assert a["fails"] == ["expiry_day", "iv_falling"] and a["bucket"] == "expiry day"
    assert c["facts_from"] == "at the alert" and c["fails"] == ["iv_dear"] and c["bucket"] == "8+ days"
    out = GK.build(tmp_path, "upstox", log=lambda m: None)
    assert out["n"] == 4 and out["all"]["worked"] == 50.0 and out["all"]["failed"] == 25.0
    by = {r["bucket"]: r for r in out["by_dte"]}
    assert by["expiry day"]["n"] == 2 and by["expiry day"]["ret"] == 0.0 and by["expiry day"]["model"]["n"] == 1
    assert out["fail"]["n"] == 4 and out["pass"]["n"] == 0 and {x["check"] for x in out["checks"]} == {"expiry_day", "iv_falling", "iv_dear"}
    assert GK.summary(tmp_path)["n"] == 4


# ------------------------------------------------------------------ opening facts
def _day_bars(day, sym, o, path_fn):
    t0 = _ts(day, 9, 15)
    rows = []
    for i in range(375):
        p = path_fn(i)
        rows.append((sym, t0 + 60 * i, o if i == 0 else p, p + 0.1, p - 0.1, p))
    return rows


def _write(tmp_path, day, rows, vix=None):
    rec = tmp_path / "recordings"
    rec.mkdir(exist_ok=True)
    pd.DataFrame(rows, columns=["sym", "t", "o", "h", "l", "c"]).assign(v=0).to_parquet(rec / f"upstox_{day}_bars.parquet")
    if vix:
        pd.DataFrame({"ts": [int(_ts(day, 9, 15))], "key": ["NSE_INDEX|India VIX"], "ltp": [vix]}
                     ).to_parquet(rec / f"upstox_{day}_minutes.parquet")


def test_day_facts_gap_fill_and_ranges(tmp_path):
    _write(tmp_path, "2026-12-11", _day_bars("2026-12-11", "S1", 100, lambda i: 100.0)
           + _day_bars("2026-12-11", "NIFTY", 26000, lambda i: 26000.0))
    # S1 opens +1% at 101, back to 100 after 40 minutes; Nifty opens flat-ish and runs up
    _write(tmp_path, "2026-12-14", _day_bars("2026-12-14", "S1", 101, lambda i: 101 - min(i, 40) / 40 * 1.0)
           + _day_bars("2026-12-14", "NIFTY", 26000, lambda i: 26000 + i), vix=16.0)
    f = OF.day_facts(tmp_path, "upstox", "2026-12-14")
    s1 = f["syms"]["S1"]
    assert s1["gap"] == pytest.approx(1.0, abs=0.01) and s1["filled"] and 35 <= s1["fill_min"] <= 40 and not s1["kept"]
    assert s1["r15"] > 0 and f["prev"] == "2026-12-11" and f["vix"] == 16.0
    out = OF.build(tmp_path, "upstox", log=lambda m: None)
    g = {r["bin"]: r for r in out["gaps"]}
    assert g["1%+"]["n"] == 1 and g["1%+"]["filled_pct"] == 100.0 and g["1%+"]["within_pct"] == 100.0
    v = out["vix"]
    assert v["days"] == 1 and v["rows"][0]["implied"] == pytest.approx(26000 * 16 / 1600, abs=0.1)
    assert v["rows"][0]["range"] > v["rows"][0]["implied"] and not v["rows"][0]["inside"]


def test_size_reads_are_walk_forward():
    days = {f"2026-12-0{i}": {"syms": {"S1": {"r15": 1.0, "rest": 2.0}}} for i in range(1, 5)}
    days["2026-12-05"] = {"syms": {"S1": {"r15": 2.0, "rest": 4.0}}}
    days["2026-12-06"] = {"syms": {"S1": {"r15": 0.5, "rest": 2.0}}}
    r = OF.size_reads(days)
    assert r["2026-12-01"] == {} and r["2026-12-03"] == {}            # fewer than 3 days before: no read
    assert r["2026-12-04"]["S1"]["size"] == "normal"
    assert r["2026-12-05"]["S1"] == {"ratio": 2.0, "size": "big", "rest_ratio": 2.0}
    assert r["2026-12-06"]["S1"]["size"] == "small"                   # median of the 5 days before = 1.0
    s = OF.summarise(days, r)
    assert {x["size"]: x["n"] for x in s["size"]} == {"big": 1, "normal": 1, "small": 1}


# ------------------------------------------------------------------ exit shadow challengers
def test_size_switch_and_greek_gate(tmp_path):
    from tests.test_exit_shadow_359 import DAY, _setup
    ids = _setup(tmp_path)
    st = Store(tmp_path / "live.db")
    con = sqlite3.connect(tmp_path / "live.db")
    aid = con.execute("SELECT alert_id FROM paper WHERE id=?", (ids["three"],)).fetchone()[0]
    con.execute("UPDATE alerts SET option=? WHERE id=?", (json.dumps(
        {"key": "O1", "side": "CE", "strike": 100, "expiry": DAY, "iv": 30, "ltp": 10.1}), aid))   # expiry day
    con.commit()
    con.close()
    (tmp_path / "open_facts").mkdir()
    (tmp_path / "open_facts" / "upstox_reads.json").write_text(json.dumps({DAY: {"S1": {"size": "big", "ratio": 1.6}}}))
    X.build(tmp_path, "upstox", log=lambda m: None)
    rows = {r["id"]: r for r in json.loads((tmp_path / "exit_shadow" / f"upstox_{DAY}.json").read_text())}
    r3, r1 = rows[ids["three"]], rows[ids["one"]]
    assert r3["size15"] == r3["all_trail"] and r3["notes"]["size15"] == "trail (big opening)"      # 09:50 entry
    assert r1["size15"] == r1["actual"] and r1["notes"]["size15"] == "own exit (big opening)"       # 09:15 entry
    assert r3["greek_gate"] == 0.0 and r3["notes"]["greek_gate"] == "skipped (expiry day)"
    assert r1["greek_gate"] == r1["actual"] and r1["notes"]["greek_gate"] == "taken (no option facts)"
    assert st.trades(limit=50)                                                   # nothing changed in the accounts


def test_rules_and_wiring():
    c = X.cfg()
    kinds = {v.get("kind") for v in c["challengers"].values()}
    assert {"size15", "greek"} <= kinds
    for f in ("greek_check.json", "open_facts.json"):
        j = json.loads((ROOT / "rules" / f).read_text())
        assert j["on"] and j["valid_from"] and j["about"]
    from live import selfcheck
    chk = [x for x in selfcheck.static_checks() if x["id"] == "greek_open"]
    assert chk and chk[0]["ok"] is True, chk
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    assert "function greekSection" in js and "sizeSect" in js and "function gapFillTable" in js and "function vix16Line" in js   # 3.65: moved
