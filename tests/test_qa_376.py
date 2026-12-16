"""3.76 QA fixes (Mandeep, 16 Dec 2026: "pura app achhe se dekho A+ grade level par ki koi bhi dikat na rhe"):
a frozen bid / ask is dropped (AUBANK 960 CE was bought at a 09:01 quote at 10:57), trades a frozen quote already
filled are void, once-a-day jobs and the daily summary survive a restart."""
import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest

from live import badfill
from live.jobsdone import DoneSet
from live.state import MarketState, quote_max_age_for

ROOT = Path(__file__).resolve().parents[1]
K = "NSE_FO|82664"


def _state(max_age=120):
    s = MarketState()
    s.quote_max_age = max_age
    return s


# ------------------------------------------------------------------ the frozen quote
def test_a_quote_left_behind_by_the_price_is_dropped():
    s = _state()
    s.apply([{"key": K, "ltp": 21.1, "bid": 21.05, "ask": 21.2}], now_ts=1000)
    for n, px in enumerate((18.3, 17.1, 16.5)):                     # later ticks: price only, bid / ask 0
        s.apply([{"key": K, "ltp": px, "bid": 0, "ask": 0}], now_ts=1100 + 60 * n)
    i = s.get(K)
    assert i.bid is None and i.ask is None and i.ltp == 16.5
    assert (i.ask or i.ltp) == 16.5                                   # what a paper buy now pays
    assert s.stale_quotes[K][0] == 1 and not s.fresh_quote(K)


def test_a_live_quote_is_kept():
    s = _state()
    for n in range(10):
        s.apply([{"key": K, "ltp": 20 + n * 0.1, "bid": 19.9 + n * 0.1, "ask": 20.1 + n * 0.1}], now_ts=1000 + 60 * n)
    i = s.get(K)
    assert i.bid == pytest.approx(20.8) and i.ask == pytest.approx(21.0) and s.fresh_quote(K) and not s.stale_quotes


def test_a_quiet_option_keeps_its_quote():
    s = _state()                                                      # no trade for long, the quote keeps coming
    s.apply([{"key": K, "ltp": 30.0, "bid": 20.0, "ask": 21.0}], now_ts=1000)
    s.apply([{"key": K, "ltp": 30.0, "bid": 20.5, "ask": 21.5}], now_ts=2000)
    assert s.get(K).ask == 21.5


def test_off_means_as_before():
    s = _state(None)
    s.apply([{"key": K, "ltp": 21.1, "bid": 21.05, "ask": 21.2}], now_ts=1000)
    s.apply([{"key": K, "ltp": 16.5}], now_ts=9000)
    assert s.get(K).ask == 21.2


def test_the_rule_starts_on_its_day(tmp_path):
    assert quote_max_age_for("2026-12-16") is None and quote_max_age_for("2026-12-17") == 120.0
    bad = tmp_path / "q.json"
    bad.write_text("{not json")
    assert quote_max_age_for("2026-12-20", bad) is None


def test_the_accounts_spread_rule_refuses_a_dropped_quote():
    from live.books import Books
    s = _state()
    s.apply([{"key": K, "ltp": 21.1, "bid": 21.05, "ask": 21.2}], now_ts=1000)
    s.apply([{"key": K, "ltp": 16.5}], now_ts=1500)

    class BK:
        @staticmethod
        def _index_syms(a=None):
            return set()
    why = Books._spread_why({"max_spread_pct": 2}, {"sym": "AUBANK", "option": {"key": K}}, s, BK)
    assert why == "no live bid / ask for the option"


# ------------------------------------------------------------------ trades a frozen quote filled are void
class _Store:
    def __init__(self, path):
        from live.store import Store
        self.s = Store(path)

    def __getattr__(self, k):
        return getattr(self.s, k)


