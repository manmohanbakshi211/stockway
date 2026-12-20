"""A shadow exit may change a position only on information available while that position was open."""

import numpy as np
import pytest

from live import session, trendexit as tr
from tests.test_exit_shadow_359 import _setup, DAY as OLD_DAY

DAY = "2026-12-21"
OPEN = int(session.bounds(DAY)[0])


def case(d=1):
    stamps = np.arange(OPEN, OPEN + 40 * 60, 60)
    closes = np.full(40, 100.0)
    closes[15:] += 4 * d
    bars = (stamps, closes + 1, closes - 1, closes)
    vwaps = {ts + 60: 100.0 for ts in stamps}
    bids = {ts + 60: 100.0 for ts in stamps}
    bids[OPEN + 16 * 60] = 120.0
    bids[OPEN + 17 * 60] = 110.0
    r = dict(
        day=DAY,
        entry_ts=OPEN + 14 * 60 + 1,
        exit_ts=OPEN + 17 * 60,
        entry=100.0,
        net=20.0,
        stop=75.0,
        lot=50,
        lots=2,
        side="CE" if d == 1 else "PE",
    )
    return r, bars, vwaps, bids


def check(r, bars, v, bids, window=15, slip=0.0):
    return tr.compare(r, bars, v, bids, window, tr.cfg(), slip)


@pytest.mark.parametrize("d", [1, -1])
def test_entry_preserved_and_bid_only_when_armed(d):
    r, bars, v, bids = case(d)
    got = check(r, bars, v, bids)
    assert got["switch"] == OPEN + 16 * 60 and got["exit_ts"] == OPEN + 17 * 60
    assert got["reason"] == "profit lock" and got["exit"] == 110
    assert got["net"] == round(1000 - round(tr.charge_amount(10000, 11000, 2, DAY), 2), 2)
    slipped = check(r, bars, v, bids, slip=0.001)
    assert slipped["net"] < got["net"]
    for a in bars[1:]:
        a[17:] = 3000
    assert check(r, bars, v, bids) == got


def test_no_switch_after_exit_or_from_wrong_vwap_or_later_extreme():
    r, bars, v, bids = case()
    assert check(r, bars, v, bids, 60)["delta"] == 0
    assert check(dict(r, exit_ts=OPEN + 16 * 60), bars, v, bids)["delta"] == 0
    v[OPEN + 16 * 60] = 110.0
    assert check(r, bars, v, bids)["delta"] == 0
    bars[1][3] = 109
    assert check(r, bars, {}, bids)["delta"] == 0


def test_missing_marks_cannot_invent_fills():
    r, bars, v, bids = case()
    assert check(r, bars, {}, bids)["missing"] == "missing VWAP"
    bids[OPEN + 17 * 60] = 0
    assert check(r, bars, v, bids)["missing"] == "missing bid"
    bars[0][4] += 1
    assert check(r, bars, v, bids)["missing"] == "bar gap"


def test_original_stop_and_five_minute_reversal():
    r, bars, v, bids = case()
    bids[OPEN + 17 * 60] = 74.0
    assert check(r, bars, v, bids)["reason"] == "original stop"
    bids.update({t: 103.0 for t in bids})
    # Previous candle low 103, next close 102.9, above the ATR stop.
    bars[3][24] = 102.9
    bars[2][24] = 102.0
    out = check(r, bars, v, bids)
    assert out["reason"] == "confirmed reversal" and out["exit_ts"] == OPEN + 25 * 60


def test_summary_pairs_separate_and_no_promotion():
    c = tr.cfg()
    assert tr.valid(c) and not tr.valid(dict(c, shadow=False))
    row = dict(account="A", asset="stock", window=15, own=10, day=DAY, net=110, delta=100, result="switched")
    rows = [
        row,
        dict(row, net=-10, delta=-20),
        dict(row, day="2026-12-18"),
        dict(row, asset="index"),
        dict(day=DAY, asset="stock", account="A", window=15, missing="bid", own=-70),
    ]
    groups = tr.summarize(rows, c)
    assert len(groups) == 3
    g = next(g for g in groups if g["asset"] == "stock" and g["forward"])
    assert g["paired"] == 2 and g["own"] == 20 and g["days"] == 1 and g["without_best"] == -20
    assert not g["review_due"] and g["missing"] == 1


def test_build_is_paper_only_and_rejects_voided_trades(tmp_path, monkeypatch):
    ids = _setup(tmp_path)
    st = tr.store.Store(tmp_path / "live.db")
    c = dict(tr.cfg(), research_from=OLD_DAY)
    monkeypatch.setattr(tr, "cfg", lambda: c)
    path = tmp_path / "recordings" / f"upstox_{OLD_DAY}_metrics.parquet"
    path.touch(exist_ok=True)
    seen = []

    def fake(folder, day, trades, c):
        seen.extend(t["id"] for t in trades)
        return []

    monkeypatch.setattr(tr, "day_rows", fake)
    assert tr.build(tmp_path, "replay") == {} and not seen
    a = tr.build(tmp_path, "upstox")
    assert not a["held"] and not a["promotion"] and seen == [ids["three"]]
    tr.build(tmp_path, "upstox")
    assert seen == [ids["three"]]
    st.update_trade(ids["three"], status="void")
    assert not tr.build(tmp_path, "upstox")["groups"] and seen == [ids["three"]]
