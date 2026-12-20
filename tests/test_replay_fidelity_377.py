"""3.77 Replay = live (fidelity): a replay feeds the day's OWN order flow (the recording's per-minute cumulative
volume and cvd, with a stated trade-count fallback for older days), rebuilds the option chain asked for before the
day's first recorded chain, and the Lab's fidelity() scores a replayed day against its live self (the five paper
accounts, trade match both ways, P&L gap against the day's total |trade P&L|)."""
import datetime as dt
import json
import gzip

import numpy as np
import pandas as pd

from live import replay as RP, state as ST
from live.clock import IST

DAY = dt.date(2026, 11, 13)
O = int(dt.datetime.combine(DAY, dt.time(9, 15), IST).timestamp())
EXP = "2026-11-17"
FUT = "NSE_FO|AAA_FUT"
IDX = "NSE_INDEX|Nifty 50"


def _opt_key(k, side):
    return f"NSE_FO|NIFTY_1117_{k}_{side}"


def make_min_day(root, minutes=15, with_chains=True, ntrd_vals=None, vol_vals=None, cvd_vals=None):
    """A tiny recorded day: NIFTY (no own volume), its futures (cumulative volume + cvd), a few strikes of options
    with IV, the underlying's bars; optionally one recorded chain snapshot (09:20), an ntrd column, and per-minute
    FUT volume / cvd (to script a mid-day restart reset)."""
    rec, ins = root / "recordings", root / "instruments"
    rec.mkdir(parents=True, exist_ok=True)
    ins.mkdir(parents=True, exist_ok=True)
    with gzip.open(ins / "NSE_2026-11-14.json.gz", "wt") as f:
        json.dump([{"segment": "NSE_FO", "underlying_symbol": "NIFTY", "underlying_key": IDX, "instrument_type": side,
                    "instrument_key": _opt_key(k, side), "expiry": int(dt.datetime.combine(
                        dt.date.fromisoformat(EXP), dt.time(15, 30), IST).timestamp() * 1000), "strike_price": k}
                   for k in (24950, 25000, 25050) for side in ("CE", "PE")], f)
    mins, bars, chains = [], [], []
    for i in range(minutes):
        t = O + 60 * i
        c = 25000.0 + 0.5 * i
        fut_vol = vol_vals[i] if vol_vals is not None else 3000.0 * (i + 1)
        fut_cvd = cvd_vals[i] if cvd_vals is not None else 0.0
        mins.append((t, IDX, c, None, None, None, c - 1, c + 1, None, None, 0.0))            # index: no own volume
        bars.append(("NIFTY", t, c - 0.2, c + 0.3, c - 0.4, c, 0.0))
        for k in (24950, 25000, 25050):
            for side in ("CE", "PE"):
                intr = max(0.0, (c - k) if side == "CE" else (k - c))
                mins.append((t, _opt_key(k, side), round(intr + 12.0, 2), 500.0 * (i + 1), 1e4 + i, 14.0,
                             round(intr + 11.0, 2), round(intr + 13.0, 2), None, None, 0.0))   # options carry IV
        mins.append((t, FUT, c * 1.001, fut_vol, 1e5 + 10 * i, None, c, c + 1, None, None, fut_cvd))
        bars.append(("AAA", t, 1000.0, 1001.0, 999.0, 1000.5, 100.0))
    m = pd.DataFrame(mins, columns=["ts", "key", "ltp", "vol", "oi", "iv", "bid", "ask", "tbq", "tsq", "cvd"])
    if ntrd_vals is not None:
        m["ntrd"] = 0
        m.loc[m.key == FUT, "ntrd"] = list(ntrd_vals)
    m.to_parquet(rec / f"upstox_{DAY}_minutes.parquet", index=False)
    pd.DataFrame(bars, columns=["sym", "t", "o", "h", "l", "c", "v"]).to_parquet(rec / f"upstox_{DAY}_bars.parquet",
                                                                                index=False)
    cols = ["ts", "sym", "expiry", "spot", "strike", "side", "key", "ltp", "bid", "ask", "oi", "oi_chg", "vol", "iv", "delta"]
    if with_chains:
        T = O + 300                                                # 09:20: the day's first recorded chain
        for k in (24950, 25000, 25050):
            for side in ("CE", "PE"):
                intr = max(0.0, (25125.0 - k) if side == "CE" else (k - 25125.0))
                chains.append((T, "NIFTY", EXP, 25125.0, k, side, _opt_key(k, side), round(intr + 12.0, 2),
                               round(intr + 11.0, 2), round(intr + 13.0, 2), 1e4, 100.0, 1e3, 15.0, 0.5))
        pd.DataFrame(chains, columns=cols).to_parquet(rec / f"upstox_{DAY}_chains.parquet", index=False)
    else:
        pd.DataFrame([], columns=cols).to_parquet(rec / f"upstox_{DAY}_chains.parquet", index=False)
    return m


