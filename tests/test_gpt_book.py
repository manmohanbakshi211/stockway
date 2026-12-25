"""Independent GPT paper fills from a synthetic market and an isolated store."""
import datetime as dt
from types import SimpleNamespace as NS

import pytest

from live import books, buyer_trial, session
from live.clock import IST
from live.store import Store

REAL_BOOKS = REAL_WINDOW = True
T = dt.datetime(2026,12,21,10,0,20,tzinfo=IST)
A = "five_conviction"


@pytest.fixture
def market(tmp_path, monkeypatch):
    group = books.Books("upstox", Store(tmp_path/"scratch.db"), {"capital":500000},entry_only=A)
    state = {}
    start, _ = session.bounds(T.date().isoformat())
    chart = NS(today_bars=lambda sym:[[start+60*i,100,101,99,100,100] for i in range(45)])
    monkeypatch.setattr(buyer_trial.provotes,"compute",lambda *a,**kw: {"as_retest":1})
    def send(sym, num, now=T, grade="A",sector="Bank",fresh=True):
        ts=now.timestamp()
        ctx = dict(observed=ts,quoted=True,watch=False,index=False,sector=sector)
        ta = {"grade":grade,"checks":[{"id":k,"ok":True} for k in ("vwap","trend15","flow","volume")]}
        a = dict(sym=sym,kind="day_high",und_key=sym,direction="up",price=100,id=num,severity=3,
                 day=now.date().isoformat(),source="upstox",ts=ts,
                 option=dict(key=sym+"C", label=sym+" CE",lot=100,side="CE"),
                 data=dict(ta=ta,levels=dict(stop=98,target=106),trial_context=ctx))
        state[sym]=NS(ltp=100,ltt=int(ts*1000))
        state[sym+"C"]=NS(ltp=50,ask=50,bid=49.9,ltt=int(ts*1000),_qt=ts+39 if fresh else ts)
        group.ranked.offer(a,chart,now)
        return a
    return group,state,send


def test_rank_after_delay_separate_book_and_reload(market):
    g,s,send=market
    send("LOW",1,grade="B")
    send("HIGH",2)
    g.ranked.flush(s,T)
    assert not g.store.trades()
    g.load({"capital":500000})
    at=T+dt.timedelta(seconds=40)
    g.ranked.flush(s,at)
    t,=g.store.trades()
    assert t["source"]=="upstox#gpt" and t["sym"]=="HIGH" and t["mode"]=="gpt:retest:Bank"
    assert t["entry"]==pytest.approx(50.05) and t["stop"]==pytest.approx(40.04)
    assert t["entry_ts"]==at.timestamp() and t["lots"]==3
    g.ranked.flush(s,at)
    assert len(g.store.trades())==1
    s["HIGHC"].ltp=s["HIGHC"].bid=39
    g.update(s,at+dt.timedelta(seconds=2))
    t,=g.store.trades()
    assert t["status"]=="closed" and t["reason"]=="stop loss" and t["net"]<0
    assert t["exit"]==pytest.approx(39*.999)
    assert not g.store.trades(source="upstox#"+A)


def test_risk_cap_sector_stale_and_no_practice(market):
    g,s,send=market
    send("X",1,fresh=False)
    send("Y",2)
    g.ranked.flush(s,T+dt.timedelta(seconds=40))
    assert [t["sym"] for t in g.store.trades()]==["Y"]
    send("Z",3,T+dt.timedelta(minutes=1))
    s["YC"]._qt=T.timestamp()+99
    g.ranked.flush(s,T+dt.timedelta(seconds=100))
    assert len(g.store.trades())==1
    assert g.today["gpt"]["why"]["sector already open"]==1
    assert g.today["gpt"]["why"]["no fresh quote after alert"]==1
    send("NEW",4,T+dt.timedelta(minutes=4),sector="Other")
    g.ranked.flush(s,T+dt.timedelta(seconds=280))
    assert g.ranked.halt==T.date().isoformat() and len(g.store.trades())==1
    for source in ("sim","replay"):
        assert "gpt" not in books.Books(source,g.store,{}).books


@pytest.mark.parametrize("reason",["blocked","cash","stale","disabled","late","crossed","invalidated"])
def test_no_entry_without_live_checks(market,reason):
    g,s,send=market
    send("Z",1)
    if reason=="cash":
        g.load({"capital":500000},{"gpt":{"capital":200}})
    if reason=="stale":
        s["ZC"]._qt=T.timestamp()
    if reason=="blocked":
        g.risk_for=lambda *a,**kw:{"verdict":"BLOCK"}
    if reason=="disabled":
        g.load({"auto":False})
    if reason=="crossed":
        s["ZC"].bid=60
    if reason=="invalidated":
        s["Z"].ltp=97
    g.ranked.flush(s,T+dt.timedelta(seconds=100 if reason=="late" else 40))
    assert not g.store.trades()


def test_gpt_not_in_ordinary_every_alert_path(market):
    g,s,send=market
    a=send("XYZ",1)
    assert "gpt" not in g.consider(a,s,T)
    assert not g.books["gpt"].open_trades()
    assert set(g.books)=={A,"selected_alerts","gpt","openvol"}
