"""3.19 alert quality score (live/quality.py), the Quality pick account and the Telegram shadow comparison."""
import datetime as dt
import json
import sqlite3

from live import books as BK, quality as Q
from live.clock import IST


def _ts(day: str, hhmm: str) -> float:
    return dt.datetime.fromisoformat(f"{day}T{hhmm}:00").replace(tzinfo=IST).timestamp()


def _db(path, rows, alerts=()):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE outcomes (alert_id INTEGER PRIMARY KEY, source TEXT, day TEXT, ts REAL, sym TEXT, kind TEXT, "
              "direction TEXT, severity INTEGER, is_index INTEGER, o60 REAL, resolved_ts REAL)")
    c.execute("CREATE TABLE alerts (id INTEGER PRIMARY KEY, ts REAL, day TEXT, source TEXT, sym TEXT, kind TEXT, "
              "direction TEXT, severity INTEGER, data TEXT)")
    for i, (day, kind, ix, hhmm, o60, sev) in enumerate(rows, 1):
        t = _ts(day, hhmm)
        c.execute("INSERT INTO outcomes VALUES (?,?,?,?,?,?,?,?,?,?,?)", (i, "upstox", day, t, "X", kind, "up", sev, ix, o60, t + 3600))
    for i, day, sev, data in alerts:
        c.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?,?,?,?)", (i, 0, day, "upstox", "X", "k", "up", sev, json.dumps(data)))
    c.commit()
    c.close()


def test_small_groups_lean_on_their_bigger_group():
    c = {**Q.DEFAULTS}
    rows = [("good", 0, _ts("2026-12-01", "10:30"), 5.0)] * 300 + [("bad", 0, _ts("2026-12-01", "10:30"), -5.0)] * 300
    rows += [("lucky", 1, _ts("2026-12-01", "10:30"), 40.0)] * 3          # 3 alerts at +40%: can't top the list
    m = {"sums": Q.fit(rows, c)}
    qg, ng, _ = Q.score(m, "good", 0, _ts("2026-12-02", "10:30"), c)
    qb, _, _ = Q.score(m, "bad", 0, _ts("2026-12-02", "10:30"), c)
    ql, nl, _ = Q.score(m, "lucky", 1, _ts("2026-12-02", "10:30"), c)
    assert qg > 3.5 and qb < -3.5 and ng == 300 and nl == 3
    assert ql < qg                                                          # shrunk toward the overall average
    assert Q.fit([("x", 0, _ts("2026-12-01", "10:30"), 900.0)], c)["x"][0] == c["clip"]   # one spike is clipped
    assert Q.bucket(_ts("2026-12-01", "09:20"), c) == 0 and Q.bucket(_ts("2026-12-01", "14:30"), c) == 3


def test_learns_only_from_days_before_today(tmp_path):
    db = tmp_path / "live.db"
    _db(db, [("2026-12-01", "orb", 0, "10:00", 10.0, 2)] * 150 + [("2026-12-02", "orb", 0, "10:00", -30.0, 2)] * 150)
    m = Q.learn(db, "2026-12-02")
    assert m["rows"] == 150 and m["sums"]["orb"][0] == 1500.0            # 2 Dec's own alerts are not used
    assert Q.learn(db, "2026-12-03")["rows"] == 300


def test_verdict_take_and_send(monkeypatch, tmp_path):
    db = tmp_path / "live.db"
    _db(db, [("2026-12-01", "orb", 0, "10:00", 10.0, 2)] * 150 + [("2026-12-01", "fade", 0, "10:00", -8.0, 3)] * 150
        + [("2026-12-01", "rare", 0, "10:00", 30.0, 2)] * 20)
    day = dt.datetime.now(IST).date().isoformat()
    m = Q.learn(db, day)
    monkeypatch.setattr(Q, "model", lambda *a, **k: m)
    base = {"direction": "up", "ts": _ts(day, "10:05"), "is_index": 0, "option": {"key": "x"}}
    good = Q.verdict({**base, "kind": "orb"}, tmp_path)
    assert good["take"] and good["send"] and good["q"] >= 2 and good["n"] == 150
    assert not Q.verdict({**base, "kind": "fade"}, tmp_path)["send"]
    assert not Q.verdict({**base, "kind": "rare"}, tmp_path)["send"]       # too few graded alerts of the type
    assert not Q.verdict({**base, "kind": "orb", "option": None}, tmp_path)["take"]
    assert Q.verdict({**base, "kind": "orb", "direction": "info"}, tmp_path) is None
    t = Q.table(m)
    assert t[0]["kind"] == "rare" and any(r["kind"] == "orb" and r["bar"] for r in t)