def test_a_replay_feeds_the_day_own_order_flow_not_the_synthetic_path(tmp_path):
    make_min_day(tmp_path)
    rec = RP.Recording(tmp_path, DAY.isoformat())
    assert rec.has_trades_col is False                   # the fixture predates the trade-count column
    got = rec.flow_at(O + 120, {FUT})                   # the clock entering 09:17: the completed minute 09:16
    assert len(got) == 1, got
    lab, buy, sell, n, approx = got[FUT]
    assert lab == O + 60 and n == 1 and approx           # the fallback: the minutes that traded, marked approximate
    # the split is exactly (dv +/- dc) / 2 of the two snapshots that bracket that minute
    idx = rec.m_by_key[FUT]
    vol = np.nan_to_num(rec.m_val[idx][:, rec._i_vol])
    cvd = np.nan_to_num(rec.m_val[idx][:, rec._i_cvd])
    j = int(np.searchsorted(rec.m_ts[idx], lab + 60, side="right")) - 1
    assert buy == (vol[j] - vol[j - 1] + cvd[j] - cvd[j - 1]) / 2
    assert sell == (vol[j] - vol[j - 1] - cvd[j] + cvd[j - 1]) / 2
    assert rec.flow_at(O + 120, {FUT}) == {}             # the cursor: a completed minute is fed at most once
    # and it lands in the state's per-minute flow without classifying a single tick
    st = ST.MarketState()
    st.feed_recorded_flow(FUT, lab, buy, sell, n, approx)
    assert st.inst(FUT).flow[-1] == [lab, buy, sell, n] and st.inst(FUT).flow_approx
    d = st.inst(FUT).as_dict()
    assert "ntrd" not in d and "flow_approx" not in d and "flow" not in d


def test_a_day_with_trade_counts_keeps_the_recording_own_count(tmp_path):
    make_min_day(tmp_path, ntrd_vals=[0, 2, 5, 9, 14, 20, 27, 35, 44, 54, 65, 77, 90, 104, 119])   # a rising cumulative counter
    rec = RP.Recording(tmp_path, DAY.isoformat())
    assert rec.has_trades_col and rec.m_ntrd is not None
    a = rec.flow_at(O + 120, {FUT})[FUT]            # the minute just completed: its own trade count
    b = rec.flow_at(O + 180, {FUT})[FUT]
    assert (a[3], b[3]) == (3, 4) and a[4] is False and b[4] is False    # the recording's own counts, not approximate
    # a step DOWN in the counter (an app restart reset the day) is an unknown minute: it feeds nothing, and the next
    # normal minute (whose count rises again) feeds that minute's own split.
    root2 = tmp_path / "reset"
    root2.mkdir()
    make_min_day(root2, ntrd_vals=[0, 2, 5, 9, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44])          # 9 -> 4 at j=4: the reset
    rec2 = RP.Recording(root2, DAY.isoformat())
    assert rec2.flow_at(O + 240, {FUT}) == {}          # the step-down minute (j=4: 9 -> 4): nothing is fed for it
    got = rec2.flow_at(O + 300, {FUT})[FUT]
    assert got[3] == 4 and got[4] is False             # the next minute (j=5: 4 -> 8) rises again: its own split is fed


