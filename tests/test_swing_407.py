"""4.07 Swing: daily candles and facts (lab/swingdata.py), the funnel, the look of the day and the test (live/swing.py)."""
import datetime as dt
import io
import json
import re
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest

from lab import histwin, swingdata as SD
from live import swing as SW

ROOT = Path(__file__).resolve().parents[1]
IST = SW.IST
D = dt.date


def cfg():
    return json.loads((ROOT / "rules" / "swing.json").read_text())


def days(n, last="2026-12-30"):
    return [d.date().isoformat() for d in pd.bdate_range(end=last, periods=n)]


def frame(sym, closes, last="2026-12-30", **k):
    c = np.asarray(closes, dtype=float)
    o = np.r_[c[0], c[:-1]]
    x = {"sym": sym, "day": days(len(c), last), "o": o, "h": np.maximum(o, c) * 1.005, "l": np.minimum(o, c) * .995, "c": c,
         "v": np.full(len(c), 1e5), "dq": np.full(len(c), 5e4), "tv": np.full(len(c), 5000.)}
    x.update(k)
    return pd.DataFrame(x)


# ---------------------------------------------------------------- the files
CM = "SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n"


def cm(day):
    return (CM + f"TITAN, EQ, {day}, 100, 101, 105, 99, 104, 104, 102, 1000, 1.02, 10, 400, 40\nTITAN, BL, {day}, 100, 90, 90, 90, 90, 90, 90, 5, 0.01, 1, 5, 100\n"
            f"GSEC, GS, {day}, 100, 101, 105, 99, 104, 104, 102, 1000, 1.02, 10, -, -\n").encode()


def test_a_holiday_served_with_the_day_before_is_no_day():
    assert SD.shares(cm("30-Dec-2026"), D(2026, 12, 30)).sym.tolist() == ["TITAN"]
    assert float(SD.shares(cm("30-Dec-2026"), D(2026, 12, 30)).c.iloc[0]) == 104
    assert len(SD.shares(cm("24-Dec-2026"), D(2026, 12, 25))) == 0
    assert len(SD.shares(b"PK\x03\x04 an excel file", D(2022, 8, 8))) == 0


def test_update_keeps_days_remembers_holidays_and_says_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(histwin, "swing_since", lambda: D(2026, 12, 21))
    ix = "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value\nNifty 50,{},1,2,0.5,1.5\n"
    asked = []

    def get(url):
        asked.append(url)
        d = re.search(r"(\d{8})", url)
        if "sec_bhav" in url:
            day = dt.datetime.strptime(d.group(1), "%d%m%Y").date()
            if day == D(2026, 12, 29):
                raise RuntimeError("HTTP 503")
            return cm(f"{D(2026, 12, 24) if day == D(2026, 12, 25) else day:%d-%b-%Y}")
        if "ind_close" in url:
            return ix.format(f"{dt.datetime.strptime(d.group(1), '%d%m%Y'):%d-%m-%Y}").encode()
        return None
    now = dt.datetime(2026, 12, 30, 19, tzinfo=IST)
    r = SD.update(tmp_path, now, log=lambda m: None, get=get)
    assert r["cm"]["last"] == "2026-12-30" and "2026-12-29" in r["error"] and "503" in r["error"]
    P = SD.read(tmp_path, "cm")
    assert "2026-12-25" not in set(P.day) and "2026-12-29" not in set(P.day) and P.day.nunique() == 6
    assert SD.read_json(tmp_path / "swing" / "cm" / "none.json") == ["2026-12-25"]
    asked.clear()
    SD.update(tmp_path, now, log=lambda m: None, get=get)
    assert [u for u in asked if "sec_bhav" in u and "29122026" not in u] == []          # only the missing day is asked again


def test_only_companies_no_funds():
    eq = b"SYMBOL,NAME OF COMPANY, SERIES\nTITAN,Titan Company Limited,EQ\nALIVUS,Alivus Life Sciences,EQ\n"
    ind = b"Company Name,Industry,Symbol,Series,ISIN Code\nTitan Company Ltd.,Consumer Durables,TITAN,EQ,X\n"
    assert SD.companies(eq, ind) == {"TITAN": ["Titan Company Limited", "Consumer Durables"], "ALIVUS": ["Alivus Life Sciences", None]}
    assert SD.companies(None, ind) == {}


