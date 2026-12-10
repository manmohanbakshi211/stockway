"""3.11: an index's volume, breadth and buyer / seller flow from its member stocks (lab/idxflow.py), the same code live
and on saved days; the members' download (3.47: recent days only, in data/members); the chart's volume bars."""
import datetime as dt
import json
import math

import numpy as np
import pandas as pd
import pytest

from lab import idxflow as X

DAY = dt.date(2026, 11, 27)


def _t0(d):
    return X.session_start(d)


def _rows5(d, base=100.0, vol=1000.0, drift=0.0):
    t0 = _t0(d)
    out = []
    for k in range(X.SLOTS):
        c = base + drift * k
        out.append([t0 + 300 * k, c - drift / 2, c + 0.5, c - 0.5, c, vol])
    return out


def _days(n, end=DAY):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= dt.timedelta(days=1)
    return sorted(out)


def _write_member(tmp, sym, days, base=100.0, vol=1000.0, drift=0.0):
    rows = []
    for d in days:
        rows += _rows5(d, base, vol, drift)
    df = pd.DataFrame(rows, columns=["ts", "o", "h", "l", "c", "v"])
    df["ts"] = df["ts"].astype(np.int64)
    df.to_parquet(X.member_file(tmp, sym), index=False)


@pytest.fixture
def two_stock_index(tmp_path, monkeypatch):
    cfg = {"TEST": [{"since": "2021-01-01", "weights": {"AAA": 3, "BBB": 1}}],
           "study": {"breakout": {}, "aseem_24": {}}}
    f = tmp_path / "index_members.json"
    f.write_text(json.dumps(cfg))
    monkeypatch.setattr(X, "CFG_FILE", f)
    X._CFG[0] = None
    X._MAT_CACHE.clear()
    X._FILE_CACHE.clear()
    yield tmp_path
    X._CFG[0] = None


def test_members_are_dated_and_scaled():
    w_old = X.members("BANKNIFTY", dt.date(2025, 6, 2))
    w_jan = X.members("BANKNIFTY", dt.date(2026, 1, 15))
    w_now = X.members("BANKNIFTY", dt.date(2026, 11, 27))
    assert len(w_old) == 12 and "YESBANK" not in w_old
    assert len(w_jan) == 14 and "YESBANK" in w_jan and "UNIONBANK" in w_jan
    assert abs(sum(w_now.values()) - 1) < 1e-9 and 0.17 < w_now["HDFCBANK"] < 0.19
    n = X.members("NIFTY", DAY)
    assert len(n) == 50 and max(n, key=n.get) == "HDFCBANK"
    assert set(X.all_members("BANKNIFTY")) >= set(w_old) | set(w_now)
    assert X.members("NOPE", DAY) == {}


def test_slots_aggregates_one_minute_bars():
    t0 = _t0(DAY)
    rows = [[t0 + 60 * i, 100 + i, 101 + i, 99 + i, 100.5 + i, 10] for i in range(10)]
    a = X.slots(rows, t0)
    assert a.shape == (X.SLOTS, 5)
    assert a[0].tolist() == [100, 105, 99, 104.5, 50] and a[1].tolist() == [105, 110, 104, 109.5, 50]
    assert np.isnan(a[2]).all()


