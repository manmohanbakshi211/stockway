"""3.12: footprint chart (live/footprint.py): each classified trade by minute and price; candles with price rows,
delta, POC, value area, imbalances; saved per day for the real market only; the chart page's view."""
import datetime as dt
import types

import numpy as np
import pytest

from live import footprint as F

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DAY = dt.date(2026, 11, 30)
T0 = int(dt.datetime.combine(DAY, dt.time(9, 15), IST).timestamp())


def _book():
    b = F.Book()
    b.set_keys({"K_S": ("ABC", "ABC"), "K_F": ("NIFTY", "NIFTY futures (near month)")})
    return b


def test_add_sums_per_minute_and_price_with_ohlc():
    b = _book()
    b.add("K_S", T0, 100.0, 10, 1)
    b.add("K_S", T0, 100.0, 5, -1)
    b.add("K_S", T0, 100.5, 7, 1)
    b.add("K_S", T0, 99.5, 3, -1)
    b.add("NOT_RECORDED", T0, 1.0, 1, 1)
    b.add("K_S", T0, 100.0, 0, 1)                      # nothing traded / no side: ignored
    b.add("K_S", T0, 100.0, 4, 0)
    b.add("K_S", T0 + 60, 101.0, 2, 1)                 # next minute: the first one is filed
    M, P, B, S, BM, O, H, L, C = b.export("K_S")
    assert list(zip(M.tolist(), P.tolist(), B.tolist(), S.tolist())) == [
        (T0, 9950, 0, 3), (T0, 10000, 10, 5), (T0, 10050, 7, 0), (T0 + 60, 10100, 2, 0)]
    assert BM.tolist() == [T0, T0 + 60] and (O[0], H[0], L[0], C[0]) == (100.0, 100.5, 99.5, 99.5)
    assert b.n == 5 and b.day() == DAY.isoformat() and not b.has("NOT_RECORDED")


def test_a_new_day_starts_clean():
    b = _book()
    b.add("K_S", T0, 100.0, 10, 1)
    b.add("K_S", T0 + 86400, 101.0, 1, 1)
    M = b.export("K_S")[0]
    assert M.tolist() == [T0 + 86400] and b.n == 1


def test_candles_rows_delta_poc_value_area_and_imbalance():
    b = _book()
    # one 5-minute candle: prices 100.00 .. 101.00, heavy buying at 100.50 / 100.75 / 101.00 against little selling below
    for m in range(5):
        t = T0 + 60 * m
        b.add("K_S", t, 100.00, 50, -1)
        b.add("K_S", t, 100.25, 30, -1)
        b.add("K_S", t, 100.25, 10, 1)
        b.add("K_S", t, 100.50, 100, 1)
        b.add("K_S", t, 100.50, 5, -1)
        b.add("K_S", t, 100.75, 90, 1)
        b.add("K_S", t, 101.00, 80, 1)
    b.add("K_S", T0 + 300, 101.0, 1, 1)                # the next candle
    r = F.candles(*b.export("K_S"), t0=T0, tf=5, row=0.25)
    c0, c1 = r["candles"]
    assert r["row"] == 0.25 and c0["t"] == T0 + 19800 and c1["t"] == T0 + 300 + 19800
    assert c0["buy"] == 5 * (10 + 100 + 90 + 80) and c0["sell"] == 5 * (50 + 30 + 5) and c0["delta"] == c0["buy"] - c0["sell"]
    rows = {p: (s, b_, f) for p, s, b_, f in c0["rows"]}
    assert [x[0] for x in c0["rows"]] == sorted(rows, reverse=True)     # highest price first
    assert rows[100.5][:2] == (25, 500) and c0["poc"] == 100.5
    assert rows[100.5][2] & 1 and rows[100.75][2] & 1 and rows[101.0][2] & 1     # buy 3x+ the sell one row below
    assert rows[100.0][2] & 2                                                    # sell 250 vs buy 50 one row above
    assert c0["stacked"] == [[100.5, 101.25, "buy"]]
    assert c0["val"] <= c0["poc"] < c0["vah"]
    tot = sum(s + b_ for s, b_, _ in rows.values())
    inside = sum(s + b_ for p, (s, b_, _) in rows.items() if c0["val"] <= p < c0["vah"])
    assert inside >= 0.7 * tot
    auto = F.candles(*b.export("K_S"), t0=T0, tf=5)
    assert auto["row"] in F.cfg()["row_steps"] and auto["row"] >= (101 - 100) / F.cfg()["rows_per_candle"]


def test_nice_row_steps():
    c = F.cfg()
    assert F.nice_row(0.3, c) == 0.05 and F.nice_row(60, c) == 5 and F.nice_row(1e9, c) == c["row_steps"][-1]


def test_save_load_restore_and_prune(tmp_path):
    b = _book()
    for m in range(3):
        b.add("K_F", T0 + 60 * m, 25000.0 + m, 75, 1 if m % 2 == 0 else -1)
    b.add("K_S", T0, 100.0, 10, 1)
    f = b.save(tmp_path)
    assert f.name == f"{DAY}.npz"
    x = F.Book.load(f)
    for k in ("K_F", "K_S"):
        assert all(np.array_equal(a, b_) for a, b_ in zip(b.export(k), x.export(k)))
    assert x.names["K_F"][1] == "NIFTY futures (near month)" and x.day() == DAY.isoformat()
    y = _book()
    assert y.restore(tmp_path, DAY.isoformat()) == b.n
    y.add("K_S", T0 + 120, 100.5, 1, 1)                 # keeps recording after a restart
    assert y.export("K_S")[0].tolist() == [T0, T0 + 120]
    assert F.Book().save(tmp_path) is None              # nothing recorded: nothing written
    for d in ("2026-10-01", "2026-10-02", "2026-10-05"):
        (tmp_path / "footprint" / f"{d}.npz").write_bytes(f.read_bytes())
    assert F.prune(tmp_path, keep_days=2) == 2 and F.saved_days(tmp_path) == ["2026-10-05", DAY.isoformat()]


