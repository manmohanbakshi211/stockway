"""3.47 (Mandeep, 11 Dec 2026): the 5-year code is cut for good, research runs on the live recorded days, and every setup
is tested again in fresh paper accounts (the old trades move to an archive; learnings and the system stay)."""
import datetime as dt
import importlib.util
import inspect
import json
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- the cut
def test_no_five_year_module_rule_tool_or_route_is_left():
    for m in ("lab.dhan_hist", "lab.fiveroot", "lab.fusion5y", "lab.idxflow_study"):
        assert importlib.util.find_spec(m) is None, m
    for f in ("rules/fusion5y.json", "tools/ship_research.py"):
        assert not (ROOT / f).exists(), f
    from lab import proc
    assert not {"fusion5y", "idxflow"} & set(proc.JOBS)
    from live import registry
    assert registry.get("lab5y").get("label") != "5-year Lab rule"
    import webapp.server as S
    paths = {getattr(r, "path", "") for r in S.app.routes}
    assert not [p for p in paths if "lab5y" in p or "fusion5y" in p], paths
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    for bad in ("/api/fusion5y", "/api/factory/lab5y", "src=5y", "draw5y", "massLab", '"5y", "1y"'):
        assert bad not in js, bad


def test_no_python_file_reads_the_five_year_folder():
    hits = []
    for d in ("lab", "live", "webapp", "radar", "tools"):
        for f in (ROOT / d).rglob("*.py"):
            src = f.read_text(errors="ignore")
            if '"lab5y"' in src or "'lab5y'" in src or "dhan_hist" in src or "fusion5y" in src:
                hits.append(str(f.relative_to(ROOT)))
    assert sorted(hits) == ["live/freshstart.py", "live/selfcheck.py"], hits   # moves the leftovers away / checks they are gone


def test_dhan_ids_kept_for_the_live_parts():
    from lab import dhan_ids
    for mod in ("live/mtf.py", "live/dhanintel.py", "live/dhandepth.py", "lab/idxflow.py"):
        assert "dhan_ids" in (ROOT / mod).read_text(), mod
    assert dhan_ids.SCRIP_MASTER.startswith("https://") and callable(dhan_ids.stock_ids)


def test_bigmove_reads_only_the_apps_own_history(tmp_path):
    from lab import bigmove as B
    (tmp_path / "lab5y" / "history" / "AAA").mkdir(parents=True)
    (tmp_path / "lab5y" / "history" / "AAA" / "raw_2026-10.parquet").write_text("x")
    (tmp_path / "history" / "BBB").mkdir(parents=True)
    (tmp_path / "history" / "BBB" / "raw_2026-11.parquet").write_text("x")
    (tmp_path / "history" / "NIFTY").mkdir(parents=True)
    (tmp_path / "history" / "NIFTY" / "raw_2026-11-27.parquet").write_text("x")
    src = B.sources(tmp_path)
    assert set(src) == {"BBB", "NIFTY"} and "AAA" not in src


def test_labs_show_one_lab(tmp_path):
    from lab import daytype, disha, packs, pattern_learn
    assert set(daytype.view(tmp_path, [tmp_path])["labs"]) == {"1y"}
    assert disha.view(tmp_path, [tmp_path, tmp_path / "lab5y"])["labs"] == {}
    assert packs.root(tmp_path) == tmp_path / "packs"
    assert "lab5" not in pattern_learn.view(tmp_path)
    assert "data5" not in inspect.signature(pattern_learn.view).parameters


# ---------------------------------------------------------------- research on the recorded days, every night
def test_recorded_day_research_runs_before_the_history_check():
    from live.engine import LiveEngine
    src = inspect.getsource(LiveEngine._nightly_lab)
    assert src.index("self._recorded_research(log)") < src.index('hist = self.data_dir / "history"')
    assert 'proc.run("fusion"' not in src                                       # once, in _recorded_research
    assert 'proc.run("fusion", self.data_dir' in inspect.getsource(LiveEngine._recorded_research)
    assert "fusion5y" not in inspect.getsource(LiveEngine) and "factory_rules_5y" not in inspect.getsource(LiveEngine)


def test_nightly_runs_the_fusion_lab_without_any_history(tmp_path, monkeypatch):
    import types
    from lab import proc
    from live.engine import LiveEngine
    ran = []
    monkeypatch.setattr(proc, "run", lambda job, d, **kw: ran.append(job))
    fake = types.SimpleNamespace(data_dir=tmp_path, ai=types.SimpleNamespace(enabled=lambda: False), log=lambda m: None,
                                 lab_paused=lambda: False)
    fake._recorded_research = lambda log: LiveEngine._recorded_research(fake, log)
    LiveEngine._nightly_lab(fake)                                               # no data/history at all
    assert ran == ["fusion", "replay_lab", "tape_cloud"]                        # 3.69: the Replay Lab after it; 3.96: then the packing


