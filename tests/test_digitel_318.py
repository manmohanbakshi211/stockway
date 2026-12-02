"""3.18 gun pieces from the "Digitel Indicator" folder (lab/tfacts.py ind_rf / ind_ssl / ind_vel / ind_lsw) and the
strategy file that tests them (rules/strategy_files/digitel_indicators.json). No look-ahead and live = Lab for these
facts are checked with every other timeframe fact in tests/test_tfacts.py."""
import json
from pathlib import Path

import numpy as np

from lab import factory as F, packs as P, tfacts as T

FILE = Path(__file__).resolve().parents[1] / "rules" / "strategy_files" / "digitel_indicators.json"


def _ohlc(c, wick=0.5):
    c = np.asarray(c, float)
    o = np.r_[c[0], c[:-1]]
    return o, np.maximum(o, c) + wick, np.minimum(o, c) - wick, c


def test_range_filter_flat_in_chop_then_flips_once_with_the_trend():
    rng = np.random.default_rng(1)
    flat = 100 + rng.normal(0, 0.05, 200)                    # tiny moves: the filter line sits still
    down = flat[-1] - np.arange(1, 81) * 0.6
    up = down[-1] + np.arange(1, 121) * 0.6
    f = T.ind_rf(*_ohlc(np.r_[flat, down, up]))
    assert f["rf_flat"][150:200].max() >= 10                 # chop: the line has not moved for many candles
    assert (f["rf_dir"][250:280] == -1).all() and (f["rf_dir"][-30:] == 1).all()
    ups = np.nonzero(f["rf_x"][280:] == 1)[0]
    assert len(ups) == 1 and f["rf_flat"][-1] == 0           # one buy flip in the rally; the line keeps moving


def test_ssl_hybrid_follows_a_trend_and_marks_the_baseline_channel():
    c = np.r_[np.full(80, 100.0), 100 + np.arange(1, 121) * 0.5]
    f = T.ind_ssl(*_ohlc(c, wick=0.2))
    assert np.isnan(f["ssl_base"][:60]).all()                # HMA 60 needs 60 + sqrt(60) candles
    assert (f["ssl_dir"][-20:] == 1).all() and (f["ssl_base"][-20:] > 0.2).all() and (f["ssl_ch"][-20:] == 0).all()
    assert f["ssl_ch"][75] == 1                              # flat stretch: price sits on the baseline
    hma = T._hma(np.arange(100, dtype=float), 16)            # Hull MA of a line: lag (16-1)/3 cut to 2/3 of a candle
    assert abs(hma[-1] - (99 - 2 / 3)) < 1e-9


def test_momentum_burst_has_a_cooldown():
    rng = np.random.default_rng(3)
    c = 100 + np.cumsum(rng.normal(0, 1.0, 3000))
    o = np.r_[c[0], c[:-1]] + rng.normal(0, 0.3, 3000)
    h, l = np.maximum(o, c) + rng.random(3000), np.minimum(o, c) - rng.random(3000)
    v = T.ind_vel(o, h, l, c)["vel_burst"]
    i = np.nonzero(v)[0]
    assert len(i) > 20 and (np.diff(i) > 5).all()


def test_liquidity_sweep_then_a_deeper_one_is_a_sequence():
    # a swing low at 95, a wick to 94 that closes back at 96, a green candle; then a deeper sweep of the next swing low
    c = [100, 99, 98, 97, 96, 95, 96, 97, 98, 99, 100, 101, 102, 100, 99, 96, 97, 98, 99, 100, 101,
         99, 98, 97, 96, 95.5, 96, 97, 98, 99, 100, 100.5, 100, 99.5, 99, 98.5, 97, 98, 99, 100]
    o, h, l, c = _ohlc(c, wick=0.1)
    l = l.copy()
    l[15] = 94.0                                             # sweep of the swing low at 95 (bar 5)
    l[36] = 93.0                                             # deeper sweep of the swing low at 95.4 (bar 25)
    f = T.ind_lsw(o, h, l, c, piv=3, major=10, window=50)
    assert f["lsw"][16] == 1 and f["lsw_seq"][16] == 1 and f["lsw_major"][16] == 1
    assert f["lsw"][37] == 1 and f["lsw_seq"][37] == 2
    assert (f["lsw"][:16] == 0).all() and np.count_nonzero(f["lsw"]) == 2     # nothing else, nothing early


def test_strategy_file_loads_with_known_facts_only():
    raw = FILE.read_bytes()
    r = P.check(raw, each=False)
    assert r["fatal"] is None and not r["problems"] and len(r["rules"]) == 52 and len(r["cannot_test"]) == 3
    d = json.loads(raw)
    used = {c[0] for s in d["strategies"] for c in s["conds"]}
    assert used <= set(F.FEATURES)
    assert {"rf_x_5m", "ssl_x_5m", "vel_burst_5m", "lsw_seq_5m", "rf_flat_5m", "rf_x_15m"} <= used
    assert not any(k in json.dumps(d).lower() for k in ("order_id", "place_order", "broker", "transaction_type"))
