"""3.52: five candidate paper accounts in place of the many (Mandeep, 11 Dec 2026), no-trade zones for accounts that
take alerts, and a trusted conviction model kept until a retrain is trusted."""
import datetime as dt
import json
from pathlib import Path

from live import learn
from live.books import Books, cfg
from live.clock import IST

REAL_BOOKS = True          # 3.52: checks the real accounts file (tests/conftest.py)

ROOT = Path(__file__).resolve().parents[1]
FIVE = ["five_conviction", "five_zones", "five_index", "five_inplay", "five_breakout"]


class _Store:
    def trades(self, **k):
        return []


def _books():
    return Books("upstox", _Store(), {"capital": 500000, "kinds": "all", "min_severity": 2}, log=lambda m: None)


def test_only_the_five_are_on_and_the_rest_are_kept():
    j = json.loads((ROOT / "rules" / "paper_books.json").read_text())
    on = sorted(k for k, b in j["books"].items() if b.get("on", True))
    assert on == sorted(FIVE) and j["five"]["ids"] == FIVE
    off = [b for k, b in j["books"].items() if k not in FIVE]
    assert len(off) == 45 and all(b["on"] is False and "3.52" in b["retired_by"] for b in off)   # records kept, not deleted
    b = _books()
    assert sorted(b.books) == sorted(FIVE) and not b.errors


def test_all_five_share_the_chart_exit_and_watch_both_charts():
    sp = cfg()["books"]
    for k in FIVE:
        s = sp[k]
        assert s["pick"]["own_risk"] is True and s["review"] == "show"
        assert s["chart_rr"] == {"far_pct": 20, "min_rr": 2, "delta": 0.5, "level_stop": True, "tf_min": 5}   # chart stop
        assert s["exit_list"] == [None, 25, 400, 10, 0.55]                    # 3.56: -25% cap, keep 55% once +10%, no target
        assert s["paper"]["reversal"] == {"tf_min": 5, "arm_pct": 10}          # spot chart: 5-minute reversal close
        h = s["paper"]["handoff"]                                                # option chart: floors, divergence, dead trade
        assert h == {"slabs": [[10, 0.55]], "div": 0.9, "persist_s": 2, "nomove_min": 20, "nomove_r": 0.3}
        assert "climax" not in h and "stock_cap" not in h                      # the parts that lost money in 3.45's replay


def test_entries_are_unique():
    sp = cfg()["books"]
    picks = [json.dumps(sp[k]["pick"], sort_keys=True) for k in FIVE]
    assert len(set(picks)) == 5
    assert sp["five_conviction"]["pick"]["min_ta"] == "A" and "min_model_p" not in sp["five_conviction"]["pick"]   # 3.56
    assert sp["five_zones"]["pick"]["skip_inside_ib"] and sp["five_zones"]["pick"]["skip_window"] == ["11:00", "12:30"]
    assert sp["five_index"]["pick"]["segment"] == "index" and "min_model_p" not in sp["five_index"]["pick"]
    assert sp["five_inplay"]["pick"]["in_play"] and sp["five_inplay"]["pick"]["first_per_sym"]
    assert sp["five_breakout"]["pick"]["segment"] == "stock" and sp["five_breakout"]["pick"]["skip_against_trend_day"]


def test_zones_and_segment():
    b = _books()
    z = {"inside_ib": True, "box": {"pct": 0.4}}
    b.zones = lambda s: z
    t1030 = dt.datetime(2026, 12, 11, 10, 30, tzinfo=IST)
    t1130 = dt.datetime(2026, 12, 11, 11, 30, tzinfo=IST)
    stock = {"sym": "RELIANCE", "direction": "up", "option": {"key": "k"}, "kind": "orb", "severity": 3, "data": {}}
    nifty = {**stock, "sym": "NIFTY"}
    bk = b.books["five_index"]
    w = lambda k, a, t: b._zone_why(b.specs[k]["pick"], a, t, bk)
    assert w("five_index", stock, t1030) == "index options only"
    assert w("five_breakout", nifty, t1030) == "stock options only"
    assert w("five_index", nifty, t1030) == "inside the first-hour range (no-trade zone)"
    assert "11:00-12:30" in w("five_zones", stock, t1130)
    assert w("five_conviction", stock, t1130) is None                       # A has no zones: A vs B measures them
    z["inside_ib"] = False
    assert w("five_index", nifty, t1030) is None


