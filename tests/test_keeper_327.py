"""3.27: profit keeper, in-play list, In play account gates, follower re-entry.

Mandeep, 3 Dec 2026: "trade ne profit kamaya ... peak se kam se kam 60% book karle ... pehle profit book karlo" and
"itne saare fno stocks ... 9 baje ... best opportunity par nazar ... achhe moves nahi chodne". Paper only."""
import datetime as dt

import pytest

from live import books as B, inplay as IP
from live.clock import IST
from live.paper import PaperBook, costs
from live.store import Store

DAY = "2026-11-09"


def _t(h, m, s=0):
    return dt.datetime.fromisoformat(f"{DAY}T{h:02d}:{m:02d}:{s:02d}").replace(tzinfo=IST)


class Inst:
    def __init__(self, ltp, bid=None, ask=None, ltt=None):
        self.ltp, self.bid, self.ask, self.ltt, self.t = ltp, bid if bid is not None else ltp, ask if ask is not None else ltp, ltt, None


def _state(at, **px):
    ms = int((at - dt.timedelta(seconds=20)).timestamp() * 1000)
    s = {k: (v if isinstance(v, Inst) else Inst(v)) for k, v in px.items()}
    for v in s.values():
        v.ltt = ms
    s.setdefault("UND", Inst(500.0))
    s["UND"].ltt = ms
    return s


MAIN = {"capital": 500000, "risk_pct": 1.0, "max_daily_loss_pct": 3.0, "target_pct": 1000, "stop_pct": 40,
        "max_hold_min": 300, "exit_time": "15:15", "no_entry_after": "14:45", "min_severity": 1, "max_open": 5,
        "max_trades_day": 10, "max_lots": 5, "kinds": "all"}
OPT = {"key": "O1", "label": "S1 100 CE", "side": "CE", "lot": 1000}


def _book(tmp_path, keeper, facts=None):
    st = Store(tmp_path / "t.db")
    pb = PaperBook(st, "upstox#k", dict(MAIN, keeper=keeper), log=lambda m: None)
    pb.facts = facts
    tid = pb._open(_state(_t(10, 0), O1=10.0), _t(10, 0), sym="S1", kind="orb", opt=OPT, entry=10.0, ltp=10.0, lots=1,
                   direction=1, manual=0, und_key="UND")
    return st, pb, tid


def _profit(px, entry=10.0, qty=1000):
    return (px - entry) * qty - costs(entry, px, qty)


def test_keeper_waits_for_a_real_profit_then_keeps_half(tmp_path):
    st, pb, tid = _book(tmp_path, {"arm_costs": 10, "keep": 0.5})
    rt = costs(10.0, 10.0, 1000)
    assert _profit(10.3) < 10 * rt                                    # a small profit: not armed yet
    pb.update(_state(_t(10, 1), O1=10.3), _t(10, 1))
    pb.update(_state(_t(10, 2), O1=10.05), _t(10, 2))
    assert st.trades(source="upstox#k")[0]["status"] == "open"
    pb.update(_state(_t(10, 3), O1=12.0), _t(10, 3))                 # best profit ~ +Rs1,950: armed
    pb.update(_state(_t(10, 4), O1=11.1), _t(10, 4))                 # still more than half
    assert st.trades(source="upstox#k")[0]["status"] == "open"
    pb.update(_state(_t(10, 5), O1=10.9), _t(10, 5))                 # below half of the best
    t = st.trades(source="upstox#k")[0]
    assert t["status"] == "closed" and t["reason"] == "profit kept" and t["net"] > 0
    assert t["net"] == pytest.approx(_profit(10.9), abs=1)


def test_keeper_stall_needs_weak_facts(tmp_path):
    facts = {"S1": {"flow": 30, "ret_5m": 0.2}}
    st, pb, tid = _book(tmp_path, {"arm_costs": 6, "keep": 0.7, "stall_min": 10, "near": 0.7}, facts=lambda s: facts.get(s))
    pb.update(_state(_t(10, 1), O1=12.0), _t(10, 1))                 # the best, armed
    pb.update(_state(_t(10, 12), O1=11.8), _t(10, 12))               # 11 min, still strong: stays
    assert st.trades(source="upstox#k")[0]["status"] == "open"
    facts["S1"] = {"flow": -10, "ret_5m": 0.1}                       # order flow turned against
    pb.update(_state(_t(10, 13), O1=11.8), _t(10, 13))
    t = st.trades(source="upstox#k")[0]
    assert t["status"] == "closed" and t["reason"] == "profit booked (stalled)"


def test_keeper_off_without_the_setting_and_never_on_sales(tmp_path):
    st, pb, tid = _book(tmp_path, None)
    pb.update(_state(_t(10, 1), O1=12.0), _t(10, 1))
    pb.update(_state(_t(10, 2), O1=10.5), _t(10, 2))
    assert st.trades(source="upstox#k")[0]["status"] == "open"
    st2 = Store(tmp_path / "s.db")
    pb2 = PaperBook(st2, "upstox#s", dict(MAIN, keeper={"arm_costs": 1, "keep": 0.9}, short_margin_pct=9), log=lambda m: None)
    pb2._open(_state(_t(10, 0), O1=10.0), _t(10, 0), sym="S1", kind="x", opt=OPT, entry=10.0, ltp=10.0, lots=1,
              direction=-1, manual=0, und_key="UND", exit=[None, 50, 400])
    pb2.update(_state(_t(10, 1), O1=8.0), _t(10, 1))
    pb2.update(_state(_t(10, 2), O1=9.5), _t(10, 2))
    assert st2.trades(source="upstox#s")[0]["status"] == "open"


