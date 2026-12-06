"""3.43 Nazar list (live/nazar.py): indices, sectors and stocks under watch before, during and after the session, with a
movement notice when a listed name moves. Information only."""
import datetime as dt
import threading
import types

from live import nazar as NZ

IST = NZ.IST


class Store:
    def __init__(self):
        self.d = {}

    def get(self, k, default=None):
        return self.d.get(k, default)

    def put(self, k, v):
        self.d[k] = v


class TG:
    def __init__(self):
        self.sent = []

    def send(self, t):
        self.sent.append(t)


def _bars(day, path, start="09:15"):
    t0 = dt.datetime.combine(day, dt.time(9, 15), IST).timestamp()
    return types.SimpleNamespace(bars=[[t0 + 60 * i, p, p + 0.05, p - 0.05, p, 100] for i, p in enumerate(path)])


def _engine(day, tmp_path, metrics=None, bars=None, filings=None, cal=None, temp=None, manual=None):
    e = types.SimpleNamespace()
    e.store = Store()
    if manual:
        e.store.put("watchlist:manual", manual)
    e.data_dir = str(tmp_path)
    e.metrics = metrics or {}
    e.daily = {"NIFTY": {"prev": {"h": 1e9, "l": 0}}, "TATASTEEL": {"prev": {"h": 151.0, "l": 147.0}},
               **{s: {} for s in ("LT", "TCS", "INFY", "ITC", "HAL", "WIPRO", "SBIN")}}
    e.uni = None
    e.state = types.SimpleNamespace(lock=threading.Lock(), bars=bars or {})
    e.context = types.SimpleNamespace(filings=filings or [], events_cal=cal or [])
    e.temperature = temp
    e.inplay = {}
    e.telegram = TG()
    e.alerts_mem = []
    e.expmove_now = lambda now=None: {"NIFTY": {"pct": 1.1, "word": "big day"}}
    e.opengap_now = lambda now=None: {"gap_pct": 0.42, "word": "gap up"}
    e.nextopen_now = lambda now=None: {"up": [{"sym": "INFY", "gap_pct": 1.4, "size_x": 2.1}], "down": []}
    e._movers = lambda: {"hot": []}
    return e


def test_phases_and_the_session_the_list_is_for():
    sat = dt.datetime(2026, 12, 5, 18, 0, tzinfo=IST)
    assert NZ.phase(sat) == "closed" and NZ.for_day(sat) == dt.date(2026, 12, 7)
    mon_pre = dt.datetime(2026, 12, 7, 8, 40, tzinfo=IST)
    assert NZ.phase(mon_pre) == "pre" and NZ.for_day(mon_pre) == dt.date(2026, 12, 7)
    assert NZ.phase(dt.datetime(2026, 12, 7, 11, 0, tzinfo=IST)) == "live"
    eve = dt.datetime(2026, 12, 7, 16, 0, tzinfo=IST)
    assert NZ.phase(eve) == "closed" and NZ.for_day(eve) == dt.date(2026, 12, 8)
    assert NZ.last_close(dt.date(2026, 12, 7)) == dt.datetime(2026, 12, 4, 15, 30, tzinfo=IST).timestamp()


def test_the_list_after_the_close_says_why_each_name_is_there(tmp_path):
    now = dt.datetime(2026, 12, 5, 18, 0, tzinfo=IST)                     # Saturday evening -> list for Monday 7 Dec
    e = _engine(now.date(), tmp_path, manual=["SBIN"],
                filings=[{"sym": "LT", "label": "Order win", "time": "04-Dec-2026 17:45:00", "desc": "Bagging of orders", "seq": 1},
                         {"sym": "ITC", "label": "Order win", "time": "04-Dec-2026 11:00:00", "desc": "old", "seq": 2},
                         {"sym": "HAL", "label": None, "time": "04-Dec-2026 18:00:00", "desc": "noise", "seq": 3}],
                cal=[{"sym": "TCS", "date": "2026-12-07", "results": True}, {"sym": "WIPRO", "date": "2026-12-09", "results": True}],
                temp={"sectors": [{"sector": "Metals", "temp": 90, "chg": 2.1, "n": 8}, {"sector": "IT", "temp": 10, "chg": -1.5, "n": 9},
                                  {"sector": "Auto", "temp": 55, "chg": 0.1, "n": 7}]})
    items = NZ.build(e, now)
    syms = {v["sym"]: v for v in items.values()}
    assert {"NIFTY", "SBIN", "LT", "TCS", "Metals", "IT"} <= set(syms)
    assert "ITC" not in syms and "HAL" not in syms and "WIPRO" not in syms and "Auto" not in syms
    assert "INFY" not in syms                                              # opening gaps only before the open
    assert "Order win filed 04 Dec 17:45" in syms["LT"]["reasons"][0]["words"]
    assert "Results Mon 07 Dec" in syms["TCS"]["reasons"][0]["words"]
    assert syms["NIFTY"]["reasons"][0]["words"].startswith("expected move ±1.1%")
    assert syms["Metals"]["kind"] == "sector" and "hot" in syms["Metals"]["reasons"][0]["words"]


