"""3.25: the 'with the Nifty' gate (4th shadow list) and the opening drive read + strategy file."""
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

from lab import factory as F, packs as P
from live import marketread as MR, quality as Q
from live.clock import IST

ROOT = Path(__file__).resolve().parents[1]


def test_against_the_nifty():
    down_nifty = {"vs_vwap_pct": -0.4, "chg_pct": -0.8}
    assert Q.against_index("up", 0, down_nifty) is True and Q.against_index("down", 0, down_nifty) is False
    assert Q.against_index("up", 0, {"vs_vwap_pct": -0.4, "chg_pct": 0.2}) is False      # both must be against
    assert Q.against_index("up", 1, down_nifty) is None and Q.against_index("up", 0, None) is None


def test_verdict_send_gate(monkeypatch, tmp_path):
    from tests.test_quality_319 import _db, _ts
    db = tmp_path / "live.db"
    _db(db, [("2026-12-01", "orb", 0, "10:00", 10.0, 2)] * 150)
    day = dt.datetime.now(IST).date().isoformat()
    m = Q.learn(db, day)
    monkeypatch.setattr(Q, "model", lambda *a, **k: m)
    a = {"direction": "up", "ts": _ts(day, "10:05"), "is_index": 0, "option": {"key": "x"}, "kind": "orb"}
    v = Q.verdict(a, tmp_path, vs_vwap_pct=0.4, nifty={"vs_vwap_pct": -0.3, "chg_pct": -0.6})
    assert v["send_vwap"] and v["against_index"] is True and not v["send_gate"]
    v = Q.verdict(a, tmp_path, vs_vwap_pct=0.4, nifty={"vs_vwap_pct": 0.3, "chg_pct": 0.6})
    assert v["send_gate"]
    db2 = tmp_path / "c.db"
    _db(db2, [("2026-12-03", "k", 0, "10:00", 5.0, 2), ("2026-12-03", "k", 0, "10:00", -7.0, 2)],
        alerts=[(1, "2026-12-03", 2, {"quality": {"send": True, "send_vwap": True, "send_gate": True}}),
                (2, "2026-12-03", 2, {"quality": {"send": True, "send_vwap": True, "send_gate": False}})])
    r = Q.compare(db2, "2026-12-03")
    assert r["total"]["vwap"]["n"] == 2 and r["total"]["gate"]["n"] == 1 and r["total"]["gate"]["avg"] == 5.0


def _e(hm, spot, chg, open_):
    h, m = map(int, hm.split(":"))
    t0 = dt.datetime(2026, 12, 2, 9, 15, tzinfo=IST).timestamp()
    return SimpleNamespace(data_dir=ROOT / "nope", clock=SimpleNamespace(now=lambda: dt.datetime(2026, 12, 2, h, m, tzinfo=IST)),
                           metrics={"NIFTY": {"spot": spot, "chg_pct": chg}}, regimes={}, rider=SimpleNamespace(read={}),
                           charts=SimpleNamespace(today_bars=lambda s: [[t0, open_, open_, open_, open_, 0]]))


def test_opening_drive_reads_2_dec():
    pc = 25893.3
    spot = 25663.0
    e = _e("09:35", spot, (spot / pc - 1) * 100, 25800.7)                 # 2 Dec: gap -0.36%, -0.53% since the open
    r = MR.opening_drive(e, "NIFTY")
    assert r["says"] == "down" and "gap -0.36%" in r["detail"] and "59%" in r["record"]
    assert MR.opening_drive(_e("09:25", spot, -0.9, 25800.7), "NIFTY")["says"] == "none"           # still forming
    assert MR.opening_drive(_e("12:30", spot, -0.9, 25800.7), "NIFTY")["detail"].startswith("over")
    flat = MR.opening_drive(_e("09:40", 25890.0, 0.0, 25880.0), "RELIANCE")                         # no gap: no view
    assert flat["says"] == "none" and flat["of"] == "NIFTY"
    assert MR.read(e, "NIFTY")["reads"][0]["id"] == "odrive"


def test_opening_drive_strategy_file():
    raw = (ROOT / "rules" / "strategy_files" / "opening_drive.json").read_bytes()
    r = P.check(raw, each=False)
    assert r["fatal"] is None and not r["problems"] and len(r["rules"]) == 16
    used = {c[0] for s in json.loads(raw)["strategies"] for c in s["conds"]}
    assert used <= set(F.FEATURES) and {"gap", "open_fall", "open_rise"} <= used
