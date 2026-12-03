"""3.30.5: paper trades left open on an earlier day (3 Dec 2026: the database broke at 13:08, the 15:31 close could not
write, 138 trades were still open on 4 Dec) are closed as of that day's exit time, at the day's recorded price."""
import datetime as dt
import sqlite3
from types import SimpleNamespace

import pandas as pd
import pytest

from live.clock import IST
from live.paper import PaperBook
from live.store import Store

CFG = {"capital": 500000, "risk_pct": 1.0, "max_daily_loss_pct": 3.0, "target_pct": 30, "stop_pct": 20, "max_hold_min": 60,
       "exit_time": "15:15", "no_entry_after": "14:45", "min_severity": 1, "max_open": 5, "max_trades_day": 10,
       "max_lots": 5, "kinds": "all"}
OPT = {"key": "O1", "label": "S1 100 CE", "side": "CE", "lot": 100}


class Inst:
    def __init__(self, ltp):
        self.ltp = self.bid = self.ask = ltp
        self.ltt, self.t = None, None


def _at(day, h, m):
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(h, m), IST)


def _state(at, **px):
    s = {k: Inst(v) for k, v in px.items()}
    s["UND"] = Inst(500.0)
    for v in s.values():
        v.ltt = int((at - dt.timedelta(seconds=20)).timestamp() * 1000)
    return s


def _book(tmp_path):
    st = Store(tmp_path / "p.db")
    pb = PaperBook(st, "upstox#x", dict(CFG), log=lambda m: None)
    pb._open(_state(_at("2026-12-03", 10, 0), O1=10.0), _at("2026-12-03", 10, 0), sym="S1", kind="orb", opt=OPT,
             entry=10.0, ltp=10.0, lots=1, direction=1, manual=0, und_key="UND")
    return st, pb


def test_closed_at_the_days_recorded_price(tmp_path):
    st, pb = _book(tmp_path)
    seen = []
    pb.price_at = lambda k, day, hm, d: seen.append((k, day, hm, d)) or 12.5
    assert pb.settle_stale(_at("2026-12-04", 9, 5)) == 1
    t = st.trades(source="upstox#x")[0]
    assert t["status"] == "closed" and t["exit"] == 12.5 and t["reason"] == "closed after its day (the recorded 15:15 price)"
    assert t["exit_ts"] == _at("2026-12-03", 15, 15).timestamp() and t["day"] == "2026-12-03"
    assert seen == [("O1", "2026-12-03", "15:15", 1)]


def test_falls_back_to_the_last_price_and_leaves_todays_trades(tmp_path):
    st, pb = _book(tmp_path)
    assert pb.settle_stale(_at("2026-12-03", 14, 0)) == 0                      # same day: untouched
    assert st.trades(source="upstox#x")[0]["status"] == "open"
    pb.price_at = lambda *a: None
    assert pb.settle_stale(_at("2026-12-04", 9, 5)) == 1
    t = st.trades(source="upstox#x")[0]
    assert t["exit"] == 10.0 and t["reason"] == "closed after its day (the last price it saw)"


def test_update_settles_once_a_new_day_starts(tmp_path):
    st, pb = _book(tmp_path)
    pb.update(_state(_at("2026-12-04", 9, 20), O1=20.0), _at("2026-12-04", 9, 20))
    t = st.trades(source="upstox#x")[0]
    assert t["status"] == "closed" and t["exit"] == 10.0 and t["exit_ts"] == _at("2026-12-03", 15, 15).timestamp()


def test_engine_reads_the_days_recording(tmp_path):
    from live.engine import LiveEngine as Engine
    rec = tmp_path / "recordings"
    rec.mkdir()
    t1515 = _at("2026-12-03", 15, 15).timestamp()
    con = sqlite3.connect(rec / "upstox_2026-12-03.sqlite")
    con.execute("CREATE TABLE minutes (ts INTEGER, key TEXT, ltp REAL, vol REAL, oi REAL, iv REAL, bid REAL, ask REAL, "
                "tbq REAL, tsq REAL, cvd REAL)")
    con.executemany("INSERT INTO minutes (ts, key, ltp, bid, ask) VALUES (?,?,?,?,?)",
                    [(t1515 - 60, "O1", 11.0, 10.9, 11.1), (t1515, "O1", 12.0, 11.9, 12.1), (t1515 + 60, "O1", 13.0, 12.9, 13.1)])
    con.commit()
    con.close()
    e = SimpleNamespace(data_dir=tmp_path, _real_source=lambda: "upstox")
    assert Engine._recorded_price(e, "O1", "2026-12-03", "15:15", 1) == 11.9         # bid at 15:15 for a buy
    assert Engine._recorded_price(e, "O1", "2026-12-03", "15:15", -1) == 12.1
    assert Engine._recorded_price(e, "O2", "2026-12-03", "15:15", 1) is None
    pd.DataFrame({"ts": [t1515 - 60, t1515], "key": ["O1", "O1"], "ltp": [11.0, 12.0], "vol": 0.0, "oi": 0.0, "iv": 0.0,
                  "bid": [10.9, 0.0], "ask": [11.1, 12.1], "tbq": 0.0, "tsq": 0.0, "cvd": 0.0}).to_parquet(
        rec / "upstox_2026-12-03_minutes.parquet")
    assert Engine._recorded_price(e, "O1", "2026-12-03", "15:15", 1) == 12.0         # no bid: last price
    assert Engine._recorded_price(e, "O1", "2026-12-04", "15:15", 1) is None


def test_settle_all_accounts_without_a_session(tmp_path):
    """4 Dec 02:55: after a night restart the 3 Dec trades still showed open (no session, no paper book): the watcher
    closes every real account's leftovers; practice sources are left alone."""
    from live.engine import LiveEngine as Engine
    st = Store(tmp_path / "w.db")
    for src in ("upstox", "upstox#best_buy", "sim"):
        pb = PaperBook(st, src, dict(CFG), log=lambda m: None)
        pb._open(_state(_at("2026-12-03", 10, 0), O1=10.0), _at("2026-12-03", 10, 0), sym="S1", kind="orb", opt=OPT,
                 entry=10.0, ltp=10.0, lots=1, direction=1, manual=0, und_key="UND")
    e = SimpleNamespace(store=st, log=lambda m: None, _real_source=lambda: "upstox",
                        cfg=lambda: {"live": {"paper": dict(CFG)}}, _recorded_price=lambda k, d, hm, dr: 14.0)
    assert Engine._settle_stale_all(e, _at("2026-12-04", 3, 0)) == 2
    by = {t["source"]: t for t in st.trades(limit=10)}
    assert by["upstox"]["status"] == "closed" and by["upstox#best_buy"]["exit"] == 14.0
    assert by["sim"]["status"] == "open"
    assert Engine._settle_stale_all(e, _at("2026-12-04", 3, 1)) == 0