# ---------------------------------------------------------------- the daily index-member refresh
def test_member_refresh_once_per_complete_session(monkeypatch):
    import webapp.server as S
    from lab import dhan_budget, dhan_token
    monkeypatch.setattr(S, "_market_pause", lambda: False)
    monkeypatch.setattr(S, "_lab_cfg", lambda: {"dhan_client_id": "x", "dhan_token": "y"})
    monkeypatch.setattr(dhan_token, "is_dead", lambda: False)
    monkeypatch.setattr(dhan_budget, "used", lambda: 0)
    m = S.MembersRefresh()
    night = dt.datetime(2026, 12, 11, 1, 20)
    assert m.data_day(night) == dt.date(2026, 12, 10) and m.data_day(dt.datetime(2026, 12, 11, 15, 45)) == dt.date(2026, 12, 11)
    assert m.should_auto_start(night) is True
    m.st.update(status="done", result_day="2026-12-10", finished=night.isoformat())
    assert m.should_auto_start(night + dt.timedelta(hours=6)) is False          # 07:20: same complete day
    assert m.should_auto_start(dt.datetime(2026, 12, 11, 16, 0)) is True        # after the close: the new day
    m.st.update(status="network", finished=night.isoformat())
    assert m.should_auto_start(night + dt.timedelta(minutes=5)) is False        # a failed run waits 15 minutes
    assert m.should_auto_start(night + dt.timedelta(minutes=20)) is True
    monkeypatch.setattr(S, "_lab_cfg", lambda: {})
    assert m.should_auto_start(night + dt.timedelta(minutes=20)) is False       # no Dhan login: never


# ---------------------------------------------------------------- fresh paper accounts
def _db(f: Path, sql: str):
    con = sqlite3.connect(str(f))
    con.executescript(sql)
    con.commit()
    con.close()


def test_fresh_start_moves_old_trades_and_five_year_leftovers_once(tmp_path):
    from live import freshstart as FS
    d = tmp_path
    _db(d / "bench.db", "CREATE TABLE bench_trades (id INTEGER, day TEXT); INSERT INTO bench_trades VALUES (1, '2026-12-03');")
    _db(d / "live.db", "CREATE TABLE paper (id INTEGER, day TEXT); CREATE TABLE kv (k TEXT, v TEXT); INSERT INTO kv VALUES ('watch', '[]');")
    (d / "lab5y" / "history").mkdir(parents=True)
    (d / "fusion5y.json").write_text("{}")
    (d / "recordings").mkdir()
    (d / "recordings" / "upstox_2026-12-03_minutes.parquet").write_text("keep")
    (d / "lab").mkdir()
    (d / "lab" / "factory.json").write_text("{}")
    rep = FS.run(d, log=lambda m: None, now=dt.datetime(2026, 12, 11, 1, 30))
    arch = d / FS.ARCHIVE
    assert not (d / "bench.db").exists() and (arch / "bench.db").exists()      # old trades: moved, not deleted
    with sqlite3.connect(str(arch / "bench.db")) as con:
        assert con.execute("SELECT COUNT(*) FROM bench_trades").fetchone()[0] == 1
    assert (d / "live.db").exists() and "live.db: no trades, kept" in rep["kept"]   # no trades: settings stay
    assert not (d / "lab5y").exists() and (arch / "five_year" / "lab5y" / "history").is_dir()
    assert not (d / "fusion5y.json").exists() and (arch / "five_year" / "fusion5y.json").exists()
    assert (d / "recordings" / "upstox_2026-12-03_minutes.parquet").read_text() == "keep"   # recorded days stay
    assert (d / "lab" / "factory.json").exists()                                 # the Lab's learnings stay
    assert FS.done(d) and json.loads((d / FS.MARKER).read_text())["id"] == "3.47"
    _db(d / "bench.db", "CREATE TABLE bench_trades (id INTEGER, day TEXT); INSERT INTO bench_trades VALUES (2, '2026-12-14');")
    assert FS.run(d, log=lambda m: None) == {"skipped": "already done"}        # once only: new trades are never moved
    assert (d / "bench.db").exists()


def test_fresh_start_moves_a_live_db_with_paper_trades_and_keeps_wal_together(tmp_path):
    from live import freshstart as FS
    d = tmp_path
    con = sqlite3.connect(str(d / "live.db"))
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript("CREATE TABLE paper (id INTEGER, day TEXT); INSERT INTO paper VALUES (1, '2026-12-08');")
    con.commit()
    con.close()
    (d / "paths.db").write_bytes(b"not a database")
    rep = FS.run(d, log=lambda m: None)
    arch = d / FS.ARCHIVE
    assert not (d / "live.db").exists() and not (d / "live.db-wal").exists() and (arch / "live.db").exists()
    with sqlite3.connect(str(arch / "live.db")) as c2:
        assert c2.execute("SELECT COUNT(*) FROM paper").fetchone()[0] == 1
    assert (d / "paths.db").exists() and rep["problems"] and not FS.done(d)       # unreadable: left, tried next start


def test_fresh_start_runs_first_at_app_start_and_never_under_tests():
    import webapp.server as S
    src = inspect.getsource(S._startup)
    assert src.index("freshstart.run(") < src.index("dhan_budget.setup(") < src.index("Thread(target=scheduler_loop")
    assert '"pytest" not in sys.modules' in src