def test_facts_volume_breadth_flow_and_relative_volume():
    t0 = _t0(DAY)
    up = X.slots(_rows5(DAY, 100, 1000, drift=0.1), t0)      # AAA rising all day, above yesterday's close
    dn = X.slots(_rows5(DAY, 50, 4000, drift=-0.1), t0)      # BBB falling all day, below yesterday's close
    w = {"AAA": 0.75, "BBB": 0.25}
    prev = {"AAA": 99.0, "BBB": 51.0}
    f = X.facts({"AAA": up, "BBB": dn}, w, prev)
    v0 = (100 * 1000 + 50 * 4000) / 1e7
    assert math.isclose(f["ix_val"][0], v0, rel_tol=1e-9)
    assert math.isclose(f["ix_val_cum"][1], f["ix_val"][0] + f["ix_val"][1])
    assert math.isclose(f["ix_breadth"][10], 0.75 - 0.25)            # weighted: +1 x 0.75, -1 x 0.25
    assert f["ix_up_n"][10] == 1 and f["ix_n"][10] == 2 and f["ix_cover"][10] == 1.0
    assert -1 <= f["ix_updown"][10] <= 1 and np.isnan(f["ix_rvol"]).all()
    # usual value: AAA's bars usually half today's, BBB's equal -> weighted 0.75 x 2 + 0.25 x 1
    prof = {"AAA": (X.bar_value(up) / 2, np.cumsum(X.bar_value(up) / 2)), "BBB": (X.bar_value(dn), np.cumsum(X.bar_value(dn)))}
    f2 = X.facts({"AAA": up, "BBB": dn}, w, prev, prof)
    assert math.isclose(f2["ix_rvol"][5], 0.75 * 2 + 0.25 * 1, rel_tol=1e-6)
    assert math.isclose(f2["ix_rvol_cum"][5], 0.75 * 2 + 0.25 * 1, rel_tol=1e-6)
    # live: a bar 40% done is compared with 40% of its usual value (not the whole bar)
    part = {"AAA": up.copy(), "BBB": dn.copy()}
    for a in part.values():
        a[6, 4] *= 0.4
        a[7:] = np.nan
    f3 = X.facts(part, w, prev, prof, k_last=6, frac_last=0.4)
    assert math.isclose(f3["ix_rvol"][6], 1.75, rel_tol=1e-6)
    # not enough of the index has a price: unknown, not a guess
    f4 = X.facts({"BBB": dn}, w, prev)
    assert np.isnan(f4["ix_breadth"]).all() and f4["ix_cover"][3] == 0.25


def test_profile_and_lab_table_from_member_files(two_stock_index):
    tmp = two_stock_index
    days = _days(25)
    _write_member(tmp, "AAA", days, 100, 1000, 0.05)
    _write_member(tmp, "BBB", days, 50, 2000, -0.05)
    m = X.matrix(tmp, "AAA")
    assert m[0] == days and m[1].shape == (25, X.SLOTS, 5)
    pr = X.profile(tmp, "TEST", DAY)
    assert set(pr) == {"AAA", "BBB"}
    i = len(days) - 1                                   # the profile for the last day == the Lab's rolling profile
    assert np.allclose(pr["AAA"][0], m[3][i]) and np.allclose(pr["AAA"][1], m[4][i])
    pc = X.prev_closes(tmp, "TEST", DAY)
    assert math.isclose(pc["AAA"], 100 + 0.05 * 74, rel_tol=1e-6)
    t = X.lab_table(tmp, "TEST", log=lambda s: None)
    assert len(t) == 25 * X.SLOTS and set(X.KEYS) <= set(t.columns)
    last = t[t["date"] == DAY]
    assert np.allclose(last["ix_rvol"].dropna(), 1.0, atol=1e-5)    # same volume every day: 1x usual
    assert X.table_path(tmp, "TEST").exists()
    t2 = X.lab_table(tmp, "TEST", log=lambda s: (_ for _ in ()).throw(AssertionError("rebuilt")))   # cached
    assert len(t2) == len(t)


class _FakeDhan:
    def __init__(self, fail_after=None):
        self.calls, self.bodies, self.fail_after = 0, [], fail_after

    def post(self, path, body):
        from lab.dhan import DhanError
        assert path == "/charts/intraday" and body["exchangeSegment"] == "NSE_EQ" and body["interval"] == "5"
        self.calls += 1
        self.bodies.append(body)
        if self.fail_after is not None and self.calls > self.fail_after:
            raise DhanError("Network error: offline")
        a, b = dt.date.fromisoformat(body["fromDate"]), dt.date.fromisoformat(body["toDate"])
        ts, d = [], a
        while d < b:
            if d.weekday() < 5:
                t0 = _t0(d)
                ts += [t0 + 300 * k for k in range(X.SLOTS)]
            d += dt.timedelta(days=1)
        n = len(ts)
        return {"timestamp": ts, "open": [10.0] * n, "high": [11.0] * n, "low": [9.0] * n, "close": [10.5] * n, "volume": [100] * n}


