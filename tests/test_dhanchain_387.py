"""3.87 Dhan option chains: greeks and IV for the options only Dhan streams (live/dhanchain.py, rules/dhan_chain.json).
One underlying every ~3 s (Dhan's option-chain limit), the most overdue first; only the Dhan-only options get them;
never a price, never the last-update time. Offline (a fake client answers in Dhan's v2 shape)."""
import datetime as dt
import json
import time
import types

from live import dhanchain as DC
from live.state import MarketState as State
from tests.test_dhanfeed_383 import _world

EXP = dt.date(2026, 12, 29)


def _oc(strikes):
    return {"data": {"last_price": 26010.0, "oc": {f"{k:.6f}": {
        "ce": {"security_id": 1, "last_price": 100.0, "implied_volatility": 12.5, "oi": 1000,
               "greeks": {"delta": 0.52, "gamma": 0.001, "theta": -9.1, "vega": 14.2}},
        "pe": {"security_id": 2, "last_price": 90.0, "implied_volatility": 13.0, "oi": 900,
               "greeks": {"delta": -0.48, "gamma": 0.001, "theta": -8.7, "vega": 14.0}}} for k in strikes}}}


def test_dhans_chain_is_read_strike_by_strike():
    r = DC.parse_chain(_oc([26000.0, 26050.0])["data"]["oc"])
    assert r[(26000.0, "CE")]["delta"] == 0.52 and r[(26000.0, "PE")]["delta"] == -0.48
    assert r[(26050.0, "CE")]["iv"] == 12.5 and r[(26050.0, "PE")]["vega"] == 14.0
    assert DC.parse_chain({"x": {}, "26000.000000": {"ce": {}}}) == {}


class FakeClient:
    def __init__(self):
        self.calls = []

    def post(self, path, body, tries=None):
        self.calls.append((path, body))
        return _oc([float(k) for k in range(25900, 26101, 50)])


def _engine():
    uni, st0, ids = _world()
    uni.by_key = {}
    for u in uni.underlyings.values():
        for k, sides in u.chains[EXP].items():
            for o in sides.values():
                uni.by_key[o.key] = ("OPT", u.symbol, o)
    uni.ex_tok = {"NSE_EQ|RIL": "2885"}
    st = State()
    for k in uni.by_key:
        st.apply([{"key": k, "ltp": 10.0}], 1000.0)
    nifty = uni.underlyings["NIFTY"].chains[EXP]
    up_key = nifty[26000.0]["CE"].key                       # Upstox streams NIFTY 26000 CE
    only = {o.key for k in (25950.0, 26050.0) for o in nifty[k].values()} | {nifty[26000.0]["PE"].key}
    e = types.SimpleNamespace(uni=uni, state=st, opt_dhan=only, opt_subs={up_key}, inplay={}, alerts_mem=[], running=True,
                              clock=types.SimpleNamespace(now=lambda: dt.datetime(2026, 12, 21, 10, 0)))
    return e, up_key, only


def test_only_the_dhan_only_options_get_dhans_greeks_and_nothing_else_changes():
    e, up_key, only = _engine()
    e.state.get(up_key).delta = 0.61                       # Upstox's own
    cl = FakeClient()
    ch = DC.DhanChains(e, cl, log=lambda m: None, index_map={"NSE_INDEX|Nifty 50": 13})
    t_before = {k: e.state.get(k).t for k in only}
    n = ch.fetch("NIFTY")
    assert cl.calls == [("/optionchain", {"UnderlyingScrip": 13, "UnderlyingSeg": "IDX_I", "Expiry": "2026-12-29"})]
    assert n == len(only) == 5
    for k in only:
        i = e.state.get(k)
        assert i.delta in (0.52, -0.48) and i.iv in (12.5, 13.0) and i.ltp == 10.0 and i.t == t_before[k]
    assert e.state.get(up_key).delta == 0.61                # Upstox's greeks kept
    ch.fetch("RELIANCE")
    assert cl.calls[-1][1] == {"UnderlyingScrip": 2885, "UnderlyingSeg": "NSE_EQ", "Expiry": "2026-12-29"}
    v = ch.view()
    assert v["chains"] == 2 and v["greeks"] == 5


def test_the_most_overdue_underlying_goes_first(monkeypatch):
    e, up_key, only = _engine()
    ril = e.uni.underlyings["RELIANCE"].chains[EXP][1300.0]["CE"].key
    e.opt_dhan = set(only) | {ril}
    monkeypatch.setattr(DC, "cfg", lambda: {**DC.DEFAULTS, "on": True, "index_every_s": 120, "hot_every_s": 180,
                                            "all_every_s": 900})
    ch = DC.DhanChains(e, FakeClient(), log=lambda m: None, index_map={"NSE_INDEX|Nifty 50": 13})
    now = 10_000.0
    assert ch.wanted() == {"NIFTY": 120.0, "RELIANCE": 900.0}
    ch.last = {"NIFTY": now - 125, "RELIANCE": now - 990}
    assert ch.next_sym(now) == "RELIANCE"                    # 3.91: 1.10x its wish vs 1.04x (relative lateness)
    ch.last = {"NIFTY": now - 130, "RELIANCE": now - 950}
    assert ch.next_sym(now) == "NIFTY"                       # 1.08x vs 1.06x (by seconds RELIANCE was later)
    e.alerts_mem = [{"sym": "RELIANCE", "ts": time.time(), "direction": "up"}]
    assert ch.wanted()["RELIANCE"] == 180.0                  # alerted: hot
    ch.last = {"NIFTY": now - 100, "RELIANCE": now - 100}
    assert ch.next_sym(now) is None                          # nothing due


def test_state_greeks_never_touch_a_price_and_the_rules_and_limits():
    st = State()
    st.apply([{"key": "K", "ltp": 5.0, "bid": 4.9}], 1000.0)
    i = st.get("K")
    t0, ticks = i.t, i.ticks
    assert st.set_greeks({"K": {"delta": 0.3, "iv": 20.0, "ltp": 99.0}, "NEW": {"delta": 0.1}}) == 1
    assert i.delta == 0.3 and i.iv == 20.0 and i.ltp == 5.0 and i.t == t0 and i.ticks == ticks and st.get("NEW") is None
    c = json.loads(DC.CFG_FILE.read_text())
    assert c["on"] is True and float(c["gap_s"]) >= 3.0      # Dhan allows one chain call every 3 s
    import inspect
    from live import engine as E
    st_src = inspect.getsource(E.LiveEngine._start_dhanchain)
    assert 'getattr(self.feed, "dhan", None) is None' in st_src and "is_practice(self.source)" in st_src
    assert "per_sec=1.0 / float(c.get(\"gap_s\") or 14.0)" in st_src and "from lab.dhan import Dhan" in st_src
