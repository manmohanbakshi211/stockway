"""3.65 placement (claude/fit_audit_1213.md items 3, 6, 7): VIX/16 and gap fill on the Live / Moves pages, the Greek
check on alert cards and Alert quality, the Activity registry, the old-history wording."""
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace

from live import activity as A, openfacts as OF

ROOT = Path(__file__).resolve().parents[1]


def test_vix_today_from_the_live_feed(tmp_path):
    (tmp_path / "open_facts.json").write_text(json.dumps({"vix": {"days": 9, "inside_pct": 66.7, "ratio_median": 1.01,
                                                                  "rows": [{"day": "2026-12-11"}]}}))
    st = {"NSE_INDEX|India VIX": SimpleNamespace(ltp=16.0)}
    e = SimpleNamespace(state=SimpleNamespace(get=st.get), metrics={"NIFTY": {"cp": 26000.0}}, data_dir=tmp_path)
    v = OF.vix_today(e)
    assert v["implied_pts"] == 260 and v["implied_pct"] == 1.0 and v["lo"] == 25740 and v["hi"] == 26260
    assert v["record"]["inside_pct"] == 66.7 and v["rows"][0]["day"] == "2026-12-11"
    e2 = SimpleNamespace(state=None, metrics={}, data_dir=tmp_path)
    assert "implied_pts" not in OF.vix_today(e2) and OF.vix_today(e2)["record"]["days"] == 9


def test_activity_lists_the_after_close_builds(tmp_path):
    for k in ("excursion", "strict", "exit_shadow", "doors", "regime", "effort", "open_facts", "greek_check", "closes"):
        assert k in A.AFTER, k
    (tmp_path / "exit_shadow.json").write_text(json.dumps({"made": time.time() - 600, "total": {"trades": 50, "actual": -42421}}))
    row = A._job(SimpleNamespace(data_dir=tmp_path), "exit_shadow")
    assert row["state"] == "ok" and row["page"] == "paper" and "50 trades" in (row["num"] or "")
    assert A._ago("2026-12-13T06:00:00+05:30")


def test_pages_carry_the_moved_pieces():
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    assert "✓ Greeks" in js and "${gChip}" in js                                   # alert card
    assert "${vix16Line(d.vix16)}" in js and "${vix16Line(v.vix16)}${vix16Table(v.vix16)}" in js
    assert "gapFillTable(v.gapfill, v.fill_within)" in js and "${greekSection(d.greek)}" in js
    xs = js[js.index("function exitShadow"):js.index("function gapFillTable")]
    assert "greekSect" not in xs and "vixSect" not in xs and "gapSect" not in xs   # off the Paper card
    api = (ROOT / "webapp" / "live_api.py").read_text()
    assert '"vix16": vx, "gapfill": gf' in api and '"greek": _greek(e)' in api


def test_no_page_promises_years_of_new_research():
    for f in ("live.js", "app.js"):
        s = (ROOT / "webapp" / "static" / f).read_text()
        assert not re.search(r"Test strategies on years|10 years of daily prices|Train the radar on 10 years|tests trading rules on years", s)