def test_download_is_resumable_once_a_day_and_through_the_client(two_stock_index, monkeypatch):
    tmp = two_stock_index
    from lab import dhan_ids
    monkeypatch.setattr(dhan_ids, "stock_ids", lambda cache, syms, fetch=True: {"AAA": {"id": 1, "lot": 1}})
    monkeypatch.setattr(X, "MEMBER_DAYS", (DAY - dt.date(2026, 6, 1)).days)
    d = _FakeDhan()
    r = X.download(d, tmp, log=lambda s: None, today=DAY)
    assert r["fetched"] == 1 and d.calls >= 2                       # 90-day windows
    man = json.loads((X.members_dir(tmp) / "manifest.json").read_text())
    assert man["not_at_dhan"] == ["BBB"] and man["syms"]["AAA"]["checked"] == DAY.isoformat()
    df = pd.read_parquet(X.member_file(tmp, "AAA"))
    assert df["ts"].is_unique and len(df) % X.SLOTS == 0
    n0 = d.calls
    X.download(d, tmp, log=lambda s: None, today=DAY)                # once a day
    assert d.calls == n0
    nxt = DAY + dt.timedelta(days=3)
    X.download(d, tmp, log=lambda s: None, today=nxt)                # next day: only from the last saved day
    assert d.calls == n0 + 1 and d.bodies[-1]["fromDate"] == DAY.isoformat()
    df2 = pd.read_parquet(X.member_file(tmp, "AAA"))
    assert df2["ts"].is_unique and df2["ts"].max() > df["ts"].max()      # new days added (3.47: the window slides)


def test_download_stops_on_network_trouble_and_keeps_what_it_has(two_stock_index, monkeypatch):
    tmp = two_stock_index
    from lab import dhan_ids
    monkeypatch.setattr(dhan_ids, "stock_ids", lambda cache, syms, fetch=True: {"AAA": {"id": 1, "lot": 1}, "BBB": {"id": 2, "lot": 1}})
    monkeypatch.setattr(X, "MEMBER_DAYS", (DAY - dt.date(2026, 3, 1)).days)
    r = X.download(_FakeDhan(fail_after=1), tmp, log=lambda s: None, today=DAY)
    assert r["result"] == "network"
    man = json.loads((X.members_dir(tmp) / "manifest.json").read_text())
    assert "checked" not in man["syms"]["AAA"]                       # fetched again next run
    assert X.member_file(tmp, "AAA").exists()                         # the first window is kept
    d = _FakeDhan()
    r = X.download(d, tmp, log=lambda s: None, today=DAY)
    assert r["result"] == "done" and d.bodies[0]["fromDate"] > "2026-03-01"


def test_members_live_in_data_members_and_keep_recent_days_only(two_stock_index, monkeypatch):
    """3.47: the 5-year member archive is cut: files sit in data/members (never data/lab5y) and a refresh drops rows
    older than MEMBER_DAYS; the first fetch asks only for those days."""
    tmp = two_stock_index
    from lab import dhan_ids
    monkeypatch.setattr(dhan_ids, "stock_ids", lambda cache, syms, fetch=True: {"AAA": {"id": 1, "lot": 1}})
    assert X.members_dir(tmp) == tmp / "members" and not (tmp / "lab5y").exists()
    old = _days(5, DAY - dt.timedelta(days=400))                     # an old file with year-old rows
    _write_member(tmp, "AAA", old + [DAY - dt.timedelta(days=10)])
    d = _FakeDhan()
    X.download(d, tmp, log=lambda s: None, today=DAY)
    df = pd.read_parquet(X.member_file(tmp, "AAA"))
    first = dt.datetime.fromtimestamp(int(df["ts"].min()) + X.IST_OFFSET, dt.timezone.utc).date()
    assert first >= DAY - dt.timedelta(days=X.MEMBER_DAYS + 1) and df["ts"].is_unique
    (tmp / "members" / "AAA.parquet").unlink()
    (tmp / "members" / "manifest.json").unlink()
    d2 = _FakeDhan()
    X.download(d2, tmp, log=lambda s: None, today=DAY)
    assert d2.bodies[0]["fromDate"] == (DAY - dt.timedelta(days=X.MEMBER_DAYS)).isoformat() and d2.calls <= 2
    assert not hasattr(X, "START") and not hasattr(X, "DHAN_YEARS")


