"""4.01 The next session's Nazar List: made after the close from the last session's chart, the headlines and the filings."""
import datetime as dt
import json
import threading
import types

import pandas as pd
import pytest

from live import context as CX, nazar as NZ, nextday as ND, notify
from live import session

IST = NZ.IST
FRI, SAT, MON = dt.date(2026, 12, 18), dt.date(2026, 12, 19), dt.date(2026, 12, 21)
SYMS = [f"S{i:02d}" for i in range(70)] + ["YESBANK", "SBIN", "BANKINDIA"]


class Store(dict):
    def put(self, k, v):
        self[k] = v


def candles(n=22, last=None):
    """n quiet sessions to Fri 18 Dec; `last`: {sym: [o, h, l, c, v]} on the last one."""
    days, d = [], FRI
    while len(days) < n:
        if NZ._trading(d):
            days.append(d.isoformat())
        d -= dt.timedelta(days=1)
    q = {s: [100.0, 101.0, 99.0, 100.0, 1000.0] for s in SYMS}
    out = {k: {s: list(v) for s, v in q.items()} for k in days}
    out[days[0]].update(last or {})
    return {"days": out, "src": {k: "NSE" for k in days}}


def engine(tmp_path, cs=None, news=(), filings=()):
    e = types.SimpleNamespace(store=Store(), data_dir=str(tmp_path), metrics={}, daily={}, uni=None, words={"YESBANK": ["yes bank"]}, inplay={},
                              temperature=None, telegram=None, alerts_mem=[], logs=[])
    e.log = e.logs.append
    e.state = types.SimpleNamespace(lock=threading.Lock(), bars={})
    e.context = types.SimpleNamespace(filings=list(filings), events_cal=[], fo_symbols=set(SYMS))
    e.news = types.SimpleNamespace(items=list(news))
    e.expmove_now = e.opengap_now = e.nextopen_now = lambda now=None: {}
    if cs:
        ND._save(tmp_path, cs)
    return e


def ts(day, h, m=0):
    return dt.datetime.combine(day, dt.time(h, m), IST).timestamp()


BIG = {"S01": [100, 108, 99, 107.5, 6000], "S02": [100, 100.5, 92, 92.5, 5000], "S03": [100, 101.2, 98.9, 100.2, 1100]}


def test_the_last_sessions_chart_makes_the_list_on_a_saturday(tmp_path):
    e = engine(tmp_path, candles(last=BIG))
    it = {v["sym"]: v for v in NZ.build(e, dt.datetime.combine(SAT, dt.time(11), IST)).values() if v["kind"] == "stock"}
    assert set(it) == {"S01", "S02"}                                            # a normal day is no reason
    w = it["S01"]["reasons"][0]["words"]
    assert it["S01"]["reasons"][0]["src"] == "chart" and "+7.5% on 6.0x volume" in w and "closed above its 20-day high" in w
    assert it["S01"]["levels"] == {"day": "2026-12-18", "h": 108, "l": 99, "c": 107.5} and "below its 20-day low" in it["S02"]["reasons"][0]["words"]


def test_a_split_is_not_a_move(tmp_path):
    cs = candles(last={"S01": [20, 20.2, 19.8, 20, 5000]})                       # 1 share of 100 became 5 of 20
    e = engine(tmp_path, cs)
    (tmp_path / "corp_actions.json").write_text(json.dumps({"rows": [{"sym": "S01", "ex_date": "2026-12-18", "factor": 0.2}]}))
    r = ND.chart(tmp_path, "2026-12-18")["S01"]
    assert r["ret"] == 0 and r["vx"] == 1 and r["rx"] == 1 and r["brk"] == 0
    assert not [v for v in NZ.build(e, dt.datetime.combine(SAT, dt.time(11), IST)).values() if v["kind"] == "stock"]


def test_news_and_filings_since_the_close_only(tmp_path):
    news = [{"title": "Yes Bank board to weigh fundraise", "ts": ts(SAT, 20), "syms": ["YESBANK"], "tone": 0},
            {"title": "Stocks to watch: Yes Bank, SBI", "ts": ts(MON, 7), "syms": ["YESBANK", "SBIN"], "tone": 0},
            {"title": "Old story on S05", "ts": ts(FRI, 14), "syms": ["S05"], "tone": 1}]
    fil = [{"sym": "S06", "label": "Results", "severity": 2, "time": "18-Dec-2026 19:00:00", "seq": 1},
           {"sym": "S07", "label": "Order win", "severity": 2, "time": "18-Dec-2026 11:00:00", "seq": 2},
           {"sym": "TINYCO", "label": "Order win", "severity": 2, "time": "19-Dec-2026 11:00:00", "seq": 3}]
    e = engine(tmp_path, candles(last=BIG), news, fil)
    it = {v["sym"]: v for v in NZ.build(e, dt.datetime.combine(MON, dt.time(8, 30), IST)).values() if v["kind"] == "stock"}
    assert set(it) == {"S01", "S02", "YESBANK", "SBIN", "S06"}                   # not the old ones, not a company outside F&O
    assert it["S06"]["next"] == 4 and it["YESBANK"]["next"] == 1.5 and it["SBIN"]["next"] == 0.5
    assert "on 1 \"stocks to watch\" list" in it["YESBANK"]["reasons"][0]["words"]


