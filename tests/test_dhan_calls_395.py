"""3.95 (23 Dec 2026, Mandeep: "resolve the dhan error things"; the Dhan card showed 401 errors by 10:55).

Measured on that morning's 1,465 recorded Dhan answers: only 8 were real refusals (HTTP 429), each the fifth or later call
inside one second. The rest came from (1) yesterday's Dhan workers still running next to today's, (2) one refusal pausing
every data call for 2 to 15 minutes, (3) every stock tried against that pause counted as an error, and (4) one mover list
Dhan answers with "no data", asked every minute."""
import datetime as dt
import json
import threading
import time
import types

import pytest

from lab import dhan as D, market_limits as limits
from live import dhanintel as I, dhanrecord as DR, errlog

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    errlog.reset()
    monkeypatch.setattr(limits, "dhan", limits.Ledger())
    yield
    errlog.reset()


def test_the_pace_never_puts_five_calls_in_a_second(monkeypatch):
    now = [1_797_998_400.0]
    monkeypatch.setattr(limits.time, "time", lambda: now[0])
    monkeypatch.setattr(limits.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    at = []
    for i in range(40):
        limits.reserve_dhan("/data/technical" if i % 2 else "/charts/intraday", False)
        at.append(now[0])
    assert limits.valid() and all(b - a > 1.15 for a, b in zip(at, at[4:]))     # room for uneven network times


def test_a_refused_data_call_rests_seconds_and_other_groups_keep_the_long_rest(monkeypatch):
    now = [1_797_998_400.0]
    monkeypatch.setattr(limits.time, "time", lambda: now[0])
    r = types.SimpleNamespace(headers={})
    got = []
    for _ in range(7):
        limits.dhan.pause("data", r)
        got.append(limits.dhan.active()["data"])
        now[0] += got[-1] + 1
    assert got == [15, 30, 60, 120, 240, 300, 300]
    now[0] += 301
    limits.dhan.pause("data", r)
    assert limits.dhan.active()["data"] == 15                                    # quiet for a while: short again
    limits.dhan.pause("chain", r)
    limits.dhan.pause("data", types.SimpleNamespace(headers={"Retry-After": "90"}))
    assert limits.dhan.active() == {"data": 90, "chain": 120}                    # Dhan's own wish is kept


def test_a_call_held_back_by_the_pause_says_it_was_not_sent(monkeypatch):
    c = D.Dhan("1", "tok", per_sec=1000)
    c.s.post = lambda *a, **k: pytest.fail("sent during the pause")
    from lab import dhan_budget
    monkeypatch.setattr(dhan_budget, "wait", lambda **k: None)
    limits.dhan.pause("data", types.SimpleNamespace(headers={}))
    with pytest.raises(D.DhanError) as e:
        c.post("/data/technical", {})
    assert e.value.status == 429 and e.value.sent is False and D.DhanError("x").sent is True


def test_a_refused_chart_call_is_kept_in_the_journal(monkeypatch):
    c = D.Dhan("1", "tok", per_sec=1000)
    monkeypatch.setattr(c, "_wait", lambda path: None)
    c.s.post = lambda *a, **k: types.SimpleNamespace(status_code=429, headers={}, text="", json=lambda: {})
    with pytest.raises(D.DhanError):
        c.post("/charts/intraday", {})
    assert [r["n"] for r in errlog.today("Dhan charts")] == [1]


# ---------------------------------------------------------------- news and movers
class _Client:
    client_id, token = "1", None

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def post(self, path, body, tries=5):
        self.calls.append(body.get("category") or path)
        r = self.answer(path, body)
        if isinstance(r, Exception):
            raise r
        return r


def _intel(tmp_path, answer, monkeypatch):
    it = I.DhanIntel(_Client(answer), tmp_path, log=lambda m: None)
    it.ids = {"1": "X"}
    monkeypatch.setattr(it, "_dead", lambda: False)
    return it


def test_news_and_movers_wait_quietly_while_the_shared_pause_runs(tmp_path, monkeypatch):
    held = D.DhanError("data paused after HTTP 429 for 12 s", status=429)
    held.sent = False
    it = _intel(tmp_path, lambda p, b: held, monkeypatch)
    assert it.news() == []
    it.refresh_movers(dt.date(2026, 12, 29))
    assert not it.cool and not it.errors and not errlog.today("Dhan")            # no 2 to 15 minute rest of their own
    it.news()
    assert it.d.calls.count("/data/newsheadline") == 2                           # asked again the next minute


def test_a_list_dhan_has_no_data_for_rests_alone(tmp_path, monkeypatch):
    def answer(path, body):
        if body["category"] == "TOP_VOLUME":
            return D.DhanError("Dhan /data/marketmovers: System is unable to fetch data due to incorrect parameters or no data present")
        return {"data": [{"symbol": "TCS"}]}
    it = _intel(tmp_path, answer, monkeypatch)
    exp = dt.date(2026, 12, 29)
    for _ in range(5):
        it.refresh_movers(exp)
    assert it.d.calls.count("TOP_VOLUME") == 1 and it.d.calls.count("OI_GAINERS") == 10
    assert set(it.movers) == {"opt_oi_gainers", "fut_oi_gainers", "price_gainers", "price_losers"}
    rows = errlog.today("Dhan movers")
    assert len(rows) == 1 and rows[0]["n"] == 1 and "opt_volume" in rows[0]["text"]
    assert it.missing().startswith("opt_volume (next try ")                      # and the System page says so
    it.list_rest["opt_volume"] = (time.time() - 1, 600)
    it.refresh_movers(exp)
    assert it.list_rest["opt_volume"][1] == 1200
    it.list_rest["opt_volume"] = (time.time() - 1, 3600)
    it.d.answer = lambda p, b: {"data": [{"symbol": "INFY"}]}
    it.refresh_movers(exp)
    assert it.movers["opt_volume"] == ["INFY"] and it.missing() is None          # back by itself


# ---------------------------------------------------------------- technical record
def _recorder(tmp_path, answers):
    """answers: symbol order -> list of results / exceptions, taken one per call."""
    asked = []

    def post(path, body, tries=None):
        asked.append(body["securityId"])
        r = answers.pop(0) if answers else {"data": 1}
        if isinstance(r, Exception):
            raise r
        return r
    r = DR.DhanRecord(types.SimpleNamespace(uni=None), types.SimpleNamespace(post=post), tmp_path, log=lambda m: None)
    r.e.uni = types.SimpleNamespace(underlyings={"NIFTY": 1, "BANKNIFTY": 1})
    r.hot = lambda limit: ["TCS", "INFY"]
    r._ids = lambda s: (s, "NSE_EQ", "EQUITY")
    r.stop_ev = types.SimpleNamespace(is_set=lambda: False, wait=lambda s: waited.append(s))
    waited = r.waited = []
    return r, asked


def test_a_busy_dhan_is_waited_out_once_and_the_round_is_completed(tmp_path):
    held = D.DhanError("data paused after HTTP 429 for 9 s", status=429)
    held.sent = False
    r, asked = _recorder(tmp_path, [{"data": 1}, D.DhanError("refused", status=429), held])
    now = dt.datetime(2026, 12, 23, 10, 0, tzinfo=IST)
    assert r.record_technical(now, {"timeframes": ["5"], "max_syms": 5}) == 4
    assert asked == ["NIFTY", "BANKNIFTY", "BANKNIFTY", "BANKNIFTY", "TCS", "INFY"] and len(r.waited) == 2
    assert [x["n"] for x in errlog.today("Dhan technical")] == [1]                # the one real refusal, once
    assert r.view()["error"] is None and r.view()["technical"] == 4               # it works again: no old error left
    rows = [json.loads(x)["sym"] for x in (tmp_path / "dhan_technical" / "2026-12-23.jsonl").read_text().splitlines()]
    assert rows == ["NIFTY", "BANKNIFTY", "TCS", "INFY"]


def test_a_dhan_that_stays_busy_ends_the_round_and_says_how_much_is_missing(tmp_path):
    r, asked = _recorder(tmp_path, [D.DhanError("refused", status=429)] * 9)
    assert r.record_technical(dt.datetime(2026, 12, 23, 10, 0, tzinfo=IST), {"timeframes": ["5"]}) == 0
    assert len(asked) == 4 and "4 of 4 not read" in r.view()["error"] and r.view()["error_at"]


# ---------------------------------------------------------------- one set of workers
def test_a_new_start_ends_the_workers_of_the_last_one():
    from live import engine as E
    import inspect
    src = inspect.getsource(E.LiveEngine._reset)
    assert src.index("self._stop_dhan_workers()") < src.index("self.dhanrec = None") < src.index("self.dhan_intel = None")
    stopped = []
    e = E.LiveEngine.__new__(E.LiveEngine)
    e._stop_dhan_workers()                                                       # the very first start: nothing there yet
    for name in ("depth", "book", "dhanfeed", "dhanchain", "dhanrec", "dhancas"):
        setattr(e, name, types.SimpleNamespace(stop=lambda n=name: stopped.append(n)))
    e.dhan_intel = types.SimpleNamespace(stop_ev=threading.Event())
    e._stop_dhan_workers()
    assert sorted(stopped) == ["book", "depth", "dhancas", "dhanchain", "dhanfeed", "dhanrec"]
    assert e.dhanrec is None and e.dhancas is None and e.dhan_intel.stop_ev.is_set()


def test_the_movers_worker_ends_with_its_own_client():
    from live import engine as E
    e = types.SimpleNamespace(dhan_intel=types.SimpleNamespace(stop_ev=threading.Event()), running=False)
    old = e.dhan_intel
    t = threading.Thread(target=E.LiveEngine._movers_loop, args=(e, old), daemon=True)
    t.start()
    time.sleep(0.05)
    assert t.is_alive()
    e.dhan_intel = types.SimpleNamespace(stop_ev=threading.Event())               # the next start made a new one
    old.stop_ev.set()
    t.join(2)
    assert not t.is_alive()


def test_the_self_check_sees_a_second_worker():
    from live import selfcheck
    row = lambda: next(c for c in selfcheck.static_checks({}) if c["id"] == "dhan_one_worker_set")
    ev = threading.Event()
    two = [threading.Thread(target=ev.wait, daemon=True, name="dhan-record") for _ in range(2)]
    assert row()["ok"]
    [t.start() for t in two]
    try:
        assert not row()["ok"] and "dhan-record x2" in row()["detail"]
    finally:
        ev.set()
        [t.join(2) for t in two]
    assert row()["ok"]


def test_an_old_connection_drop_says_it_is_back(tmp_path):
    from live import book as B
    b = B.OrderBook("1", lambda: "t", tmp_path, log=lambda m: None)
    assert b.state()["error"] is None and b.state()["back"] is None
    now = time.time()
    b.status.update(error="[Errno 65] No route to host", at=now - 1800)
    b.d20.update(insts={"TCS": ("NSE_EQ", 1)}, state="live: 1 books")
    b.books[(20, "TCS")] = {"bid": [], "ask": [], "ts": now - 2}
    assert b.state()["back"] is True and b.state()["error_at"]
    b.d20["state"] = "reconnecting"
    assert b.state()["back"] is False
