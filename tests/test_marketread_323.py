"""3.23 Market read (live/marketread.py): every direction read side by side, counted, with its record; reads only."""
import datetime as dt
import json
from types import SimpleNamespace

from lab import daytype as DT, disha as DS
from live import marketread as MR
from live.clock import IST

DAY = "2026-12-03"


def _e(tmp_path, regimes=None, metrics=None, rider=None):
    return SimpleNamespace(data_dir=tmp_path, clock=SimpleNamespace(now=lambda: dt.datetime(2026, 12, 3, 11, 30, tzinfo=IST)),
                           regimes=regimes or {}, metrics=metrics or {}, rider=SimpleNamespace(read=rider or {}))


def test_every_read_with_its_record_and_the_count(tmp_path, monkeypatch):
    (tmp_path / "disha.json").write_text(json.dumps({"checkpoints": {"120": {"champion": {"acc": 54.9, "acc_base": 49.7}}}}))
    (tmp_path / "daytype.json").write_text(json.dumps({"trusted": True, "trend_dir_hint": 83.6}))
    monkeypatch.setitem(DS.NOW, "NIFTY", {"day": DAY, "at": "11:15", "p_up": 62.0, "trusted": False})
    monkeypatch.setitem(DT.NOW, "NIFTY", {"day": DAY, "at": "10:15", "trend": True, "dir": -1, "p": 71.0,
                                          "probs": {"trend": 71.0, "range": 25.0, "quiet": 4.0}})
    e = _e(tmp_path, regimes={"NIFTY": {"label": "Trend up"}}, metrics={"NIFTY": {"buildup_sign": -1, "buildup": "Short build-up", "pcr": 0.8}},
           rider={"NIFTY": {"readings": {"up": {"agree": {"families": 4}}, "down": {"agree": {"families": 1}}}}})
    v = MR.read(e, "nifty")
    r = {x["id"]: x for x in v["reads"]}
    assert r["disha"]["says"] == "up" and "54.9%" in r["disha"]["record"] and r["disha"]["strength"] == 24
    assert r["daytype"]["says"] == "down" and "83.6%" in r["daytype"]["record"] and r["daytype"]["trusted"] is True
    assert r["regime"]["says"] == "up" and r["rider"]["says"] == "up" and r["options"]["says"] == "down"
    assert v["count"] == {"up": 3, "down": 2, "none": 1} and v["conflict"] and v["summary"].startswith("Mixed: 3 say up, 2 say down")
    assert r["odrive"]["says"] == "none"                          # 3.25: the opening drive, no bars in this fake engine
    assert "mind_small" not in r                                   # no MindGame object: those reads are left out


def test_stocks_use_the_nifty_reads_and_quiet_means_no_view(tmp_path, monkeypatch):
    monkeypatch.setitem(DT.NOW, "NIFTY", {"day": DAY, "at": "10:15", "trend": False, "dir": 0, "probs": {"trend": 20, "range": 70, "quiet": 10}})
    monkeypatch.setitem(DS.NOW, "NIFTY", {"day": "2026-12-02", "p_up": 70})                 # yesterday's read: ignored
    v = MR.read(_e(tmp_path), "RELIANCE")
    r = {x["id"]: x for x in v["reads"]}
    assert r["daytype"]["says"] == "none" and "range day" in r["daytype"]["detail"] and r["daytype"]["of"] == "NIFTY"
    assert r["disha"]["says"] == "none" and v["count"]["up"] == 0 and v["summary"] == "No read has a direction right now"


def test_mindgame_lean_without_ai(tmp_path):
    class MG:
        big = {}

        def small(self, sym, tfs):
            return ({"1m": {"score": 0.6, "items": [], "control": "buyers"}, "3m": {"score": 0.5, "items": [], "control": "buyers"},
                     "5m": {"score": 0.1, "items": [], "control": "balanced"}}, {})
    v = MR.read(_e(tmp_path), "NIFTY", MG())
    r = {x["id"]: x for x in v["reads"]}
    assert r["mind_small"]["says"] == "up" and r["mind_big"]["says"] == "none"
