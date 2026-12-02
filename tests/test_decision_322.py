"""3.22 decision score (live/decision.py): the judges' categories, day-counted worth, backfitting, the walk-forward
history (quality from the days before only) and the daily check against the quality score alone."""
import datetime as dt
import json
import sqlite3
from types import SimpleNamespace

from live import decision as DC, scoreboard as SB
from live.clock import IST


def test_categories():
    assert DC.regime_cat("Trend up", "up") == "trend with the alert" and DC.regime_cat("Trend down", "up") == "trend against the alert"
    assert DC.regime_cat("Quiet range", "down") == "Quiet range" and DC.regime_cat(None, "up") == "none"
    assert DC.daytype_call({"trend": 20, "range": 70, "quiet": 10}) == "range" and DC.daytype_call(None) == "no read yet"
    assert DC.disha_cat(65, "up") == "agrees strongly" and DC.disha_cat(55, "down") == "against"
    assert DC.disha_cat(35, "up") == "against strongly" and DC.disha_cat(None, "up") == "no read yet"
    p = DC.paths("orb", "up", "PASS", "Range", {"trend": 60, "range": 40}, 58)
    assert p == {"risk": ("PASS",), "regime": ("Range", "orb"), "daytype": ("trend", "orb"), "disha": ("agrees",)}


def test_worth_is_counted_in_days_not_alerts():
    k = 5.0
    one_day = DC.fit_factor([("a",)] * 1000, [3.0] * 1000, ["d1"] * 1000)
    many = DC.fit_factor([("a",)] * 20, [3.0] * 20, [f"d{i}" for i in range(20)])
    assert abs(DC.effect(one_day, ("a",), k) - 3 / 6) < 1e-9          # 1000 alerts on one day = 1 day of record
    assert abs(DC.effect(many, ("a",), k) - 3 * 20 / 25) < 1e-9


def test_backfitting_does_not_count_one_signal_twice():
    rows = []
    for i in range(400):
        good = i % 2 == 0
        rows.append({"day": f"2026-11-{1 + i % 20:02d}", "y": 2.0 if good else -2.0, "q": 0.0,
                     "paths": {"risk": ("PASS" if good else "BLOCK",), "regime": ("Range" if good else "Quiet range", "orb"),
                               "daytype": ("trend", "orb"), "disha": ("no read yet",)}})
    m = DC.fit(rows, {**DC.DEFAULTS, "passes": 3})
    s, parts = DC.score(m, 0.0, rows[0]["paths"])
    assert 1.2 < s < 2.3                                             # about +2, not +4 from two judges saying the same
    assert {p["judge"] for p in parts} == {"risk", "regime", "daytype", "disha"}


def _db(path, days):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE alerts (id INTEGER PRIMARY KEY, data TEXT)")
    c.execute("CREATE TABLE outcomes (alert_id INTEGER, source TEXT, day TEXT, ts REAL, sym TEXT, kind TEXT, is_index INTEGER, "
              "direction TEXT, o60 REAL, resolved_ts REAL)")
    i = 0
    for day in days:
        for j in range(60):
            i += 1
            ts = dt.datetime.fromisoformat(f"{day}T10:{j % 60:02d}:00").replace(tzinfo=IST).timestamp()
            good = j % 3 == 0
            c.execute("INSERT INTO alerts VALUES (?,?)", (i, json.dumps({"risk": {"verdict": "PASS" if good else "BLOCK"}, "regime": "Range"})))
            c.execute("INSERT INTO outcomes VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (i, "upstox", day, ts, "NIFTY", "orb" if j % 2 else "fade", 1, "up", 6.0 if good else -2.0, ts + 3600))
    c.commit()
    c.close()


def test_history_check_and_scoreboard(tmp_path, monkeypatch):
    days = [(dt.date(2026, 11, 2) + dt.timedelta(days=i)).isoformat() for i in range(30)]
    days = [d for d in days if dt.date.fromisoformat(d).weekday() < 5][:16]
    _db(tmp_path / "live.db", days)
    (tmp_path / "daytype_live.json").write_text(json.dumps({"days": [{"day": days[-1], "sym": "NIFTY", "made": 0, "probs": {"trend": 70, "range": 30}}]}))
    rows = DC.history(tmp_path / "live.db", tmp_path, "2026-12-31")
    assert len(rows) == 16 * 60 and rows[0]["q"] == 0.0                # the first day has no earlier record
    assert all(r["paths"]["daytype"][0] == "no read yet" for r in rows if r["day"] != days[-1])
    assert rows[-1]["paths"]["daytype"][0] == "trend"
    monkeypatch.setattr(DC.QL, "cfg", lambda: {**DC.QL.DEFAULTS, "min_q": 0.0, "min_type_n": 1})
    r = DC.check(tmp_path / "live.db", tmp_path, test_n=6)
    assert len(r["by_day"]) == 6 and r["verdict"] in ("wins", "loses") and r["total"]["s"]["n"] == r["total"]["q"]["n"]
    assert r["worth"]["risk"][0]["said"] == "PASS" and r["worth"]["risk"][0]["worth"] > 0
    (tmp_path / "decision_check.json").write_text(json.dumps(r))
    j = {x["id"]: x for x in SB.judges(SimpleNamespace(data_dir=tmp_path), "upstox", "2026-12-31")}
    assert j["decision"]["status"] in ("win", "lose") and "same" in j["decision"]["result"]
