"""Same-day scheduling uses completed recordings, the session clock and the normal nightly quota."""
import datetime as dt
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from lab import replaylab as rl
from live import replay, session, snapshots

REAL_WINDOW = True
DATE = dt.date(2026, 12, 21)
DAY = DATE.isoformat()
PREV = "2026-12-18"
NOW = dt.datetime.combine(DATE, dt.time(16, 15), rl.IST)


def recording(root, day=DAY):
    rec = root / "recordings"
    rec.mkdir(exist_ok=True)
    for part in replay.PARTS:
        pq.write_table(pa.table({"ts": [1]}), rec / f"upstox_{day}_{part}.parquet")
    return rec


def test_wait_until_recording_closes_and_writer_is_finished(tmp_path):
    rec = recording(tmp_path)
    end = session.session(DATE)["record_until"]
    assert not rl.pending(tmp_path, today=end-dt.timedelta(seconds=1))
    working = rec/f"upstox_{DAY}.sqlite"
    working.touch()
    assert not rl.pending(tmp_path, today=NOW)
    working.unlink()
    assert rl.pending(tmp_path, today=NOW.astimezone(dt.timezone.utc)) == [DAY]
    assert not rl.pending(tmp_path, today=DATE)
    assert not rl.pending(tmp_path, dict(rl.cfg(), same_day=False), today=NOW)


@pytest.mark.parametrize("part", replay.PARTS)
def test_never_queue_missing_broken_or_empty_parts(tmp_path, part):
    rec = recording(tmp_path)
    path = rec/f"upstox_{DAY}_{part}.parquet"
    path.unlink()
    assert not rl.pending(tmp_path, today=NOW)
    path.write_bytes(b"incomplete")
    assert not rl.pending(tmp_path, today=NOW)
    pq.write_table(pa.table({"ts": []}), path)
    assert not rl.pending(tmp_path, today=NOW)


def test_today_precedes_backlog_and_is_published_once(tmp_path, monkeypatch):
    for day in (DAY, PREV, "2026-12-17", "2026-12-22"):
        recording(tmp_path, day)
    snapshots.take(tmp_path, PREV)
    assert rl.pending(tmp_path, today=NOW) == [DAY, PREV, "2026-12-17"]
    seen = []
    def run(root, day, *args):
        if seen:
            assert rl.view(root)["fidelity_only"][0]["day"] == DAY
        seen.append(day)
        data = dict(day=day, version=rl._version(), branches={}, alerts=1, trades=[], seconds=1,
                    unseen=False, fidelity=rl.fidelity([], []))
        result = root / rl.DIR / f"{day}.json"
        result.parent.mkdir(exist_ok=True)
        result.write_text(json.dumps(data))
        return data
    monkeypatch.setattr(rl, "run_day", run)
    monkeypatch.setattr(rl, "_deadline", lambda *a: dt.datetime.now(rl.IST)+dt.timedelta(hours=6))
    assert rl.run(tmp_path, now=NOW)["done"] == 2
    assert seen == [DAY, PREV]
    assert rl.pending(tmp_path, today=NOW) == ["2026-12-17"]


def test_explicit_request_cannot_force_today_early(tmp_path, monkeypatch):
    recording(tmp_path)
    monkeypatch.setattr(rl, "run_day", lambda *a: pytest.fail("premature replay"))
    monkeypatch.setattr(rl, "_deadline", lambda *a: dt.datetime.now(rl.IST)+dt.timedelta(hours=6))
    assert rl.run(tmp_path, now=NOW.replace(hour=13), days=[DAY,"2026-12-22"])["done"] == 0


def test_pre_reset_replay_only_session_cannot_change_fresh_average(tmp_path):
    folder = tmp_path / rl.DIR
    folder.mkdir()
    for day, n in (("2026-11-27", 0), (PREV, 1)):
        score = dict(live_trades=n, replay_trades=1, both_ways_pct=100 if n else None, pnl_gap_pct=0)
        (folder / f"{day}.json").write_text(json.dumps(dict(day=day, fidelity=score, branches={})))
    summary = rl.build_summary(tmp_path)
    assert summary["fidelity"]["days"] == 1 and summary["fidelity"]["avg_both_pct"] == 100
    assert len(summary["fidelity_only"]) == 2


def test_scan_reports_never_replace_the_nightly_replay(tmp_path, monkeypatch):
    from types import SimpleNamespace
    nightly = tmp_path / rl.DIR / f"{PREV}.json"
    nightly.parent.mkdir()
    nightly.write_text('{"version":"old"}')

    def prepare(root, day, work, c):
        assert work.is_relative_to(nightly.parent / "scan")
        work.mkdir(parents=True)
        (work / f"{day}.json").write_text(json.dumps(dict(status="closed", paper=[], scan_steps=1500)))
        return dict(live_paper=[], unseen=False)

    def start(cmd, **kwargs):
        assert "--scan-replay" in cmd
        return SimpleNamespace(poll=lambda: 0)

    monkeypatch.setattr(rl, "prepare", prepare)
    monkeypatch.setattr(rl.subprocess, "Popen", start)
    monkeypatch.setattr(rl, "day_pattern", lambda *args, **kwargs: {})
    for _ in range(2):
        result = rl.run_day(tmp_path, PREV, dict(rl.cfg(), scan_replay=True))
        assert result["scan_steps"] == 1500 and not result["fidelity"]["pass"]
    assert len(list(nightly.parent.glob(f"scan/run-*/{PREV}.json"))) == 2
    assert nightly.read_text() == '{"version":"old"}'
