"""3.80 mover-timing shadow (live/mover_shadow.py, recorded only): the day's top movers replayed minute by minute
against five lists - the frozen 09:20 in-play list (yardstick), the in-play formula on a rolling refresh, a price-led
list at any volume, and the nazar base with and without that source. Records when each first listed each mover and
which breaks it would have noticed in time. No live list, alert, paper account or default changes.

The research it encodes (data/archive/fable_p2/q12_v2.json): a frozen 09:20 list and a heat / volume-led list are
blind to ~1 in 4 of the day's big moves (they ran on <=1.2x volume); a price-led source (top by |30-min return|, at
ANY volume) catches them, and lists the late movers earlier than the frozen list. Shadow only - nothing trades."""
import datetime as dt
import json
from pathlib import Path

import pandas as pd

from live import exitshadow as X, mover_shadow as MV

ROOT = Path(__file__).resolve().parents[1]
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DAY = "2026-12-17"


def _ts(day, h, m):
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(h, m), IST).timestamp()


def T915():
    return _ts(DAY, 9, 15)


# ---------------------------------------------------------------- unit tests on the pure list functions
def _met(rows):
    """rows: [(ts, sym, chg_pct, rel_vol, ret_5m, heat, is_index)] -> the unpacked metrics frame the lists read."""
    return pd.DataFrame(rows, columns=["ts", "sym", "chg_pct", "rel_vol", "ret_5m", "heat", "is_index"])


def test_inplay_top_lists_the_morning_active_and_never_an_index():
    t = _ts(DAY, 9, 20)
    met = _met([
        (t, "A", 5.0, 2.0, 0.5, 80.0, False),      # moving today, up volume pace, last-5-min momentum
        (t, "B", 0.0, 0.0, 0.0, None, False),        # flat: low score
        (t, "NIFTY", 0.4, 0.0, 0.0, None, True),      # an index: never listed
    ])
    assert MV.inplay_top(met, t, 1) == {"A"}
    assert MV.inplay_top(met, t, 2) == {"A", "B"}
    assert "NIFTY" not in MV.inplay_top(met, t, 10)


def test_heat_movers_is_blind_until_the_metric_has_heat():
    t = _ts(DAY, 9, 30)
    met = _met([
        (t, "A", 1.0, 1.0, 0.1, None, False),    # heat not populated yet (before ~10:00): not a heat mover
        (t, "B", 1.0, 1.0, 0.1, 90.0, False),    # hot
    ])
    assert MV.heat_movers(met, t, 5) == {"B"}


def test_price_led_catches_a_low_volume_mover_that_heat_and_0920_miss():
    """The whole point: a stock that jumped 15% in 30 min at ZERO volume is caught by the price-led source, but not
    by the heat list (no heat) nor by the 09:20 in-play list (it was flat that morning)."""
    t = _ts(DAY, 11, 30)
    close = {"BIG": pd.Series([100.0, 115.0], index=[t - 1800, t]),
             "FLAT": pd.Series([200.0, 200.0], index=[t - 1800, t])}
    assert MV.price_led(close, t, 1, 30) == {"BIG"}
    met = _met([(t, "BIG", 4.5, 0.0, 0.3, None, False), (t, "FLAT", 0.2, 0.0, 0.0, None, False)])
    assert MV.heat_movers(met, t, 6) == set()                              # heat is blind (heat None)
    morning = _met([(_ts(DAY, 9, 20), "BIG", 0.0, 0.0, 0.0, None, False),
                    (_ts(DAY, 9, 20), "FLAT", 0.2, 0.0, 0.0, None, False)])
    assert "BIG" not in MV.inplay_top(morning, _ts(DAY, 9, 20), 1)        # flat at 09:20: not in the morning list


# ---------------------------------------------------------------- a synthetic recorded day
def _bars_df():
    """375 one-minute bars (09:15-15:30). Ten morning movers (+3% by 10:15, then flat); BIG flat till 11:00 then +15%;
    LATE flat till 13:00 then +22.5% - the day's biggest ranges are the two LATE movers that were quiet in the morning."""
    def path(sym, base, move_from, move_to, run):
        rows = []
        for i in range(375):
            p = base + (run * min(1.0, (i - move_from) / (move_to - move_from)) if i >= move_from else 0.0)
            rows.append((sym, T915() + 60 * i, p, p + 0.02, p - 0.02, p + 0.001, 500.0))
        return rows
    rows = path("NIFTY", 25000.0, 0, 100, 150.0)
    for k in range(10):
        rows += path(f"M{k}", 100.0, 0, 60, 3.0)
    rows += path("BIG", 100.0, 105, 165, 15.0)          # 11:00 -> 12:00
    rows += path("LATE", 200.0, 225, 300, 45.0)         # 13:00 -> 14:15
    return pd.DataFrame(rows, columns=["sym", "t", "o", "h", "l", "c", "v"])