def test_a_restart_reset_minute_is_not_fed_and_the_next_normal_minute_is(tmp_path):
    """3.77: the app's cvd / ntrd (and the cumulative volume) restart from 0 at an app restart - 15 Dec, 12:24. A
    one-minute buy / sell burst far larger than the minute's volume would come from that reset. So the reset minute is
    UNKNOWN (fed nothing) and only the next normal minute (the day's own split) is fed."""
    make_min_day(tmp_path,
                 vol_vals=[3000, 6000, 9000, 1200, 5000, 8000, 11000, 14000, 17000, 20000, 23000, 26000, 29000, 32000, 35000],
                 cvd_vals=[0, 100, 200, -800, 50, 200, 400, 600, 800, 1000, 1200, 1400, 1600, 1800, 2000],
                 ntrd_vals=[0, 5, 12, 2, 9, 18, 30, 44, 60, 78, 98, 120, 144, 170, 198])
    rec = RP.Recording(tmp_path, DAY.isoformat())
    # the reset lands at the 09:18 snapshot: the volume steps back (9000 -> 1200), cvd and the counter reset to ~0.
    assert rec.flow_at(O + 180, {FUT}) == {}            # the reset minute is unknown: nothing is fed for it
    got = rec.flow_at(O + 240, {FUT})[FUT]             # the 09:18 minute (5000 - 1200 = 3800 traded) is normal again
    lab, buy, sell, n, approx = got
    assert lab == O + 180 and approx is False
    assert (buy, sell, n) == (2325.0, 1475.0, 7)        # dv = 3800, dc = 850 (cvd reset near 0 then rose 50 - -800)
    assert buy + sell == 3800.0                          # always 0 <= buy, sell and buy + sell = the minute's volume


def test_a_chain_asked_before_the_first_recorded_snapshot_is_rebuilt_from_the_minute_quotes(tmp_path):
    make_min_day(tmp_path, with_chains=False)          # no recorded chain at all: every ask is a rebuild
    rec = RP.Recording(tmp_path, DAY.isoformat())
    rest = RP.RecordingREST(rec, RP.ReplayClock(DAY, 10), type("U", (), {"underlyings": {}})())
    rest.und = {IDX: "NIFTY"}
    t, rows = rec.chain("NIFTY", dt.date.fromisoformat(EXP), O + 20)       # 09:15:20: nothing recorded yet
    assert rows is not None and len(rows) == 6 and int(rows["rebuilt"].iloc[0]) == 1
    assert (rows["iv"].notna()).sum() == 6 and "spot" in rows and rows["spot"].iloc[0] > 0     # the early IV is in
    out = rest.option_chain(IDX, dt.date.fromisoformat(EXP))
    assert out and out[0]["strike_price"] and out[0]["underlying_spot_price"] > 0


