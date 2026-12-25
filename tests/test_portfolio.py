"""Real paper routing with temporary trades and synthetic quotes. No broker or live DB."""
import datetime as dt
import json
from types import SimpleNamespace as NS

import pytest

from live import books, portfolio, session
from live.clock import IST
from live.store import Store

REAL_BOOKS = REAL_WINDOW = True
A, F = "five_conviction", "selected_alerts"
NOW = dt.datetime(2026, 12, 21, 10, 0, tzinfo=IST)


def group(tmp_path):
    g = books.Books("upstox", Store(tmp_path/"copy.db"), {"capital": 500000}, entry_only=A)
    g.opening = lambda sym, now: "big"
    return g


def signal(sym="XYZ", kind="orb", grade="A", now=NOW, play=False):
    t = now.timestamp()*1000
    a = dict(id=1, day=now.date().isoformat(), sym=sym, severity=3, kind=kind, und_key=sym, direction="up",
             is_index=sym=="NIFTY", option=dict(key=sym+"CE", side="CE", lot=100, label=sym+" call", delta=.5),
             data=dict(ta=dict(grade=grade), levels=dict(stop=998,rr=3),plan_R=dict(chand=3),inplay=play))
    state = {sym:NS(ltp=1000,ltt=t),sym+"CE":NS(ltp=20,bid=19.95,ask=20,ltt=t)}
    return a,state


def test_opening_no_partial_or_future_data(tmp_path):
    d = tmp_path/"open_facts"
    d.mkdir()
    for day,val in [(14,1),(15,1),(16,1),(17,1),(21,6),(22,6),(23,6),(24,6),(25,6)]:
        (d/f"upstox_2026-12-{day}.json").write_text(json.dumps({"syms":{"XYZ":{"r15":val}}}))
    start = session.bounds("2026-12-21")[0]
    bars = [[start+60*i,100,101.25,100,101] for i in range(15)]
    e = NS(data_dir=tmp_path,source="upstox",charts=NS(today_bars=lambda sym:bars))
    assert portfolio.opening(e,"XYZ", NOW.replace(hour=9,minute=29)) == "early"
    assert portfolio.opening(e,"XYZ", NOW.replace(hour=9,minute=30)) == "big"
    bars.pop()
    assert portfolio.opening(e,"XYZ", NOW) == "missing"
    bars.append(bars[0])
    assert portfolio.opening(e,"XYZ", NOW) == "missing"


@pytest.mark.parametrize("sym,kind,grade,play,route", [
    ("NIFTY","orb","B",False,"C:all_trail"),
    ("XYZ","orb","B",True,"D:all_trail"),
    ("XYZ","setup_pdh_break","B",False,"E:all_trail"),
    ("XYZ","sharp_move","A",False,"B:big"),
    ("XYZ","vwap_cross","A",False,"A:big"),
    ("XYZ","day_low","A",False,"A:own"),
    ("XYZ","orb","A",False,"B:big"),
])
def test_single_selected_fill(tmp_path,sym,kind,grade,play,route):
    g = group(tmp_path)
    a,state = signal(sym,kind,grade,play=play)
    out = g.consider(a,state,NOW)
    assert out[F] == "taken", (out,g.errors)
    assert set(out)=={A,F} and "paper_route" not in a["data"]
    rows = g.books[F].open_trades()
    assert len(rows)==1 and rows[0]["mode"]=="route:"+route
    assert json.loads(rows[0]["plan"])["style"] == ("lvl" if route.endswith("own") else "chand")
    assert g.books[F].close_manual(rows[0]["id"], state, NOW)
    assert "already traded" in g.consider(a,state,NOW)[F]
    assert not g.books[F].open_trades()


def test_only_source_qualified_alerts(tmp_path):
    g=group(tmp_path)
    a,s=signal(kind="sharp_move")
    g.zones=lambda sym: {"inside_ib":True}
    assert "inside" in g.consider(a,s,NOW)[F]
    g.zones=None
    assert "11:00" in g.consider(*signal(kind="sharp_move",now=NOW.replace(hour=11)),NOW.replace(hour=11))[F]
    for a,s in [signal(kind="day_high"),signal(grade="B"),signal(kind="beyond_priced",grade="B")]:
        assert g.consider(a,s,NOW)[F]!="taken"
    assert not g.books[F].open_trades()


