"""3.30.8: what 3-4 Dec 2026 showed: an end-of-day step failing stopped the whole close; the evening report on a day the
scanner never ran called the day before's 746 trades (all accounts) "Main account"; no notice before the open when
nobody had logged in; the database refusing to save was found hours later."""
import datetime as dt
import inspect
from types import SimpleNamespace

from live.clock import IST
from live.store import Store


def test_end_of_day_steps_are_isolated():
    from live.engine import LiveEngine
    logs = []
    e = SimpleNamespace(log=logs.append)
    boom = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("database disk image is malformed"))
    assert LiveEngine._eod(e, "closing the paper trades", boom) is None
    assert logs == ["End of day: closing the paper trades failed: database disk image is malformed"]
    assert LiveEngine._eod(e, "x", lambda a, b=0: a + b, 2, b=3) == 5
    src = inspect.getsource(LiveEngine._end_of_day) + inspect.getsource(LiveEngine._end_of_day_finish)   # 3.48: two halves
    for step in ("closing the paper trades", "saving the recording", "grading the alerts", "the last scan"):
        assert f'self._eod("{step}"' in src


def _trade(st, source, day, net):
    with st.lock:
        st.db.execute("INSERT INTO paper (source, day, sym, status, net, gross, costs, entry, exit, lots, lot, entry_ts, exit_ts) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (source, day, "S", "closed", net, net, 0, 10, 11, 1, 100, 1, 2))
        st.db.commit()
    st.paper_changed()


def test_evening_report_is_that_day_and_each_account(tmp_path):
    from live import analyst
    st = Store(tmp_path / "a.db")
    for _ in range(3):
        _trade(st, "upstox", "2026-12-03", 100.0)
    for _ in range(2):
        _trade(st, "upstox#best_buy", "2026-12-03", -50.0)
    _trade(st, "sim", "2026-12-03", 999.0)
    e = SimpleNamespace(store=st, source=None, _real_source=lambda: "upstox", paper=None, books=None, alerts_mem=[])
    f = analyst.facts(e, tmp_path, "2026-12-04")
    assert f["paper"] == [] and f["paper_note"] == "no paper trades on 2026-12-04"
    f = analyst.facts(e, tmp_path, "2026-12-03")
    assert [(r["name"], r["trades"]) for r in f["paper"]][0] == ("Main account", 3)
    assert f["paper"][1]["trades"] == 2 and "Best buy" in f["paper"][1]["name"] and len(f["paper"]) == 2


def _health(tok=None, running=False):
    from live import health as H
    sent = []
    e = SimpleNamespace(cfg=lambda: {"live": {"source": "upstox"}}, running=running, tokens=SimpleNamespace(load=lambda: tok),
                        telegram=SimpleNamespace(send=sent.append), log=lambda m: None,
                        store=SimpleNamespace(get=lambda k, d=None: None, put=lambda k, v: None))
    return H.Health(e), sent


def test_login_notice_before_the_open():
    h, sent = _health(tok=None)
    h._login(dt.datetime(2026, 12, 7, 8, 50, tzinfo=IST), 0, {}, True, False)      # Monday, no login
    assert len(sent) == 1 and "log in with Upstox before 09:15" in sent[0]
    h2, sent2 = _health(tok={"access_token": "x"})
    h2._login(dt.datetime(2026, 12, 7, 8, 50, tzinfo=IST), 0, {}, True, False)
    h3, sent3 = _health(tok=None)
    h3._login(dt.datetime(2026, 12, 5, 8, 50, tzinfo=IST), 0, {}, False, False)    # Saturday: no session
    h4, sent4 = _health(tok=None)
    h4._login(dt.datetime(2026, 12, 7, 7, 0, tzinfo=IST), 0, {}, True, False)      # too early
    assert sent2 == [] and sent3 == [] and sent4 == []


def test_database_notice_at_once():
    import time
    h, sent = _health()
    t = time.time()
    h.errs.extend([(t - 10, "Paper account x update failed: database disk image is malformed")] * 2)
    h._database(None, t, {}, True, True)
    assert sent == []
    h.errs.append((t, "Live scanner error: database disk image is malformed"))
    h._database(None, t, {}, True, True)
    assert len(sent) == 1 and "cannot save to its database" in sent[0] and "start it again" in sent[0]


def test_each_option_once_a_day(tmp_path):
    from live import books as B
    st = Store(tmp_path / "o.db")
    rows = [("upstox", "O1", 1, "closed", 300.0, 1, None, None), ("upstox#a", "O1", 2, "closed", 900.0, 3, None, None),
            ("upstox#b", "O2", 3, "open", None, 2, 12.0, 10.0), ("sim", "O3", 4, "closed", 5000.0, 1, None, None)]
    with st.lock:
        for src, k, ts, status, net, lots, last, entry in rows:
            st.db.execute("INSERT INTO paper (source, day, opt_key, entry_ts, status, net, lots, lot, qty, last, entry, dir) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?,1)", (src, "2026-12-03", k, ts, status, net, lots, 100, 100 * lots, last, entry))
        st.db.commit()
    st.paper_changed()
    o = B.once_a_day(st, "upstox", "2026-12-03")
    assert o == {"net": 300.0 + 200.0, "n": 2, "all_n": 3}      # O1 once (main's), O2 open 1 lot (+2 x 100), sim left out
