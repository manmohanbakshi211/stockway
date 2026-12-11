"""3.58 (Mandeep, 11 Dec 2026, 18:36: "yes purana sab fix karo", to also cutting the Strategy Lab's 3-year bar
table): every Lab job and every download reads the recorded days only (lab/histwin.py); a Lab job on too few recorded
days waits and saves nothing, so the earlier results and trained models stay; the learnings are copied once."""
import datetime as dt
import inspect
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from lab import histwin as H

ROOT = Path(__file__).resolve().parents[1]
REAL_WINDOW = True


def _bars(days, n_per_day=3):
    rows = []
    for d in days:
        for b in range(n_per_day):
            for di in (1, -1):
                rows.append({"sym": "NIFTY", "date": d, "bar": b, "tod": 10.0 + 5 * b, "dir": di, "premium": 100.0,
                             "pnl_std": 10.0 * di})
    return pd.DataFrame(rows)


def _days(start, n):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def test_bullets():
    j = json.loads((ROOT / "rules" / "history_window.json").read_text())
    assert j["lab_min_days"] == 60 and H.lab_min_days() == 60
    assert "lab/*.json" in j["snapshot"] and not any("token" in s or "dhan_" in s for s in j["snapshot"])


def test_lab_cut_waits_on_too_few_days():
    old = _bars(_days(dt.date(2025, 1, 6), 300))
    new = _bars(_days(dt.date(2026, 11, 4), 14))
    with pytest.raises(H.TooFew) as e:
        H.lab_cut(pd.concat([old, new]))
    assert "60 recorded days" in str(e.value) and "has 14" in str(e.value)
    assert H.lab_cut(pd.DataFrame()).empty                     # an empty table passes (callers say "no history yet")
    ok = H.lab_cut(pd.concat([old, _bars(_days(dt.date(2026, 11, 4), 61))]))
    assert pd.to_datetime(ok["date"]).dt.date.min() >= dt.date(2026, 11, 4) and H.days(ok) == 61


def test_floor_split_files():
    assert H.floor(dt.date(2015, 1, 1)) == dt.date(2026, 11, 4) and H.floor(dt.date(2026, 12, 1)) == dt.date(2026, 12, 1)
    assert H.floor("2014-01-01") == "2026-11-04" and H.floor(None) == dt.date(2026, 11, 4)
    assert H.split([], wanted="2025-01-01") == "2025-01-01"
    ds = [d.isoformat() for d in _days(dt.date(2026, 11, 4), 10)]
    assert ds[0] < H.split(ds, 0.6, "2025-01-01") <= ds[-1]      # a split inside the window, not before it
    fs = [Path(f"raw_{t}.parquet") for t in ("2024-09", "2026-10-28", "2026-11", "2026-11-25", "2026-12-02")]
    assert [f.stem for f in H.files(fs)] == ["raw_2026-11", "raw_2026-11-25", "raw_2026-12-02"]


def test_load_or_build_reads_the_window(tmp_path, monkeypatch):
    from lab import factory as F
    (tmp_path / "lab").mkdir()
    df = pd.concat([_bars(_days(dt.date(2025, 3, 3), 40)), _bars(_days(dt.date(2026, 11, 4), 5))])
    for k in F.FEATURES:
        df[k] = 0.0
    for e in F.all_exits():
        df["pnl_" + e] = 1.0
    df.to_parquet(F.cache_path(tmp_path), index=False)
    with pytest.raises(H.TooFew):
        F.load_or_build(tmp_path, log=lambda m: None)
    monkeypatch.setattr(H, "lab_min_days", lambda: 5)
    got = F.load_or_build(tmp_path, log=lambda m: None)
    assert H.days(got) == 5 and pd.to_datetime(got["date"]).dt.date.min() >= dt.date(2026, 11, 4)
    assert len(pd.read_parquet(F.cache_path(tmp_path))) == len(df)        # the saved table itself is untouched