def test_good_charts_keep_their_place_when_the_news_is_loud(tmp_path):
    news = [{"title": f"{s} story {k}", "ts": ts(SAT, 9 + k), "syms": [s], "tone": 0} for s in SYMS[10:60] for k in range(3)]
    e = engine(tmp_path, candles(last=BIG), news)
    now = dt.datetime.combine(MON, dt.time(8, 30), IST)
    it = [v["sym"] for v in NZ.build(e, now).values() if v["kind"] == "stock"]
    assert len(it) == NZ.cfg()["next"]["max"] and {"S01", "S02"} <= set(it)


def test_the_list_is_kept_before_the_open_and_stays_the_same_in_the_session(tmp_path):
    e = engine(tmp_path, candles(last=BIG))
    n = NZ.Nazar(e)
    n._next_at = 9e12                                                            # no network in a test
    n.tick(dt.datetime.combine(MON, dt.time(9, 9), IST))
    f = tmp_path / "nextday" / "list_2026-12-21.json"
    assert [r["sym"] for r in json.loads(f.read_text())["list"]] == ["S01", "S02"]
    (tmp_path / "nextday" / "candles.json").unlink()                             # nothing to work it out from any more
    n.tick(dt.datetime.combine(MON, dt.time(10, 0), IST))
    live = {v["sym"]: v for v in n.view(dt.datetime.combine(MON, dt.time(10, 0), IST))["items"] if v["kind"] == "stock"}
    assert set(live) == {"S01", "S02"} and live["S01"]["levels"]["h"] == 108
    assert not ND.freeze(tmp_path, "2026-12-21", {}) and len(json.loads(f.read_text())["list"]) == 2      # once a day


def test_the_list_is_graded_against_the_days_biggest_moves(tmp_path):
    cs = candles(last=BIG)
    e = engine(tmp_path, cs)
    ND.freeze(tmp_path, "2026-12-21", NZ.build(e, dt.datetime.combine(MON, dt.time(8, 30), IST)))
    assert ND.grade(tmp_path, e.log) == 0                                        # the day is not over
    cs["days"]["2026-12-21"] = {s: [100.0, 101.0, 99.0, 100.0, 1000.0] for s in SYMS}
    cs["days"]["2026-12-21"].update({"S01": [107, 120, 106, 119, 5000.0], "S02": [92.5, 93.3, 91.7, 92.5, 1000.0], **{f"S{i}": [100, 106, 99, 105, 3000.0] for i in range(20, 39)}})
    ND._save(tmp_path, cs)
    assert ND.grade(tmp_path, e.log) == 1 and ND.grade(tmp_path, e.log) == 0
    r = ND.record(tmp_path)
    assert r["days"] == 1 and r["names"] == 2 and r["hit"] == 1 and r["chance"] == round(40 / 73, 1) and "S20" in r["last"]["missed"]
    assert r["last"]["by"]["chart"] == [2, 1]


def test_a_replay_gathers_nothing_and_the_gpt_accounts_question_is_unchanged(tmp_path):
    e = engine(tmp_path, candles(last=BIG), filings=[{"sym": "S06", "label": "Results", "severity": 2, "time": "18-Dec-2026 19:00:00", "seq": 1}])
    now = dt.datetime.combine(MON, dt.time(9, 9), IST)
    it = {v["sym"]: v for v in NZ.build(e, now).values() if v["kind"] == "stock"}
    assert it["S06"].get("base") and not it["S01"].get("base") and it["S01"]["next"] > 0         # only the old sources count there
    e._session_worker = True
    n = NZ.Nazar(e)
    n._gather = lambda *a: (_ for _ in ()).throw(AssertionError("a replay went to the internet"))
    n.tick(now)
    assert not (tmp_path / "nextday" / "list_2026-12-21.json").exists()


# ---------------------------------------------------------------- the candles
def bars(rec, day, syms, minutes=375):
    a = int(session.bounds(day)[0])
    pd.DataFrame([(s, a + 60 * m, 100.0, 101.0, 99.0, 100.5, 10) for s in syms for m in range(minutes)],
                 columns=["sym", "t", "o", "h", "l", "c", "v"]).to_parquet(rec / f"upstox_{day}_bars.parquet")


