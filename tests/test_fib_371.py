"""3.71 Fibonacci golden pocket (Mandeep's PDF, 14 Dec 2026): the swing's length and size next to the retracement
(lab/tfacts.py ind_fib), and the strategy file rules/strategy_files/fibonacci_golden_pocket.json."""
import json
from pathlib import Path

import numpy as np

from lab import packs as P, tfacts as T

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "rules" / "strategy_files" / "fibonacci_golden_pocket.json"


def _old_fib(o, h, l, c):
    """ind_fib as it was before 3.71 (fib_up / fib_dn must not move)."""
    sh, sl, shi, sli = T._swings(h, l, 3)
    m = len(c)
    fu, fd = np.full(m, np.nan), np.full(m, np.nan)
    his, los = [], []
    for t in range(m):
        if shi[t] >= 0 and (not his or his[-1][0] != shi[t]):
            his.append((int(shi[t]), sh[t]))
        if sli[t] >= 0 and (not los or los[-1][0] != sli[t]):
            los.append((int(sli[t]), sl[t]))
        if his and los:
            ih, H = his[-1]
            before = [v for i, v in los if i < ih]
            if before and H > before[-1]:
                fu[t] = (H - c[t]) / (H - before[-1])
            il, L = los[-1]
            before = [v for i, v in his if i < il]
            if before and before[-1] > L:
                fd[t] = (c[t] - L) / (before[-1] - L)
    return fu, fd


def _walk(n=400, seed=3):
    rng = np.random.default_rng(seed)
    c = 100 + np.cumsum(rng.normal(0, 1, n))
    h, l = c + rng.random(n), c - rng.random(n)
    return c.copy(), h, l, c


def test_retracement_does_not_move():
    for seed in (1, 2, 3):
        o, h, l, c = _walk(seed=seed)
        new = T.ind_fib(o, h, l, c)
        fu, fd = _old_fib(o, h, l, c)
        assert np.array_equal(np.isnan(new["fib_up"]), np.isnan(fu)) and np.allclose(new["fib_up"], fu, equal_nan=True)
        assert np.allclose(new["fib_dn"], fd, equal_nan=True)


def test_a_known_swing_has_its_length_and_size():
    c = np.r_[np.linspace(110, 100, 10), np.linspace(100, 120, 11)[1:], np.linspace(120, 112, 9)[1:]]
    h, l = c + 0.2, c - 0.2
    f = T.ind_fib(c, h, l, c)
    i = len(c) - 1                                  # the swing high (bar 19) is confirmed 3 bars later
    assert f["fib_up_len"][i] == 10                 # swing low at bar 9, swing high at bar 19
    atr = T._atr(h, l, c)
    assert abs(f["fib_up_size"][i] - (120.2 - 99.8) / atr[19]) < 1e-9
    assert abs(f["fib_up"][i] - (120.2 - c[i]) / (120.2 - 99.8)) < 1e-9


def test_no_peek_at_later_bars():
    o, h, l, c = _walk(n=300, seed=7)
    full = T.ind_fib(o, h, l, c)
    for cut in (120, 200, 260):
        part = T.ind_fib(o[:cut], h[:cut], l[:cut], c[:cut])
        for k in ("fib_up_len", "fib_up_size", "fib_dn_len", "fib_dn_size"):
            assert np.allclose(part[k], full[k][:cut], equal_nan=True), (k, cut)


def test_the_new_facts_are_in_the_lab_and_live():
    from lab import factory as F
    tf = json.loads((ROOT / "rules" / "tf_facts.json").read_text())["tfs"]
    for t in ("5m", "30m"):
        assert {"fib_up_len", "fib_up_size", "fib_dn_len", "fib_dn_size"} <= set(tf[t]["fib"])
        for k in ("fib_up_len", "fib_up_size", "fib_dn_len", "fib_dn_size"):
            assert f"{k}_{t}" in F.FEATURES


def test_the_strategy_file_loads_whole_with_its_controls():
    r = P.check(FILE.read_bytes())
    assert not r.get("fatal") and not r.get("problems")
    st = r["strategies"]
    assert len(st) == 10 and all(s["status"] == "ok" for s in st)
    names = [s["name"] for s in st]
    assert sum("(control)" in n for n in names) == 4 and sum(n.endswith("(call)") for n in names) == 5
    raw = json.loads(FILE.read_text())
    assert raw["id"] == "fibonacci_golden_pocket" and raw["cannot_test"]
    for s in raw["strategies"]:
        facts = {c[0] for c in s["conds"]} | {c[0] for c in (s.get("then") or {}).get("conds", [])}
        side = "up" if s["dir"] == 1 else "dn"
        assert any(f.startswith(f"fib_{side}_") for f in facts)            # calls on up swings, puts on down swings
        assert any(f.startswith(f"fib_{side}_len_") for f in facts) and any(f.startswith(f"fib_{side}_size_") for f in facts)
        if s.get("then"):
            ch = [c for c in s["then"]["conds"] if c[0] == "smc_choch"][0]
            assert (ch[1], ch[2] > 0) == ((">", True) if s["dir"] == 1 else ("<", False))
