"""3.56 (Mandeep, 11 Dec 2026, after the first day of the five accounts): the technical funnel (chart facts only), the
option spread limit, lots by risk, the time budget, Telegram's wrong-token stop and the Trend Rider scan switched off."""
import datetime as dt
import json
from pathlib import Path

import pytest

from live import funnel as F
from live.books import Books, cfg
from live.clock import IST

ROOT = Path(__file__).resolve().parents[1]
REAL_BOOKS = True
FIVE = ["five_conviction", "five_zones", "five_index", "five_inplay", "five_breakout"]


def _alert(direction="up", ev=None, rr=2.5, daily=1):
    ev = ev if ev is not None else ["above VWAP", "rising 15 min", "above opening range", "volume 1.8× normal",
                                    "buyers aggressive (order flow)", "market rising"]
    return {"direction": direction, "data": {"evidence": [{"label": x, "agree": True} for x in ev],
                                             "levels": {"rr": rr}, "bigger": {"daily": {"trend": daily}},
                                             "model_p": 99, "context": {"news_al": 5, "global_al": 5}}}


def test_grade_reads_chart_facts_only():
    g = F.grade(_alert())
    assert g["grade"] == "A" and g["score"] == 6 and g["of"] == 6 and g["must_ok"]
    assert [c["id"] for c in g["checks"]] == ["vwap", "trend15", "orange", "volume", "flow", "room"]
    assert {i["id"] for i in g["info"]} == {"market", "daily"}            # shown, not scored
    b = F.grade(_alert(rr=1.5))                                            # one check short: B
    assert b["grade"] == "B" and b["score"] == 5
    c = F.grade(_alert(ev=["above VWAP", "above opening range", "volume 2.0× normal", "buyers aggressive (order flow)"]))
    assert c["grade"] == "C" and not c["must_ok"]                          # the 15-minute must-pass check is missing
    a = _alert()
    a["data"]["evidence"][0]["agree"] = False                              # price on the wrong side of VWAP
    assert F.grade(a)["grade"] == "C"
    # no model, news or global input changes it
    x, y = _alert(), _alert()
    y["data"].update(model_p=1, context={"news_al": -9, "global_al": -9})
    assert F.grade(x) == F.grade(y)
    assert F.grade({"direction": "neutral", "data": {}}) is None
    assert F.at_least("A", "B") and F.at_least("B", "B") and not F.at_least("C", "B") and not F.at_least(None, "B")


def test_rules_file_records_the_evidence():
    j = json.loads((ROOT / "rules" / "funnel.json").read_text())
    assert j["valid_from"] == "2026-12-11" and j["grades"] == {"A": 6, "B": 5}
    assert sum(1 for c in j["checks"] if c.get("must")) == 2
    assert "19 recorded days" in j["evidence"]["test"] and "not_helping" in j["evidence"]


class _Store:
    def trades(self, **k):
        return []


class _Q:
    def __init__(self, ltp, bid=None, ask=None):
        self.ltp, self.bid, self.ask = ltp, bid, ask


def _books():
    return Books("upstox", _Store(), {"capital": 500000, "kinds": "all", "min_severity": 2}, log=lambda m: None)


def test_pick_needs_the_grade():
    b = _books()
    a = {"sym": "RELIANCE", "direction": "up", "option": {"key": "k"}, "kind": "orb", "severity": 3, "day": "2026-12-14",
         "data": {"ta": {"grade": "B"}}}
    assert b.pick("five_conviction", a) == "technical grade B (needs A or better)"
    a["data"]["ta"]["grade"] = "A"
    assert b.pick("five_conviction", a) is None
    a["data"] = {}
    assert b.pick("five_inplay", a) == "technical grade none (needs B or better)"


def test_spread_limit():
    b = _books()
    bk = b.books["five_index"]
    p = b.specs["five_conviction"]["pick"]
    st = {"k": _Q(68.35, 49.0, 68.35)}                                     # SYRMA on 11 Dec: a 33% spread
    a = {"sym": "SYRMA", "option": {"key": "k"}}
    assert "wider than 2%" in b._spread_why(p, a, st, bk)
    st = {"k": _Q(100, 99.5, 100.5)}
    assert b._spread_why(p, a, st, bk) is None
    st = {"k": _Q(100, 99.2, 100.8)}                                       # 1.6%: fine for a stock, too wide for an index
    assert b._spread_why(p, {"sym": "NIFTY", "option": {"key": "k"}}, st, bk).endswith("wider than 1%")
    assert b._spread_why(p, a, {"k": _Q(100, 0, 0)}, bk) == "no live bid / ask for the option"