def test_the_lab_fidelity_is_the_phase_1_matcher_with_a_flat_day_safe_bar(tmp_path):
    from lab import replaylab as RL
    live = [{"source": "upstox#five_conviction", "sym": "AAA", "dir": 1, "entry_ts": 1000.0, "net": 100.0},
            {"source": "upstox#five_conviction", "sym": "BBB", "dir": 1, "entry_ts": 2000.0, "net": -100.0},
            {"source": "upstox", "sym": "XXX", "dir": -1, "entry_ts": 3000.0, "net": -900.0}]    # the main account
    replay = [{"source": "replay#five_conviction", "sym": "AAA", "dir": 1, "entry_ts": 1050.0, "net": 100.0},
              {"source": "replay#five_conviction", "sym": "BBB", "dir": 1, "entry_ts": 2020.0, "net": -100.0},
              {"source": "replay#five_zones", "sym": "CCC", "dir": 1, "entry_ts": 2500.0, "net": 20.0}]
    f = RL.fidelity(live, replay)
    assert f["live_trades"] == 2 and f["replay_trades"] == 3, f            # the main account is excluded
    assert f["matched"] == 2 and f["both_ways_pct"] == 66.7, f
    assert f["five_accounts_live_net"] == 0 and f["pnl_gap"] == 20, f
    assert f["total_abs_pnl"] == 200 and f["pnl_gap_pct"] == 10.0, f       # a flat day (net 0) cannot break % of net
    assert f["pass"] is False, f                                           # 66.7 < 90
    # an entry more than 2 minutes apart, or the wrong direction, is not the same trade
    assert RL.fidelity(live, [replay[0]])["matched"] == 1
    assert RL.fidelity(live, [{"source": "replay#five_conviction", "sym": "AAA", "dir": 1, "entry_ts": 1001.0, "net": 0.0},
                              {"source": "replay#five_conviction", "sym": "BBB", "dir": -1, "entry_ts": 2000.0, "net": 0.0}])["matched"] == 1


def test_a_void_live_trade_matches_but_stays_out_of_the_money(tmp_path):
    """3.77 (Mandeep, 16 Dec: 3.76's badfill voids a frozen-quote fill live; the quote-age check starts 17 Dec, so a
    replay of 15/16 Dec still takes that fill and, in the replay, it is NOT void). The MATCH counts it (it happened
    live); the P&L gap leaves the void live trade and its matched replay twin out (the money the app counts)."""
    from lab import replaylab as RL
    live = [
        {"source": "upstox#five_conviction", "sym": "AAA", "dir": 1, "entry_ts": 1000.0, "net": 500.0, "status": "closed"},
        {"source": "upstox#five_conviction", "sym": "MPH", "dir": 1, "entry_ts": 2000.0, "net": 600.0, "status": "void"},  # the badfill void
    ]
    replay = [
        {"source": "replay#five_conviction", "sym": "AAA", "dir": 1, "entry_ts": 1010.0, "net": 500.0},
        {"source": "replay#five_conviction", "sym": "MPH", "dir": 1, "entry_ts": 2005.0, "net": 700.0},      # the twin: not void in the replay
    ]
    f = RL.fidelity(live, replay)
    assert f["void_live"] == 1, f
    assert f["matched"] == 2, f                                       # the void still counts for the match
    assert f["live_reproduced_pct"] == 100.0, f
    assert f["five_accounts_live_net"] == 500, f                     # the void live fill drops out of the money figure
    assert f["five_accounts_replay_net"] == 500, f                   # ... and its twin does too: the gap is what the app counts
    assert f["pnl_gap"] == 0 and f["pnl_gap_pct"] == 0.0, f
    assert f["total_abs_pnl"] == 500, f
    # a replay twin that does NOT match anything is still counted (only matched voids drop out)
    g = RL.fidelity(live, replay + [{"source": "replay#five_conviction", "sym": "ZZZ", "dir": 1, "entry_ts": 9000.0, "net": -100.0}])
    assert g["five_accounts_replay_net"] == 400 and g["pnl_gap"] == 100, g


