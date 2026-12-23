"""3.69 Replay Lab (lab/replaylab.py) and morning model snapshots (live/snapshots.py)."""
import datetime as dt
import json
import sqlite3
from pathlib import Path

import pytest

from lab import replaylab as RL
from live import snapshots as SN

ROOT = Path(__file__).resolve().parents[1]
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def test_snapshot_takes_patterns_never_secrets_and_prunes(tmp_path):
    (tmp_path / "lab").mkdir()
    for f in ("daytype.joblib", "expmove.joblib", "strict.json", "lab/factory.json", "upstox_token.json", "user_settings.json"):
        (tmp_path / f).write_text(f)
    c = {**RL.cfg(), "snapshot": ["*.joblib", "strict.json", "lab/*.json", "*token*", "user_settings.json"], "keep_snapshots": 2}
    assert SN.take(tmp_path, "2026-12-14", c) == 4 and SN.has(tmp_path, "2026-12-14")
    files = json.loads((SN.path(tmp_path, "2026-12-14") / "snapshot.json").read_text())["files"]
    assert sorted(files) == ["daytype.joblib", "expmove.joblib", "lab/factory.json", "strict.json"]
    assert SN.take(tmp_path, "2026-12-14", c) == 0                       # once a day
    (tmp_path / "strict.json").write_text("later")                         # learned after that morning
    out = tmp_path / "work"
    assert sorted(SN.apply(tmp_path, "2026-12-14", out)) == sorted(files) and (out / "strict.json").read_text() == "strict.json"
    SN.take(tmp_path, "2026-12-15", c)
    SN.take(tmp_path, "2026-12-16", c)
    assert not SN.has(tmp_path, "2026-12-14") and SN.has(tmp_path, "2026-12-16")   # kept 2
    assert SN.apply(tmp_path, "2026-12-01", out) == []


def _live_db(p: Path):
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE alerts (id INTEGER PRIMARY KEY, day TEXT, source TEXT, sym TEXT)")
    con.execute("CREATE TABLE paper (id INTEGER PRIMARY KEY, day TEXT, source TEXT, net REAL)")
    con.execute("CREATE TABLE kv (k TEXT, v TEXT)")
    for d in ("2026-12-11", "2026-12-14", "2026-12-15"):
        con.execute("INSERT INTO alerts(day, source, sym) VALUES (?,?,?)", (d, "upstox", "S1"))
        con.execute("INSERT INTO paper(day, source, net) VALUES (?,?,?)", (d, "upstox#five_index", 100.0))
    con.execute("INSERT INTO kv VALUES ('daily:upstox:2026-12-14', '{}')")
    con.commit()
    con.close()


def test_prepare_cuts_the_day_and_later_and_puts_the_morning_back(tmp_path):
    data = tmp_path / "data"
    (data / "recordings").mkdir(parents=True)
    (data / "lab").mkdir()
    _live_db(data / "live.db")
    (data / "daytype.joblib").write_text("old")
    SN.take(data, "2026-12-14", {**RL.cfg(), "snapshot": ["*.joblib"]})
    (data / "daytype.joblib").write_text("learned later")
    (data / "bigmove.joblib").write_text("made later")                     # did not exist that morning
    work = tmp_path / "work" / "2026-12-14"
    prep = RL.prepare(data, "2026-12-14", work, RL.cfg())
    assert prep["unseen"] and prep["cut_rows"] == 4
    con = sqlite3.connect(work / "data" / "live.db")
    assert con.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 1 and con.execute("SELECT COUNT(*) FROM kv").fetchone()[0] == 2
    assert con.execute("SELECT source FROM alerts").fetchone()[0] == "replay"          # 3.96: the earlier record, under the replay's name
    assert (work / "data" / "daytype.joblib").read_text() == "old" and not (work / "data" / "bigmove.joblib").exists()
    assert (work / "data" / "recordings").is_symlink()
    con.close()
    assert sqlite3.connect(data / "live.db").execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 3   # the real one untouched
    reh = RL.prepare(data, "2026-12-15", tmp_path / "work" / "2026-12-15", RL.cfg())
    assert not reh["unseen"] and "rehearsal" in reh["models"]