def test_daytype_and_expmove_keep_their_models(tmp_path):
    from lab import daytype as DT, expmove as EM
    for f in (DT.MODEL, DT.OUT, EM.MODEL, EM.OUT):
        (tmp_path / f).write_text('{"old": true}')
    t = pd.DataFrame({k: [0.0] * 4 for k in DT.BASE_COLS + list(DT.cfg()["facts"])})
    t["sym"], t["date"] = "NIFTY", [d.isoformat() for d in _days(dt.date(2026, 11, 4), 4)]
    r = DT.learn(tmp_path, log=lambda m: None, df=t)
    assert "needs" in (r.get("note") or "") and json.loads((tmp_path / DT.OUT).read_text()) == {"old": True}
    EM._save(tmp_path, {"ok": False, "why": "not enough years"}, keep=True)
    assert json.loads((tmp_path / EM.OUT).read_text()) == {"old": True}
    (tmp_path / EM.MODEL).unlink()                                     # no trained model: the note is written as before
    EM._save(tmp_path, {"ok": False, "why": "not enough years"}, keep=True)
    assert json.loads((tmp_path / EM.OUT).read_text())["ok"] is False
    src = inspect.getsource(EM.learn)
    assert '"not enough years", "as_of": time.time()}, keep=True)' in src


def test_disha_keeps_its_model_when_nothing_is_learnt(tmp_path):
    from lab import disha as DS
    (tmp_path / DS.MODEL).write_text("old model")
    (tmp_path / DS.OUT).write_text('{"old": true}')
    df = pd.DataFrame({"sym": ["NIFTY"] * 3, "date": ["2026-11-04", "2026-11-05", "2026-11-06"], "tod": [60.0] * 3})
    DS.learn(tmp_path, log=lambda m: None, df=df)
    assert (tmp_path / DS.MODEL).read_text() == "old model" and json.loads((tmp_path / DS.OUT).read_text()) == {"old": True}


def test_situation_and_router_wait_without_saving(tmp_path):
    from lab import factory as F, router_lab as RL, situation as SI
    (tmp_path / "lab").mkdir()
    _bars(_days(dt.date(2026, 11, 4), 6)).assign(day_range=0.0, day_ret=0.0, gap=0.0, vix=12.0, dte=2.0, d_trend=0.0) \
        .to_parquet(F.cache_path(tmp_path), index=False)
    (tmp_path / SI.OUT).write_text('{"old": true}')
    rule = {"id": "r1", "dir": 1, "conds": [["tod", "<", 400.0]], "win": [0, 400], "exit": "std", "max_day": 3, "syms": ["NIFTY"]}
    r = SI.learn(tmp_path, log=lambda m: None, rules=[rule])
    assert r.get("kept") and "60 recorded days" in r["note"] and json.loads((tmp_path / SI.OUT).read_text()) == {"old": True}
    (tmp_path / RL.OUT).write_text('{"old": true}')
    r2 = RL.run(tmp_path, log=lambda m: None)
    assert r2.get("kept") and json.loads((tmp_path / RL.OUT).read_text()) == {"old": True}


def test_pattern_learning_keeps_the_lab_result(tmp_path):
    from lab import pattern_learn as PL
    c = PL.cfg()["lab"]
    (tmp_path / "lab").mkdir()
    df = _bars(_days(dt.date(2026, 11, 4), 6))
    for p in c["patterns"]:
        df[p] = 1.0
    df["pnl_" + c["exit"]] = 5.0
    df["ret_b6"] = 0.1
    for sp in c["dims"]:
        if sp.get("fact") and sp["fact"] not in df.columns:
            df[sp["fact"]] = 0.0
    df.to_parquet(tmp_path / "lab" / "factory_bars.parquet", index=False)
    (tmp_path / "lab" / PL.OUT).write_text(json.dumps({"lab": {"days": 500, "verdict": "old"}}))
    PL.run(tmp_path, log=lambda m: None)
    lab = json.loads((tmp_path / "lab" / PL.OUT).read_text())["lab"]
    assert lab["verdict"] == "old" and lab["days"] == 500 and "waits for 60" in lab["kept"]


def test_downloads_start_at_the_window(tmp_path, monkeypatch):
    from lab import bhav
    b = bhav.Bhavcopy(tmp_path, lambda m: None)
    window = [dt.date(2026, 11, 4) + dt.timedelta(days=i) for i in range(30)]
    b.done = {"ok": [d.isoformat() for d in window], "missing": []}
    logs = []
    b.log = logs.append
    b.download(dt.date(2015, 1, 1), end=window[-1])               # 2015 asked: only the window is due (all done)
    assert logs == ["End-of-day history is up to date."]
    for mod, needle in (("lab.upstox_hist", "start = _hw.floor(start)"), ("lab.data", "start = _hw.floor(start)"),
                        ("lab.stock_hist", "start = _hw.floor(start)"), ("lab.scenario", "start=_hw.since().isoformat()"),
                        ("lab.eod_study", "start=_hw.since().isoformat()")):
        assert needle in inspect.getsource(__import__(mod, fromlist=["x"])), mod
    srv = (ROOT / "webapp" / "server.py").read_text()
    assert "dt.date(2015, 1, 1)" not in srv and srv.count("start = _hw.floor(dt.date(end.year - years, end.month, 1))") == 2


