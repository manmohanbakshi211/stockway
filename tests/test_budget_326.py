"""3.26: trade budget followers, Model pick, premium locks, excursion book, the model list on Alert quality.

Mandeep, 3 Dec 2026: research on taking profit and cutting loss -> "banao sab ek saath". Follower accounts copy every
automatic buy of every account once per option per day (1 lot, same exit) and add their own gates (first N a day,
spread, a no-entry window); Model pick trades alerts the conviction model rates 35%+; two premium locks on the trailing
exit; the excursion book measures each closed trade's best sellable price. Paper only."""
import datetime as dt
import json
import sqlite3

import pytest

from lab.exits import LivePlan
from live import books as B, excursion as X, quality as Q
from live.clock import IST
from live.store import Store

DAY = "2026-11-09"


def _t(h, m, day=DAY):
    return dt.datetime.fromisoformat(f"{day}T{h:02d}:{m:02d}:00").replace(tzinfo=IST)


class Inst:
    def __init__(self, ltp, bid=None, ask=None, ltt=None):
        self.ltp, self.bid, self.ask, self.ltt, self.t = ltp, bid if bid is not None else ltp, ask if ask is not None else ltp, ltt, None


MAIN = {"capital": 500000, "risk_pct": 1.0, "max_daily_loss_pct": 3.0, "target_pct": 20, "stop_pct": 15,
        "max_hold_min": 60, "exit_time": "15:15", "no_entry_after": "14:45", "min_severity": 2, "max_open": 5,
        "max_trades_day": 10, "max_lots": 5, "kinds": ["volume_surge"]}

FOLLOW = {"f_all": {"name": "All", "pick": {"follow": True}, "paper": {}},
          "f_cap": {"name": "Cap 2", "pick": {"follow": True, "day_cap": 2}, "paper": {}},
          "f_spr": {"name": "Spread", "pick": {"follow": True, "max_spread_pct": 0.5, "max_spread_pct_index": 0.8}, "paper": {}},
          "f_mid": {"name": "No midday", "pick": {"follow": True, "skip_window": ["11:00", "12:30"]}, "paper": {}},
          "src": {"name": "Source", "pick": {"min_severity": 1, "risk_pass": True}, "paper": {"max_open": 20, "max_trades_day": 50}},
          "model": {"name": "Model pick", "pick": {"min_model_p": 35, "risk_pass": True, "min_severity": 1}, "paper": {"max_trades_day": 10}}}


@pytest.fixture
def books(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "cfg", lambda: {"books": FOLLOW})
    st = Store(tmp_path / "t.db")
    return st, B.Books("upstox", st, dict(MAIN), None, log=lambda m: None)


def _alert(i, key, sym=None, model_p=None, is_index=False):
    d = {"focus": True, "score": 80, "risk": {"verdict": "PASS", "lots": 2}}
    if model_p is not None:
        d["model_p"] = model_p
    return {"id": i, "sym": sym or f"S{i}", "kind": "orb", "severity": 3, "direction": "up", "title": "t", "und_key": "UND",
            "is_index": is_index, "option": {"key": key, "label": f"{sym or 'S' + str(i)} 100 CE", "side": "CE", "lot": 100,
                                             "expiry": "2026-11-27"}, "data": d}


def _state(at=None, **px):
    ms = int(((at - dt.timedelta(seconds=30)) if at else _t(9, 59)).timestamp() * 1000)
    s = {k: (v if isinstance(v, Inst) else Inst(v, ltt=ms)) for k, v in px.items()}
    for v in s.values():
        v.ltt = ms
    s.setdefault("UND", Inst(500.0, ltt=ms))
    return s


def _src(st, acct):
    return st.trades(source=f"upstox#{acct}")


