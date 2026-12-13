"""3.67 Day read and the menu regroup (claude/fit_audit_1213.md items 4-5)."""
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

from live import openfacts as OF, session as S

ROOT = Path(__file__).resolve().parents[1]
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _engine(tmp_path, now, bars):
    return SimpleNamespace(clock=SimpleNamespace(now=lambda: now), data_dir=tmp_path, source="upstox",
                           charts=SimpleNamespace(today_bars=lambda s: bars.get(s, [])),
                           uni=SimpleNamespace(indices=[SimpleNamespace(symbol="NIFTY")]))


def test_opening_size_today_against_the_usual(tmp_path):
    d = tmp_path / "open_facts"
    d.mkdir()
    for day in ("2026-12-09", "2026-12-10", "2026-12-11"):
        (d / f"upstox_{day}.json").write_text(json.dumps({"syms": {"NIFTY": {"r15": 0.4, "rest": 1.0}}, "v": 2}))
    t0 = S.bounds("2026-12-14")[0]
    bars = {"NIFTY": [[t0 + 60 * i, 26000, 26000 + (i + 1) * 13, 26000 - 1, 26000, 0] for i in range(15)]}
    early = _engine(tmp_path, dt.datetime(2026, 12, 14, 9, 25, tzinfo=IST), bars)
    assert OF.size_today(early) == {"wait": "after 09:30", "from": "09:30"}
    late = _engine(tmp_path, dt.datetime(2026, 12, 14, 9, 31, tzinfo=IST), bars)
    r = OF.size_today(late)["rows"][0]
    assert r["sym"] == "NIFTY" and r["size"] == "big" and r["ratio"] == round((196 / 26000 * 100) / 0.4, 2)


def test_page_menu_and_paper_card():
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    app = (ROOT / "webapp" / "static" / "app.js").read_text()
    html = (ROOT / "webapp" / "static" / "index.html").read_text()
    assert "async function pageDayRead" in js and "dayread: pageDayRead" in js and "Which forecaster has been right" in js
    xs = js[js.index("function exitShadow"):js.index("function dayReadSections")]
    assert "doorsSect" not in xs and "regSect" not in xs and 'href="#/dayread"' in xs      # Paper keeps the exits only
    assert 'dayread: { label: "Day read"' in app and 'research: { label: "Research"' in app and 'label: "Evidence"' in app
    assert 'href="#/dayread" data-group="dayread"' in html and 'data-group="research"' in html and "Ghanshyam</a>" not in html
    api = (ROOT / "webapp" / "live_api.py").read_text()
    assert '@router.get("/api/dayread")' in api


def test_activity_follows_the_new_groups():
    from live import activity as A
    assert A.ROUTE_PAGE["dayread"] == "market" and A.ROUTE_PAGE["fusion"] == "lab" and A.ROUTE_PAGE["ghanshyam"] == "lab"
    assert A.PAGES["results"][0] == "Evidence" and A.PAGES["lab"][0] == "Research"
