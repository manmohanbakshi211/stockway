"""3.15 seller engine: the Nifty expiry-day straddle sell on paper (live/seller.py, rules/seller.json, two accounts)."""
import datetime as dt
import inspect
import json
from pathlib import Path

import pytest

from live import books as B
from live import seller as SL
from live.store import Store
from live.universe import Option, Underlying
from tests.test_books import MAIN, Inst, _ms, _t

ROOT = Path(__file__).resolve().parents[1]
EXP = "2026-12-01"                       # a Tuesday: Nifty's weekly expiry


def _und(sym="NIFTY", expiry=dt.date(2026, 12, 1)):
    ch = {}
    for k in (25900.0, 26000.0, 26100.0):
        ch[k] = {s: Option(f"{sym}{int(k)}{s}", sym, s, k, expiry, 65) for s in ("CE", "PE")}
    return Underlying(sym, sym, f"IDX|{sym}", True, 65, expiries=[expiry, expiry + dt.timedelta(days=7)], chains={expiry: ch})


def _state(sym="NIFTY", ce=60.0, pe=55.0, spot=26020.0):
    return {f"{sym}26000CE": Inst(ce, _ms(EXP, 10, 14)), f"{sym}26000PE": Inst(pe, _ms(EXP, 10, 14)),
            f"IDX|{sym}": Inst(spot, _ms(EXP, 10, 14))}


def test_rules_and_defaults():
    c = json.loads((ROOT / "rules" / "seller.json").read_text())
    assert c["syms"] == ["NIFTY"] and c["entry_tod"] == 60 and c["stop_pct"] == 50 and c["lots"] == 1
    assert SL.cfg()["skip_trend_p"] == 45
    assert SL.entry_slot() == 12 and SL.due(12) and SL.due(13) and not SL.due(11) and not SL.due(14)


def test_expiry_day_and_legs():
    u = _und()
    assert SL.is_expiry_day(u, dt.date(2026, 12, 1)) and not SL.is_expiry_day(u, dt.date(2026, 11, 30))
    lg = SL.legs(u, _state(), 26020.0, dt.date(2026, 12, 1))
    assert lg["strike"] == 26000.0 and set(lg["legs"]) == {"CE", "PE"} and lg["credit"] == 115.0
    assert lg["legs"]["CE"]["lot"] == 65 and "26000 CE 01 Dec" in lg["legs"]["CE"]["label"]
    assert SL.legs(u, {}, 26020.0, dt.date(2026, 12, 1)) is None              # no prices yet


def test_takes_plain_and_challenger():
    assert SL.takes({"at": "10:15", "p_trend": 80.0}, False)[0] is True       # the plain account always sells
    assert SL.takes({"at": "10:15", "p_trend": 50.0}, True)[0] is False
    assert SL.takes({"at": "10:15", "p_trend": 30.0}, True)[0] is True
    ok, why = SL.takes(None, True)
    assert ok and "no day-type read" in why


def test_signal_once_on_the_entry_bar_of_an_expiry_day():
    u, st = _und(), _state()
    done = set()
    now = _t(EXP, 10, 15)
    assert SL.signal(u, st, 26020.0, now, 11, done) is None                  # the 10:10 bar: not yet
    a = SL.signal(u, st, 26020.0, now, 12, done)
    assert a["kind"] == "expiry_sell" and a["direction"] == "neutral" and a["severity"] == 2
    assert a["data"]["seller"]["paper"] is True and a["data"]["seller"]["strike"] == 26000.0
    assert SL.signal(u, st, 26020.0, now, 13, done) is None                  # once a day
    assert SL.signal(u, st, 26020.0, _t("2026-11-30", 10, 15), 12, set()) is None   # not an expiry day
    bn = SL.signal(_und("BANKNIFTY"), _state("BANKNIFTY"), 26020.0, now, 12, set())
    assert bn and bn["data"]["seller"]["paper"] is False                     # recorded only
    assert SL.signal(_und("FINNIFTY"), _state("FINNIFTY"), 26020.0, now, 12, set()) is None