def test_candles_from_the_recording_first_and_the_exchange_when_it_has_them(tmp_path, monkeypatch):
    rec = tmp_path / "recordings"
    rec.mkdir()
    bars(rec, "2026-12-17", SYMS)
    bars(rec, "2026-12-18", SYMS)
    bars(rec, "2026-12-16", SYMS, minutes=120)                                   # the app came late: not whole
    c = {"next": {**NZ.cfg()["next"], "days": 3, "pace_s": 0}}
    asked = []

    def ask(tool, args, have=()):
        asked.append(tool)
        if tool == "get_bulk_quote":
            return {"quotes": [{"symbol": s, "date": "2026-12-17", "open": 1, "high": 2, "low": 1, "close": 2, "volume": 5} for s in args["symbols"]]}
        return {"data": [{"date": "2026-12-16", "series": "EQ", "open": 5, "high": 6, "low": 4, "close": 5, "volume": 7}]}
    now = dt.datetime.combine(FRI, dt.time(16, 30), IST)
    r = ND.refresh(tmp_path, now, SYMS, c, log=lambda m: None, ask=ask, sleep=lambda s: None)
    d = ND.load(tmp_path)
    assert d["src"] == {"2026-12-16": "NSE", "2026-12-17": "recorded", "2026-12-18": "recorded"} and r["last"] == "recorded"
    assert d["days"]["2026-12-18"]["S01"] == [100.0, 101.0, 99.0, 100.5, 3750.0]
    assert asked.count("get_bulk_quote") == 2 and asked.count("get_stock_history") == len(SYMS)       # 50 names at a time
    late = lambda tool, args: {"quotes": [{"symbol": s, "date": "2026-12-18", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 3800} for s in args.get("symbols", [])]}
    r = ND.refresh(tmp_path, now, SYMS, c, log=lambda m: None, ask=late, sleep=lambda s: None)
    assert r["last"] == "NSE" and ND.load(tmp_path)["days"]["2026-12-18"]["S01"] == [100, 102, 99, 101, 3800]


def test_a_bonds_price_is_not_the_shares(tmp_path):
    days = {"2026-12-17": {"S01": [100, 101, 99, 100, 10], "S02": [100, 101, 99, 100, 10], "S03": [100, 101, 99, 100, 10]},
            "2026-12-18": {"S01": [101, 103, 100, 102, 12]}}
    bond = [29.0, 29.5, 28.8, 29.1, 400]
    got = ND.checked({"S01": bond, "S02": bond, "S03": [20, 20.4, 19.9, 20.2, 50]}, days, "2026-12-18", [{"sym": "S03", "ex_date": "2026-12-18", "factor": 0.2}])
    assert got == {"S01": [101, 103, 100, 102, 12], "S03": [20, 20.4, 19.9, 20.2, 50]}          # own recording; left out; a split is fine
    assert ND.checked({"S01": [101, 103, 100, 102.1, 13]}, days, "2026-12-18", [])["S01"][4] == 13
    days["2026-12-17"]["S02"][4] = days["2026-12-18"]["S01"][4] = 1e6                             # the block window: right price, no volume
    assert ND.checked({"S01": [102, 102, 102, 102, 900], "S02": [100, 100, 100, 100, 9e5]}, days, "2026-12-18", []) == {"S01": [101, 103, 100, 102, 1e6]}


def test_no_internet_keeps_what_is_there_and_says_so(tmp_path):
    ND._save(tmp_path, candles())

    def down(tool, args):
        raise OSError("no route")
    r = ND.refresh(tmp_path, dt.datetime.combine(FRI, dt.time(20), IST), SYMS, {"next": {**NZ.cfg()["next"], "days": 30}}, log=lambda m: None, ask=down, sleep=lambda s: None)
    assert ND.load(tmp_path)["days"] and (r["error"] is None or "no route" in r["error"])
    d = ND.load(tmp_path)
    d["src"]["2026-12-18"] = "recorded"
    ND._save(tmp_path, d)
    r = ND.refresh(tmp_path, dt.datetime.combine(FRI, dt.time(20), IST), SYMS, NZ.cfg(), log=lambda m: None, ask=down, sleep=lambda s: None)
    assert "no route" in r["error"] and "no route" in ND.load(tmp_path)["error"]


def test_history_before_the_window_is_never_read(monkeypatch):
    from lab import histwin
    monkeypatch.setattr(histwin, "since", lambda: dt.date(2026, 11, 4))
    got = ND.closed_days(dt.datetime(2026, 11, 12, 18, 0, tzinfo=IST), 24)
    assert got[0] == "2026-11-04" and got[-1] == "2026-11-12"
    assert ND.closed_days(dt.datetime(2026, 11, 12, 12, 0, tzinfo=IST), 24)[-1] == "2026-11-11"