def test_lots_by_risk():
    b = _books()
    bk = b.books["five_index"]
    rs = b.specs["five_index"]["risk_size"]
    # 11 Dec NIFTY 25750 CE: 158.80, lot 65, Nifty 25,728.7, chart stop 25,652 -> ~24% away; 1% of 5L -> 2 lots
    st = {"o": _Q(158.8, 158.6, 158.8), "u": _Q(25728.7)}
    a = {"sym": "NIFTY", "und_key": "u", "option": {"key": "o", "lot": 65}, "data": {"levels": {"stop": 25652.06}}}
    assert b._risk_lots(bk, a, st, rs) == (2, None)
    # a stop 2% away still counts 10% (the floor), within 15% of capital in premium
    a2 = {**a, "data": {"levels": {"stop": 25700}}}
    n, why = b._risk_lots(bk, a2, st, rs)
    assert why is None and n == int(500000 * 0.01 // (158.8 * 65 * 0.10)) and n * 158.8 * 65 <= 500000 * 0.15
    # one lot risking more than 1.5% of capital is not taken
    st3 = {"o": _Q(1200, 1199, 1200), "u": _Q(64000)}
    a3 = {"sym": "BANKNIFTY", "und_key": "u", "option": {"key": "o", "lot": 30}, "data": {"levels": {"stop": 63000}}}
    lots, why = b._risk_lots(bk, a3, st3, rs)
    assert lots is None and "per-trade limit" in why


def test_time_budget():
    from live.paper import PaperBook
    b = _books()
    bk = b.books["five_inplay"]
    assert bk.cfg["time_budget"]["windows"] == [["09:25", "10:30", 4], ["10:30", "12:30", 3], ["12:30", "15:00", 3]]
    t = lambda h, m: dt.datetime(2026, 12, 14, h, m, tzinfo=IST)
    tr = lambda h, m: {"entry_ts": t(h, m).timestamp()}
    assert "next entry window from 09:25" in bk._budget_why([], t(9, 18))
    assert bk._budget_why([tr(9, 26)] * 3, t(9, 40)) is None
    w = bk._budget_why([tr(9, 26)] * 4, t(9, 40))
    assert "4 trades already in 09:25-10:30" in w and "next window from 10:30" in w
    assert bk._budget_why([tr(9, 26)] * 4, t(10, 31)) is None                # the morning's trades do not use the midday budget
    assert "no new entries after the last entry window" in bk._budget_why([], t(15, 1))
    g = bk.guard(t(9, 40))
    assert g["blocked"] is False


def test_five_accounts_in_place():
    sp = cfg()["books"]
    on = sorted(k for k, v in sp.items() if v.get("on", True))
    assert on == sorted(FIVE)
    for k in FIVE:
        s = sp[k]
        assert s["pick"]["min_ta"] in ("A", "B") and s["pick"]["max_spread_pct"] == 2 and s["pick"]["max_spread_index_pct"] == 1
        assert s["risk_size"] == {"risk_pct": 1, "max_risk_pct": 1.5, "stop_floor_pct": 10, "stop_cap_pct": 25, "max_premium_pct": 15}
        assert "conf_size" not in s and "min_model_p" not in s["pick"] and "3.56" in s["explain"]
        assert "setup_cpr_breakout" not in (s["pick"].get("kinds") or [])
    assert sp["five_conviction"]["name"] == "A · Top technical" and sp["five_zones"]["name"].startswith("B · Top technical")


def test_telegram_stops_after_a_wrong_token(monkeypatch):
    from live import notify as N
    logs, calls = [], []

    class R:
        status_code, text = 404, '{"ok":false,"error_code":404,"description":"Not Found"}'
    monkeypatch.setattr(N.requests, "post", lambda *a, **k: calls.append(1) or R())
    cfgd = {"telegram": {"bot_token": "123:abc", "chat_id": "42"}}
    tg = N.Telegram(lambda: cfgd, log=logs.append)
    tg.send("one")
    import time
    for _ in range(50):
        if logs:
            break
        time.sleep(0.05)
    assert any("not set up right" in m for m in logs) and "123:abc" not in " ".join(logs)
    assert not tg.enabled()
    n = len(calls)
    tg.send("two")
    time.sleep(0.2)
    assert len(calls) == n                                                  # nothing more is sent to the wrong bot
    cfgd["telegram"]["bot_token"] = "456:def"                              # a new token: sending again
    assert tg.enabled()


def test_trend_rider_scan_is_off_and_kept():
    j = json.loads((ROOT / "rules" / "buy_setup.json").read_text())
    assert j["on"] is False and "3.56" in j["off_note"]


def test_engine_grades_alerts_before_saving():
    src = (ROOT / "live" / "engine.py").read_text()
    i, k = src.index("_ta = _funnel.grade(a)"), src.index('a["id"] = self.store.add_alert(a)')
    assert i < k and src.index("self.books.consider(a, self.state, now, main=main_trade)") > k