def test_quality_pick_account_takes_only_alerts_above_the_bar():
    acct = BK.cfg()["books"]["quality"]
    assert acct["pick"] == {"quality": True, "risk_pass": True} and acct["exit_style"] == "chand"
    bs = BK.Books.__new__(BK.Books)
    bs.specs = {"quality": acct}
    a = {"direction": "up", "option": {"key": "x"}, "severity": 2, "kind": "orb", "data": {}}
    assert bs.pick("quality", a) == "no quality score yet"
    a["data"]["quality"] = {"q": 0.4, "take": False}
    assert "below the bar" in bs.pick("quality", a)
    a["data"]["quality"] = {"q": 2.5, "take": True}
    assert bs.pick("quality", a) is None


def test_shadow_compare_old_telegram_list_vs_quality_list(tmp_path):
    db = tmp_path / "live.db"
    _db(db, [("2026-12-03", "k", 0, "10:00", 10.0, 3), ("2026-12-03", "k", 0, "10:00", -20.0, 2),
             ("2026-12-03", "k", 0, "10:00", 4.0, 3)],
        alerts=[(1, "2026-12-03", 3, {"quality": {"send": False}}), (2, "2026-12-03", 2, {"quality": {"send": True}}),
                (3, "2026-12-03", 3, {"quality": {"send": True}}), (4, "2026-12-02", 3, {"quality": {"send": True}})])
    r = Q.compare(db, "2026-12-03")
    d = r["days"][0]
    assert d["day"] == "2026-12-03" and len(r["days"]) == 1
    assert d["old"]["n"] == 2 and d["old"]["avg"] == 7.0 and d["old"]["up_pct"] == 100.0
    assert d["new"]["n"] == 2 and d["new"]["avg"] == -8.0 and d["both"]["n"] == 1
    assert r["total"]["new"]["graded"] == 2


def test_vwap_side_third_list_324(tmp_path, monkeypatch):
    c = Q.cfg()
    assert Q.vwap_wrong("up", -0.3, 0, c) is True and Q.vwap_wrong("up", -0.1, 0, c) is False      # stocks: below -0.15%
    assert Q.vwap_wrong("down", 0.2, 1, c) is True and Q.vwap_wrong("down", 0.05, 1, c) is False   # index: -0.1%
    assert Q.vwap_wrong("up", None, 0, c) is None
    db = tmp_path / "live.db"
    _db(db, [("2026-12-01", "orb", 0, "10:00", 10.0, 2)] * 150)
    day = dt.datetime.now(IST).date().isoformat()
    m = Q.learn(db, day)
    monkeypatch.setattr(Q, "model", lambda *a, **k: m)
    base = {"direction": "up", "ts": _ts(day, "10:05"), "is_index": 0, "option": {"key": "x"}, "kind": "orb"}
    v = Q.verdict(base, tmp_path, vs_vwap_pct=-0.6)
    assert v["send"] and v["vwap_wrong"] is True and not v["send_vwap"]
    v = Q.verdict(base, tmp_path, vs_vwap_pct=0.4)
    assert v["send"] and v["send_vwap"]
    assert not Q.verdict(base, tmp_path)["send_vwap"]                     # VWAP unknown: not in the third list
    db2 = tmp_path / "c.db"
    _db(db2, [("2026-12-03", "k", 0, "10:00", 6.0, 2), ("2026-12-03", "k", 0, "10:00", -9.0, 2)],
        alerts=[(1, "2026-12-03", 2, {"quality": {"send": True, "send_vwap": True}}),
                (2, "2026-12-03", 2, {"quality": {"send": True, "send_vwap": False}})])
    r = Q.compare(db2, "2026-12-03")
    assert r["total"]["new"]["n"] == 2 and r["total"]["vwap"]["n"] == 1 and r["total"]["vwap"]["avg"] == 6.0