def test_the_matcher_indexes_each_accounts_own_replay_list_not_the_days_global_one(tmp_path):
    """3.77: the match is done per account on that account's slice of the day's replay trades. The slice keeps the
    GLOBAL positions (the void-twin set needs them), so a day whose second account's trades sit AFTER the first's
    (the usual order) used to index its used[] / slice with the global position - an IndexError on a real day.
    One account, no crash; two accounts with a void in the second, no crash, the void twin left out of the money."""
    from lab import replaylab as RL
    replay = [
        {"source": "replay#five_conviction", "sym": "AAA", "dir": 1, "entry_ts": 1000.0, "net": 100.0},
        {"source": "replay#five_conviction", "sym": "BBB", "dir": 1, "entry_ts": 2000.0, "net": 50.0},
        {"source": "replay#five_conviction", "sym": "CCC", "dir": 1, "entry_ts": 5000.0, "net": 20.0},   # no live twin
        {"source": "replay#five_zones", "sym": "DDD", "dir": 1, "entry_ts": 3000.0, "net": -30.0},        # the 2nd account
        {"source": "replay#five_zones", "sym": "EEE", "dir": -1, "entry_ts": 4000.0, "net": 80.0},       # comes LATER in the list
    ]
    live = [
        {"source": "upstox#five_conviction", "sym": "AAA", "dir": 1, "entry_ts": 1000.0, "net": 100.0, "status": "closed"},
        {"source": "upstox#five_conviction", "sym": "BBB", "dir": 1, "entry_ts": 2000.0, "net": 50.0, "status": "closed"},
        {"source": "upstox#five_zones", "sym": "DDD", "dir": 1, "entry_ts": 3000.0, "net": -30.0, "status": "closed"},
        {"source": "upstox#five_zones", "sym": "EEE", "dir": -1, "entry_ts": 4000.0, "net": 80.0, "status": "void"},
    ]
    f = RL.fidelity(live, replay)                                    # the global-index bug: this raised before the fix
    assert f["matched"] == 4 and f["void_live"] == 1, f
    assert f["per_account"]["five_zones"] == {"live": 2, "replay": 2, "matched": 2}, f
    assert f["five_accounts_live_net"] == 120, f                     # the void live fill drops out of the money
    assert f["five_accounts_replay_net"] == 140, f                   # ... and its twin (EEE, the LAST replay trade)
    assert f["pnl_gap"] == 20 and f["total_abs_pnl"] == 180, f


def test_a_scoring_bug_never_loses_the_replayed_day(tmp_path, monkeypatch):
    """3.77: run_day takes tens of minutes to replay a day. A bug in the fidelity scoring must not lose it -
    the day is saved with its fidelity marked as an error, and the summary / the next redo skip it and re-score it.
    (This is exactly what the global-index bug did to 15 Dec's 01:23 replay: the day saved with no fidelity at all.)"""
    import subprocess
    from lab import replaylab as RL
    c = dict(RL.cfg())
    day = "2026-12-15"
    work = tmp_path / RL.DIR / "work" / day
    (work / "data").mkdir(parents=True, exist_ok=True)
    (work / f"{day}.json").write_text(json.dumps({"status": "done", "paper": [
        {"source": "replay#five_conviction", "sym": "AAA", "net": 100.0, "status": "closed"}]}))
    monkeypatch.setattr(RL, "prepare", lambda *a, **k: {"live_paper": [
        {"source": "upstox#five_conviction", "sym": "AAA", "dir": 1, "entry_ts": 1000.0, "net": 100.0, "status": "void"}]})

    class _P:
        def poll(self):
            return 0

        def terminate(self):
            pass

        def wait(self, *a):
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(RL.subprocess, "Popen", lambda *a, **k: _P())
    monkeypatch.setattr(RL, "trades_of", lambda *a, **k: ([], {"_all": {"trades": 1, "actual": 100}}))
    monkeypatch.setattr(RL, "day_pattern", lambda *a, **k: {"key": "big · up", "size": "big"})

    def _boom(*a, **k):
        raise IndexError("list index out of range")
    monkeypatch.setattr(RL, "fidelity", _boom)                     # the scoring step blows up
    out = RL.run_day(tmp_path, day, c)                              # ... but the day must still be saved
    assert out is not None and out["fidelity"] == {"error": "IndexError: list index out of range"}
    saved = json.loads((tmp_path / RL.DIR / f"{day}.json").read_text())
    assert saved["fidelity"]["error"].startswith("IndexError")
    assert saved.get("fidelity_tries") == 1                          # 3.78: the 1st failure: one retry is allowed
    assert RL._done_enough(saved, {"redo_before_version": "3.77"}) is False   # not 'done': the next redo re-scores it


