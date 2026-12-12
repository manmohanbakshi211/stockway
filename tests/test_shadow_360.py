"""3.60 (Mandeep, 13 Dec 2026, 04:51: "Banao"; claude/reels_1213.md): opening doors (live/doors.py), effort vs result
at a level (live/effort.py), and two more challengers in the exit shadow (doors exit, gap-day wait). Shadow only."""
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from live import doors as DR, effort as EF, exitshadow as X

ROOT = Path(__file__).resolve().parents[1]
IST = DR.IST
PREV, DAY = "2026-12-11", "2026-12-14"              # Friday -> Monday


def _ts(day, h, m):
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(h, m), IST).timestamp()


def test_profile_value_area():
    rng = np.random.default_rng(1)
    mid = np.r_[np.full(300, 105.0), np.linspace(100, 110, 75)] + rng.normal(0, 0.1, 375)
    p = DR.profile(mid + 0.3, mid - 0.3, np.ones(375))
    assert 104 <= p["poc"] <= 106 and p["val"] < p["poc"] < p["vah"] and p["l"] <= p["val"] and p["vah"] <= p["h"]
    assert p["vah"] - p["val"] < 0.6 * (p["h"] - p["l"])                    # most of the time was around 105


def test_doors_and_reads():
    p = {"val": 100, "vah": 104, "l": 95, "h": 110}
    assert [DR.door(o, p) for o in (102, 106, 97, 112, 90)] == ["balance", "lean_up", "lean_dn", "gap_up", "gap_dn"]
    assert DR.read("lean_up", 105, p)[:2] == ("trend", 1) and DR.read("lean_up", 103, p)[2] == "rejected"
    assert DR.read("gap_dn", 94, p)[:2] == ("trend", -1) and DR.read("gap_dn", 96, p)[2] == "fills"
    assert DR.read("balance", 120, p)[0] == "range"
    assert DR.prev_session(dt.date(2026, 12, 14)) == dt.date(2026, 12, 11)


def _bars(day, sym, path, base, drift, vol=1000.0):
    t915 = _ts(day, 9, 15)
    rows = []
    for i in range(375):
        p = base + drift * i / 375
        rows.append((sym, t915 + 60 * i, p, p + 0.2, p - 0.2, p, vol))
    return rows


def _write_days(tmp_path):
    rec = tmp_path / "recordings"
    rec.mkdir(parents=True)
    cols = ["sym", "t", "o", "h", "l", "c", "v"]
    y = _bars(PREV, "S1", None, 100, 4) + _bars(PREV, "NIFTY", None, 25900, 40, 0.0)   # S1 100 -> 104 yesterday
    t = _bars(DAY, "S1", None, 106, 6) + _bars(DAY, "NIFTY", None, 25910, -5, 0.0)     # S1 opens 106 (above value
    pd.DataFrame(y, columns=cols).to_parquet(rec / f"upstox_{PREV}_bars.parquet")      # and above the range) and runs
    pd.DataFrame(t, columns=cols).to_parquet(rec / f"upstox_{DAY}_bars.parquet")
    return rec


def test_day_reads_and_summary(tmp_path):
    _write_days(tmp_path)
    r = DR.day_reads(tmp_path, "upstox", DAY)
    s1, nf = r["S1"], r["NIFTY"]
    assert s1["door"] == "gap_up" and s1["what"] == "runs" and s1["read"] == "trend" and s1["dir"] == 1 and s1["by_volume"]
    assert s1["graded"]["trend_day"] and s1["graded"]["after_pct"] > 0
    assert not nf["by_volume"] and nf["door"] in ("balance", "lean_up", "lean_dn", "gap_up", "gap_dn")
    out = DR.build(tmp_path, "upstox", log=lambda m: None)
    assert out["n"] == 2 and out["by_door"]["gap_up"]["trend_right_pct"] == 100.0
    assert (tmp_path / "doors" / f"upstox_{DAY}.json").exists() and DR.summary(tmp_path)["n"] == 2