# ---------------------------------------------------------------- the filings
class Nse:
    def __init__(self, rows):
        self.rows, self.asked = rows, []

    def announcements(self, frm=None, to=None):
        self.asked.append(frm)
        return self.rows


def ctx(tmp_path, rows):
    c = CX.Context(tmp_path, log=lambda m: None)
    c.nse = Nse(rows)
    return c


ROWS = [{"seq_id": str(1000 + i), "symbol": s, "desc": "Bagging/Receiving of orders/contracts", "attchmntText": "award of order", "an_dt": "26-Dec-2026 10:00:00"}
        for i, s in enumerate(["TINYCO"] * 900 + ["SBIN"])]


def test_the_first_look_asks_for_every_day_since_the_close(tmp_path):
    c = ctx(tmp_path, ROWS)
    fired = []
    c.on_filing = fired.append
    c.poll_filings()
    assert c.nse.asked[0] is not None and not fired                              # by date; no flood of alerts at the start
    c.poll_filings()
    assert c.nse.asked[1] is None                                                # a minute later the newest 20 are enough
    c._filings_ok -= 3600
    c.poll_filings()
    assert c.nse.asked[2] is not None                                            # an hour asleep: by date again
    now = dt.datetime(2026, 12, 28, 8, 0, tzinfo=IST)
    c._filings_ok = None
    assert c._filings_from(now) == dt.date(2026, 12, 24)                          # over Christmas and the weekend


def test_fo_names_that_come_late_still_sort_the_filings(tmp_path):
    c = ctx(tmp_path, ROWS)
    c.poll_filings()
    c.set_fo({"SBIN", "S01"})
    assert [f["sym"] for f in c.filings] == ["SBIN"]                              # not lost behind 900 small companies
    c.nse.rows = [{"seq_id": "5000", "symbol": "S01", "desc": "Acquisition", "attchmntText": "", "an_dt": "27-Dec-2026 10:00:00"}]
    c.poll_filings()
    assert [f["sym"] for f in c.filings] == ["S01", "SBIN"]


def test_filings_are_read_at_night_and_on_weekends(monkeypatch):
    from live import engine as E

    class D(dt.datetime):
        when = None

        @classmethod
        def now(cls, tz=None):
            return cls.when
    monkeypatch.setattr(E.dt, "datetime", D)
    e = types.SimpleNamespace(cfg=lambda: {"live": {"filings": True}})
    f = E.LiveEngine._filings_wanted
    D.when = dt.datetime(2026, 12, 28, 11, 0, tzinfo=IST)
    assert f(e) == 60
    for w in (dt.datetime(2026, 12, 27, 11, 0, tzinfo=IST), dt.datetime(2026, 12, 28, 23, 0, tzinfo=IST)):
        D.when = w
        assert f(e) == 900
    e.cfg = lambda: {"live": {"filings": False}}
    assert not f(e)


# ---------------------------------------------------------------- which company a headline is about
@pytest.mark.parametrize("title, want", [
    ("Stocks to watch: Infosys, Dr Reddy's, Olectra Green, IREDA, Tata Power", {"INFY", "DRREDDY", "TATAPOWER", "IREDA"}),
    ("SBI, Bank of Baroda and BoI rise", {"SBIN", "BANKBARODA", "BANKINDIA"}),
    ("State Bank of India raises funds; Reserve Bank of India holds", {"SBIN"}),
    ("Oil slips as Federal Reserve holds; Supreme Court on coal blocks", set()),
    ("Banks fall on cyber attack fears", set()), ("Lt Governor sets sail for recovery", set()),
    ("SBI Card, SBI Life fall", {"SBICARD", "SBILIFE"}), ("L&T Finance profit up", {"LTF"}), ("L&T bags order", {"LT"}),
    ("BSE Smallcap index falls; MCX gold up", set()), ("Sun Pharma, HCL Tech and REC in focus", {"SUNPHARMA", "HCLTECH", "RECLTD"}),
])
def test_company_names(title, want):
    names = json.loads((NZ.CFG_FILE.parent / "names.json").read_text())["names"]
    raw = {"INFY": "Infosys", "TATAPOWER": "Tata Power"}
    uni = types.SimpleNamespace(underlyings={s: types.SimpleNamespace(name=raw.get(s, s)) for s in [*names, *raw]})
    assert set(notify.match_symbols(title, notify.symbol_words(uni), 12)) == want


def test_the_list_never_trades_and_is_wired():
    import inspect
    from live import engine as E
    src = inspect.getsource(ND)
    assert not any(w in src for w in ("place_order", "keyring", "try_open", "sqlite3"))
    assert "self._names_ready()" in inspect.getsource(E.LiveEngine._nazar_tick) and 'x.get("sym")' in inspect.getsource(E.LiveEngine._book_list)