def test_a_zone_stops_the_entry_in_consider():
    b = _books()
    b.zones = lambda s: {"inside_ib": True}
    opened = []
    for bk in b.books.values():
        bk.try_open = lambda *a, **k: opened.append(1) or None
    a = {"sym": "NIFTY", "direction": "up", "option": {"key": "k", "ltp": 100}, "kind": "orb", "severity": 3,
         "data": {"levels": {"stop": 25000, "rr": 3}, "ta": {"grade": "A"}}, "price": 25100}   # 3.56: graded A
    out = b.consider(a, {}, dt.datetime(2026, 12, 11, 10, 30, tzinfo=IST))
    assert out["five_index"] == "inside the first-hour range (no-trade zone)"
    assert out["five_breakout"] in ("stock options only", "strength below 2") or "stock" in out["five_breakout"]


def _rows(n_days, per_day, seed=1):
    import random
    rng = random.Random(seed)
    rows, ts = [], 1_765_000_000
    days = [f"2026-11-{d:02d}" for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13)]
    for d in range(n_days):
        for _ in range(per_day):
            ts += 60
            chg = rng.uniform(-3, 3)
            f = learn.features({"kind": "orb", "sym": "NIFTY", "direction": "up", "severity": 2, "price": 100,
                                "data": {}}, {"chg_pct": chg}, [], None, 120, {})
            rows.append({"ts": ts, "day": days[d], "features": json.dumps(f), "o0": 50,
                         "result": "hit" if rng.random() < (0.8 if chg > 0 else 0.2) else "miss", "o60": 0.0})
    return rows


def test_a_trusted_model_is_kept_until_a_retrain_is_trusted(tmp_path):
    r = learn.Ranker(tmp_path, "t", log=lambda m: None)
    assert r.train(_rows(6, 120))["trained"]
    feats = learn.features({"kind": "orb", "sym": "NIFTY", "direction": "up", "severity": 2, "price": 100, "data": {}},
                           {"chg_pct": 2.5}, [], None, 120, {})
    p0 = r.predict(feats)
    info = r.train(_rows(1, 150))                               # the fresh record: one day, not trusted
    assert info["trained"] and info["days"] == 6 and "days" in info["retry"]["why"]
    assert abs(r.predict(feats) - p0) < 1e-12
    info = r.train(_rows(1, 50))                                # too few alerts: kept too
    assert info["trained"] and "graded alerts" in info["retry"]["why"]
    r2 = learn.Ranker(tmp_path, "t")                            # kept on disk with the note
    assert r2.info["trained"] and r2.info.get("retry")
    fresh = learn.Ranker(tmp_path, "new", log=lambda m: None)   # no trusted model before: unchanged behaviour
    assert not fresh.train(_rows(1, 150))["trained"]


def test_paper_page_shows_accounts_as_chips():
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    css = (ROOT / "webapp" / "static" / "app.css").read_text()
    assert '<div class="pp-chips" role="group" aria-label="Paper accounts">' in js and 'id="pp-book-sel"' not in js.split("function bookTabs()")[1].split("function bookReview()")[0]
    assert 'const tone = !moved ? "flat" : net > 0 ? "up" : net < 0 ? "down" : "flat";' in js
    assert '"Open", open, openPnl' in js and '"Booked", nBooked, booked' in js and "Net today" in js
    assert ".pp-chip.up { background: var(--up-soft)" in css and ".pp-chip.down { background: var(--down-soft)" in css
    api = (ROOT / "webapp" / "live_api.py").read_text()
    assert '"today_booked": a.get("today_booked") or 0' in api and '"closed_today": sum(1 for t in (sm.get("closed") or []) if t.get("day") == day)' in api