def test_option_file_keeps_traded_stock_options_near_the_price():
    x = pd.DataFrame({"TradDt": "2026-12-31", "FinInstrmTp": ["STO", "STO", "STO", "IDO"], "TckrSymb": ["TITAN", "TITAN", "TITAN", "NIFTY"], "XpryDt": "2027-01-25",
                      "StrkPric": [100, 150, 100, 100], "OptnTp": ["CE", "CE", "PE", "CE"], "ClsPric": 5., "TtlTradgVol": [10, 10, 0, 10], "UndrlygPric": 101., "NewBrdLotQty": 50})
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("a.csv", x.to_csv(index=False))
    o = SD.options(b.getvalue(), D(2026, 12, 31))
    assert len(o) == 1 and o.iloc[0].k == 100 and o.iloc[0].lot == 50


# ---------------------------------------------------------------- candles
def test_split_bonus_and_known_small_step_are_taken_out():
    c = np.r_[np.full(80, 1000.), np.full(40, 200.)]                    # a split 1:5 (open far below the last close)
    P = frame("A", c)
    P.loc[80, ["o", "h", "l"]] = [201, 203, 199]
    q = SD.adjust(P)
    assert abs(q.c.iloc[0] - 200) < 1 and q.c.iloc[-1] == 200 and q.v.iloc[0] == 5e5
    c = np.r_[np.full(80, 1000.), np.full(40, 800.)]                    # a 1:4 bonus: only with the app's own list
    P = frame("B", c)
    P.loc[80, "o"] = 802
    assert SD.adjust(P).c.iloc[0] == 1000
    assert abs(SD.adjust(P, {("B", P.day[80]): .8}).c.iloc[0] - 800) < 1e-6
    P.loc[80, "o"] = 998                                                # the list says so, the price does not: left alone
    assert SD.adjust(P, {("B", P.day[80]): .8}).c.iloc[0] == 1000


def test_facts_know_nothing_of_tomorrow():
    rng = np.random.default_rng(3)
    c = 100 * np.exp(np.cumsum(rng.normal(.001, .02, 420)))
    P = frame("A", c)
    a = SD.table(P.iloc[:400], cfg()).iloc[0]
    P.loc[400:, ["o", "h", "l", "c", "v", "dq"]] = 1.
    b = SD.table(P.iloc[:400], cfg()).iloc[0]
    assert a.drop("setups").equals(b.drop("setups"))
    assert a.high250 == pytest.approx(P.h.iloc[149:399].max())          # yesterday and before, never today
    assert 0 < a.rsi_week < 100 and 0 < a.rsi_month < 100


def test_every_setup_reads_known_facts_and_unknown_is_no():
    c = cfg()
    f = SD.facts({k: frame("A", np.linspace(100, 200, 420))[k].to_numpy() for k in ("o", "h", "l", "c", "v", "dq", "tv", "day")})
    for s in c["setups"]:
        for w in s["when"]:
            assert w[0] in f and w[1] in SD.OPS and (not isinstance(w[2], str) or w[2] in f), (s["id"], w)
    assert set(c["score"]["facts"]) <= set(f)
    assert not SD.holds({"a": None}, [["a", ">", 1]]) and SD.holds({"a": 2, "b": 1}, [["a", ">", "b", 1.5]])


def test_pull_back_to_the_44_average_is_found():
    c = np.linspace(100, 160, 300)
    P = frame("A", c)
    a44 = c[-44:].mean()
    P.loc[299, ["o", "h", "l", "c"]] = [a44 * 1.002, a44 * 1.02, a44 * .999, a44 * 1.015]
    assert "avg44" in SD.table(P, cfg()).iloc[0].setups
    P.loc[299, ["o", "c"]] = [a44 * 1.015, a44 * 1.002]                 # a red candle is not enough
    assert "avg44" not in SD.table(P, cfg()).iloc[0].setups


def test_today_without_delivery_keeps_the_delivery_facts():
    P = frame("A", np.linspace(100, 160, 300))
    P.loc[299, ["dq", "tv"]] = np.nan
    r = SD.table(P, cfg()).iloc[0]
    assert r.deliv20 == pytest.approx(.5) and r.deliv_trend == pytest.approx(1.) and (r.deliv_x is None or np.isnan(r.deliv_x))