def _met_df():
    """Recorded metrics: the ten M movers are active at 09:20 (so the frozen list takes them); BIG and LATE are flat
    that morning (heat None all day) - only their PRICE moves, which the price-led source sees."""
    data = []

    def row(hh, mm, sym, chg, rel, ret5, heat, is_index=False):
        data.append({"ts": _ts(DAY, hh, mm), "sym": sym,
                    "data": json.dumps({"chg_pct": chg, "rel_vol": rel, "ret_5m": ret5, "heat": heat,
                                        "is_index": is_index})})
    for hh, mm in ((9, 20), (11, 10), (13, 10)):
        for k in range(10):
            row(hh, mm, f"M{k}", 3.0, 1.0, 0.3, 70.0)
    for hh, mm, chg in ((9, 20, 0.0), (11, 10, 4.5), (13, 10, 8.0)):
        row(hh, mm, "BIG", chg, 0.0, 0.0, None)          # heat None: the heat list never sees it
    for hh, mm, chg in ((9, 20, 0.0), (11, 10, 0.0), (13, 10, 3.5)):
        row(hh, mm, "LATE", chg, 0.0, 0.0, None)
    row(9, 20, "NIFTY", 0.4, 0.0, 0.0, None, True)
    return pd.DataFrame(data, columns=["ts", "sym", "data"])


def _write_day(tmp_path):
    rec = tmp_path / "recordings"
    rec.mkdir(parents=True, exist_ok=True)
    _bars_df().to_parquet(rec / f"upstox_{DAY}_bars.parquet")
    _met_df().to_parquet(rec / f"upstox_{DAY}_metrics.parquet")


# ---------------------------------------------------------------- integration
def test_no_lookahead_a_bar_is_known_only_after_it_closes(tmp_path):
    _write_day(tmp_path)
    close = MV._close_series(pd.read_parquet(tmp_path / "recordings" / f"upstox_{DAY}_bars.parquet"))
    t = _ts(DAY, 9, 15) + 60 * 70
    assert close["BIG"].loc[: t].index.max() <= t          # a bar stamped at minute m reads from m+60, never earlier


def test_day_replay_has_no_movers_or_no_recording_gives_none(tmp_path):
    assert MV.day_replay(tmp_path, "upstox", DAY, MV.cfg()) is None      # no recording at all
    rec = tmp_path / "recordings"
    rec.mkdir(parents=True)
    flat = [(s, T915() + 60 * i, 100.0, 100.01, 99.99, 100.0, 10.0) for s in ("A", "B") for i in range(375)]
    pd.DataFrame(flat, columns=["sym", "t", "o", "h", "l", "c", "v"]).to_parquet(rec / f"upstox_{DAY}_bars.parquet")
    met = pd.DataFrame([{"ts": _ts(DAY, 11, 0), "sym": s, "data": json.dumps(
        {"chg_pct": 0.0, "rel_vol": 0.0, "ret_5m": 0.0, "heat": 0.0, "is_index": False})} for s in ("A", "B")],
        columns=["ts", "sym", "data"]).to_parquet(rec / f"upstox_{DAY}_metrics.parquet")
    assert MV.day_replay(tmp_path, "upstox", DAY, MV.cfg()) is None     # a flat day (no >=1% mover): nothing to grade


def test_the_frozen_list_misses_the_late_movers_that_the_price_led_source_catches(tmp_path):
    _write_day(tmp_path)
    r = MV.day_replay(tmp_path, "upstox", DAY, MV.cfg())
    assert set(r["variants"]) >= {"BIG", "LATE"}
    big, late = r["variants"]["BIG"], r["variants"]["LATE"]
    assert big["inplay_static"]["listed"] is False and late["inplay_static"]["listed"] is False    # quiet at 09:20
    assert big["price_led"]["listed"] is True and late["price_led"]["listed"] is True             # the price-led source
    assert big["price_led"]["list_hm"] < "12:00"                                                  # before the move's extreme
    assert big["price_led"]["breaks_noticed"] >= 1 and big["inplay_static"]["breaks_noticed"] == 0


def test_build_records_the_price_led_source_beating_the_heat_only_base(tmp_path):
    _write_day(tmp_path)
    out = MV.build(tmp_path, "upstox", log=lambda m: None)
    assert out["days"] == 1 and (tmp_path / "mover_shadow" / f"upstox_{DAY}.json").exists()
    assert (tmp_path / "mover_shadow.json").exists()
    day = json.loads((tmp_path / "mover_shadow" / f"upstox_{DAY}.json").read_text())
    assert isinstance(day, list) and day[0]["day"] == DAY and "variants" in day[0]
    # adding the price-led source notices at least the breaks the heat-only base does, plus the late movers' own
    assert out["nazar_priceled"]["breaks_noticed"] >= out["nazar_base"]["breaks_noticed"]
    assert out["price_led"]["breaks_noticed"] >= 2                            # the late movers' day-high breaks, in time


def test_rules_and_wiring():
    r = json.loads((ROOT / "rules" / "mover_shadow.json").read_text())
    assert r["valid_from"] and int(r["price_top"]) > 0 and int(r["window_min"]) > 0 and int(r["top_movers"]) > 0
    import inspect
    assert '("Mover shadow", _mv.build)' in inspect.getsource(X.build_all)
    from live import selfcheck
    c = [y for y in selfcheck.static_checks() if y["id"] == "mover_shadow"]
    assert c and c[0]["ok"] and "price" in c[0]["detail"]