def test_before_the_open_adds_the_gap(tmp_path):
    now = dt.datetime(2026, 12, 7, 8, 50, tzinfo=IST)
    e = _engine(now.date(), tmp_path)
    items = NZ.build(e, now)
    assert "stock:INFY" in items and "expected to open +1.4%" in items["stock:INFY"]["reasons"][0]["words"]
    assert any("GIFT Nifty says open +0.42%" in r["words"] for r in items["index:NIFTY"]["reasons"])


def test_movements_in_the_session_once_each_way_and_telegram_limits(tmp_path):
    day = dt.date(2026, 12, 7)
    path = [150.0] * 40 + [150.5, 151.2, 152.0]                            # quiet, then through the day's and yesterday's high
    e = _engine(day, tmp_path, manual=["TATASTEEL"], bars={"TATASTEEL": _bars(day, path)},
                metrics={"TATASTEEL": {"chg_pct": 1.3, "spot": 152.0, "rel_vol": 3.5, "day_o": 150.0}})
    n = NZ.Nazar(e)
    now = dt.datetime.combine(day, dt.time(9, 15), IST) + dt.timedelta(minutes=len(path) + 1)
    n.tick(now)
    kinds = {(f["what"], f["side"]) for f in n.state["feed"]}
    assert ("day_break", "up") in kinds and ("prev_break", "up") in kinds and ("vol_burst", "up") in kinds
    first = len(n.state["feed"])
    n._last_check = 0
    n.tick(now + dt.timedelta(seconds=61))
    assert len(n.state["feed"]) == first                                   # each fires once
    sent = [t for t in e.telegram.sent if "Nazar</b> 🟢" in t]
    assert len(sent) == 1 and "TATASTEEL" in sent[0] and "on your watchlist" in sent[0] and "not a trade" in sent[0]
    assert any("Nazar list for" in t for t in e.telegram.sent)             # the day's list, once
    v = n.view(now)
    assert v["phase"] == "live" and v["items"][0]["kind"] == "index" and v["feed"]
    assert v["items"][[x["sym"] for x in v["items"]].index("TATASTEEL")]["last"]["side"] == "up"


def test_nothing_before_0930_and_a_new_filing_is_a_movement(tmp_path):
    day = dt.date(2026, 12, 7)
    e = _engine(day, tmp_path, manual=["LT"], bars={"LT": _bars(day, [100.0] * 10 + [101.0])})
    item = {"key": "stock:LT", "sym": "LT", "kind": "stock", "reasons": []}
    early = dt.datetime.combine(day, dt.time(9, 27), IST)
    assert NZ.check(e, item, early, {}, NZ.cfg()) == []
    e.context.filings = [{"sym": "LT", "label": "Order win", "time": "07-Dec-2026 10:05:00", "desc": "Bagging", "seq": 9}]
    mv = NZ.check(e, item, dt.datetime.combine(day, dt.time(10, 10), IST), {}, NZ.cfg())
    assert any(m["mv"] == "news" and "Order win" in m["words"] for m in mv)


def test_the_engine_never_runs_it_for_a_practice_source():
    import inspect
    from live import engine
    src = inspect.getsource(engine.LiveEngine._nazar_tick)
    assert "PRACTICE" in src and "return" in src
    assert "self._nazar_tick(now)" in inspect.getsource(engine.LiveEngine)


def test_only_fno_names_and_results_weigh_more_than_other_board_meetings(tmp_path):
    now = dt.datetime(2026, 12, 5, 18, 0, tzinfo=IST)
    e = _engine(now.date(), tmp_path, cal=[{"sym": "TCS", "date": "2026-12-07", "results": True},
                                           {"sym": "HDFCLIFE", "date": "2026-12-07", "results": False, "purpose": "Fund Raising"},
                                           {"sym": "TIPSFILMS", "date": "2026-12-07", "results": False, "purpose": "Delisting"}])
    e.daily.update({"TCS": {}, "HDFCLIFE": {}})                              # the app's universe
    items = NZ.build(e, now)
    assert "stock:TIPSFILMS" not in items
    assert items["stock:TCS"]["score"] > items["stock:HDFCLIFE"]["score"]
    v = NZ.Nazar(e)
    v.state["items"] = items
    assert v.view(now)["items"][0]["sym"] == "NIFTY"
