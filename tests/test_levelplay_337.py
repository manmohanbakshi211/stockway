"""3.37 Level play (lab/levelplay.py): entries that wait for the market and exits on the chart, judged on the option's
real bid next to the underlying's recorded 1-minute bars."""
import datetime as dt

import numpy as np

from lab import fusionlab as FL, levelplay as LP, multiverse as MV
from live.clock import IST

DAY0 = dt.datetime(2026, 11, 18, 9, 15, tzinfo=IST).timestamp()


def _u(m):
    """The stock: quiet near 100 with a dip to 99 at 10:00, a break to 100.8 by 10:30, up to 102 by 11:15, back to
    99.5 by 12:00, flat after."""
    if m <= 45:
        return 100 - (m / 45) * 1.0 if m <= 45 else 0
    if m <= 70:
        return 99 + (m - 45) / 25 * 1.0
    if m <= 75:
        return 100 + (m - 70) / 5 * 0.8
    if m <= 120:
        return 100.8 + (m - 75) / 45 * 1.2
    if m <= 165:
        return 102 - (m - 120) / 45 * 2.5
    return 99.5


def _world():
    rows = []
    for m in range(376):
        a, b = _u(m), _u(m + 1)
        rows.append([DAY0 + 60 * m, a, max(a, b) + 0.02, min(a, b) - 0.02, b, 1000.0])
    rows = np.array(rows)
    t0 = DAY0 + 75 * 60 + 10                              # the signal: 10:30:10, just after the 10:30 close
    W = MV.M + 21 + 1
    grid = t0 + np.arange(W) * 60
    mins = (grid - DAY0) / 60
    U = np.array([_u(int(x)) for x in mins])
    bid = np.clip(5 + 2 * (U - 100.8), 0.5, None).astype(np.float32)
    ask = (bid + 0.05).astype(np.float32)
    end = dt.datetime(2026, 11, 18, 15, 15, tzinfo=IST).timestamp()
    D = {"n": 1, "t0": np.array([t0]), "sym": np.array(["AAA"]), "facts": [{"dir": 1.0}], "kinds": [["x"]],
         "j_end": np.array([int((end - t0) // 60)]),
         "strikes": {"atm": {"bid": bid[None, :], "ask": ask[None, :], "entry": np.array([[ask[0]]], np.float32),
                             "lot_value": np.array([ask[0] * 100], np.float32)}}}
    return D, {"AAA": rows}, W


def test_levels_at_the_signal_and_the_path_next_to_the_option():
    D, bars, W = _world()
    U = LP.prepare(D, bars, {}, W)
    lv = U["lv"]
    assert 100.6 < lv["p0"][0] < 101.0 and lv["atr"][0] > 0
    assert lv["swing"][0] < 99.1                          # the 10:00 dip, confirmed two bars later
    assert lv["sig_far"][0] > lv["sig_near"][0]
    assert np.isfinite(U["AC5"][0]).sum() > 50 and not np.isfinite(U["AC5"][0, 0])
    assert np.nanmax(U["AH"][0]) > 101.9


def test_entries_that_wait():
    D, bars, W = _world()
    U = LP.prepare(D, bars, {}, W)
    st = D["strikes"]["atm"]
    fp, je = st["entry"][:, 0], D["j_end"]
    assert LP.entry_index(["now"], U, st["ask"], fp, je)[0][0] == 0
    assert LP.entry_index(["late", 2], U, st["ask"], fp, je)[0][0] == 2
    e, px = LP.entry_index(["trail", 5, 15], U, st["ask"], fp, je)
    assert 1 <= e[0] <= 15 and px[0] >= st["ask"][0, 0] * 1.05
    e, _ = LP.entry_index(["confirm5"], U, st["ask"], fp, je)
    assert 1 <= e[0] <= 6                                 # the next 5-minute close is above the signal bar
    e, _ = LP.entry_index(["retest", 0.15, 20], U, st["ask"], fp, je)
    assert e[0] == -1                                     # a straight run: no retest, no trade


def test_chart_exits_against_the_premium_ones():
    from lab.rules import costs
    D, bars, W = _world()
    U = LP.prepare(D, bars, {}, W)
    c = {"delays": [0], "entries": [["now"]], "exits": [["tsh", None, None, None, None]],
         "level_exits": [["sigbar", None, None, None], ["atr1", None, "chand:2", None], ["swing", "2R", None, None]]}
    ws = LP.ways(c)
    assert [w["live"] for w in ws] == [True, False, False, False] and "trail 2 ATR" in ws[2]["words"]
    X, V = LP.ways_matrix(D, ws, U, costs("2026-11-18"))
    assert V.all()
    held, sig, chand = X[0, 0], X[0, 1], X[0, 2]
    assert chand > 5 and chand > sig and chand > held     # the trail keeps the run-up; holding to 15:15 gives it back
    e = np.array([0])
    te = LP.level_exit_index(["atr1", None, "chand:2", None], U, e, D["j_end"], MV.M)
    assert 45 <= te[0] <= 80                              # soon after the 11:15 top
    ts = LP.level_exit_index(["sigbar", None, None, None], U, e, D["j_end"], MV.M)
    assert 80 <= ts[0] <= 90 and ts[0] > te[0]           # the signal bar's low (~100) breaks at ~11:56, on a 5-min close


def test_the_fusion_lab_tests_every_way():
    c = FL.cfg()
    ws = LP.ways(c)
    assert len(ws) == len(c["entries"]) * (len(c["exits"]) + len(c["level_exits"]) + len(c.get("ladder_exits") or []))
    assert {w["entry"][0] for w in ws} == {"now", "late", "trail", "confirm5", "retest", "level"}
    assert all(w["live"] == (w["entry"][0] in ("now", "late") and w["exit_kind"] == "prem") for w in ws)
    assert LP.max_wait(c) >= 21


def test_where_the_money_goes():
    from lab.rules import costs
    D, _bars, _W = _world()
    g = LP.drag(D, costs("2026-11-18"))
    assert g["n"] == 1 and g["bidask"] < g["mid"] and g["net"] < g["bidask"]       # spread, then fees
    a = FL._drag_avg([g, {**g, "mid": g["mid"] + 2}, None])
    assert a["days"] == 2 and a["spread"] < 0 and a["fees"] < 0
    assert abs(a["mid"] + a["spread"] + a["fees"] - a["net"]) < 0.05
