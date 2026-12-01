"""3.17: an index's "current market" footprint from all its stocks by weight (live/footprint.py market_map, live/state.py),
next to the futures footprint; the chart picks either (mode)."""
import datetime as dt
import types

import pytest

from lab import idxflow
from live import footprint as F

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DAY = dt.date(2026, 12, 1)
T0 = int(dt.datetime.combine(DAY, dt.time(9, 15), IST).timestamp())
U = lambda key, idx, fut=None: types.SimpleNamespace(key=key, is_index=idx, fut_key=fut)


def _uni(missing=()):
    und = {"NIFTY": U("NSE_INDEX|Nifty 50", True, "F_NIFTY"), "BANKNIFTY": U("NSE_INDEX|Nifty Bank", True, "F_BN")}
    for ix in ("NIFTY", "BANKNIFTY"):
        for s in idxflow.members(ix, DAY):
            if s not in missing:
                und.setdefault(s, U(f"NSE_EQ|{s}", False))
    return types.SimpleNamespace(underlyings=und)


def test_market_map_uses_every_member_and_weight():
    names, fpx, cover = F.market_map(_uni(), DAY)
    w = idxflow.members("NIFTY", DAY)
    assert len(w) == 50 and names["IXM|NIFTY"][0] == "NIFTY" and "50 stocks" in names["IXM|NIFTY"][1]
    assert cover["NIFTY"] == pytest.approx(100.0) and cover["BANKNIFTY"] == pytest.approx(100.0)
    hd = dict((k, wf) for k, _ik, wf in fpx["NSE_EQ|HDFCBANK"])
    assert set(hd) == {"IXM|NIFTY", "IXM|BANKNIFTY"} and hd["IXM|NIFTY"] == pytest.approx(w["HDFCBANK"])
    _n, _f, cov2 = F.market_map(_uni(missing=("HDFCBANK",)), DAY)
    assert cov2["NIFTY"] == pytest.approx(100 * (1 - w["HDFCBANK"]), abs=0.1)     # a member not live: less cover


def test_member_trades_build_the_index_footprint_at_the_index_price():
    from live.state import MarketState
    st = MarketState()
    names, fpx, _ = F.market_map(_uni(), DAY)
    st.fp = F.Book()
    st.fp.set_keys({"NSE_EQ|HDFCBANK": ("HDFCBANK", "HDFCBANK"), **names})
    st.fpx = fpx
    st.flow_keys.add("NSE_EQ|HDFCBANK")
    st.apply([{"key": "NSE_INDEX|Nifty 50", "ltp": 26012.35}], now_ts=T0 + 2)
    st.apply([{"key": "NSE_EQ|HDFCBANK", "ltp": 1700.0, "vol": 1000, "bid": 1699.9, "ask": 1700.0}], now_ts=T0 + 5)
    st.apply([{"key": "NSE_EQ|HDFCBANK", "ltp": 1700.0, "vol": 1100, "bid": 1699.9, "ask": 1700.1}], now_ts=T0 + 10)  # buy 100
    w = idxflow.members("NIFTY", DAY)["HDFCBANK"]
    M, P, B, S = st.fp.export("IXM|NIFTY")[:4]
    assert P.tolist() == [2601235] and B[0] == pytest.approx(100 * 1700.0 * w, rel=1e-5) and S[0] == 0
    assert st.fp.export("NSE_EQ|HDFCBANK")[2][0] == 100                              # the stock's own footprint unchanged
    bn = st.fp.export("IXM|BANKNIFTY")[0]
    assert len(bn) == 0                                                               # no Bank Nifty price yet: nothing placed


def test_view_modes_live_and_saved(tmp_path):
    b = F.Book()
    b.set_keys({"F_NIFTY": ("NIFTY", "NIFTY futures (near month)"), "IXM|NIFTY": ("NIFTY", F.market_label("NIFTY", 50))})
    b.add("F_NIFTY", T0, 26050.0, 75, 1)
    b.add("IXM|NIFTY", T0, 26010.0, 2.5e6, -1)
    e = types.SimpleNamespace(fp=b, data_dir=tmp_path, uni=types.SimpleNamespace(underlyings={"NIFTY": U("K_I", True, "F_NIFTY")}))
    m = F.view(e, "NIFTY", tf=5, mode="market")
    assert m["mode"] == "market" and m["modes"] == ["market", "futures"] and m["units"] == "rupees"
    assert "current market" in m["inst"] and m["candles"][0]["sell"] == pytest.approx(2.5e6) and "weight" in m["about"]
    f = F.view(e, "NIFTY", tf=5, mode="futures")
    assert f["mode"] == "futures" and f["candles"][0]["buy"] == 75 and "futures" in f["inst"]
    b.save(tmp_path)
    off = types.SimpleNamespace(fp=None, data_dir=tmp_path, uni=None)
    assert F.view(off, "NIFTY", mode="market")["candles"][0]["sell"] == pytest.approx(2.5e6)
    assert F.view(off, "NIFTY", mode="futures")["candles"][0]["buy"] == 75
    stock = F.view(types.SimpleNamespace(fp=b, data_dir=tmp_path, uni=types.SimpleNamespace(underlyings={"ABC": U("K_S", False)})), "ABC", mode="market")
    assert stock["modes"] == [] and stock["mode"] is None
