"""Nothing collides: the same checks the System page shows, plus code-level rules. Run after every change."""
import re
from pathlib import Path

REAL_BOOKS = True          # 3.52: checks the real accounts file (tests/conftest.py)
REAL_WINDOW = True         # 3.57: and the real history window

ROOT = Path(__file__).resolve().parents[1]


def _code():
    for p in list((ROOT / "lab").glob("*.py")) + list((ROOT / "live").glob("*.py")) + list((ROOT / "webapp").glob("*.py")):
        yield p, p.read_text()


def test_static_checks_all_pass():
    from radar.config import load_config
    from live import selfcheck
    bad = [c for c in selfcheck.static_checks(load_config()) if c["ok"] is not True]
    assert not bad, bad


def test_runtime_checks_on_a_fresh_app(tmp_path):
    from radar.config import load_config
    from live import selfcheck
    from live.engine import LiveEngine
    e = LiveEngine(load_config, tmp_path)
    bad = [c for c in selfcheck.runtime_checks(e, tmp_path, {"scheduler_age_s": 5}) if c["ok"] is False and c["id"] != "disk"]
    assert not bad, bad


def test_every_dhan_data_call_goes_through_the_shared_limiter():
    """Only lab/dhan.py talks to api.dhan.co for data (it shares one speed limit and one daily count); the token
    keeper may call the renew endpoint. Nothing else calls Dhan directly."""
    allowed = {"dhan.py", "dhan_token.py"}
    offenders = [p.name for p, s in _code() if "https://api.dhan.co" in s and p.name not in allowed]   # (the order-book websocket has its own limit)
    assert not offenders, offenders


def test_token_changes_go_through_the_keeper():
    """Every place the app itself writes a Dhan token holds the keeper's lock (pasting one in Settings is your action)."""
    s = (ROOT / "webapp" / "server.py").read_text()
    lines = s.splitlines()
    for i, line in enumerate(lines):
        if re.search(r'save_user_settings\(\{"lab\.dhan_token"|ch = \{"lab\.dhan_token"', line):
            ctx = "\n".join(lines[max(0, i - 4):i + 1])
            assert "dhan_token.LOCK" in ctx or "lambda tok" in ctx, f"server.py line {i + 1} writes the token without the lock"


def test_one_live_price_feed():
    """Live prices come through ONE feed router (live/feeds.py). 2.52: Kite joins only through it as a backup /
    cross-check, and only live/kite.py talks to Kite. 3.85 (Mandeep: "dhan ... main, upstox backup"): Dhan's Live
    Market Feed is the main feed, created once by the engine and handed to the router; only live/dhanmain.py and the
    3.83 shadow (live/dhanfeed.py, skipped while Dhan is the main feed) open it, within Dhan's 5 connections."""
    s = (ROOT / "live" / "engine.py").read_text()
    assert "api-feed.dhan.co" not in s and s.count("DhanMainFeed(") == 1 and "dhan=dhan, dhan_map=dmap" in s
    import json as _json
    d = _json.loads((ROOT / "rules" / "feeds.json").read_text())["dhan"]
    sh = _json.loads((ROOT / "rules" / "dhan_feed.json").read_text())
    assert 1 <= int(d["connections"]) <= 5 and int(d["max_per_connection"]) <= 5000
    ex = _json.loads((ROOT / "rules" / "dhan_extra.json").read_text())
    cas = 1 if (ex.get("cas") or {}).get("on") else 0                      # 3.89: the closing auction, its own socket
    assert int(d["connections"]) + int(sh.get("connections") or 1) + cas <= 5   # even if all ran, inside Dhan's 5
    assert s.count("FeedRouter(") == 1 and s.count("UpstoxFeed(") == 1 and "KiteFeed(" in s
    assert "ws.kite.trade" not in s and "api.kite.trade" not in s
    offenders = [p.name for p, t in _code() if ("ws.kite.trade" in t or "api.kite.trade" in t) and p.name != "kite.py"]
    assert not offenders, offenders