def test_followers_copy_once_per_option_with_one_lot(books):
    st, bs = books
    now = _t(10, 0)
    out = bs.consider(_alert(1, "O1"), _state(O1=10.0), now)
    assert out["src"] == "taken" and _src(st, "src")[0]["lots"] == 2
    for f in ("f_all", "f_cap", "f_spr", "f_mid"):
        tr = _src(st, f)
        assert len(tr) == 1 and tr[0]["lots"] == 1 and tr[0]["mode"] == "follow" and tr[0]["opt_key"] == "O1"
    bs.followed(_src(st, "src")[0], _state(O1=10.0), now)            # the same option again (another account): once a day
    assert len(_src(st, "f_all")) == 1
    assert bs.today["f_all"]["why"]["already took this option today"] == 1
    assert st.trades(source="upstox") == []                            # the main account untouched


def test_follower_keeps_the_source_exit(books):
    st, bs = books
    bs.consider(_alert(1, "O1"), _state(O1=10.0), _t(10, 0))
    s, f = _src(st, "src")[0], _src(st, "f_all")[0]
    assert (f["target"], f["stop"], f["hold_max"], f["plan"]) == (s["target"], s["stop"], s["hold_max"], s["plan"])
    bs.update(_state(_t(10, 5), O1=12.5), _t(10, 5))                              # +25% > the 20% target: both close on target
    assert _src(st, "src")[0]["reason"] == _src(st, "f_all")[0]["reason"] == "target"


def test_day_cap_window_and_spread_gates(books):
    st, bs = books
    for i, k in enumerate(("O1", "O2", "O3"), 1):
        bs.consider(_alert(i, k), _state(_t(10, i), **{k: 10.0}), _t(10, i))
    assert len(_src(st, "f_all")) == 3 and len(_src(st, "f_cap")) == 2
    assert bs.today["f_cap"]["why"]["first 2 trades of the day already taken"] == 1
    bs.consider(_alert(4, "O4"), _state(_t(11, 30), O4=10.0), _t(11, 30))         # inside 11:00-12:30
    assert len(_src(st, "f_mid")) == 3 and bs.today["f_mid"]["why"]["no new entries 11:00-12:30"] == 1
    bs.consider(_alert(5, "O5"), _state(_t(12, 40), O5=Inst(10.0, bid=9.9, ask=10.0)), _t(12, 40))   # ~1% spread on a stock
    assert not any(t["opt_key"] == "O5" for t in _src(st, "f_spr"))
    assert any(t["opt_key"] == "O5" for t in _src(st, "f_all"))
    bs.consider(_alert(6, "O6", sym="NIFTY", is_index=True), _state(_t(12, 45), O6=Inst(100.0, bid=99.4, ask=100.0)), _t(12, 45))
    assert any(t["opt_key"] == "O6" for t in _src(st, "f_spr"))       # 0.6% on an index: within 0.8%


def test_followers_skip_sales_legs_and_your_own_trades(books):
    st, bs = books
    base = {"id": 9, "source": "upstox#src", "sym": "S1", "kind": "orb", "opt_key": "O9", "label": "S1 100 CE", "side": "CE",
            "lot": 100, "lots": 1, "entry": 10.0, "target": 12.0, "stop": 8.5, "und_key": "UND", "hold_max": None,
            "trail": None, "plan": None, "alert_id": 1}
    for t in ({**base, "dir": -1, "manual": 0}, {**base, "dir": 1, "manual": 4}, {**base, "dir": 1, "manual": 0, "mode": "leg:trail"}):
        bs.followed(t, _state(O9=10.0), _t(10, 0))
    assert _src(st, "f_all") == []
    bs.followed({**base, "dir": 1, "manual": 0, "mode": "auto"}, _state(O9=10.0), _t(10, 0))
    assert len(_src(st, "f_all")) == 1


def test_main_account_trades_reach_the_followers(books, tmp_path):
    from live.paper import PaperBook
    st, bs = books
    pb = PaperBook(st, "upstox", dict(MAIN, auto=True, kinds=["orb"]), log=lambda m: None)
    pb.after_open = bs.followed
    tid = pb.try_open(_alert(1, "O1"), _state(O1=10.0), _t(10, 0))
    assert tid and len(_src(st, "f_all")) == 1


def test_model_pick_takes_only_high_model_readings(books):
    st, bs = books
    assert bs.pick("model", _alert(1, "O1")) == "no conviction model reading"
    assert bs.pick("model", _alert(1, "O1", model_p=20)).startswith("conviction model 20% below 35%")
    assert bs.pick("model", _alert(1, "O1", model_p=41)) is None
    out = bs.consider(_alert(2, "O2", model_p=41), _state(O2=10.0), _t(10, 0))
    assert out["model"] == "taken"