def test_a_failing_fidelity_retries_once_then_counts_as_done(tmp_path, monkeypatch):
    """3.78: _done_enough used to treat every error-fidelity as not-done, so a day whose scoring keeps failing would
    be re-replayed every night (~49 min each). Now a day carries a fidelity_tries count: the 1st failure allows one
    retry; after the 2nd failure it counts as done, with the error shown on the day's file and the Replay Lab page."""
    import subprocess
    from lab import replaylab as RL
    c = dict(RL.cfg())
    day = "2026-12-15"

    def _mk_run():
        work = tmp_path / RL.DIR / "work" / day
        (work / "data").mkdir(parents=True, exist_ok=True)
        (work / f"{day}.json").write_text(json.dumps({"status": "done", "paper": [
            {"source": "replay#five_conviction", "sym": "AAA", "net": 100.0, "status": "closed"}]}))
        monkeypatch.setattr(RL, "prepare", lambda *a, **k: {"live_paper": [
            {"source": "upstox#five_conviction", "sym": "AAA", "dir": 1, "entry_ts": 1000.0, "net": 100.0, "status": "void"}]})

        class _P:
            def poll(self):
                return 0
            def terminate(self):
                pass
            def wait(self, *a):
                return 0
            def kill(self):
                pass
        monkeypatch.setattr(RL.subprocess, "Popen", lambda *a, **k: _P())
        monkeypatch.setattr(RL, "trades_of", lambda *a, **k: ([], {"_all": {"trades": 1, "actual": 100}}))
        monkeypatch.setattr(RL, "day_pattern", lambda *a, **k: {"key": "big · up", "size": "big"})

        def _boom(*a, **k):
            raise IndexError("list index out of range")
        monkeypatch.setattr(RL, "fidelity", _boom)                  # the scoring step blows up, every time

    # 1st failure: the day file gets fidelity_tries 1 and is not done
    _mk_run()
    o1 = RL.run_day(tmp_path, day, c)
    assert o1["fidelity"]["error"].startswith("IndexError") and o1["fidelity_tries"] == 1
    s1 = json.loads((tmp_path / RL.DIR / f"{day}.json").read_text())
    assert s1["fidelity_tries"] == 1 and RL._done_enough(s1, {"redo_before_version": "3.77"}) is False
    # 2nd failure: the day file gets fidelity_tries 2 and NOW counts as done
    _mk_run()
    o2 = RL.run_day(tmp_path, day, c)
    assert o2["fidelity_tries"] == 2
    s2 = json.loads((tmp_path / RL.DIR / f"{day}.json").read_text())
    assert s2["fidelity_tries"] == 2 and s2["fidelity"]["error"].startswith("IndexError")
    assert RL._done_enough(s2, {"redo_before_version": "3.77"}) is True    # done: not re-replayed every night



def test_a_day_replayed_by_an_older_version_is_replayed_again(tmp_path):
    """3.77: an old saved result (3.70 / 3.73, no fidelity key) is not 'done' - the day is replayed again, and the
    stale file is MOVED to data/replay_lab/before_3.77/ first (kept, never deleted)."""
    from lab import replaylab as RL
    c = {"redo_before_version": "3.77"}
    assert RL._done_enough({"trades": [], "version": "3.73"}, c) is False            # 3.73 < 3.77
    assert RL._done_enough({"trades": [], "fidelity": {}, "version": "3.77"}, c) is True
    assert RL._done_enough({"trades": []}, c) is False                              # no fidelity key (3.70 era)
    assert RL._done_enough({"trades": [], "fidelity": {}, "version": "3.78"}, c) is True    # dotted, as numbers
    # the stash: run_day's first step moves a stale result out of the way
    rl = tmp_path / "replay_lab"
    rl.mkdir()
    (rl / "2026-12-11.json").write_text('{"day": "2026-12-11", "version": "3.70", "trades": []}')
    (rl / "2026-11-27.json").write_text('{"day": "2026-11-27", "version": "3.78", "fidelity": {}, "trades": []}')
    RL._stash_old_result(tmp_path, "2026-12-11", c)
    kept = rl / "before_3.77" / "2026-12-11.json"
    assert kept.exists() and not (rl / "2026-12-11.json").exists()                  # moved, not deleted
    RL._stash_old_result(tmp_path, "2026-11-27", c)
    assert (rl / "2026-11-27.json").exists() and not (rl / "before_3.77" / "2026-11-27.json").exists()  # current stays