def test_gap_from_metrics(tmp_path):
    rec = tmp_path / "recordings"
    rec.mkdir()
    t = _ts(DAY, 9, 15)
    pd.DataFrame([(t + 5, "S2", json.dumps({"spot": 99.0, "chg_pct": 0.0})), (t + 30, "S2", json.dumps({"spot": 98.5, "chg_pct": -1.25})),
                  (t + 400, "S3", json.dumps({"spot": 50.0, "chg_pct": 2.0}))], columns=["ts", "sym", "data"]) \
        .to_parquet(rec / f"upstox_{DAY}_metrics.parquet")
    assert DR.gaps_from_metrics(tmp_path, "upstox", DAY) == {"S2": -1.25}          # S3 came after the first minutes


def _five_trade_setup(tmp_path):
    from live.store import Store
    st = Store(tmp_path / "live.db")
    a = st.add_alert({"ts": _ts(DAY, 9, 49), "day": DAY, "sym": "S1", "kind": "orb", "direction": "up", "severity": "info",
                      "title": "t", "detail": "d", "data": {"chart": {"atr": 0.5}}})
    base = {"day": DAY, "sym": "S1", "kind": "orb", "opt_key": "O1", "label": "S1 105 CE", "side": "CE", "lot": 100, "lots": 1,
            "qty": 100, "status": "closed", "dir": 1, "target": 999, "stop": 1, "last": 5, "und_key": "U", "manual": 0,
            "alert_id": a, "und_entry": 106.5, "entry": 5.0}
    early = st.add_trade({**base, "source": "upstox#five_index", "entry_ts": _ts(DAY, 9, 20), "exit_ts": _ts(DAY, 9, 40),
                          "exit": 5.2, "net": 10.0, "costs": 10.0})
    late = st.add_trade({**base, "source": "upstox#five_index", "entry_ts": _ts(DAY, 10, 0), "exit_ts": _ts(DAY, 10, 20),
                         "exit": 5.3, "net": 20.0, "costs": 10.0})
    b = pd.read_parquet(tmp_path / "recordings" / f"upstox_{DAY}_bars.parquet")
    s1 = b[b.sym == "S1"]
    pd.DataFrame({"ts": s1.t + 60, "key": "O1", "ltp": 5 + (s1.c - 106) * 0.5, "bid": (5 + (s1.c - 106) * 0.5) * 0.99,
                  "ask": (5 + (s1.c - 106) * 0.5) * 1.01, "vol": 0, "oi": 0}).to_parquet(
        tmp_path / "recordings" / f"upstox_{DAY}_minutes.parquet")
    return early, late


def test_exit_shadow_doors_and_gap_wait(tmp_path):
    _write_days(tmp_path)
    early, late = _five_trade_setup(tmp_path)
    out = X.build_all(tmp_path, "upstox", log=lambda m: None)
    rows = {r["id"]: r for r in json.loads((tmp_path / "exit_shadow" / f"upstox_{DAY}.json").read_text())}
    e, l_ = rows[early], rows[late]
    assert e["doors_exit"] == e["actual"] and e["notes"]["doors_exit"] == "own exit"        # before the 09:45 read
    assert l_["doors_exit"] == l_["all_trail"] and l_["notes"]["doors_exit"] == "trail (door: trend)"
    assert e["gap_wait"] == 0.0 and e["notes"]["gap_wait"].startswith("skipped (gap +")      # S1 opened ~+1.9%
    assert l_["gap_wait"] == l_["actual"]
    assert out["total"]["gap_wait"] == pytest.approx(l_["actual"])
    assert (tmp_path / "doors.json").exists()