def test_rules_file_has_the_326_accounts():
    c = B.cfg()["books"]
    fol = {k for k, v in c.items() if (v.get("pick") or {}).get("follow")}
    assert {"sys_all", "sys_first10", "sys_spread", "sys_nomid", "sys_budget"} <= fol
    assert c["sys_first10"]["pick"]["day_cap"] == 10 and c["sys_nomid"]["pick"]["skip_window"] == ["11:00", "12:30"]
    assert c["model"]["pick"]["min_model_p"] == 35
    assert c["trail_situation"]["protect"]["fast_lock"]["unless_trend"] is True
    for k in fol | {"model", "trail_situation"}:
        assert not c[k].get("capital"), "sized by the capital chosen in the app"


# ---------------------------------------------------------------- premium locks (lab/exits.py LivePlan)
def _lp(protect):
    return LivePlan("chand", 100.0, 1, 1.0, 10.0, 0.0, protect=protect)


def test_fast_lock_gives_back_half_then_exits():
    lp = _lp({"fast_lock": {"arm_pct": 20, "keep": 0.5}})
    assert lp.check(100.1, 12.4, 60) is None                    # +24%: armed
    assert "fast" in lp.armed
    assert lp.check(100.1, 11.3, 120) is None                   # +13% > half of 24%
    assert lp.check(100.1, 11.1, 180) == "profit lock"          # +11% <= 12%
    d = LivePlan.from_dict(lp.to_dict())
    assert d.armed == "fast" and d.bo == pytest.approx(24.0)


def test_fast_lock_within_minutes_and_trend_day(monkeypatch):
    lp = _lp({"fast_lock": {"arm_pct": 20, "keep": 0.5, "within_min": 10}})
    assert lp.check(100.1, 12.5, 15 * 60) is None and lp.armed == ""     # +25% but after 10 minutes: not armed
    lp = _lp({"fast_lock": {"arm_pct": 20, "keep": 0.5, "unless_trend": True}})
    monkeypatch.setattr(LivePlan, "_trend_with_me", lambda self: True)
    lp.check(100.1, 12.4, 60)
    assert lp.check(100.1, 10.5, 120) is None                   # trend day its way: no lock


def test_premium_trail_only_on_expiry_day_options():
    off = _lp({"prem_trail": {"arm_pct": 40, "keep": 0.6, "expiry_only": True}, "exp_today": False})
    off.check(100.1, 15.0, 60)
    assert off.check(100.1, 11.0, 120) is None                 # not expiring today: nothing
    on = _lp({"prem_trail": {"arm_pct": 40, "keep": 0.6, "expiry_only": True}, "exp_today": True})
    assert on.check(100.1, 15.0, 60) is None                   # +50%: armed
    assert on.check(100.1, 13.1, 120) is None                  # +31% > 30%
    assert on.check(100.1, 12.9, 180) == "premium trail"


def test_old_protect_unchanged_by_premium_locks():
    lp = _lp({"lock_at_r": 1.5, "lock_keep_r": 0.5})
    lp.check(101.0, 20.0, 60)
    assert "bo" not in lp.to_dict() and "armed" not in lp.to_dict()


def test_paper_closes_on_profit_lock(books):
    st, bs = books
    from live.paper import PaperBook
    pb = PaperBook(st, "upstox#x", dict(MAIN), log=lambda m: None)
    a = _alert(1, "O1")
    a["data"]["factory"] = {"plan": {"style": "chand", "R": 5.0, "protect": {"fast_lock": {"arm_pct": 20, "keep": 0.5}}}}
    tid = pb._open(_state(O1=10.0), _t(10, 0), sym="S1", kind="orb", opt=a["option"], entry=10.0, ltp=10.0, lots=1,
                   direction=1, manual=0, und_key="UND", plan=a["data"]["factory"]["plan"])
    pb.update(_state(_t(10, 2), O1=12.6), _t(10, 2))
    pb.update(_state(_t(10, 4), O1=11.1), _t(10, 4))
    t = st.trades(source="upstox#x")[0]
    assert tid and t["status"] == "closed" and t["reason"] == "profit lock"