def test_build_ranks_freezes_and_grades(tmp_path):
    root = tmp_path / "swing"
    (root / "cm").mkdir(parents=True)
    (root / "ix").mkdir()
    P = pd.concat([frame(f"S{i:02d}", 100 * np.exp(np.arange(320) * (i - 15) / 6000)) for i in range(30)] + [frame("GOLDBEES", np.linspace(50, 90, 320))], ignore_index=True)
    P.to_parquet(root / "cm" / "2026-12.parquet")
    frame("Nifty 50", np.linspace(20000, 25000, 320))[["sym", "o", "h", "l", "c", "day"]].to_parquet(root / "ix" / "2026-12.parquet")
    SD.write_json(root / "names.json", {f"S{i:02d}": [f"Share {i}", "Power" if i > 14 else "Realty"] for i in range(30)})
    SD.write_json(root / "fo.json", ["S29"])
    all_days = sorted(P.day.unique())
    SD.write_json(root / "lists.json", {all_days[-12]: {"best": ["S29", "S28"], "all": sorted(P.sym.unique())}})
    assert SD.build(tmp_path, log=lambda m: None)["shares"] == 30
    v = SD.read_json(root / "view.json")
    assert v["shares"][0]["sym"] in ("S28", "S29") and v["shares"][-1]["sym"] in ("S00", "S01") and "Rising" in v["shares"][0]["words"]
    assert v["sectors"][0]["sector"] == "Power" and v["market"]["indices"][0]["above200"] and v["market"]["breadth"]["n"] == 30
    assert v["grade"]["5"]["ahead"] > 0 and v["grade"]["10"]["n"] == 1 and "20" not in v["grade"]
    assert v["day"] in SD.read_json(root / "lists.json")
    x = SW.share_view(tmp_path, "S29")
    assert len(x["candles"]) == 320 and x["company"] is None
    y = SW.shares_view(tmp_path)
    assert set(y["shares"][0]) == set(SW.SHOWN) and y["setup_info"][0]["record"]


def test_decide_uses_todays_candle_so_far(tmp_path):
    root = tmp_path / "swing" / "cm"
    root.mkdir(parents=True)
    pd.concat([frame(s, np.linspace(100, 160, 300)) for s in ("A", "B")]).to_parquet(root / "2026-12.parquet")
    r = SD.decide(tmp_path, {"A": [160, 165, 159, 164, 5e4], "C": [1, 1, 1, 1, 1]}, "2026-12-31")
    assert r["candles_to"] == "2026-12-30" and [x["sym"] for x in r["shares"]] == ["A"] and r["shares"][0]["close"] == 164


# ---------------------------------------------------------------- the calendar and the exits
EXP = [D(2027, 1, 25), D(2027, 2, 23), D(2027, 3, 30)]


def test_window_of_the_right_sessions():
    a = cfg()["account"]
    assert SW.sessions(D(2026, 12, 31), D(2027, 1, 25)) == 17
    assert SW.window(EXP, D(2026, 12, 31), a) == {"expiry": "2027-01-25", "left": 17, "open": True, "next": None, "until": "2027-01-05"}
    w = SW.window(EXP, D(2027, 1, 8), a)
    assert not w["open"] and w["next"] == "2027-01-19"


@pytest.mark.parametrize("pct,peak,held,left,why", [
    (-40, 0, 1, 15, "40% down"), (-39.9, 0, 1, 15, None), (39, 80, 5, 10, "half of its best gain"), (41, 80, 5, 10, None), (10, 39, 5, 10, None),
    (5, 5, 15, 9, "15 sessions held"), (5, 5, 14, 3, "3 sessions before the expiry"), (5, 5, 14, 4, None)])
def test_exit_rule(pct, peak, held, left, why):
    r = SW.exit_reason(pct, peak, held, left, cfg()["account"])
    assert (r is None) if why is None else why in r


# ---------------------------------------------------------------- the funnel
def row(sym, score, setups=("gfs",), close=100.):
    return {"sym": sym, "score": score, "setups": list(setups), "close": close, "words": "w"}


def call(ask=20., bid=19.8, lot=1000, q=5000, **k):
    return {"key": "NSE_FO|1", "label": "X", "expiry": "2027-01-25", "strike": 100., "left": 17, "lot": lot, "ask": ask, "bid": bid, "asks": [(ask, q)], **k}


