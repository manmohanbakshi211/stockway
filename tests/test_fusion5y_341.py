"""3.41 Fusion 5Y: the Fusion judge on the 5-year Lab's 1-minute option history (lab/fusion5y.py)."""
import datetime as dt
import json

import numpy as np
import pandas as pd

from lab import fusion5y as F5, fusionlab as FL, levelplay as LP
from live.clock import IST


def _day_frame(day: dt.date, up_break: bool, rng) -> pd.DataFrame:
    """A stock near 100: quiet, then (on break days) through the day's high at 10:15 and up 3% by 11:15."""
    t0 = dt.datetime.combine(day, dt.time(9, 15), IST).timestamp()
    spot = np.full(375, 100.0)
    spot[:60] += rng.normal(0, 0.05, 60).cumsum() * 0.2
    if up_break:
        spot[60:120] = spot[59] + np.linspace(0.3, 3.0, 60)
        spot[120:] = spot[119]
    else:
        spot[60:] = spot[59] + rng.normal(0, 0.05, 315).cumsum() * 0.2
    rows = []
    for m in range(375):
        s = float(spot[m])
        base = round(s)
        for off in range(-3, 4):
            k = base + off
            for side in ("CE", "PE"):
                px = max(s - k, 0) + 2.0 if side == "CE" else max(k - s, 0) + 2.0
                rows.append({"ts": int(t0 + 60 * m), "off": off, "side": side, "open": px, "high": px, "low": px,
                             "close": px, "iv": 20.0, "volume": 100.0, "oi": 1000.0 + m, "strike": float(k), "spot": s})
    return pd.DataFrame(rows)


def _world(tmp_path, n_days=14):
    rng = np.random.default_rng(3)
    base = tmp_path / "lab5y" / "history" / "AAA"
    base.mkdir(parents=True)
    days = [d for d in (dt.date(2026, 10, 20) + dt.timedelta(i) for i in range(40)) if d.weekday() < 5][:n_days]
    by_month = {}
    for i, d in enumerate(days):                                        # each day in its nearest monthly contract's file
        mth = d.strftime("%Y-%m") if d <= F5.expiry_of("raw_" + d.strftime("%Y-%m")) else (d.replace(day=28) + dt.timedelta(days=7)).strftime("%Y-%m")
        by_month.setdefault(mth, []).append(_day_frame(d, up_break=(i % 2 == 0), rng=rng))
    for mth, frames in by_month.items():
        pd.concat(frames).to_parquet(base / f"raw_{mth}.parquet", index=False)
    (tmp_path / "lab5y" / "history" / "AAA" / "raw_2026-10-28.parquet").write_text("weekly name: skipped")
    return days


def _c():
    c = F5.cfg()
    c.update(since="2026-01", min_days=8, min_support=5, min_train_trades=3, min_train_days=3, top_k=10, pair_atoms=6,
             max_atoms=80)
    return c


def test_signals_facts_and_prices_from_history(tmp_path):
    days = _world(tmp_path)
    c = _c()
    r = F5.extract(tmp_path, c, log=lambda m: None)
    assert r["files"] == 2 and r["made"] == 2 and r["done"]
    d = F5.load_all(tmp_path, c)
    assert set(d["day"]) <= {str(x) for x in days} and set(d["kind"]) <= set(F5.KINDS)
    br = d[(d["kind"] == "brk_dayhi") & (d["dir"] == 1)]
    late = br[(br["min"] >= 59) & (br["min"] <= 70)]
    assert len(late) >= 5                                               # the 10:15 breaks are found
    assert {"dte", "gap_al", "daymove_al", "hs_pct", "v_ema_stack_5_10", "oi_chg30", "prem_pct"} <= set(d.columns)
    E = len(LP.ways(c))
    assert {f"X{E - 1}", f"V{E - 1}"} <= set(d.columns)
    good = late[late["day"].isin([str(x) for x in days[::2]])]
    assert good["X0"].mean() > 10                                       # ATM call bought on the break, held: it paid
    assert (d["hs_pct"] > 0).all()                                      # every price carries the measured half-spread
    again = F5.extract(tmp_path, c, log=lambda m: None)
    assert again["made"] == 0 and again["kept"] == 2                    # cached per file
    stale = tmp_path / "lab" / "fusion5y" / "AAA__raw_2026-10__v1.parquet"
    stale.write_text("old")
    F5.extract(tmp_path, c, log=lambda m: None)
    assert not stale.exists()                                           # an older version's cache is cleared


def test_the_judge_runs_on_history_and_writes_its_own_file(tmp_path):
    _world(tmp_path, n_days=16)
    c = _c()
    res = F5.run(tmp_path, log=lambda m: None, c=c)
    assert res["ok"] and res["signals"] > 20 and res["ways"] == len(LP.ways(c))
    assert (tmp_path / "fusion5y.json").exists() and not (tmp_path / "fusion.json").exists()
    assert res["universe"]["symbols"] == 1 and res["drag"] and res["drag"]["spread"] < 0
    assert res["by_year"] and F5.view(tmp_path)["ok"]
    assert res["live_picks"] == [] and FL.runs(tmp_path, name="fusion5y_runs.jsonl")


def test_the_half_spread_comes_from_the_measured_table():
    m = F5.cfg()["spread_model"]
    assert F5.half_spread(m, False, 3.0, True) > 0.05                   # a cheap stock option on expiry day: very wide
    assert F5.half_spread(m, True, 150.0, False) < 0.005                # an index option: tight
    assert F5.half_spread({"edges": [0, None], "cells": {}, "default_pct": 1.0}, False, 10, False) == 0.01
    assert F5.expiry_of("raw_2025-09") == dt.date(2025, 9, 30) and F5.expiry_of("raw_2024-12") == dt.date(2024, 12, 26)


def test_facts_frame_and_list_give_the_same_atoms():
    facts = [{"a": float(i), "dir": 1.0 if i % 2 else -1.0} for i in range(40)]
    c = {"quantiles": [0.25, 0.75], "min_support": 5, "max_atoms": None}
    A1 = FL.atoms(facts, [["k"]] * 40, c)
    A2 = FL.atoms(pd.DataFrame(facts), [["k"]] * 40, c)
    assert A1 == A2
    for a in A1:
        if "fact" in a:
            assert (FL.atom_mask(a, facts, [["k"]] * 40) == FL.atom_mask(a, pd.DataFrame(facts), [["k"]] * 40)).all()


def test_the_job_the_page_and_the_api_know_it():
    from lab import proc
    from live import activity
    assert "fusion5y" in proc.JOBS and "fusion5y" in activity.JOBS
    js = open("webapp/static/live.js").read()
    assert "/api/fusion5y" in js and 'data-src' in js
    from webapp import live_api
    assert any(getattr(r, "path", "") == "/api/fusion5y" for r in live_api.router.routes)


def test_paise_options_are_not_trades_and_a_tick_is_the_floor():
    """3.42 (6 Dec 2026): the 5-year 'cheap expiry week' gain came from options bought for paise (+5,000% prints)."""
    m = F5.cfg()["spread_model"]
    assert F5.half_spread(m, False, 0.10, False) == 0.25                 # half of a Rs 0.05 tick on a Rs 0.10 option
    assert F5.half_spread(m, True, 150.0, False) < 0.005                 # a liquid option keeps its measured spread
    assert F5.cfg()["min_premium"] >= 1 and FL.cfg()["min_premium"] >= 1
    assert F5.CACHE_V == "v2"