def _day(d, unseen, key, by):
    return {"day": d, "unseen": unseen, "pattern": {"key": key}, "alerts": 10, "accounts": {},
            "branches": {"_all": {"trades": 5, **by}}}


def test_the_picker_learns_only_from_earlier_days():
    c = {**RL.cfg(), "min_days": 2, "min_pattern_days": 1}
    days = {
        "2026-12-14": _day("2026-12-14", True, "big · up", {"actual": -100, "all_trail": 500}),
        "2026-12-15": _day("2026-12-15", True, "small · flat", {"actual": 200, "all_trail": -300}),
        "2026-12-16": _day("2026-12-16", True, "big · up", {"actual": -50, "all_trail": 400}),
        "2026-12-17": _day("2026-12-17", True, "small · flat", {"actual": 100, "all_trail": -200}),
        "2026-12-18": _day("2026-12-18", False, "big · down", {"actual": 10, "all_trail": 20}),
    }
    s = RL.summarise(days, c)
    rows = {r["day"]: r for r in s["rows"]}
    assert rows["2026-12-14"]["pick"] == "actual" and "too few" in rows["2026-12-14"]["why"]
    assert rows["2026-12-16"]["pick"] == "all_trail" and "same pattern" not in rows["2026-12-16"]["why"] \
        and "this pattern" in rows["2026-12-16"]["why"]                         # learned from 14 Dec only
    assert rows["2026-12-17"]["pick"] == "actual" and rows["2026-12-17"]["picked"] == 100
    assert rows["2026-12-18"]["pick"] in ("actual", "all_trail") and not rows["2026-12-18"]["unseen"]
    u = s["unseen"]
    assert u["days"] == 4 and u["actual"] == 150 and u["hindsight"] == 500 + 200 + 400 + 100
    assert u["picker"] == -100 + 200 + 400 + 100 and u["fixed"]["all_trail"] == 400 and s["rehearsal"]["days"] == 1
    assert {p["pattern"] for p in s["patterns"]} == {"big · up", "small · flat", "big · down"}


def test_day_pattern_from_what_was_known_by_0945(tmp_path):
    from live import openfacts as OF
    d = tmp_path / "open_facts"
    d.mkdir()
    for x in ("2026-12-09", "2026-12-10", "2026-12-11"):
        (d / f"upstox_{x}.json").write_text(json.dumps({"syms": {"NIFTY": {"r15": 0.2, "rest": 1}}, "v": OF.DAY_V}))
    (d / "upstox_2026-12-14.json").write_text(json.dumps({"syms": {"NIFTY": {"r15": 0.3, "rest": 1, "gap": 0.7}}, "vix": 18.0, "v": OF.DAY_V}))
    p = RL.day_pattern(tmp_path, "2026-12-14")
    assert p["size"] == "big" and p["gap"] == "up big" and p["vix"] == "high" and p["key"] == "big · up big"


