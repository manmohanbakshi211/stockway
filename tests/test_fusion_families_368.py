"""3.68: the Fusion Lab's new fact families (d_ day reads, g_ Greek check, f_ footprint), each known at the signal's
own minute, appended after the older families' atom cut."""
import datetime as dt
import json
import sqlite3

import pytest

from lab import fusionlab as FL
from live import session as S

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DAY = "2026-12-14"


def _ts(h, m):
    return dt.datetime.combine(dt.date.fromisoformat(DAY), dt.time(h, m), IST).timestamp()


def _reads(tmp_path, monkeypatch):
    of = tmp_path / "open_facts"
    of.mkdir()
    from live import openfacts as OF
    for d in ("2026-12-09", "2026-12-10", "2026-12-11"):
        (of / f"upstox_{d}.json").write_text(json.dumps({"syms": {"S1": {"r15": 0.5, "rest": 1.0}}, "v": OF.DAY_V}))
    (of / f"upstox_{DAY}.json").write_text(json.dumps({"syms": {"S1": {"r15": 1.0, "rest": 2.0, "gap": 0.8}}, "vix": 16.0,
                                                       "v": OF.DAY_V}))
    (tmp_path / "doors").mkdir()
    (tmp_path / "doors" / f"upstox_{DAY}.json").write_text(json.dumps([{"sym": "S1", "door": "gap_up", "read": "trend", "dir": 1}]))
    (tmp_path / "regime").mkdir()
    (tmp_path / "regime" / f"upstox_{DAY}.json").write_text(json.dumps([{"sym": "S1", "windows": [[_ts(10, 15), "trending", -1]]}]))
    from live import effort as EF
    monkeypatch.setattr(EF, "candle_deltas", lambda dd, day, c=None: {"S1": [(_ts(9, 40), 5000.0), (_ts(10, 20), -800.0)]})


def test_day_reads_only_what_was_known_at_the_minute(tmp_path, monkeypatch):
    _reads(tmp_path, monkeypatch)
    at = FL.day_read_facts(tmp_path, DAY, "upstox")
    early = at("S1", _ts(9, 20), 1)                         # before the first 15 minutes end and before 09:45
    assert early["d_gap_al"] == 0.8 and early["d_early_gap"] == 1 and early["d_vix16"] == 1.0
    assert "d_open_size" not in early and "d_door_al" not in early and "d_regime_al" not in early and "f_delta_al" not in early
    mid = at("S1", _ts(9, 50), 1)
    assert mid["d_open_size"] == 2.0 and mid["d_door_al"] == 1 and mid["d_early_gap"] == 0 and mid["f_delta_al"] == 1
    late = at("S1", _ts(10, 30), 1)                         # the 10:15 window trended down: against an up signal
    assert late["d_regime_al"] == -1 and late["d_regime_dead"] == 0 and late["f_delta_al"] == -1
    assert at("S1", _ts(10, 30), -1)["d_gap_al"] == -0.8 and at("S1", _ts(10, 30), -1)["d_regime_al"] == 1
    assert at("S9", _ts(10, 30), 1).get("d_vix16") == 1.0 and "d_gap_al" not in at("S9", _ts(10, 30), 1)


def test_greek_facts_from_the_signals_own_facts():
    t = _ts(10, 0)
    g = FL.greek_facts({"dte": 0, "iv_hv": 1.3, "iv_chg15": -0.7, "spot": 100.0, "iv": 30.0, "opt_px": 2.0}, DAY, t, 1)
    assert g["g_pass"] == 0 and g["g_expiry"] == 1 and g["g_iv_dear"] == 1 and g["g_iv_falling"] == 1 and g["g_theta_pct"] > 10
    ok = FL.greek_facts({"dte": 9, "iv_hv": 0.9, "iv_chg15": 0.1}, DAY, t, -1)
    assert ok == {"g_pass": 1, "g_expiry": 0, "g_iv_dear": 0, "g_iv_falling": 0}
    assert FL.greek_facts({"noise": 1.0}, DAY, t, 1) == {}


def test_late_families_never_push_older_atoms_out():
    c = {**FL.cfg(), "min_support": 2, "max_atoms": 4, "late_atoms": 3}
    facts = [{"a_x": float(i), "m_y": float(i % 3), "g_pass": float(i % 2), "d_gap_al": float(i) - 2} for i in range(8)]
    kinds = [[] for _ in facts]
    A = FL.atoms(facts, kinds, c)
    old = [a for a in A if not a.get("fact", "").startswith(FL.LATE_FAMILIES)]
    base = FL.atoms([{k: v for k, v in f.items() if not k.startswith(FL.LATE_FAMILIES)} for f in facts], kinds, c)
    assert old == base and len(old) == 4                       # exactly the older atoms, cut as before
    late = [a for a in A if a.get("fact", "").startswith(FL.LATE_FAMILIES)]
    assert 1 <= len(late) <= 3
    assert not FL.live_ready({"all": [late[0]]}) and FL.live_ready({"all": [old[0]]})


def test_full_run_carries_the_new_families(tmp_path, monkeypatch):
    from tests.test_fusionlab_335 import DAYS, _world
    _world(tmp_path, monkeypatch)
    con = sqlite3.connect(tmp_path / "bench.db")
    for sig, ctx in con.execute("SELECT sig, ctx FROM bench_signals").fetchall():
        d = json.loads(ctx)
        d.update({"dte": 0 if sig.endswith(("1", "3")) else 8, "iv_hv": 1.2 if sig.endswith("5") else 0.9, "iv_chg15": 0.0})
        con.execute("UPDATE bench_signals SET ctx=? WHERE sig=?", (json.dumps(d), sig))
    con.commit()
    con.close()
    c = FL.cfg()
    c.update(min_days=8, min_support=10, min_train_trades=10, min_train_days=3, pair_atoms=10, top_k=10)
    res = FL.run(tmp_path, log=lambda m: None, c=c)
    assert res["ok"] and res["families"].get("Greek check (g_)", 0) >= 1   # d_ needs recorded bars (unit test above)