def test_full_trail_survives_reload_and_never_calls_quick_exit(tmp_path):
    g = group(tmp_path)
    a,s=signal()
    assert g.consider(a,s,NOW)[A]=="taken"
    assert g.books[A].open_trades()[0]["mode"]=="route:A:big"
    g=group(tmp_path)
    for name in (A,F):
        b=g.books[name]
        b._handoff=b._reversal=lambda *args: pytest.fail("quick exit fired")
        s["XYZ"].ltp=1000
        b.update(s,NOW+dt.timedelta(seconds=3))
        assert b.open_trades()
        s["XYZ"].ltp=996
        b.update(s,NOW+dt.timedelta(seconds=6))
        assert not b.open_trades()
        assert b.summary(s)["closed"][0]["reason"]=="chart stop"


def test_normal_opening_keeps_original_and_practice_isolated(tmp_path):
    g = group(tmp_path)
    g.opening=lambda *args:"normal"
    assert g.consider(*signal(),NOW)[A]=="taken"
    t=g.books[A].open_trades()[0]
    assert t["mode"]=="route:A:base_normal" and t["trail"] and json.loads(t["plan"])["style"]=="lvl"
    for src in ("sim","replay"):
        assert F not in books.Books(src,g.store,{}).books


def test_no_trail_without_chart_risk_or_auto(tmp_path):
    g=group(tmp_path)
    a,s=signal()
    a["data"]["plan_R"]={}
    assert all("chart risk" in r for r in g.consider(a,s,NOW).values())
    g.load({"auto":False})
    assert all(r!="taken" for r in g.consider(*signal(),NOW).values())
    assert not g.store.trades()


def test_shared_window_and_source_caps(tmp_path):
    g=group(tmp_path)
    for i in range(5):
        a,s=signal("XYZ"+str(i),"vwap_cross")
        a["id"]=i+1
        assert (g.consider(a,s,NOW)[F]=="taken")== (i<4)
    assert len(g.books[F].open_trades())==4


def test_no_legacy_ledgers_or_balances_after_reload(tmp_path):
    g = group(tmp_path)
    for _ in range(2):
        assert set(g.books) == set(g.specs) == {A,F,"gpt","openvol"}
        assert set(g.templates) == set(books.cfg()["five"]["ids"])
        assert {b["id"] for b in g.list()} == {A,F,"gpt","openvol"}
        assert g.books[F].cfg["capital"] == 500000
        g.load({"capital":500000}, {"five_index":{"capital": 1}})


def test_removed_accounts_cannot_reenter_api_or_totals(tmp_path, monkeypatch):
    from webapp import live_api as api
    from live import daybook, dayreport
    from fastapi import HTTPException
    g = group(tmp_path)
    day = NOW.date().isoformat()
    for bid in ["main","five_zones","five_inplay","five_breakout","five_index",A,F]:
        src="upstox"+("#"+bid if bid!="main" else "")
        g.store.add_trade({"source":src,"day":day,"status":"closed","net":50.0,"costs":1,"entry_ts":NOW.timestamp(),
                           "sym":"XYZ","label":"XYZ CE","kind":"orb","lots":1,"entry":20,"lot":10,"exit":25,"opt_key":bid})
    e=NS(source="upstox",paper=None,store=g.store,data_dir=tmp_path,metrics={},running=False,state=None,
         cfg=lambda:{"live":{"source":"upstox"}},underlying_view=lambda s:{},_real_source=lambda:"upstox")
    monkeypatch.setattr(api,"_engine",e)
    assert api.live_paper()["book"] == A and api.live_paper(book=F)["book"] == F
    assert {b["id"] for b in api.live_paper_books()["compare"]} == {A,F,"gpt","openvol"}
    assert api.live_paper_total()["total"]["booked"]==100
    assert dayreport.build(g.store,"upstox",day)["paper"]["n"]==1
    cal=daybook.calendar(g.store,tmp_path,"upstox",day[:7])
    assert set(cal["names"])=={A,F,"gpt","openvol"} and cal["total"]["net"]==100
    for gone in ("main","five_zones","five_index","five_inplay","five_breakout","trail"):
        with pytest.raises(HTTPException) as err:
            api.live_paper(book=gone)
        assert err.value.status_code==404
        with pytest.raises(HTTPException):
            api.live_paper_book_keep(gone)
    assert len(g.store.trades())==7  # keep the original records for research