def test_funnel_takes_the_strongest_and_says_why_not():
    c = cfg()
    rows = [row("WEAK", 60), row("NOSET", 99, ["rsi60"]), row("WIDE", 98), row("DEAR", 97), row("HELD", 96), row("A", 95), row("B", 90), row("C", 85), row("SPLIT", 84), row("LATE", 83)]
    o = {"WIDE": call(bid=18.), "DEAR": call(ask=60., bid=59.8), "SPLIT": {"step": "clean", "why": "a split"}, "LATE": {"step": "window", "why": "11 sessions"}}
    f = SW.funnel(rows, lambda r: o.get(r["sym"], call()), {"HELD"}, 6, 5e5, 5e5, c)
    assert [b["sym"] for b in f["buys"]] == ["A", "B"] and all(b["lots"] == 1 for b in f["buys"])
    w = {x["sym"]: x.get("why") for x in f["names"]}
    assert "spread" in w["WIDE"] and "one lot costs" in w["DEAR"] and w["HELD"] == "held already" and "places" in w["C"]
    assert f["count"] == {"all": 10, "strong": 9, "setup": 8, "window": 7, "clean": 6, "option": 4, "free": 3, "bought": 2}


def test_funnel_keeps_to_places_and_money_and_fills_through_the_prices():
    c = cfg()
    assert SW.funnel([row("A", 95)], lambda r: call(), set(), 0, 5e5, 5e5, c)["buys"] == []
    f = SW.funnel([row("A", 95), row("B", 94)], lambda r: call(), set(), 6, 30000, 5e5, c)
    assert [b["sym"] for b in f["buys"]] == ["A"] and "money" in f["names"][1]["why"]
    b = SW.funnel([row("A", 95)], lambda r: {**call(ask=5., bid=4.95), "asks": [(5., 2000), (5.1, 9000)]}, set(), 6, 5e5, 5e5, c)["buys"][0]
    assert b["lots"] == 5 and b["price"] == pytest.approx((2000 * 5 + 3000 * 5.1) / 5000)


# ---------------------------------------------------------------- the account
class State(dict):
    def __missing__(self, k):
        return None


def engine(tmp_path, exp=EXP, syms=("AAA", "BBB", "CCC")):
    def u(s):
        ch = {e: {k: {"CE": NS(key=f"NSE_FO|{abs(hash((s, e, k))) % 10**6}", lot=1000), "PE": None} for k in (95., 100., 105.)} for e in exp}
        return NS(symbol=s, key=f"NSE_EQ|{s}", is_index=False, expiries=list(exp), chains=ch, lot=1000, strikes=lambda e, ch=ch: sorted(ch[e]))
    us = {s: u(s) for s in syms}
    st = State({x.key: NS(ltp=100., day_o=99., day_h=101., day_l=98.5, vol=1000) for x in us.values()})
    sent = []
    e = NS(data_dir=tmp_path, log=lambda m: None, uni=NS(stocks=list(us.values()), underlyings=us), state=st, source="upstox", paper=NS(cfg={"capital": 500000}),
           cfg=lambda: {"live": {"source": "upstox"}, "lab": {}, "paper": {}}, telegram=NS(send=sent.append), lab_paused=lambda: True, sent=sent)
    return e


def quote_all(sw, bid, ask):
    sw.quotes = lambda keys: {k: {"bid": bid, "ask": ask, "bids": [(bid, 10**6)], "asks": [(ask, 10**6)]} for k in keys}


def facts(day, rows, to):
    return {"day": day, "candles_to": to, "shares": rows}


def at(y, m, d, h=15, mi=18):
    return dt.datetime(y, m, d, h, mi, tzinfo=IST)


def test_a_trade_from_the_buy_to_the_sale_over_days_and_a_restart(tmp_path):
    e = engine(tmp_path)
    s = SW.Swing(e)
    quote_all(s, 19.9, 20.)
    rows = [row("AAA", 95), row("BBB", 90), row("CCC", 85)]
    s.decide(at(2026, 12, 31), cfg(), facts("2026-12-31", rows, "2026-12-30"))
    assert [t["sym"] for t in s.open()] == ["AAA", "BBB"] and s.error is None and len(e.sent) == 2 and "BUY AAA 100 CE 25 Jan" in e.sent[0]
    t = s.open()[0]
    assert t["entry"] == 20 and t["qty"] == 1000 and t["left"] == 17 and s.b["days"]["2026-12-31"]["count"]["bought"] == 2
    s = SW.Swing(e)                                                     # the app was started again
    quote_all(s, 30., 30.2)
    s.decide(at(2027, 1, 1), cfg(), facts("2027-01-01", [], "2026-12-31"))
    assert len(s.open()) == 2 and s.open()[0]["peak"] == 50 and s.b["days"]["2027-01-01"]["sold"] == 0
    quote_all(s, 24.9, 25.)
    s.decide(at(2027, 1, 4), cfg(), facts("2027-01-04", [], "2027-01-01"))
    done = [t for t in s.b["trades"] if t["status"] == "closed"]
    assert len(done) == 2 and "half of its best gain" in done[0]["reason"] and done[0]["net"] == pytest.approx(4900 - done[0]["fees"]) and done[0]["fees"] > 0
    a = s.account()
    assert a["sum"]["closed"] == 2 and a["sum"]["net"] == round(sum(t["net"] for t in done)) and a["test"] == {"closed": 2, "looks": [40, 80, 120], "next": 40, "state": "collecting"}


