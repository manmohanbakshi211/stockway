"""3.21 Trials scoreboard (live/scoreboard.py), feed-silence minutes (live/health.py), AI back-off after the plan's
usage limit (live/notify.py)."""
import datetime as dt
import json
import time
from types import SimpleNamespace

from live import books as BK, health as H, notify as N, scoreboard as SB
from live.clock import IST
from live.store import Store


def _trade(st, src, day, net):
    st.add_trade({"source": src, "day": day, "sym": "X", "kind": "k", "status": "closed", "net": net, "lots": 1, "lot": 1,
                  "entry": 1.0, "exit": 1.0})


def _engine(tmp_path, st, today):
    return SimpleNamespace(store=st, data_dir=tmp_path, clock=SimpleNamespace(now=lambda: dt.datetime.combine(today, dt.time(16, 0), IST)),
                           _real_source=lambda: "upstox", books=None, ai=None, health=SimpleNamespace(state={"feed": "ok"}))


def test_accounts_win_lose_mixed_learning_and_due_date(tmp_path, monkeypatch):
    st = Store(tmp_path / "live.db")
    days = [(dt.date(2026, 11, 2) + dt.timedelta(days=i)) for i in range(40)]
    days = [d.isoformat() for d in days if d.weekday() < 5][:22]
    for d in days:
        _trade(st, "upstox", d, -100)                     # main loses 100 a day
        _trade(st, "upstox#good", d, 200)
        _trade(st, "upstox#bad", d, -500)
        _trade(st, "upstox#meh", d, -50)                  # ahead of main but losing money
    for d in days[-5:]:
        _trade(st, "upstox#new", d, 10)
    books = {"good": {"name": "Good", "on": True}, "bad": {"name": "Bad", "on": True}, "meh": {"name": "Meh", "on": True},
             "new": {"name": "New", "on": True}, "none": {"name": "None", "on": True}}
    monkeypatch.setattr(BK, "cfg", lambda: {"books": books, "review": {}})
    e = _engine(tmp_path, st, dt.date.fromisoformat(days[-1]))
    rows = {r["id"]: r for r in SB.accounts(e, "upstox", days[-1])}
    assert rows["good"]["status"] == "win" and rows["bad"]["status"] == "lose" and rows["meh"]["status"] == "mixed"
    assert rows["new"]["status"] == "learning" and rows["new"]["days"] == 5 and rows["new"]["due"] > days[-1]
    assert rows["none"]["status"] == "waiting"
    (tmp_path / "accounts_review.json").write_text(json.dumps({"retired": {"bad": {"since": days[-1], "why": "behind"}}}))
    assert {r["id"]: r for r in SB.accounts(e, "upstox", days[-1])}["bad"]["status"] == "off"


def test_judges_read_the_model_files(tmp_path):
    (tmp_path / "daytype.json").write_text(json.dumps({"trusted": True, "walk": {"accuracy": 60, "base_accuracy": 55, "tested_days": 500}}))
    (tmp_path / "disha.json").write_text(json.dumps({"checkpoints": {"60": {"hhmm": "10:15", "trusted": False, "champion":
        {"acc": 50.2, "acc_base": 49.5, "acc_conf": 55.6, "halves": [{"acc": 44.2}, {"acc": 56.2}]}}}}))
    (tmp_path / "router_lab.json").write_text(json.dumps({"days": 262, "variants": {"router": {"avg_day": -7}, "sells_only": {"avg_day": 276}}}))
    (tmp_path / "strict.json").write_text(json.dumps({"passing": [], "setups": [{"setup": "a"}] * 3, "days": 17}))
    (tmp_path / "situation.json").write_text(json.dumps({"beats_holdout": False}))
    e = _engine(tmp_path, Store(tmp_path / "live.db"), dt.date(2026, 12, 2))
    j = {x["id"]: x for x in SB.judges(e, "upstox", "2026-12-02")}
    assert j["daytype"]["status"] == "win" and j["disha_60"]["status"] == "learning"
    assert j["router_lab"]["status"] == "lose" and "sells_only" in j["router_lab"]["result"]
    assert j["strict"]["status"] == "waiting" and j["strict"]["result"].startswith("0 of 3") and j["situation"]["status"] == "lose"


def test_build_and_base(tmp_path):
    st = Store(tmp_path / "live.db")
    st.put("health:silent:2026-12-02", [{"from": 1, "to": 2, "mins": 91.0}])
    st.put("health:gaps:2026-12-02", [{"from": 1, "to": 2, "mins": 5, "market_mins": 4.0}])
    e = _engine(tmp_path, st, dt.date(2026, 12, 2))
    b = SB.build(e)
    assert b["base"]["days"][0] == {"day": "2026-12-02", "no_price_mins": 91.0, "no_price_times": 1, "app_down_mins": 4.0}
    assert b["base"]["feed_now"] == "ok" and isinstance(b["items"], list)


def test_feed_silence_is_measured_in_market_time(tmp_path):
    st = Store(tmp_path / "live.db")
    e = SimpleNamespace(store=st, running=True, state=SimpleNamespace(last_tick=None))
    h = H.Health.__new__(H.Health)
    h.e, h.silent_from, h.state = e, None, {}
    t0 = dt.datetime(2026, 12, 2, 11, 20, tzinfo=IST).timestamp()
    e.state.last_tick = t0
    h._feed_silence(None, t0 + 30, {"feed_silent_s": 60}, True, True)
    assert h.silent_from is None
    h._feed_silence(None, t0 + 120, {"feed_silent_s": 60}, True, True)
    assert h.silent_from == t0 and h.state["feed"].startswith("silent since")
    e.state.last_tick = t0 + 5400
    h._feed_silence(None, t0 + 5401, {"feed_silent_s": 60}, True, True)
    assert h.silent_from is None and st.get("health:silent:2026-12-02")[0]["mins"] == 90.0
    h._feed_silence(None, t0 + 99999, {"feed_silent_s": 60}, True, False)          # after the close: nothing counted
    assert h.silent_from is None


def test_ai_rests_an_hour_after_the_plans_usage_limit(monkeypatch):
    ai = N.AI(lambda: {"ai": {"provider": "claude_pro", "routing": False}}, log=lambda *a: None)
    monkeypatch.setattr(ai, "enabled", lambda: True)
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise RuntimeError("Your Claude plan's usage limit is reached for now; it resets in a few hours.")
    monkeypatch.setattr(ai, "_ask_routed", boom)
    assert ai.ask("x", auto=True) is None and len(calls) == 1 and ai.paused_until > time.time() + 3000
    assert ai.ask("y", auto=True) is None and len(calls) == 1 and "paused until" in ai.last_error
    assert ai.ask("z", auto=False) is None and len(calls) == 2                          # a question you ask still tries