def test_radar_prices_and_news_from_the_window(tmp_path, monkeypatch):
    from radar import market, news, pipeline
    asked = []

    def fake(symbol, start):
        asked.append(start)
        idx = pd.date_range("2026-10-01", "2026-12-10", freq="B")
        return pd.DataFrame({"Open": 1.0, "High": 2.0, "Low": 0.5, "Close": 1.5, "Volume": 10.0}, index=idx)
    monkeypatch.setattr(market, "_download", fake)
    df = market.load_ticker("t", "^X", "2015-01-01", str(tmp_path))
    assert asked == ["2026-11-04"] and df.index.min() >= pd.Timestamp("2026-11-04")
    years = [p[0] for p in news._periods(pd.Timestamp("2026-12-11"))]
    assert years == [2026]
    assert "research now reads only the recorded days" in inspect.getsource(pipeline.train)


def test_line_book_splits_inside_the_window():
    from lab import levelbook as LB
    assert "_hw.split([x[\"date\"] for x in ev]" in inspect.getsource(LB.build)


def test_regression_tool_uses_the_saved_period():
    src = (ROOT / "tools" / "lab_regression.py").read_text()
    assert '(st.get("period") or {}).get("train")' in src and "F.Book(bars)" in src


def test_snapshot_copies_learnings_once_never_secrets(tmp_path):
    from live import freshstart as FS
    (tmp_path / "lab").mkdir()
    (tmp_path / "lab" / "factory.json").write_text('{"rules": {}}')
    (tmp_path / "daytype.joblib").write_text("m")
    (tmp_path / "upstox_token.json").write_text("SECRET")
    (tmp_path / "dhan_auto_state.json").write_text("SECRET")
    r = FS.snapshot_learnings(tmp_path, log=lambda m: None)
    out = tmp_path / FS.SNAP_DIR
    assert sorted(r["copied"]) == ["daytype.joblib", "lab/factory.json"] and (out / "lab" / "factory.json").exists()
    assert not list(out.rglob("*token*")) and not list(out.rglob("dhan_*"))
    assert (tmp_path / "lab" / "factory.json").exists() and (tmp_path / "daytype.joblib").exists()   # copied, not moved
    assert FS.snapshot_learnings(tmp_path, log=lambda m: None) == {"skipped": "already done"}
    assert "snapshot_learnings" in inspect.getsource(__import__("webapp.server", fromlist=["x"])._startup)


def test_every_reader_goes_through_the_window():
    import importlib
    for m in ("lab.factory", "lab.situation", "lab.router_lab", "lab.daytype", "lab.disha", "lab.pattern_learn",
              "lab.walk", "lab.edge", "lab.rider_lab", "radar.market", "radar.news", "radar.pipeline"):
        assert "histwin" in inspect.getsource(importlib.import_module(m)), m
    from lab import factory as F
    src = inspect.getsource(F.load_or_build)
    assert src.count("_hw.lab_cut(") == 3
    from live import engine
    assert 'except Exception as e:\n                log(f"Rule search: {e}")' in inspect.getsource(engine.LiveEngine._nightly_lab)
    from live import selfcheck
    c = [x for x in selfcheck.static_checks() if x.get("key", x.get("id")) == "recorded_days_only"]
    assert c and c[0]["ok"] and "3.58" in c[0]["name"] + c[0].get("detail", "")


def test_child_process_hook_is_test_only(monkeypatch):
    import os
    assert os.environ.get(H.TEST_OPEN) is None and H.since() == dt.date(2026, 11, 4)   # the real window here
    monkeypatch.setenv(H.TEST_OPEN, "1")
    assert H.since() == dt.date(2000, 1, 1) and H.lab_min_days() == 0
    from live import selfcheck
    c = [x for x in selfcheck.static_checks() if x.get("key", x.get("id")) == "recorded_days_only"]
    assert c and not c[0]["ok"]                       # the app with the test hook set is flagged
