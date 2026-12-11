"""3.55 (Mandeep, 11 Dec 2026 09:06: "time error new day 11dec but showing 10 dec"): before 09:15 the chart stream has
no forming candle, and every pre-open price was written into the last candle on screen, yesterday's 15:25 bar.
chPriceBar decides what a bare price does: nothing on intraday charts, a move only within the candle's own day /
week / month, a new daily candle from 09:15."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

JS = (Path(__file__).resolve().parents[1] / "webapp" / "static" / "live.js").read_text()
IST = 19800


def _helpers() -> str:
    start = JS.index("const CH_LONG_TFS = [")
    end = JS.index("function chStreamStop() {")
    return JS[start:end]


def _run(cases: list) -> list:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    src = _helpers() + "\nconst cases = " + json.dumps(cases) + ";\n" + \
        "console.log(JSON.stringify(cases.map(c => chPriceBar(c.last, c.p, c.tt, c.tf))));\n"
    out = subprocess.run([node, "-e", src], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _ist(y, mo, d, h, mi):        # a chart time: IST written as UTC seconds
    import calendar
    return calendar.timegm((y, mo, d, h, mi, 0))


def _utc(y, mo, d, h, mi):        # a real exchange time (UTC seconds) of an IST clock time
    return _ist(y, mo, d, h, mi) - IST


BAR_10DEC_1525 = {"time": _ist(2026, 12, 10, 15, 25), "open": 25729.3, "high": 25737.7, "low": 25720.0, "close": 25729.0}
DAY_10DEC = {"time": _ist(2026, 12, 10, 9, 15), "open": 25800.0, "high": 25850.0, "low": 25700.0, "close": 25729.0}


def test_preopen_price_never_touches_yesterdays_intraday_candle():
    r = _run([{"last": BAR_10DEC_1525, "p": 25596.9, "tt": _utc(2026, 12, 11, 9, 6), "tf": tf}
              for tf in ("1m", "5m", "15m", "1H", "5s")])
    assert all(x["act"] == "none" for x in r)


def test_daily_candle_moves_only_with_its_own_day():
    r = _run([
        {"last": DAY_10DEC, "p": 25740.0, "tt": _utc(2026, 12, 10, 15, 20), "tf": "1D"},   # same day: moves
        {"last": DAY_10DEC, "p": 25596.9, "tt": _utc(2026, 12, 11, 9, 6), "tf": "1D"},    # next day, pre-open: nothing
        {"last": DAY_10DEC, "p": 25610.0, "tt": _utc(2026, 12, 11, 9, 16), "tf": "1D"},   # next day after 09:15: new candle
    ])
    assert r[0]["act"] == "move" and r[0]["bar"]["close"] == 25740.0 and r[0]["bar"]["high"] == 25850.0
    assert r[1]["act"] == "none"
    assert r[2]["act"] == "new" and r[2]["bar"]["time"] == _ist(2026, 12, 11, 9, 15)
    assert r[2]["bar"]["open"] == r[2]["bar"]["close"] == 25610.0


def test_week_and_month_candles():
    wk = {"time": _ist(2026, 12, 7, 9, 15), "open": 1, "high": 2, "low": 0.5, "close": 1.5}       # Monday 7 Dec
    mo = {"time": _ist(2026, 12, 1, 9, 15), "open": 1, "high": 2, "low": 0.5, "close": 1.5}
    r = _run([
        {"last": wk, "p": 3.0, "tt": _utc(2026, 12, 11, 10, 0), "tf": "1W"},     # Friday of the same week: moves
        {"last": wk, "p": 3.0, "tt": _utc(2026, 12, 14, 10, 0), "tf": "1W"},     # next Monday: not this candle
        {"last": mo, "p": 3.0, "tt": _utc(2026, 12, 31, 10, 0), "tf": "1M"},
        {"last": mo, "p": 3.0, "tt": _utc(2027, 1, 1, 10, 0), "tf": "1M"},
        {"last": {**DAY_10DEC, "time": "2026-12-10"}, "p": 25740.0, "tt": _utc(2026, 12, 10, 15, 0), "tf": "1D"},   # string time
    ])
    assert [x["act"] for x in r] == ["move", "none", "move", "none", "move"]
    assert r[0]["bar"]["high"] == 3.0


def test_the_stream_uses_the_rule():
    on = JS[JS.index("function chStream() {"):JS.index("/* ---------------- page: Live */")]
    assert "const r = chPriceBar(lastBar, d.p, d.tt || Date.now() / 1000, CH.tf);" in on
    assert not re.search(r"else if \(d\.p\) \{[^}]*const c = \{ \.\.\.lastBar, close: d\.p", on)   # the old blind move is gone
