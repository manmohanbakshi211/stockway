"""3.13.1: the 29 Nov claim study (tools/claims_1129.py) is read-only research; its helpers give the right numbers."""
import importlib.util
import math
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("claims_1129", ROOT / "tools" / "claims_1129.py")
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


def test_priced_move_one_day_is_iv_over_sqrt252():
    assert C.priced_move(20000, 16, 375) == pytest.approx(20000 * 0.16 / math.sqrt(252))
    assert C.priced_move(20000, 16, 375 / 4) == pytest.approx(C.priced_move(20000, 16, 375) / 2)
    assert C.priced_move(20000, 16, 0) == 0


def test_value_area_holds_70pct_around_the_poc():
    # volume piled at 100-101, thin tails: POC in the pile, the value area hugs it
    h = np.array([101.0, 101.0, 101.0, 105.0, 97.0])
    l = np.array([100.0, 100.0, 100.0, 104.0, 96.0])
    v = np.array([1000.0, 1000.0, 1000.0, 50.0, 50.0])
    prof, poc, lo, hi = C.value_area(h, l, v, 0.5, 96.0)
    assert prof.sum() == pytest.approx(v.sum())
    assert 96.0 + poc * 0.5 in (100.0, 100.5, 101.0)
    assert prof[lo:hi + 1].sum() >= 0.7 * prof.sum()
    assert 96.0 + lo * 0.5 >= 99.5 and 96.0 + (hi + 1) * 0.5 <= 102.0


def test_auc_perfect_random_and_reversed():
    y = pd.Series([False, False, True, True])
    assert C.auc(pd.Series([1, 2, 3, 4]), y) == 1.0
    assert C.auc(pd.Series([4, 3, 2, 1]), y) == 0.0
    assert C.auc(pd.Series([1, 1, 1, 1]), y) == 0.5


def test_buckets():
    b = C.bucket(pd.Series([0.2, 0.7, 1.2, 3.0]))
    assert list(b.astype(str)) == ["<0.5x", "0.5-1x", "1-1.5x", ">1.5x"]


def test_live_db_is_opened_read_only(tmp_path):
    db = sqlite3.connect(tmp_path / "live.db")
    db.execute("CREATE TABLE alerts (id INTEGER)")
    db.commit()
    db.close()
    ro = C.ro_db(tmp_path)
    assert ro.execute("SELECT count(*) FROM alerts").fetchone() == (0,)
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("INSERT INTO alerts VALUES (1)")


def test_cli_rejects_unknown_study(capsys):
    assert C.main(["/nowhere", "magic"]) == 2
    assert "unknown study" in capsys.readouterr().out
    assert C.main(["--help"]) == 0


def test_no_broker_or_order_calls_in_the_study():
    src = (ROOT / "tools" / "claims_1129.py").read_text()
    for bad in ("place_order", "modify_order", "cancel_order", "requests.post", "upstox_token", "dhan_"):
        assert bad not in src