def test_live_facts_from_the_feed(two_stock_index):
    tmp = two_stock_index
    from live.state import MarketState
    st = MarketState()
    t0 = _t0(DAY)
    for sym, key, base, drift, cp in (("AAA", "K_A", 100.0, 0.1, 99.0), ("BBB", "K_B", 50.0, -0.1, 51.0)):
        st.und_keys[key] = sym
        st.flow_keys.add(key)
        vol = 0
        for i in range(32):                              # 09:15 .. 09:46, a tick a minute
            vol += 500
            px = base + drift * i
            st.apply([{"key": key, "ltp": px, "vol": vol, "bid": px - 0.05, "ask": px - 0.01 if drift > 0 else px + 0.05,
                       "cp": cp}], now_ts=t0 + 60 * i + 30)
    lv = X.Live(tmp, background=False)
    x = lv.compute(st, "TEST", DAY, t0 + 31 * 60 + 40, {"AAA": "K_A", "BBB": "K_B"})
    assert x["members"] == 2 and x["with_price"] == 2 and x["up_n"] == 1
    assert math.isclose(x["breadth"], 0.5) and x["cover"] == 1.0
    assert x["val_day_cr"] is not None and x["rvol_day"] is None           # no history on disk: no "usual" yet
    assert x["buy_share_day"] is not None and "stocks up" in x["words"]
    assert X.slim(x)["breadth"] == 0.5 and "words" not in X.slim(x)
    days = _days(21, DAY - dt.timedelta(days=1))
    _write_member(tmp, "AAA", days, 100, 400, 0.1)
    _write_member(tmp, "BBB", days, 50, 400, -0.1)
    lv2 = X.Live(tmp, background=False)
    y = lv2.compute(st, "TEST", DAY, t0 + 31 * 60 + 40, {"AAA": "K_A", "BBB": "K_B"})
    assert y["rvol_day"] is not None and y["rvol_day"] > 0 and y["prof_stocks"] == 2


def test_chart_volume_today_and_saved_days(two_stock_index):
    tmp = two_stock_index
    prev = _days(2, DAY - dt.timedelta(days=1))
    _write_member(tmp, "AAA", prev, 100, 1000)
    _write_member(tmp, "BBB", prev, 50, 1000)
    t_prev = [_t0(prev[-1]) + 900 * i for i in range(25)]             # 15-minute bars of the previous day
    t_today = [_t0(DAY) + 900 * i for i in range(2)]
    t0 = _t0(DAY)
    today = {"AAA": [[t0 + 60 * i, 1, 1, 1, 100.0, 10.0] for i in range(20)]}
    v = X.chart_volume(tmp, "TEST", t_prev + t_today, 15, today, today=DAY)
    assert math.isclose(v[0], 3 * (100 * 1000 + 50 * 1000) / 1e7)    # three 5-minute bars of both stocks
    assert math.isclose(v[25], 15 * 100 * 10 / 1e7) and math.isclose(v[26], 5 * 100 * 10 / 1e7)
    v1 = X.chart_volume(tmp, "TEST", [_t0(prev[-1]) + 60 * i for i in range(5)], 1, {}, today=DAY)
    assert v1 is None                                                # 1-minute bars of saved days: unknown
    assert X.chart_volume(tmp, "NOPE", t_today, 15, today, today=DAY) is None


def test_engine_tick_attaches_and_alerts_keep_it(two_stock_index):
    from live.engine import LiveEngine
    from live.state import MarketState
    import types

    class Clock:
        def ts(self):
            return _t0(DAY) + 3600

    st = MarketState()
    t0 = _t0(DAY)
    st.und_keys["K_A"] = "AAA"
    st.apply([{"key": "K_A", "ltp": 100.0, "vol": 1000, "cp": 99.0}], now_ts=t0 + 30)
    st.apply([{"key": "K_A", "ltp": 101.0, "vol": 2000}], now_ts=t0 + 90)
    U = lambda key, idx: types.SimpleNamespace(key=key, is_index=idx)
    fake = types.SimpleNamespace(ixlive=X.Live(two_stock_index, background=False), ixflow={}, state=st, clock=Clock(), _prof={},
                                 uni=types.SimpleNamespace(underlyings={"TEST": U("K_T", True), "AAA": U("K_A", False)}),
                                 timers=__import__("collections").defaultdict(float), log=lambda m: None)
    fake._every = lambda name, s, clock_time=True: LiveEngine._every(fake, name, s, clock_time)
    now = dt.datetime.fromtimestamp(t0 + 120, X.IST)
    LiveEngine._ixflow_tick(fake, now)
    assert fake.ixflow["TEST"]["members"] == 2 and fake.ixflow["TEST"]["with_price"] == 1
    assert "Index volume from its stocks" in fake._prof
    src = __import__("inspect").getsource(LiveEngine._emit)
    assert 'a["data"]["ixflow"] = _ix_slim(ixr)' in src and "ts - float(ixr.get(\"as_of\") or 0) <= 300" in src


def test_static_selfcheck_and_lab_job():
    from lab import proc
    from live import selfcheck
    assert "idxflow" not in proc.JOBS                                 # 3.47: the 5-year study is cut
    c = {x["id"]: x for x in selfcheck.static_checks()}
    assert c["index_volume"]["ok"] is True, c["index_volume"]
