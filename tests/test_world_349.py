"""3.49 (11 Dec 2026): world markets checked for 2026 changes. NYSE holidays and early closes are dated data (cards say
Holiday / Closed instead of 'No update'); the 23/5 US overnight session, KRX's after-market, Xetra's retail hours, LSE 24,
HKEX's discussion paper and CME's 24/7 contracts are noted where the data source does not show them."""
import datetime as dt
from pathlib import Path

from live import marketclock as M

U = dt.timezone.utc
ROOT = Path(__file__).resolve().parents[1]


def _st(key, iso):
    return M.state(key, dt.datetime.fromisoformat(iso).replace(tzinfo=U))


def test_nyse_holidays_and_early_closes():
    assert _st("^GSPC", "2026-12-25T15:00")["label"] == "Holiday"          # Christmas
    assert _st("^GSPC", "2027-03-26T15:00")["label"] == "Holiday"          # Good Friday 2027
    assert _st("INFY", "2027-07-05T15:00")["label"] == "Holiday"           # Independence Day observed
    assert _st("^VIX", "2026-12-25T15:00")["label"] == "Holiday"
    assert _st("^GSPC", "2026-12-24T17:30")["open"] is True                # 12:30 ET on the early-close day
    assert _st("^GSPC", "2026-12-24T18:30")["open"] is False               # 13:30 ET: closed early at 13:00
    assert _st("^GSPC", "2026-12-23T18:30")["open"] is True                # a normal day
    assert _st("ES=F", "2026-12-24T18:30")["open"] is True                 # futures keep their own hours


def test_notes_where_the_data_does_not_show_a_change():
    s = M.cfg()["sessions"]
    assert "overnight" in s["US"]["note"] and s["US"]["open"] == "09:30" and s["US"]["close"] == "16:00"
    assert "after-market" in s["KOREA"]["note"] and s["KOREA"]["close"] == "15:30"
    assert "22:00" in s["XETRA"]["note"] and s["XETRA"]["close"] == "17:30"
    for k in ("LONDON", "HONGKONG", "CME"):
        assert s[k].get("note"), k
    assert s["GIFT"]["since"][0]["open"] == "05:15"


def test_world_hours_self_check_and_the_adr_label():
    from live import selfcheck
    c = {x["id"]: x for x in selfcheck.runtime_checks(None, "data", {})}
    assert c["world_hours"]["ok"] is True, c["world_hours"]
    assert "ADR at its last US session" in (ROOT / "webapp" / "static" / "live.js").read_text()