# ---------------------------------------------------------------- excursion book
def _rec(tmp_path, day, rows):
    import pandas as pd
    (tmp_path / "recordings").mkdir(exist_ok=True)
    pd.DataFrame(rows, columns=["ts", "key", "ltp", "bid", "ask"]).to_parquet(tmp_path / "recordings" / f"upstox_{day}_minutes.parquet")


def test_excursion_book_peak_capture_and_system(tmp_path):
    st = Store(tmp_path / "live.db")
    t0 = _t(10, 0).timestamp()
    base = {"day": DAY, "sym": "S1", "kind": "orb", "opt_key": "O1", "label": "S1 100 CE", "side": "CE", "lot": 100,
            "lots": 1, "qty": 100, "entry": 10.0, "entry_ts": t0, "exit_ts": t0 + 600, "status": "closed", "dir": 1,
            "target": 12, "stop": 8, "last": 9.0, "costs": 50.0}
    st.add_trade({**base, "source": "upstox", "exit": 9.0, "net": -150.0})                      # gave back
    st.add_trade({**base, "source": "upstox#trail", "lots": 2, "qty": 200, "entry_ts": t0 + 1, "exit": 11.5, "net": 250.0})
    _rec(tmp_path, DAY, [(t0, "O1", 10.0, 9.95, 10.0), (t0 + 120, "O1", 13.0, 12.9, 13.0), (t0 + 300, "O1", 9.0, 8.95, 9.0)])
    out = X.build(tmp_path, "upstox", log=lambda m: None)
    a = {r["acct"]: r for r in out["accounts"]}
    assert a["main"]["peak"] == pytest.approx((12.9 - 10) * 100 - 50)                         # best bid, after costs
    assert a["main"]["gave_n"] == 0                                                            # +240 < give_min 1000
    assert a["trail"]["peak"] == pytest.approx((12.9 - 10) * 200 - 50)
    assert a["trail"]["capture_pct"] == pytest.approx(250 / 530 * 100, abs=0.1)
    sy = out["system"]
    assert sy["total"]["n"] == 1 and sy["total"]["all_n"] == 2 and sy["days"][0]["net"] == -150   # first account, per lot
    assert (tmp_path / "excursion" / f"upstox_{DAY}.json").exists() and X.summary(tmp_path)["trades"] == 2
    assert X.aggregate([{**r, "day": DAY} for r in X.day_rows(tmp_path / "live.db", tmp_path, "upstox", DAY)], 100)["accounts"]


def test_excursion_due_once_after_the_close():
    done = set()
    assert not X.due(_t(15, 0), done) and X.due(_t(15, 40), done)
    done.add(("excursion", DAY))
    assert not X.due(_t(16, 0), done)


# ---------------------------------------------------------------- the model list on Alert quality
def test_quality_compare_has_the_model_list(tmp_path):
    con = sqlite3.connect(tmp_path / "live.db")
    con.execute("CREATE TABLE alerts (id INTEGER PRIMARY KEY, day TEXT, source TEXT, severity INTEGER, direction TEXT, data TEXT)")
    con.execute("CREATE TABLE outcomes (alert_id INTEGER, o60 REAL, resolved_ts REAL, ts REAL)")
    for i, (mp, o60) in enumerate(((50, 10.0), (10, -5.0), (40, 4.0)), 1):
        con.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?)", (i, DAY, "upstox", 2, "up",
                                                                json.dumps({"quality": {"send": True}, "model_p": mp})))
        con.execute("INSERT INTO outcomes VALUES (?,?,?,?)", (i, o60, 4000, 0))
    con.commit()
    con.close()
    r = Q.compare(tmp_path / "live.db", DAY, "upstox", {**Q.cfg(), "model_min_p": 35})
    assert r["total"]["model"]["n"] == 2 and r["total"]["model"]["avg"] == pytest.approx(7.0)
    assert r["total"]["new"]["n"] == 3