def test_no_price_means_no_sale_and_it_is_said(tmp_path):
    s = SW.Swing(engine(tmp_path))
    quote_all(s, 19.9, 20.)
    s.decide(at(2026, 12, 31), cfg(), facts("2026-12-31", [row("AAA", 95)], "2026-12-30"))
    s.quotes = lambda keys: {}
    s.decide(at(2027, 1, 1), cfg(), facts("2027-01-01", [], "2026-12-31"))
    assert len(s.open()) == 1 and s.open()[0]["marks"] == []


def test_missing_live_candles_or_facts_buy_nothing_and_are_tried_again(tmp_path):
    e = engine(tmp_path)
    s = SW.Swing(e)
    quote_all(s, 19.9, 20.)
    s.decide(at(2026, 12, 31), cfg(), {"error": "no daily candles yet"})
    assert s.open() == [] and "no daily candles" in s.error and "2026-12-31" not in s.b["days"]
    e.state.clear()
    s.decide(at(2026, 12, 31), cfg(), facts("2026-12-31", [row("AAA", 95)], "2026-12-30"))
    assert "live candles of only 0 of 3" in s.error and s.open() == []


def test_old_daily_candles_buy_nothing_but_the_exits_still_run(tmp_path):
    s = SW.Swing(engine(tmp_path))
    quote_all(s, 19.9, 20.)
    s.decide(at(2026, 12, 31), cfg(), facts("2026-12-31", [row("AAA", 95)], "2026-12-30"))
    quote_all(s, 11., 11.1)
    s.decide(at(2027, 1, 1), cfg(), facts("2027-01-01", [row("BBB", 95)], "2026-12-30"))
    assert s.open() == [] and "40% down" in s.b["trades"][0]["reason"] and "old facts" in s.error and "2027-01-01" not in s.b["days"]


def test_missing_files_are_topped_up_in_market_hours_but_never_a_big_load(tmp_path, monkeypatch):
    monkeypatch.delenv(SW.NO_FILES, raising=False)
    e = engine(tmp_path)
    s = SW.Swing(e)
    ran = []
    monkeypatch.setattr(s, "_files", lambda only: ran.append(only))
    go = lambda last: (SD.write_json(tmp_path / "swing" / "cm" / "days.json", {"x": [last]} if last else {}), setattr(s, "files_try", 0.), s._evening(at(2026, 12, 31, 9, 5), cfg()),
                       s.busy and s.busy.join())
    go("2026-12-30")                                                    # nothing missing
    go(None)                                                            # the first load waits for the evening
    go("2026-10-01")
    assert ran == []
    go("2026-12-29")
    assert ran == [True]
    e.lab_paused = lambda: False
    go("2026-12-29")
    assert ran == [True, False]


def test_an_unreadable_book_is_set_aside_and_yesterdays_copy_used(tmp_path):
    s = SW.Swing(engine(tmp_path))
    quote_all(s, 19.9, 20.)
    s.decide(at(2026, 12, 31), cfg(), facts("2026-12-31", [row("AAA", 95)], "2026-12-30"))
    s._save()
    s.file.write_text("{broken")
    s = SW.Swing(engine(tmp_path))
    assert len(s.open()) == 1 and "set aside" in s.error and list((tmp_path / "swing").glob("book.unreadable-*.json"))


def test_a_split_on_the_way_is_not_bought_and_a_held_one_is_sold_before_it(tmp_path):
    (tmp_path / "corp_actions.json").write_text(json.dumps({"rows": [{"sym": "AAA", "ex_date": "2027-01-05", "kind": "bonus", "purpose": "Bonus 1:1"}]}))
    s = SW.Swing(engine(tmp_path))
    quote_all(s, 19.9, 20.)
    s.decide(at(2026, 12, 31), cfg(), facts("2026-12-31", [row("AAA", 95), row("BBB", 90)], "2026-12-30"))
    assert [t["sym"] for t in s.open()] == ["BBB"] and "bonus" in s.b["days"]["2026-12-31"]["names"][0]["why"]
    s.b["trades"][0]["sym"] = "AAA"
    s.decide(at(2027, 1, 4), cfg(), facts("2027-01-04", [], "2027-01-01"))
    assert "next session" in s.b["trades"][0]["reason"]