def test_keeper_after_restart_starts_from_the_saved_peak(tmp_path):
    st, pb, tid = _book(tmp_path, {"arm_costs": 10, "keep": 0.5})
    pb.update(_state(_t(10, 1), O1=12.0), _t(10, 1))
    pb2 = PaperBook(st, "upstox#k", dict(MAIN, keeper={"arm_costs": 10, "keep": 0.5}), log=lambda m: None)   # a restart
    pb2.update(_state(_t(10, 5), O1=10.9), _t(10, 5))
    assert st.trades(source="upstox#k")[0]["reason"] == "profit kept"


# ---------------------------------------------------------------- in play
def test_inplay_ranks_movers_not_direction():
    m = {f"S{i}": {"chg_pct": i * 0.1, "rel_vol": 1.0, "ret_5m": 0.0} for i in range(30)}
    m["BIG"] = {"chg_pct": -4.0, "rel_vol": 5.0, "ret_5m": -0.8}
    m["NIFTY"] = {"is_index": True, "chg_pct": 9.0, "rel_vol": 9, "ret_5m": 9}
    r = IP.rank(m, 5)
    assert r[0]["sym"] == "BIG" and r[0]["rank"] == 1 and len(r) == 5 and "NIFTY" not in {x["sym"] for x in r}
    assert IP.rank({}, 5) == []


def test_inplay_saved_once_a_day(tmp_path):
    rows = [{"sym": "A", "rank": 1}, {"sym": "B", "rank": 2}]
    IP.save(tmp_path, DAY, rows, "09:20")
    assert IP.ranks(tmp_path, DAY) == {"A": 1, "B": 2} and IP.load(tmp_path, DAY)["at"] == "09:20"
    assert IP.ranks(tmp_path, "2026-11-10") == {}


# ---------------------------------------------------------------- In play account, follower re-entry
FOLLOW = {"keep": {"name": "Keeper", "pick": {"follow": True, "reentry": True}, "paper": {"keeper": {"arm_costs": 10, "keep": 0.5}}},
          "once": {"name": "Once", "pick": {"follow": True}, "paper": {}},
          "src": {"name": "Source", "pick": {"min_severity": 1, "risk_pass": True}, "paper": {"max_open": 20, "max_trades_day": 50}},
          "inplay": {"name": "In play", "pick": {"in_play": True, "first_per_sym": True, "risk_pass": True, "min_severity": 2,
                                                 "kinds": ["orb", "sharp_move"]}, "paper": {}}}


@pytest.fixture
def books(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "cfg", lambda: {"books": FOLLOW})
    st = Store(tmp_path / "b.db")
    return st, B.Books("upstox", st, dict(MAIN, kinds=["orb"]), None, log=lambda m: None)


def _alert(i, key, sym="S1", kind="orb", inplay=None, day=DAY):
    d = {"focus": True, "score": 80, "risk": {"verdict": "PASS", "lots": 1}}
    if inplay:
        d["inplay"] = inplay
    return {"id": i, "sym": sym, "kind": kind, "severity": 3, "direction": "up", "title": "t", "und_key": "UND", "day": day,
            "option": {"key": key, "label": f"{sym} 100 CE", "side": "CE", "lot": 1000}, "data": d}


def test_inplay_account_gates(books):
    st, bs = books
    assert bs.pick("inplay", _alert(1, "O1")) == "not on today's in-play list"
    assert bs.pick("inplay", _alert(1, "O1", kind="pattern_double_top", inplay=3)) == "alert type not taken by this account"
    assert bs.pick("inplay", _alert(1, "O1", inplay=3)) is None
    out = bs.consider(_alert(1, "O1", inplay=3), _state(_t(10, 0), O1=10.0), _t(10, 0))
    assert out["inplay"] == "taken"
    assert bs.pick("inplay", _alert(2, "O2", inplay=3)) == "already traded this stock today"


def test_follower_reentry_after_its_own_exit(books):
    st, bs = books
    bs.consider(_alert(1, "O1"), _state(_t(10, 0), O1=10.0), _t(10, 0))
    assert len(st.trades(source="upstox#keep")) == 1 and len(st.trades(source="upstox#once")) == 1
    bs.update(_state(_t(10, 2), O1=12.0), _t(10, 2))
    bs.update(_state(_t(10, 3), O1=10.9), _t(10, 3))                 # the keeper books its copy
    assert st.trades(source="upstox#keep")[0]["reason"] == "profit kept"
    src_open = [t for t in st.trades(source="upstox#src") if t["status"] == "open"]
    assert src_open                                                  # the source still holds it
    t2 = {**src_open[0], "id": 999, "entry_ts": _t(10, 30).timestamp()}
    bs.followed(t2, _state(_t(10, 30), O1=11.0), _t(10, 30))         # the same option bought again later
    assert len(st.trades(source="upstox#keep")) == 2                 # re-entry
    assert len(st.trades(source="upstox#once")) == 1                 # once a day


def test_rules_file_has_the_327_accounts():
    c = B.cfg()["books"]
    assert c["sys_keep50"]["paper"]["keeper"] == {"arm_costs": 10, "keep": 0.5} and c["sys_keep50"]["pick"]["reentry"]
    assert c["sys_keep70"]["paper"]["keeper"]["stall_min"] == 10
    assert c["inplay"]["pick"]["in_play"] and "sharp_move" in c["inplay"]["pick"]["kinds"]
    for k in ("sys_keep50", "sys_keep70", "inplay"):
        assert not c[k].get("capital")
