"""3.28: opening gap estimate from GIFT Nifty's move since Nifty's previous close (Mandeep, 3 Dec 2026: "market same
level, gap up ya gap down or kitne expected points"), what a gap that size did after the open, and its record."""
import datetime as dt
import json

import pandas as pd
import pytest

from live import indication as IN, opengap as OG
from live.clock import IST


class Store:
    def __init__(self):
        self.d = {}

    def get(self, k, default=None):
        return self.d.get(k, default)

    def put(self, k, v):
        self.d[k] = v


def test_estimate_from_gift_since_niftys_close():
    e = OG.estimate(25893.0, 25966.0, 25971.55)                     # 2 Dec-like: GIFT -0.28% since yesterday's close
    assert e["src"] == "GIFT Nifty" and e["gap_pct"] == pytest.approx(-0.28, abs=0.01)
    assert e["pts"] == round(25971.55 * e["gap_pct"] / 100) or abs(e["pts"] - 25971.55 * (25893 / 25966 - 1)) < 2
    assert e["word"] == "Small gap down" and e["band_pts"] == round(25971.55 * 0.30 / 100)
    assert OG.estimate(26200.0, 25966.0, 25971.55)["word"] == "Gap up"
    assert OG.estimate(25970.0, 25966.0, 25971.55)["word"] == "Flat"
    assert OG.estimate(None, None, 25971.55) is None and OG.estimate(25900, 25966, None) is None


def test_preopen_value_wins_when_given():
    e = OG.estimate(25893.0, 25966.0, 25971.55, preopen=25801.0)
    assert e["src"] == "pre-open" and e["open"] == 25801 and e["band_pts"] == round(25971.55 * 0.14 / 100)
    assert e["gift_gap_pct"] == pytest.approx(-0.28, abs=0.01)


def test_buckets():
    assert OG.bucket(0.1) == "<0.2%" and OG.bucket(-0.3) == "0.2-0.35%" and OG.bucket(0.5) == "0.35-0.6%"
    assert OG.bucket(-0.8) == "0.6-1.0%" and OG.bucket(1.7) == "1.0%+"


def _minutes(tmp_path):
    rows = []
    days = [("2026-11-02", 100.0, 99.5, 100.5, 100.0), ("2026-11-03", 100.9, 99.9, 101.2, 101.0),   # 0.9% gap up, fills
            ("2026-11-04", 102.7, 102.5, 103.0, 102.6)]                                               # 1.7% gap, no fill
    for day, o, low, high, close in days:
        t0 = dt.datetime.fromisoformat(f"{day}T09:15:00").replace(tzinfo=IST).timestamp()
        rows.append((t0, o, max(o, high), min(o, low), o))
        rows.append((t0 + 60 * 30, o, high, low, close))
        rows.append((t0 + 60 * 374, close, close, close, close))
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close"])
    p = tmp_path / "history" / "NIFTY"
    p.mkdir(parents=True)
    df.to_parquet(p / "minutes.parquet")
    return p / "minutes.parquet"


def test_after_open_stats_from_history(tmp_path):
    x = OG.build_stats(_minutes(tmp_path))
    b = x["buckets"]
    assert b["0.6-1.0%"]["days"] == 1 and b["0.6-1.0%"]["fill_by_10"] == 100        # 100 -> 100.9 is a 0.9% gap that filled
    assert b["1.0%+"]["fill_by_close"] == 0
    s = OG.stats(tmp_path)
    assert (tmp_path / "lab" / OG.STATS).exists() and s["buckets"]


def test_grade_and_record():
    st = Store()
    est = OG.estimate(25893.0, 25966.0, 25971.55)
    est["day"] = "2026-12-02"
    r = OG.grade(st, "2026-12-02", est, 25801.0)
    assert r["miss_pts"] == round(est["open"] - 25801) and r["sign_right"] is True      # 3.29.2: estimate - open
    rec = OG.record(st)
    assert rec["days"] == 1 and rec["sign_right"] == 1 and rec["avg_miss_pts"] == abs(r["miss_pts"])
    assert OG.grade(st, "2026-12-03", None, 25801.0) is None


def test_grade_keeps_the_gift_only_estimate_too():
    st = Store()
    pre = OG.estimate(25897.0, 25712.0, 25670.0, preopen=25780.0)
    gift = OG.estimate(25897.0, 25712.0, 25670.0)
    gift["at"] = "09:02"
    r = OG.grade(st, "2026-12-03", pre, 25769.7, gift)                                   # 3 Dec
    assert r["miss_pts"] == 10 and r["gift_open"] == gift["open"] and r["gift_miss_pts"] == round(gift["open"] - 25769.7)
    assert r["gift_at"] == "09:02" and r["gift_sign_right"] is True
    rec = OG.record(st)
    assert rec["gift_days"] == 1 and rec["gift_avg_miss_pts"] == abs(r["gift_miss_pts"]) and rec["avg_miss_pts"] == 10
    assert OG.cfg()["miss_pct"] == 0.30


def test_gift_reference_from_the_recorded_day(tmp_path):
    (tmp_path / "recordings").mkdir()
    rows = []
    for hm, spot in (("15:05", 25950.0), ("15:21", 25960.0), ("15:26", 25966.0)):
        ts = dt.datetime.fromisoformat(f"2026-12-01T{hm}:00").replace(tzinfo=IST).timestamp()
        rows.append((ts, "market", json.dumps({"gift": {"spot": spot}})))
    pd.DataFrame(rows, columns=["ts", "kind", "data"]).to_parquet(tmp_path / "recordings" / "upstox_2026-12-01_context.parquet")
    assert OG.gift_ref_from_recording(tmp_path, "upstox", "2026-12-01") == 25966.0
    assert OG.gift_ref_from_recording(tmp_path, "upstox", "2026-11-30") is None


def test_indication_rules_use_the_estimate_not_gifts_own_change():
    b = {"phase": "pre-open", "gift": {"chg_pct": 0.05}, "pressure": {"implied_pct": 0.0},
         "gap_est": {"gap_pct": -0.4, "open": 25867, "pts": -105, "src": "GIFT Nifty"}}
    r = IN.rules_word(b)
    assert r["word"] == "Gap down" and "expected open 25,867" in r["line"]
    b.pop("gap_est")
    assert IN.rules_word(b)["word"] != "Gap down"                    # without it: the old input (GIFT's own change)
