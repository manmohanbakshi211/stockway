"""3.29: zones (first-hour range = no-trade zone inside it after 10:15, last hour's box, targets with odds) and the two
follower gates (Mandeep, 3 Dec 2026: consolidation ranges, no-trade zones, retests -> "bana bhai bana"). Display and
paper only."""
import datetime as dt

import pytest

from live import books as B, zones as Z
from live.clock import IST
from live.store import Store

DAY = "2026-11-09"


def _ts(h, m):
    return dt.datetime.fromisoformat(f"{DAY}T{h:02d}:{m:02d}:00").replace(tzinfo=IST).timestamp()


def _bars(until=(11, 30), first=(100.0, 102.0), later=101.0, wild=False):
    rows = []
    t, end = _ts(9, 15), _ts(*until)
    i = 0
    while t <= end:
        hm = dt.datetime.fromtimestamp(t, IST).strftime("%H:%M")
        if hm < "10:15":
            lo, hi = first
            px = lo + (hi - lo) * ((i % 10) / 9)
        else:
            px = later + ((i % 2) * (2.0 if wild else 0.1))
        rows.append([t, px, px + 0.05, px - 0.05, px, 1000])
        t += 60
        i += 1
    return rows


def test_first_hour_range_and_no_trade_zone():
    z = Z.compute(_bars(later=101.0), "S1")
    ib = z["ib"]
    assert ib["done"] and ib["h"] == pytest.approx(102.05) and ib["l"] == pytest.approx(99.95)
    assert z["inside_ib"] is True
    assert ib["up_1x"] == pytest.approx(102.05 + 2.1) and ib["dn_half"] == pytest.approx(99.95 - 1.05)
    out = Z.compute(_bars(later=103.0), "S1")
    assert out["inside_ib"] is False


def test_range_still_forming_before_1015():
    z = Z.compute(_bars(until=(10, 0)), "S1")
    assert z["ib"]["done"] is False and z["inside_ib"] is None
    names = [n for n, *_ in Z.levels(z)]
    assert "1st hr so far high" in names and "1st hr +0.5x" not in names


def test_last_hour_box_calm_or_wild():
    z = Z.compute(_bars(later=101.0), "S1")
    assert z["box"]["minutes"] == 60 and z["calm"] is True and z["box"]["kind"] is None   # stocks: no index cut
    w = Z.compute(_bars(later=101.0, wild=True), "S1")
    assert w["calm"] is False and w["box"]["pct"] > 1.0


def test_index_box_kind_and_card_record():
    rows = [[r[0], r[1] * 250, r[2] * 250, r[3] * 250, r[4] * 250, 0] for r in _bars(later=101.0)]
    z = Z.compute(rows, "NIFTY")
    assert z["box"]["kind"] in ("tight", "normal", "wide")
    cd = Z.card(z, "NIFTY")
    assert cd["ib_record"]["broke"] == 96 and cd["box_record"]["break_in_60m"] in (90, 81, 74)
    assert Z.card(Z.compute(_bars(), "S1"), "S1")["ib_record"] is None


def test_empty_input():
    assert Z.compute([], "S1") is None and Z.levels(None) == [] and Z.card(None, "S1") is None


# ---------------------------------------------------------------- follower gates
FOLLOW = {"ib": {"name": "Outside", "pick": {"follow": True, "skip_inside_ib": True}, "paper": {}},
          "calm": {"name": "Calm", "pick": {"follow": True, "max_hour_range_pct": 1.0}, "paper": {}}}


class Inst:
    def __init__(self, ltp, ltt):
        self.ltp, self.bid, self.ask, self.ltt, self.t = ltp, ltp, ltp, ltt, None


def test_follower_zone_gates(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "cfg", lambda: {"books": FOLLOW})
    st = Store(tmp_path / "t.db")
    bs = B.Books("upstox", st, {"capital": 500000, "max_open": 5, "max_trades_day": 10, "no_entry_after": "14:45"}, None,
                 log=lambda m: None)
    now = dt.datetime.fromisoformat(f"{DAY}T11:30:00").replace(tzinfo=IST)
    t = {"id": 1, "source": "upstox#x", "sym": "S1", "kind": "orb", "opt_key": "O1", "label": "S1 100 CE", "side": "CE",
         "lot": 100, "lots": 1, "entry": 10.0, "target": 12.0, "stop": 8.5, "und_key": "UND", "hold_max": None,
         "trail": None, "plan": None, "alert_id": 1, "dir": 1, "manual": 0, "mode": "auto"}
    ms = int((now.timestamp() - 20) * 1000)
    state = {"O1": Inst(10.0, ms), "UND": Inst(101.0, ms)}
    zones = {"S1": {"inside_ib": True, "box": {"pct": 0.4}}}
    bs.zones = lambda s: zones.get(s)
    bs.followed(t, state, now)
    assert st.trades(source="upstox#ib") == [] and len(st.trades(source="upstox#calm")) == 1
    assert bs.today["ib"]["why"]["inside the first-hour range (no-trade zone)"] == 1
    zones["S2"] = {"inside_ib": False, "box": {"pct": 2.5}}
    bs.followed({**t, "id": 2, "sym": "S2", "opt_key": "O2", "label": "S2 100 CE"}, {**state, "O2": Inst(10.0, ms)}, now)
    assert len(st.trades(source="upstox#ib")) == 1 and len(st.trades(source="upstox#calm")) == 1


def test_rules_file_has_the_329_accounts():
    c = B.cfg()["books"]
    assert c["sys_out_ib"]["pick"]["skip_inside_ib"] is True and c["sys_calm"]["pick"]["max_hour_range_pct"] == 1.0
    assert Z.cfg()["record"]["ib"]["NIFTY"]["broke"] == 96