def test_accounts_sell_both_legs_with_the_stop(tmp_path):
    st = Store(tmp_path / "t.db")
    bs = B.Books("upstox", st, dict(MAIN), None, log=lambda m: None)
    assert {"seller_exp", "seller_exp_dt"} <= set(bs.books) and bs.has_seller()
    now = _t(EXP, 10, 15)
    a = SL.signal(_und(), _state(), 26020.0, now, 12, set())
    a["data"]["seller"]["read"] = {"at": "10:15", "p_trend": 30.0, "trend_call": False}
    a["und_key"] = "IDX|NIFTY"
    out = bs.offer_seller(a, _state(), now)
    assert out["seller_exp"].startswith("sold") and out["seller_exp_dt"].startswith("sold")
    tr = st.trades(source="upstox#seller_exp")
    assert sorted(t["side"] for t in tr) == ["CE", "PE"] and {t["kind"] for t in tr} == {"expiry_sell"}
    ce = next(t for t in tr if t["side"] == "CE")
    assert ce["dir"] == -1 and ce["entry"] == 60.0 and ce["stop"] == 90.0 and ce["lots"] == 1
    assert ce["capital"] == pytest.approx(26020.0 * 65 * 0.09, rel=1e-6)      # 9% of the index a leg
    assert st.trades(source="upstox") == []                                    # the main account never sells
    again = bs.offer_seller(a, _state(), now)                                  # a second signal the same day: held
    assert not again["seller_exp"].startswith("sold") and len(st.trades(source="upstox#seller_exp")) == 2


def test_challenger_skips_a_likely_trend_day(tmp_path):
    st = Store(tmp_path / "t.db")
    bs = B.Books("upstox", st, dict(MAIN), None, log=lambda m: None)
    now = _t(EXP, 10, 15)
    a = SL.signal(_und(), _state(), 26020.0, now, 12, set())
    a["data"]["seller"]["read"] = {"at": "10:15", "p_trend": 62.0, "trend_call": True}
    a["und_key"] = "IDX|NIFTY"
    out = bs.offer_seller(a, _state(), now)
    assert out["seller_exp"].startswith("sold") and "skips at 45%" in out["seller_exp_dt"]
    assert st.trades(source="upstox#seller_exp_dt") == []


def test_the_stop_buys_back_one_leg_and_the_other_rides_to_the_close(tmp_path):
    st = Store(tmp_path / "t.db")
    bs = B.Books("upstox", st, dict(MAIN), None, log=lambda m: None)
    now = _t(EXP, 10, 15)
    a = SL.signal(_und(), _state(), 26020.0, now, 12, set())
    a["data"]["seller"]["read"] = None
    a["und_key"] = "IDX|NIFTY"
    bs.offer_seller(a, _state(), now)
    bk = bs.books["seller_exp"]
    bk.update(_state(ce=95.0, pe=20.0), _t(EXP, 11, 0))                       # the call jumps past its stop
    tr = {t["side"]: t for t in st.trades(source="upstox#seller_exp")}
    assert tr["CE"]["status"] == "closed" and tr["CE"]["reason"] == "stop loss" and tr["CE"]["net"] < 0
    assert tr["PE"]["status"] == "open"
    bk.update(_state(ce=95.0, pe=5.0), _t(EXP, 15, 16))                       # out at the day's exit time
    tr = {t["side"]: t for t in st.trades(source="upstox#seller_exp")}
    assert tr["PE"]["status"] == "closed" and tr["PE"]["reason"] == "end of day" and tr["PE"]["net"] > 0


def test_wired_paper_only():
    from live import chartdata, engine
    assert "self._seller(sym, m, now, slot, emit)" in inspect.getsource(chartdata.ChartData._factory)
    assert "bs.offer_seller(a2, self.state, now)" in inspect.getsource(engine.LiveEngine._seller_offer)
    src = (ROOT / "live" / "seller.py").read_text()
    for bad in ("place_order", "modify_order", "cancel_order", "upstox_token", "dhan_"):
        assert bad not in src
    from live import registry
    assert registry.get("expiry_sell").get("shadow") is not True and registry.get("expiry_sell").get("paper") is not True


def test_study_tool_helpers():
    import importlib.util
    spec = importlib.util.spec_from_file_location("seller_study", ROOT / "tools" / "seller_study.py")
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    import pandas as pd
    st = S.stats(pd.Series([100.0, -50.0, 200.0, -25.0, 75.0]))
    assert st["n"] == 5 and st["avg"] == 60 and st["win"] == 60 and st["pf"] == 5.0 and st["worst"] == -50
    c = S.curve(pd.Series([100.0, -50.0, -60.0, 30.0], index=["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"]))
    assert c == {"days": 4, "total": 20, "max_dd": -110, "losing_run": 2}
    assert S.main(["/nowhere", "magic"]) == 2 and S.main(["--help"]) == 0