def test_dhan_options_feed_is_a_shadow_inside_dhans_limits():
    """3.83: the Dhan options feed uses Dhan's Live Market Feed (5 connections x 5,000 instruments; the 200-level order
    book is a separate socket type), one copy per engine, and only records: it never writes the app's prices."""
    import json as _json
    from live import dhanfeed as DF
    c = _json.loads((ROOT / "rules" / "dhan_feed.json").read_text())
    assert 1 <= int(c["connections"]) <= 5 and 0 < int(c["max_instruments"]) <= 5000 * int(c["connections"])
    assert c["mode"] in DF.SUB
    eng = (ROOT / "live" / "engine.py").read_text()
    assert eng.count("DhanOptionFeed(") == 1 and "api-feed.dhan.co" not in eng
    src = (ROOT / "live" / "dhanfeed.py").read_text()
    assert "state.apply" not in src and ".ltp =" not in src and "setattr(" not in src
    offenders = [p.name for p, t in _code() if "//api-feed.dhan.co" in t
                 and p.name not in ("dhanfeed.py", "dhanmain.py", "dhancas.py", "selfcheck.py")]
    assert not offenders, offenders


def test_alert_stream_stays_inside_the_upstox_option_budget():
    """3.79: when a directional alert fires, its option is kept streaming (live/engine.py _alert_stream) up to
    rules/alert_stream.json "max_extra" alert options at once - and that cap is INSIDE the Upstox option budget
    (a dated bullet). So a new alert option must be refused when (a) max_extra alert options are already being
    kept, or (b) adding it would push the total streamed options past option_budget."""
    import datetime as dt
    import inspect
    import json
    import types
    from live import engine as E
    from live.clock import IST

    src = inspect.getsource(E.LiveEngine._alert_stream)
    assert "option_budget" in src and "max_extra" in src          # the cap is checked against the Upstox budget
    assert "_seed_later" in src and "ensure_live" not in src      # a background seed, never a pin / synchronous quote
    assert "_seed_later" in src and "ensure_live" not in src      # a background seed, never a pin / synchronous quote

    cfg = json.loads((ROOT / "rules" / "alert_stream.json").read_text())
    assert cfg.get("on") and int(cfg["max_extra"]) > 0 and int(cfg["keep_min"]) > 0 and cfg["valid_from"]

    now = dt.datetime(2026, 12, 18, 10, 0, tzinfo=IST)           # on/after valid_from
    a = {"id": 1, "sym": "N", "kind": "orb", "severity": 3, "direction": "up", "option": {"key": "K"}}

    class _F:
        def subscribe(self, keys, mode):
            pass

    class _C:
        def ts(self):
            return now.timestamp()

        def now(self):
            return now

    def engine(opt_subs, holds):
        e = object.__new__(E.LiveEngine)
        e.opt_subs, e.pinned, e._alert_stream_holds = set(opt_subs), set(), dict(holds)
        e.feed = _F()
        e.rest = types.SimpleNamespace(quotes=lambda k: {})
        e.state = types.SimpleNamespace(get=lambda k, d=None: None, set_baselines=lambda b: None, apply=lambda t, ts: None)
        e.log = lambda m: None
        e._seed = lambda q, newer_than=None: None
        e._seed_later = lambda keys, why: None                  # 3.79: background seed, no-op here
        e.clock = _C()
        return e

    real_cfg = E.alert_stream_cfg
    E.alert_stream_cfg = lambda: {"on": True, "keep_min": 15, "max_extra": 2, "valid_from": cfg["valid_from"]}
    try:
        e = engine(set(), {"A1": now.timestamp() + 900, "A2": now.timestamp() + 900})
        E.LiveEngine._alert_stream(e, a, now, {"option_budget": 1900})
        assert "K" not in e.opt_subs                          # max_extra alert options already kept: the 3rd waits
        e = engine({f"W{j}" for j in range(1900)}, {})        # the strike window already streams the whole budget
        E.LiveEngine._alert_stream(e, a, now, {"option_budget": 1900})
        assert "K" not in e.opt_subs and len(e.opt_subs) == 1900     # never pushed past the option budget
        e = engine(set(), {})
        E.LiveEngine._alert_stream(e, a, now, {"option_budget": 1900})
        assert "K" in e.opt_subs and len(e.opt_subs) == 1       # the control: room to spare, it streams
    finally:
        E.alert_stream_cfg = real_cfg