def test_state_classifier_feeds_the_book():
    from live.state import MarketState
    st = MarketState()
    st.fp = _book()
    st.flow_keys.add("K_S")
    st.apply([{"key": "K_S", "ltp": 100.0, "vol": 100, "bid": 99.9, "ask": 100.0}], now_ts=T0 + 5)
    st.apply([{"key": "K_S", "ltp": 100.0, "vol": 130, "bid": 99.9, "ask": 100.1}], now_ts=T0 + 10)   # at the old ask: buy
    st.apply([{"key": "K_S", "ltp": 99.9, "vol": 150, "bid": 99.9, "ask": 100.0}], now_ts=T0 + 20)    # at the bid: sell
    M, P, B, S = st.fp.export("K_S")[:4]
    assert list(zip(P.tolist(), B.tolist(), S.tolist())) == [(9990, 0, 20), (10000, 30, 0)]


def test_view_live_then_saved(tmp_path):
    b = _book()
    b.add("K_F", T0, 25000.0, 75, 1)
    U = lambda key, idx, fut=None: types.SimpleNamespace(key=key, is_index=idx, fut_key=fut)
    e = types.SimpleNamespace(fp=b, data_dir=tmp_path,
                              uni=types.SimpleNamespace(underlyings={"NIFTY": U("K_I", True, "K_F"), "ABC": U("K_S", False)}))
    v = F.view(e, "nifty", tf=5)
    assert v["source"] == "live" and v["inst"] == "NIFTY futures (near month)" and v["candles"][0]["buy"] == 75
    assert "futures" in v["about"]
    assert F.view(e, "ABC")["candles"] == [] and "No trades recorded" in F.view(e, "ABC")["message"]
    b.save(tmp_path)
    off = types.SimpleNamespace(fp=None, data_dir=tmp_path, uni=None)            # app not running: the saved day
    w = F.view(off, "NIFTY", tf=1)
    assert w["source"] == "saved" and w["day"] == DAY.isoformat() and w["candles"][0]["vol"] == 75
    assert F.view(off, "NIFTY", tf=7)["tf"] == F.cfg()["default_tf"]


def test_engine_hooks_and_practice_never_saves(tmp_path):
    import inspect
    from live.engine import LiveEngine
    src = inspect.getsource(LiveEngine)
    assert "self.state.fp = self.fp" in src and "self.fp.restore(self.data_dir, day)" in src
    fake = types.SimpleNamespace(fp=_book(), source="sim", data_dir=tmp_path, status={}, log=lambda m: None)
    fake.fp.add("K_S", T0, 100.0, 1, 1)
    LiveEngine._save_fp_bg(fake)
    assert not (tmp_path / "footprint").exists()
    fake.source = "upstox"
    LiveEngine._save_fp_bg(fake)
    fake._fp_th.join(10)
    assert (tmp_path / "footprint" / f"{DAY}.npz").exists() and "fp_save_ms" in fake.status


def test_api_route(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from webapp import live_api
    from webapp.server import app
    b = _book()
    b.add("K_S", T0, 100.0, 10, 1)
    U = lambda key, idx, fut=None: types.SimpleNamespace(key=key, is_index=idx, fut_key=fut)
    e = types.SimpleNamespace(fp=b, data_dir=tmp_path, uni=types.SimpleNamespace(underlyings={"ABC": U("K_S", False)}))
    monkeypatch.setattr(live_api, "engine", lambda: e)
    cl = TestClient(app)
    r = cl.get("/api/live/footprint/abc?tf=1&row=0.05").json()
    assert r["sym"] == "ABC" and r["candles"][0]["rows"] == [[100.0, 0, 10, 1]] and r["row"] == 0.05
    assert cl.get("/api/live/footprint/abc?day=yesterday").status_code == 400


def test_selfcheck_footprint():
    from live import selfcheck
    c = {x["id"]: x for x in selfcheck.static_checks()}
    assert c["footprint"]["ok"] is True, c["footprint"]


def test_index_volume_buyers_today_counts_the_whole_day(tmp_path, monkeypatch):
    """3.12 fix of 3.11: the feed keeps 30 minutes of flow; the day's buyer share must not forget the morning."""
    import json
    from lab import idxflow as X
    from live.state import MarketState
    cfgf = tmp_path / "m.json"
    cfgf.write_text(json.dumps({"TEST": [{"since": "2021-01-01", "weights": {"AAA": 1}}]}))
    monkeypatch.setattr(X, "CFG_FILE", cfgf)
    X._CFG[0] = None
    st = MarketState()
    st.und_keys["K_A"] = "AAA"
    st.flow_keys.add("K_A")
    lv = X.Live(tmp_path, background=False)
    vol = 0
    for i in range(50):                                 # 50 minutes; the first 20 all buying, then all selling
        vol += 100
        px = 100.0 + (0.1 * i if i < 20 else 2.0 - 0.1 * (i - 20))
        tick = {"key": "K_A", "ltp": px, "vol": vol, "cp": 99.0,
                "bid": px - 0.05 if i < 20 else px, "ask": px if i < 20 else px + 0.05}
        st.apply([tick], now_ts=T0 + 60 * i + 30)
        if i % 5 == 4:
            x = lv.compute(st, "TEST", DAY, T0 + 60 * i + 40, {"AAA": "K_A"})
    assert len(st.get("K_A").flow) == 30                # the feed itself remembers only 30 minutes
    assert 30 < x["buy_share_day"] < 50                 # the morning's buying is still counted
    X._CFG[0] = None