def _day(tmp_path):
    from live.clock import IST
    t0 = dt.datetime(2026, 12, 16, 9, 1, tzinfo=IST).timestamp()
    rows = []
    for m in range(0, 130):                                          # 09:01 - 11:10, the quote never changes
        px = 21.1 if m < 20 else round(21.1 - (m - 20) * 0.04, 2)
        rows.append({"ts": t0 + 60 * m, "key": K, "ltp": px, "bid": 21.05, "ask": 21.2})
        rows.append({"ts": t0 + 60 * m, "key": "NSE_FO|1", "ltp": 50 + m * 0.01, "bid": 49.9 + m * 0.01, "ask": 50.1 + m * 0.01})
    (tmp_path / "recordings").mkdir()
    pd.DataFrame(rows).to_parquet(tmp_path / "recordings" / "upstox_2026-12-16_minutes.parquet")
    st = _Store(tmp_path / "live.db")
    entry = t0 + 116 * 60                                            # 10:57
    a = st.add_trade({"day": "2026-12-16", "source": "upstox#five_zones", "sym": "AUBANK", "label": "AUBANK 960 CE",
                      "opt_key": K, "entry_ts": entry, "entry": 21.2, "status": "open", "kind": "day_high", "lots": 4,
                      "lot": 500, "qty": 2000})
    b = st.add_trade({"day": "2026-12-16", "source": "upstox", "sym": "X", "label": "X 50 CE", "opt_key": "NSE_FO|1",
                      "entry_ts": entry, "entry": 51.3, "status": "open", "kind": "orb", "lots": 1, "lot": 100, "qty": 100})
    return st, a, b


def test_a_fill_at_a_frozen_quote_is_void_and_kept(tmp_path):
    st, a, b = _day(tmp_path)
    out = badfill.check_day(st, tmp_path, "2026-12-16", log=lambda m: None)
    assert out["void"] == 1
    rows = {r["id"]: r for r in st.trades(limit=10)} if hasattr(st, "trades") else {}
    with st.lock:
        got = {r["id"]: dict(r) for r in st.db.execute("SELECT id, status, reason FROM paper").fetchall()}
    assert got[a]["status"] == "void" and "frozen quote" in got[a]["reason"]
    assert got[b]["status"] == "open"
    assert rows is not None


def test_run_checks_each_day_once_and_waits_for_the_recording(tmp_path):
    st, a, b = _day(tmp_path)
    r1 = badfill.run(st, tmp_path, log=lambda m: None)
    assert r1 == {"days": ["2026-12-16"], "void": 1}
    assert badfill.run(st, tmp_path, log=lambda m: None) == {"days": [], "void": 0}
    assert badfill.check_day(st, tmp_path, "2026-12-17", log=lambda m: None) in (None, {"void": 0, "trades": []})


def test_frozen_at_needs_time_and_moves():
    c = badfill.DEFAULTS
    rows = [(60.0 * m, 20.0, 19.9, 20.1) for m in range(60)]          # frozen quote but the price never moved
    assert badfill.frozen_at(rows, 3600, c) is None
    rows = [(60.0 * m, 20.0 - m * 0.1, 19.9, 20.1) for m in range(20)]  # moved, but frozen only 19 minutes
    assert badfill.frozen_at(rows, 1200, c) is None


# ------------------------------------------------------------------ once-a-day jobs and the summary survive a restart
class _KV(dict):
    def get(self, k, d=None):
        return super().get(k, d)

    def put(self, k, v):
        self[k] = json.loads(json.dumps(v))


def test_job_markers_survive_a_restart():
    kv = _KV()
    today = dt.date.today().isoformat()
    a = DoneSet(kv)
    a.add(("lab", today))
    a.add(("dayreview", today, "15:45"))
    b = DoneSet(kv)                                                   # the app started again
    assert ("lab", today) in b and ("dayreview", today, "15:45") in b and ("lab", "2000-01-01") not in b
    assert ("lab", dt.date.today()) in b                              # a date and its text are one marker


def test_old_markers_are_pruned():
    kv = _KV()
    d = DoneSet(kv, keep_days=7)
    d.add(("lab", "2000-01-01"))
    d.add(("lab", dt.date.today().isoformat()))
    assert kv["jobs_done"] == [["lab", dt.date.today().isoformat()]]


def test_engine_and_health_use_them():
    eng = (ROOT / "live" / "engine.py").read_text()
    assert "self.brief_done = DoneSet(self.store)" in eng and '("badfill", today)' in eng
    assert "quote_max_age_for(self.clock.now().date().isoformat())" in eng
    h = (ROOT / "live" / "health.py").read_text()
    assert 'health:summary_sent:' in h and "not known after a restart" in h


def test_selfcheck_376():
    from live import selfcheck
    c = [x for x in selfcheck.static_checks() if x.get("id") == "qa_376"]
    assert c and c[0]["ok"], c
