"""Regression cases for Replay Lab diagnostics, isolated from all live stores."""
import json
import sqlite3

import pandas as pd

from lab import replaylab as rl, replay_audit as audit
from live import replay, session

REAL_WINDOW = True
DAY = "2026-12-18"
AT = int(session.bounds(DAY)[0]) + 1200


def trade(source, side="PE", **kwargs):
    row = dict(source=source+"#book", sym="ABC", kind="orb", dir=1, side=side, net=100,
               entry_ts=AT, alert_id=11, opt_key="P")
    return dict(row, **kwargs)


def evidence(source, key="P", reason="spread", seconds=0, duplicate=False):
    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE alerts (id,ts,sym,kind,direction,option,source,day);
        CREATE TABLE decisions (id,alert_id,book,why,source,day);
    """)
    aid = 11 if source == "upstox" else 88
    for i in range(1 + int(duplicate)):
        con.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?,?,?)",
                    (aid+i, AT+seconds, "ABC", "orb", "down", json.dumps({"key": key}), source, DAY))
        if reason:
            con.execute("INSERT INTO decisions VALUES (?,?,?,?,?,?)", (i, aid+i, "book", reason, source, DAY))
    result = audit.evidence(con, DAY, source)
    con.close()
    return result


def test_direction_is_buy_sell_and_cannot_replace_option_side():
    a = trade("upstox")
    b = trade("replay", "CE")
    assert rl.fidelity([a], [b])["matched"] == 0
    assert rl.fidelity([a], [trade("replay", dir=-1)])["matched"] == 0
    f = rl.fidelity([a], [trade("replay", opt_key="P2")])
    assert f["matched"] == 1 and f["contract_changes"] == 1
    assert rl.fidelity([a], [trade("replay", entry_ts=AT+120)])["matched"] == 1
    assert rl.fidelity([a], [trade("replay", entry_ts=AT+121)])["matched"] == 0


def test_put_diagnosis_uses_alert_direction_and_foreign_id_without_guessing():
    left = evidence("upstox", reason="taken")
    def first(**args):
        right = evidence("replay", **args)
        f = rl.fidelity([trade("upstox")], [], evidence=(left, right))
        assert not f["pass"] and f["both_ways_pct"] == 0
        return f["diagnosis"]["examples"][0]
    assert first()["reason"] == "spread"
    assert first(key="C")["category"] == "Different option"
    assert first(reason=None)["category"] == "Decision unavailable"
    assert first(reason="taken")["category"] == "Accepted but no matching fill"
    assert first(seconds=121)["category"] == "No corresponding alert"
    assert first(duplicate=True)["category"] == "Multiple possible alerts"
    assert first(key=None)["category"] == "Option unavailable"


def test_unmatched_in_both_directions_only_keeps_small_examples():
    ev = (evidence("upstox"), evidence("replay"))
    rows = [trade("upstox", entry_ts=AT+i) for i in range(12)]
    f = rl.fidelity(rows, [trade("replay", entry_ts=AT-600, alert_id=88)], evidence=ev)
    d = f["diagnosis"]
    assert sum(d["counts"].values()) == 13 and len(d["examples"]) == 8
    assert d["examples"][0]["side"] == "replay"
    assert f["matched"] == 0 and f["pnl_gap"] == 1100
    assert rl.fidelity([], [])["both_ways_pct"] is None


def test_recording_gaps_count_minutes_not_missing_symbols(tmp_path):
    start, end = map(int, session.bounds(DAY))
    path = tmp_path / "recordings"
    path.mkdir()
    pd.DataFrame({"ts": [start, *range(start, end, 60)][:-1]}).to_parquet(path/f"upstox_{DAY}_minutes.parquet")
    assert audit.coverage(tmp_path, DAY) == {"missing": 1, "first": ["15:29"]}
    assert "decisions" in replay.STORE_TABLES


def test_zero_branch_days_are_counted_without_training_or_nan(tmp_path):
    p = tmp_path / rl.DIR
    p.mkdir()
    for day, f in [("2026-12-14", rl.fidelity([trade("upstox")], [])),
                   ("2026-12-15", rl.fidelity([], [trade("replay")])),
                   ("2026-12-16", {"error": "missing database"})]:
        (p/f"{day}.json").write_text(json.dumps(dict(day=day, fidelity=f, branches={})))
    result = rl.build_summary(tmp_path)
    assert result["days"] == 0 and len(result["fidelity_only"]) == 3
    assert result["fidelity"]["days"] == 2 and result["fidelity"]["avg_both_pct"] == 0
    assert result["fidelity"]["unscored_days"] == 1 and not result["fidelity"]["pass_days"]
    json.dumps(result, allow_nan=False)


def test_scorer_works_when_evidence_missing():
    f = rl.fidelity([trade("upstox")], [], evidence=({"error": "old schema"}, {}))
    assert f["diagnosis"]["errors"] == ["Live: old schema"]
    assert f["diagnosis"]["examples"][0]["category"] == "Alert evidence unavailable"


def test_new_run_blocked_by_missing_minutes_or_account_change(tmp_path, monkeypatch):
    from live import books
    from types import SimpleNamespace
    work = tmp_path / rl.DIR / "work" / DAY
    (work / "data").mkdir(parents=True)
    (work / (DAY+".json")).write_text(json.dumps({"status": "closed", "paper": [trade("replay")]}))
    monkeypatch.setattr(rl, "prepare", lambda *a: {"live_paper": [trade("upstox")],
                                                 "_evidence": evidence("upstox")})
    monkeypatch.setattr(rl.subprocess, "Popen", lambda *a, **k: SimpleNamespace(poll=lambda: 0))
    monkeypatch.setattr(rl, "trades_of", lambda *a: ([], {}))
    monkeypatch.setattr(rl, "day_pattern", lambda *a, **k: {})
    con = sqlite3.connect(work/"data"/"live.db")
    con.execute("CREATE TABLE alerts(id,ts,sym,kind,direction,option,source,day)")
    con.close()
    cfg = dict(rl.cfg(), keep_work=True)
    def run(missing, valid):
        monkeypatch.setattr(audit, "coverage", lambda *a: {"missing": missing})
        monkeypatch.setattr(books, "cfg", lambda: {"entry_only":"book","portfolio":{"valid_from":valid}})
        saved = rl.run_day(tmp_path, DAY, cfg)
        assert "_evidence" not in saved and saved["fidelity"]["matched"] == 1
        return saved["fidelity"]
    assert run(0, "2026-12-19")["pass"]
    assert not run(1, "2026-12-19")["pass"]
    changed = run(0, DAY)
    assert changed["policy_mismatch"] and not changed["pass"]