def test_build_all_keeps_going_when_one_test_fails(tmp_path, monkeypatch):
    _write_days(tmp_path)
    _five_trade_setup(tmp_path)
    monkeypatch.setattr(DR, "build", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    logs = []
    out = X.build_all(tmp_path, "upstox", log=logs.append)
    assert any("Doors not built: boom" in m for m in logs) and out["total"]["trades"] == 2


def _cd(n=24):
    out = []
    for i in range(n):
        out.append({"t": 1_800_000_000 + 300 * i, "o": 101.0, "h": 101.4, "l": 100.6, "c": 101.0,
                    "delta": float((-1) ** i * 40), "lv": {}})
    return out


def test_effort_finds_absorption_then_takeover():
    cd = _cd()
    cd[12].update({"o": 101.0, "h": 101.1, "l": 100.02, "c": 100.4, "delta": -900.0})   # heavy selling at support 100
    cd[13].update({"o": 100.4, "h": 101.6, "l": 100.1, "c": 101.5, "delta": 300.0})     # no new low, buyers take over
    s = EF.find(cd, {"support": 100.0})
    assert len(s) == 1 and s[0]["dir"] == 1 and s[0]["i"] == 12 and s[0]["j"] == 13 and s[0]["z"] <= -2.5
    assert s[0]["stop"] == 100.02 and s[0]["entry"] == 101.5
    cd2 = [dict(x) for x in cd]
    cd2[13].update({"l": 99.5})                                                        # a new low: the effort worked
    assert EF.find(cd2, {"support": 100.0}) == []
    cd3 = [dict(x) for x in cd]
    cd3[13].update({"c": 100.9, "delta": 300.0})                                       # no close beyond: no takeover
    cd3[14].update({"c": 100.95, "delta": -10.0})
    cd3[15].update({"c": 100.95, "delta": 5.0})
    assert EF.find(cd3, {"support": 100.0}) == []
    cd4 = [dict(x) for x in cd]
    cd4[12]["delta"] = -40.0                                                           # no effort: only the yardstick
    assert EF.find(cd4, {"support": 100.0}) == [] and len(EF.find(cd4, {"support": 100.0}, effort=False)) >= 1


def test_effort_grade():
    sig = {"t": 1000, "dir": 1, "entry": 101.5, "stop": 100.0, "R": 1.5}
    bm = np.array([1000, 1060, 1120], float)
    assert EF.grade(sig, bm, np.array([102, 103, 104.0]), np.array([101, 101, 101.0]), np.array([102, 103, 104.0]))["result"] == "target"
    assert EF.grade(sig, bm, np.array([102, 102, 102.0]), np.array([99.9, 101, 101.0]), np.array([101, 101, 101.0]))["r"] == -1.0
    g = EF.grade(sig, bm, np.array([102, 102, 102.0]), np.array([101, 101, 101.0]), np.array([101, 101, 102.25]))
    assert g["result"] == "time" and g["r"] == pytest.approx(0.5)


def test_effort_build_on_a_saved_footprint(tmp_path):
    from live import footprint as FP
    bk = FP.Book()
    bk.set_keys({"K1": ("S9", "S9")})
    t915 = _ts(DAY, 9, 15)
    rng = np.random.default_rng(3)
    px = 200.0
    for m in range(240):
        minute = int(t915 + 60 * m)
        for _ in range(6):
            px += rng.normal(0, 0.05)
            bk.add("K1", minute, round(px, 2), float(rng.integers(1, 50)), 1 if rng.random() > 0.5 else -1)
    bk.save(tmp_path)
    out = EF.build(tmp_path, "upstox", log=lambda m: None)
    assert out["days"] in (0, 1) and (tmp_path / "effort" / f"{DAY}.json").exists()
    assert set(out) >= {"effort", "touch", "rules"}


def test_rules_and_wiring():
    d = json.loads((ROOT / "rules" / "doors.json").read_text())
    e = json.loads((ROOT / "rules" / "effort.json").read_text())
    x = json.loads((ROOT / "rules" / "exit_shadow.json").read_text())
    assert d["check"] == "09:45" and d["value_area"] == 0.7 and e["z_min"] == 2.5 and e["tf"] == 5
    assert x["challengers"]["doors_exit"]["kind"] == "doors" and x["challengers"]["gap_wait"]["gap_pct"] == 0.6
    import inspect
    from live import engine, selfcheck
    assert "_xs.build_all" in inspect.getsource(engine)
    api = (ROOT / "webapp" / "live_api.py").read_text()
    assert '"doors": DR.summary(dd)' in api and '"effort": EF.summary(dd)' in api
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    assert "Shadow tests:" in js and "Opening doors" in js and "Effort vs result at a level" in js
    c = [y for y in selfcheck.static_checks() if y["id"] == "exit_shadow"]
    assert c and c[0]["ok"] and "doors" in c[0]["detail"]
