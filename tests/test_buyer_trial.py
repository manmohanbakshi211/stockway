import datetime as dt
from types import SimpleNamespace

import pytest

from live import books, buyer_trial as bt, nazar
from live.paper import PaperBook

REAL_BOOKS = REAL_WINDOW = True


def test_only_a_and_portfolio_can_enter_after_reload_and_manual_override():
    config = books.cfg()
    group = books.Books("upstox", object(), {}, entry_only=config["entry_only"])
    for _ in range(2):
        assert [k for k, v in group.books.items() if v.allow_entries] == ["five_conviction", "selected_alerts", "gpt", "openvol"]
        group.load({"capital": 123456})
    for bk in [v for v in group.books.values() if not v.allow_entries]:
        assert bk.try_open({}, None, None, manual=True, override=True) is None
        assert bk.clone_open({}, None, None) is None
        with pytest.raises(ValueError, match="disabled"):
            bk._open(None, None, sym="X", kind="manual", opt={}, entry=0, ltp=0,
                     lots=1, direction=1, manual=True, strict=True)
    assert PaperBook(object(), "sim").allow_entries


def test_opening_has_fixed_calendar_anchor():
    rows = [(i*60, 2, 3, 1, 2, 1) for i in range(16)]
    assert nazar.opening_range([(-60, 50, 99, 0, 50, 1)]+rows, 0, 15) == (3, 1)
    assert not nazar.opening_range(rows[1:], 0, 15)
    assert not nazar.opening_range([rows[0]]+rows, 0, 15)
    assert not bt.aggregate(rows[1:], 0, 900)[0]


def test_never_consumes_practice_or_preclose():
    for source in ("replay", "sim", "upstox"):
        bt.after_close(SimpleNamespace(source=source), dt.datetime(2026,12,21,10,tzinfo=nazar.IST))


def test_rank_before_capacity_and_delay_trail():
    c = bt.config()
    row = dict(sym="X", key="X", rank=(True, False, 3.), lot=10, index=False, side=1,
               sector=None, id=1, setup="test", stop=90, grade="A", watch=False)
    low = dict(row, sym="Y", id=2, rank=(False, False, 2.))
    q = {(t,"X"):(px,px+.1) for t,px in [(60,100),(120,120),(180,105),(240,104)]}
    def check(rows, quotes, cap=500000):
        return bt.simulate({60:rows},quotes,{},0,3600,cap,"2026-12-18",c,bt.Counter())
    a = check([low,row],q)
    assert a == check([row,low],q)
    trade, = a["trades"]
    assert trade["sym"] == "X" and trade["reason"] == "trail" and trade["exit_ts"] == 240
    assert trade["net"] < (104-100)*trade["qty"]
    assert not check([row],q,10)["trades"]
    assert check([row],{(60,"X"):(99.,100.)})["net"] is None
    assert not check([row],{(60,"X"):(90.,100.)})["trades"]


def test_no_future_candle_and_index_conflict():
    c = dict(bt.config(),opening_minutes=15)
    ta = dict(grade="A",checks=[dict(id=k,ok=True) for k in ("orange","trend15","flow","vwap")])
    d = dict(ta=ta,levels=dict(stop=98,target=110),ixflow=dict(cover=1,rvol_bar=1.2,breadth=-.1,delta_5m=4))
    a = dict(id=1,ts=1200,sym="X",kind="orb",price=101,direction="up",data=d,option=dict(side="CE",key="k",lot=2))
    bars = [(99,100,98,99,2)]*3+[(99,102,99,101,4)]
    assert bt.evaluate(a,bars,0,{},c) == "index participation"
    d["ixflow"]["breadth"] = 0.3
    assert bt.evaluate(a,bars,0,{},c) == bt.evaluate(a,bars+[None],0,{},c)
    assert bt.evaluate(a,bars[:-1],0,{},c) == "incomplete candles"


def test_incomplete_days_block_inference():
    c = bt.config()
    r = dict(version=c["version"],mode="forward",net=16000,a_net=100,one_lot=200,a_one_lot=100)
    out = bt.comparison([r,dict(r,mode="diagnostic")],c)
    assert out["days"] == 1 and out["net"]["hits"] == 1 and out["promotion"] is False
    assert "adjusted_p" not in bt.comparison([r,dict(r,mode="incomplete")],c)


def test_other_desks_manage_but_cannot_enter():
    from lab.live import StrategyDesk
    from lab.expiry_desk import ExpiryDesk
    calls = []
    e = SimpleNamespace(paper=SimpleNamespace(allow_entries=False), uni=True, state=True)
    obj = SimpleNamespace(e=e, plan=[{}], day=None, cfg={"enabled": True},
                          _manage=lambda *a: calls.append("managed"), _guard=lambda *a: None,
                          trades=lambda: [], _settle=lambda *a: calls.append("settled"),
                          _save=lambda *a: calls.append("marked"))
    now = dt.datetime(2026,12,21,10,tzinfo=nazar.IST)
    StrategyDesk.tick(obj, now)
    ExpiryDesk.tick(obj, now)
    assert calls == ["managed", "settled", "marked"]


def test_forward_empty_day_retained_and_not_promoted(tmp_path):
    import pandas as pd
    day = "2026-12-21"
    start, end = map(int, bt.session.bounds(day))
    rec = tmp_path/"recordings"
    rec.mkdir()
    pd.DataFrame(columns=["t", "sym"]).to_parquet(rec/f"upstox_{day}_bars.parquet")
    pd.DataFrame({"ts": list(range(start, end, 60))}).to_parquet(rec/f"upstox_{day}_minutes.parquet")
    engine = SimpleNamespace(source="upstox", data_dir=tmp_path, log=lambda *a: None,
                             store=SimpleNamespace(alerts=lambda **k: [], trades=lambda **k: []),
                             books=SimpleNamespace(books={"five_conviction": SimpleNamespace(cfg={"capital": 500000})}))
    now = dt.datetime(2026,12,21,16,tzinfo=nazar.IST)
    bt.after_close(engine, now)
    file, = (tmp_path/"buyer_trial").glob("*/*.json")
    assert bt.json.loads(file.read_text())["mode"] == "incomplete"
    stamp = file.stat().st_mtime_ns
    bt.after_close(engine, now)
    assert file.stat().st_mtime_ns == stamp