def test_tick_only_acts_in_its_minutes_on_market_days_and_never_in_practice(tmp_path, monkeypatch):
    e = engine(tmp_path)
    s = SW.Swing(e)
    did = []
    monkeypatch.setattr(s, "decide", lambda now, c: did.append(now))
    for t in (at(2026, 12, 30), at(2026, 12, 31, 15, 17), at(2027, 1, 2), at(2027, 1, 26)):      # before the start, too early, Saturday, holiday
        s.tick(t)
    assert did == []
    s.tick(at(2026, 12, 31))
    s.tick(at(2026, 12, 31))                                            # not again within 45 s
    assert len(did) == 1
    e.source = "sim"
    s.tried.clear()
    s.tick(at(2026, 12, 31))
    assert len(did) == 1
    e.source = "upstox"
    s.tick(at(2026, 12, 31, 15, 40))
    assert s.b["days"]["2026-12-31"]["missed"]


def test_official_close_stands_in_for_a_missed_look(tmp_path):
    s = SW.Swing(engine(tmp_path))
    quote_all(s, 19.9, 20.)
    s.decide(at(2026, 12, 31), cfg(), facts("2026-12-31", [row("AAA", 95)], "2026-12-30"))
    f = tmp_path / "swing" / "opt"
    f.mkdir(parents=True)
    pd.DataFrame([{"sym": "AAA", "exp": "2027-01-25", "k": 100., "side": "CE", "c": 34., "v": 5., "und": 105., "lot": 1000., "day": d} for d in ("2026-12-31", "2027-01-01")]).to_parquet(f / "2027-01.parquet")

    class Later(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 4, 19, tzinfo=tz)
    SW.dt.datetime, old = Later, SW.dt.datetime
    try:
        s._fill_marks()
    finally:
        SW.dt.datetime = old
    t = s.open()[0]
    assert t["marks"] == [["2027-01-01", 34.0]] and t["peak"] == 70 and t["status"] == "open"


# ---------------------------------------------------------------- luck and the verdict
def test_luck_compares_with_blind_calls_of_the_same_day():
    ds = days(12, "2027-01-15")
    L = []
    for n in range(30):
        for i, d in enumerate(ds):
            up = 1 + (.06 * i if n == 0 else -.05 * i)
            L.append({"sym": f"S{n}", "exp": "2027-01-25", "k": 100., "side": "CE", "c": 10 * up, "v": 500., "und": 100., "lot": 1., "day": d})
    O = pd.DataFrame(L)
    t = {"status": "closed", "day": ds[0], "expiry": "2027-01-25", "sym": "S0", "strike": 100., "left": 12}
    r = SW.luck(O, [t], cfg(), draws=400)
    assert r["n"] == 1 and r["ours"] > 40 and r["blind"] <= -40 and r["p"] < .1
    assert SW.luck(O, [], cfg()) is None


def test_verdict_waits_for_the_written_number_of_trades():
    c = cfg()
    mk = lambda n, net: [{"status": "closed", "net": net}] * n
    assert SW.verdict(mk(39, 1), {"p": 0}, c)["state"] == "collecting"
    assert SW.verdict(mk(40, 1), {"p": .001}, c)["state"] == "passed"
    assert SW.verdict(mk(40, 1), {"p": .04}, c)["state"] == "not yet"     # three looks: a third of 5% each
    assert SW.verdict(mk(120, -1), {"p": .001}, c)["state"] == "failed"


# ---------------------------------------------------------------- the rules of the house
def test_paper_only_market_data_only():
    src = (ROOT / "live" / "swing.py").read_text() + (ROOT / "lab" / "swingdata.py").read_text()
    for bad in ("/orders", "place_order", "/funds", "/positions", "/holdings", "keyring", "get_secret", "api.upstox", "api.dhan"):
        assert bad not in src
    assert src.count(".post(") == 1 and "/marketfeed/quote" in src


def test_wiring():
    from lab import proc
    assert "swing" in proc.JOBS and not proc.in_background("swing")
    js, html = ((ROOT / "webapp" / "static" / f).read_text() for f in ("swing.js", "index.html"))
    assert "swing.js" in html and "swing: pageSwing" in js
    names = {s["id"] for s in cfg()["setups"]}
    assert set(cfg()["account"]["setups"]) <= names
    assert histwin.swing_since() == D(2022, 1, 1)