def test_system_page_endpoint(tmp_path, monkeypatch):
    import webapp.server as srv
    from fastapi.testclient import TestClient
    with TestClient(srv.app) as c:
        j = c.get("/api/system").json()
        assert {s["id"] for s in j["services"]} >= {"upstox", "dhan", "claude", "telegram", "yahoo", "nse", "kite"}
        assert all(s["roles"] for s in j["services"])
        assert not [x for x in j["checks"] if x["ok"] is False and x["id"] != "disk"]


def test_no_method_is_defined_twice():
    """2.40: a second `def _watch` in LiveEngine silently replaced the watcher loop (no 9:00 auto-start, health monitor,
    keep-awake or nightly Lab from 2.11 to 2.39). Python allows it without a word, so this test does not."""
    import ast
    dup = []
    for p, src in _code():
        for node in ast.walk(ast.parse(src)):
            body = node.body if isinstance(node, (ast.ClassDef, ast.Module)) else None
            if body is None:
                continue
            seen = {}
            for b in body:
                if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    prop = any(isinstance(d, ast.Attribute) and d.attr in ("setter", "getter", "deleter") for d in b.decorator_list)
                    if b.name in seen and not prop:
                        dup.append(f"{p.name}: {getattr(node, 'name', 'module')}.{b.name} (lines {seen[b.name]} and {b.lineno})")
                    seen[b.name] = b.lineno
    assert not dup, dup


def test_replay_one_writer_per_folder_across_processes(tmp_path, monkeypatch):
    """The tick review and the old replay share one lock, even across independent launches."""
    import subprocess
    import sys
    from lab import replaylab as lab, sessionreview
    from live import tape

    (tmp_path / tape.ACTIVE).mkdir()
    attempts = []

    def competing_run(*args):
        probe = """
import sys
from lab import replaylab as lab
lab.pending = lambda *a: []
lab.build_summary = lambda *a: {"days": 0}
result = lab.run(sys.argv[1], days=["1900-01-01"])
assert not result["ok"] and result.get("busy"), result
"""
        subprocess.run([sys.executable, "-c", probe, str(tmp_path)], cwd=ROOT, check=True, timeout=30)
        attempts.append("blocked")

    monkeypatch.setattr(sessionreview, "run", competing_run)
    monkeypatch.setattr(lab, "pending", lambda *a: [])

    def summary(folder, c):
        if folder == tmp_path:
            assert lab.run(tmp_path / "other")["ok"]
            competing_run()
        return {"days": 0}
    monkeypatch.setattr(lab, "build_summary", summary)
    assert lab.run(tmp_path)["ok"]
    assert attempts == ["blocked", "blocked"]
    assert lab.run(tmp_path, days=["1900-01-01"])["ok"]


def test_replay_failure_isolation_and_retry(tmp_path, monkeypatch):
    import pytest
    from lab import replaylab as lab, sessionreview
    from live import tape

    (tmp_path / tape.ACTIVE).mkdir()

    def broken(*args):
        raise OSError("test failure")
    monkeypatch.setattr(sessionreview, "run", broken)
    monkeypatch.setattr(lab, "pending", lambda *a: [])
    monkeypatch.setattr(lab, "build_summary", broken)
    with pytest.raises(OSError, match="test failure"):
        lab.run(tmp_path)
    monkeypatch.setattr(lab, "build_summary", lambda *a: {"days": 2})
    log = []
    assert lab.run(tmp_path, log=log.append)["days"] == 2
    assert any("Session review paused" in msg for msg in log)


def test_invalid_session_worker_preserves_legacy_report(tmp_path):
    import pytest
    from lab import replaylab as lab
    day = "2026-12-21"
    report = tmp_path / lab.DIR / (day + ".json")
    report.parent.mkdir()
    original = b'{"version":"3.69","days":1}'
    report.write_bytes(original)
    with pytest.raises(ValueError, match="isolated replay"):
        lab.run_day(tmp_path, day, dict(lab.cfg(), session_worker=True, scan_replay=False))
    assert report.read_bytes() == original
    assert list(report.parent.iterdir()) == [report]


def test_session_selfcheck_rejects_audit_as_replay_input(monkeypatch):
    from live import selfcheck, tape
    from radar.config import load_config
    monkeypatch.setattr(tape, "INPUT", tape.INPUT | {"detail"})
    status = next(c for c in selfcheck.static_checks(load_config()) if c["id"] == "session_tape")
    assert status["ok"] is False