def test_build_summary_tolerates_days_without_a_fidelity_key(tmp_path):
    """3.77: a day replayed before the fidelity key existed (3.70) has fidelity None; a current one (3.77) has it.
    build_summary must not crash on the None - it aggregates the fidelity so far over the days that HAVE one, and
    leaves the old day's row with a None fidelity."""
    from lab import replaylab as RL
    rl = tmp_path / RL.DIR
    rl.mkdir()
    day370 = {"day": "2026-12-10", "version": "3.70", "unseen": True, "pattern": {"key": "big · up", "size": "big"},
              "alerts": 5, "accounts": {}, "branches": {"_all": {"trades": 2, "actual": -100, "all_trail": 300}},
              "trades": []}                                          # a 3.70 file: no "fidelity" key at all
    day377 = {"day": "2026-12-11", "version": "3.77", "unseen": True, "pattern": {"key": "big · up", "size": "big"},
              "alerts": 6, "accounts": {}, "branches": {"_all": {"trades": 3, "actual": 50, "all_trail": 150}},
              "trades": [],
              "fidelity": {"live_trades": 2, "replay_trades": 2, "matched": 2, "void_live": 0,
                           "live_reproduced_pct": 100.0, "replay_were_live_pct": 100.0, "both_ways_pct": 100.0,
                           "five_accounts_live_net": 0, "five_accounts_replay_net": 0, "pnl_gap": 0, "pnl_gap_pct": 0.0,
                           "total_abs_pnl": 0, "min_match_pct": 90, "max_gap_pct": 15, "pass": True, "per_account": {}}}
    (rl / "2026-12-10.json").write_text(json.dumps(day370))
    (rl / "2026-12-11.json").write_text(json.dumps(day377))
    s = RL.build_summary(tmp_path)                                     # the 3.70 day's fidelity is None: must not crash
    assert s["fidelity"]["days"] == 1 and s["fidelity"]["pass_days"] == 1   # only the day that HAS a fidelity
    rows = {r["day"]: r for r in s["rows"]}
    assert rows["2026-12-10"]["fidelity"] is None and rows["2026-12-11"]["fidelity"]["live_trades"] == 2


def test_scan_skips_unknown_flow_and_uses_early_chain_before_subscription(tmp_path):
    from types import SimpleNamespace
    m = make_min_day(tmp_path)
    key = _opt_key(25000, "CE")
    missing = ((m.key == FUT) & (m.ts == O+60)) | ((m.key == key) & (m.ts < O+360))
    m[~missing].to_parquet(tmp_path / "recordings" / f"upstox_{DAY}_minutes.parquet", index=False)
    rec = RP.Recording(tmp_path, DAY.isoformat(), scan_replay=True)
    assert rec.flow_at(O+120, {FUT}) == {}
    assert rec.flow_at(O+180, {FUT})[FUT][0] == O+120
    feed = RP.ScanFeed(rec, RP.ReplayClock(DAY, 30), SimpleNamespace(underlyings={}), lambda ticks: None)
    feed.subscribe([key], "full")
    assert not feed.ticks(O, O+299)
    assert [t["ltp"] for t in feed.ticks(O+299, O+300)] == [rec.row_at(key, O+300)["ltp"]]
    assert len(feed.ticks(O+300, O+360)) == 1