def test_run_keeps_to_the_night(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(RL, "run_day", lambda dd, day, c, log, stop, deadline: seen.append(day) or None)
    monkeypatch.setattr(RL, "pending", lambda dd, c=None, today=None: ["2026-12-14", "2026-12-15", "2026-12-16"])
    # 17 Dec 2026: a fixed date (16 Dec 22:00) broke this test once the real clock passed its 08:15 deadline - run()
    # measures the time left against the real clock. The night is now the next Mon-Thu 22:00 still ahead of the clock.
    wed = dt.datetime.now(IST).replace(hour=22, minute=0, second=0, microsecond=0)
    while wed <= dt.datetime.now(IST) or wed.weekday() >= 4:
        wed += dt.timedelta(days=1)
    RL.run(tmp_path, log=lambda m: None, now=wed)
    assert seen == ["2026-12-14", "2026-12-15"]                              # per_night 2 on a weekday
    seen.clear()
    late = dt.datetime.now(IST).replace(hour=8, minute=0, second=0, microsecond=0)
    monkeypatch.setattr(RL, "_deadline", lambda now, c: dt.datetime.now(IST) + dt.timedelta(minutes=5))
    RL.run(tmp_path, log=lambda m: None, now=late)
    assert seen == []                                                       # too close to the morning
    assert json.loads((tmp_path / RL.OUT).read_text())["days"] == 0


def test_wiring():
    from lab import proc
    from live import activity as A
    assert "replay_lab" in proc.JOBS and "replay_lab" in A.JOBS and A.ROUTE_PAGE["replaylab"] == "lab"
    eng = (ROOT / "live" / "engine.py").read_text()
    assert '_p69.run("replay_lab", self.data_dir, log=log, pause=self.lab_paused)' in eng and "_sn.take(self.data_dir, today)" in eng
    js, app = (ROOT / "webapp" / "static" / "live.js").read_text(), (ROOT / "webapp" / "static" / "app.js").read_text()
    assert "async function pageReplayLab" in js and "replaylab: pageReplayLab" in js and '["replaylab", "Replay Lab"]' in app
    assert '@router.get("/api/replay_lab")' in (ROOT / "webapp" / "live_api.py").read_text()
    j = json.loads((ROOT / "rules" / "replay_lab.json").read_text())
    assert j["on"] and j["stop_before"] < "09:00" and not any("token" in p or "settings" in p for p in j["snapshot"])


def test_replay_sends_the_days_vwap():
    """3.69: a replay had no average traded price, so VWAP was missing and every replayed alert failed the funnel's
    must-pass VWAP check (graded C: the five accounts never traded in a replay)."""
    import numpy as np
    from live import replay as RP
    rec = RP.Recording.__new__(RP.Recording)
    t0 = dt.datetime(2026, 12, 11, 9, 15, tzinfo=IST).timestamp()
    rec.bars = {"S1": np.array([[t0, 100, 102, 99, 101, 1000], [t0 + 60, 101, 103, 100, 102, 3000]], float)}
    tp1, tp2 = (102 + 99 + 101) / 3, (103 + 100 + 102) / 3
    assert rec.vwap_at("S1", t0 + 59) == pytest.approx(tp1)                     # the whole first minute seen
    full = rec.vwap_at("S1", t0 + 119)
    assert full == pytest.approx((tp1 * 1000 + tp2 * 3000) / 4000)
    early = rec.vwap_at("S1", t0 + 60)                                           # a quarter of the second minute
    assert tp1 < early < full and rec.vwap_at("S9", t0) is None
    rec.open_ts = t0
    rec.m_ts = np.array([t0, t0 + 60, t0 + 120], np.int64)
    vals = np.full((3, len(RP.COLS)), np.nan)
    vals[:, RP.COLS.index("ltp")] = [200.0, 210.0, 220.0]
    vals[:, RP.COLS.index("vol")] = [100.0, 300.0, 400.0]
    rec.m_val, rec.m_by_key = vals, {"FUT": np.array([0, 1, 2])}
    assert rec.fut_vwap_at("FUT", t0 + 130) == pytest.approx((210 * 200 + 220 * 100) / 300)
    assert rec.fut_vwap_at("FUT", t0 - 10) is None and rec.fut_vwap_at("NONE", t0) is None
    src = (ROOT / "live" / "replay.py").read_text()
    assert 't["atp"] = round(vw, 2)' in src and 't["atp"] = round(fv, 2)' in src


def test_branches_read_the_upstox_recording_for_replayed_trades(monkeypatch):
    from live import exitshadow as XS
    got = {}

    def fake(db, data_dir, source, day, c=None, rec_source=None):
        got.update(source=source, rec=rec_source)
        return [{"acct": "five_index", "actual": -100.0, "all_trail": 300.0},
                {"acct": "five_zones", "actual": 50.0, "all_trail": -20.0}, {"acct": "five_zones", "skipped": "x"}]
    monkeypatch.setattr(XS, "day_rows", fake)
    br = RL.branches(Path("x.db"), "data", "2026-12-11")
    assert got == {"source": "replay", "rec": "upstox"}
    assert br["_all"]["actual"] == -50 and br["_all"]["all_trail"] == 280 and br["_all"]["trades"] == 2
    assert br["five_index"]["all_trail"] == 300
