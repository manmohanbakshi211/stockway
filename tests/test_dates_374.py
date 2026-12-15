"""3.74 (Mandeep, 15 Dec 2026: "is every time date heading and decription is good explanable ... there should not be
confusion about the dates of things showing"): every count of days carries its dates, every "today" says which day,
results on the older history say so, and the page writes dates one way (Tue 15 Dec / 15 Dec / today, 16:02)."""
import datetime as dt
import json
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from live import doors as DR, effort as EF, exitshadow as X, regime as RG, session as S
from live.record import scorecard_span

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "webapp" / "static" / "app.js").read_text()
LIVE = (ROOT / "webapp" / "static" / "live.js").read_text()
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


# ------------------------------------------------------------------ the page's date helpers, run in node
def _fn(src: str, name: str) -> str:
    """One top-level function's source (brace counting from `function name(`)."""
    i = src.index(f"function {name}(")
    j = src.index("{", i)
    depth = 0
    for k in range(j, len(src)):
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        if depth == 0:
            return src[i:k + 1]
    raise AssertionError(name)


HELPERS = ["_dayParts", "_thisYear", "dayShort", "dayLabel", "dayYear", "dayRange", "_istNow", "todayIso", "madeAt",
           "oldStudy", "daySpan"]


def _node(expr_lines: list, now_iso: str = "2026-12-15T16:30:00+05:30") -> list:
    if not shutil.which("node"):
        pytest.skip("node not installed")
    mon = re.search(r"^const _MON = .*$", APP, re.M).group(0)
    js = "\n".join([f"Date.now = () => Date.parse({json.dumps(now_iso)});",
                    "const state = { status: { research_from: '2026-11-04' } };", mon]
                   + [_fn(APP, n) for n in HELPERS]
                   + [f"console.log(JSON.stringify([{', '.join(expr_lines)}]));"])
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_day_words_are_one_style():
    got = _node(['dayShort("2026-12-15")', 'dayLabel("2026-12-15")', 'dayLabel("2025-12-15")', 'dayShort("14-DEC-2026")',
                 'dayLabel(null)', 'dayLabel("not a day")', 'dayYear("2026-01-09")',
                 'dayRange("2024-09-25", "2026-01-09")', 'dayRange("2026-12-11", "2026-12-15")'])
    assert got == ["15 Dec", "Tue 15 Dec", "15 Dec 2025", "14 Dec", "–", "not a day", "9 Jan 2026",
                   "25 Sep 2024 – 9 Jan 2026", "11 Dec – 15 Dec"]


def test_day_span_names_the_days():
    got = _node(['daySpan(["2026-12-11", "2026-12-14", "2026-12-15", "2026-12-14"])',
                 'daySpan(["2026-11-27", "2026-12-11"])',
                 'daySpan(["2026-11-04","2026-11-05","2026-11-06","2026-11-09","2026-11-10","2026-11-11","2026-12-15"])',
                 'daySpan(null, 3)', 'daySpan([], 0)', 'daySpan(["2026-12-15"])'])
    assert got == ["3 days: 11, 14, 15 Dec", "2 days: 27 Nov, 11 Dec", "7 days, 4 Nov – 15 Dec", "3 days", "",
                   "1 day: 15 Dec"]


def test_made_at_reads_epoch_and_ist_text():
    t = dt.datetime(2026, 12, 15, 16, 2, tzinfo=IST).timestamp()
    got = _node([f"madeAt({t})", 'madeAt("2026-12-14 18:54:40")', 'madeAt("2026-12-14T09:05:00+05:30")', 'madeAt("")',
                 'todayIso()'])
    assert got == ["today, 16:02", "Mon 14 Dec, 18:54", "Mon 14 Dec, 09:05", "", "2026-12-15"]
    # just after midnight IST it is already the next day, whatever the computer's own clock zone
    assert _node(["todayIso()"], "2026-12-15T18:40:00Z") == ["2026-12-16"]


def test_older_study_is_marked():
    got = _node(['oldStudy("2024-09-25", "2026-11-23")', 'oldStudy("2026-11-04")', 'oldStudy(null)'])
    assert got[0].startswith("older study on history before Wed 4 Nov") and "(to Mon 23 Nov)" in got[0]
    assert got[1:] == ["", ""]


# ------------------------------------------------------------------ which day "today" is
def _at(y, m, d, hh, mm):
    return dt.datetime(y, m, d, hh, mm, tzinfo=IST)


def test_phase_before_open_open_after_close_and_holiday():
    p = S.phase(_at(2026, 12, 15, 8, 0))
    assert p["phase"] == "before_open" and p["day"] == "2026-12-15" and p["last_session"] == "2026-12-14"
    p = S.phase(_at(2026, 12, 15, 10, 0))
    assert p["phase"] == "open" and p["last_session"] == "2026-12-15" and p["next_session"] == "2026-12-16"
    p = S.phase(_at(2026, 12, 15, 16, 30))
    assert p["phase"] == "after_close" and p["last_session"] == "2026-12-15" and "after the close" in p["words"]
    p = S.phase(_at(2026, 12, 19, 11, 0))                                  # Saturday
    assert p["phase"] == "no_session" and p["last_session"] == "2026-12-18" and p["next_session"] == "2026-12-21"
    if S.session(dt.date(2026, 12, 25)) is None:                           # Christmas, when the calendar has it
        p = S.phase(_at(2026, 12, 24, 17, 0))
        assert p["next_session"] == "2026-12-28"


# ------------------------------------------------------------------ every count of days carries its dates
def test_exit_shadow_aggregates_list_their_days():
    rows = [{"day": "2026-12-14", "acct": "five_breakout", "actual": -500.0, "all_trail": -300.0,
             "en": {"retest": {"in": False, "own": 0.0, "trail": 0.0}}},
            {"day": "2026-12-11", "acct": "five_zones", "actual": 400.0, "all_trail": 600.0,
             "en": {"retest": {"in": True, "own": 400.0, "trail": 650.0}}}]
    c = {"challengers": {}, "entries": {"retest": {"kind": "retest"}}}
    a = X.aggregate(rows, c)
    assert a["total"]["dates"] == ["2026-12-11", "2026-12-14"]
    assert {x["acct"]: x["dates"] for x in a["accounts"]} == {"five_breakout": ["2026-12-14"], "five_zones": ["2026-12-11"]}
    e = X.aggregate_entries(rows, c)
    assert e["total"]["dates"] == ["2026-12-11", "2026-12-14"] and all(x["dates"] for x in e["accounts"])


def test_doors_effort_regime_list_their_days():
    g = {"trend_day": True, "day_dir": 1, "after_pct": 0.2}
    dr = [{"day": d, "door": "inside", "what": "open", "read": "range", "dir": 1, "by_volume": False, "graded": g}
          for d in ("2026-12-15", "2026-12-11", "2026-12-15")]
    assert DR.summarise(dr)["dates"] == ["2026-12-11", "2026-12-15"]
    ef = [{"day": "2026-12-14", "setup": "effort", "dir": 1, "r": 1.0, "result": "target"},
          {"day": "2026-12-11", "setup": "touch", "dir": -1, "r": -1.0, "result": "stop"}]
    s = EF.summarise(ef)
    assert s["days"] == 2 and s["dates"] == ["2026-12-11", "2026-12-14"]
    rg = RG.summarise([{"day": "2026-12-15", "reads": {}}, {"day": "2026-12-14", "reads": {}}], {"checks": []})
    assert rg["dates"] == ["2026-12-14", "2026-12-15"] and rg["days"] == 2


def test_scorecard_span_covers_the_graded_rows(tmp_path):
    class Store:
        lock = __import__("threading").Lock()
        db = sqlite3.connect(tmp_path / "x.db", check_same_thread=False)
    Store.db.execute("CREATE TABLE outcomes (ts REAL, day TEXT, source TEXT, result TEXT)")
    Store.db.executemany("INSERT INTO outcomes VALUES (?,?,?,?)",
                         [(1, "2026-12-11", "upstox", "hit"), (2, "2026-12-14", "upstox", None),
                          (3, "2026-12-15", "upstox", "miss"), (4, "2026-12-16", "sim", "hit")])
    assert scorecard_span(Store, "upstox") == {"first": "2026-12-11", "last": "2026-12-15", "days": 2}
    assert scorecard_span(Store, "upstox", limit=1) == {"first": "2026-12-15", "last": "2026-12-15", "days": 1}
    assert scorecard_span(Store, "replay") == {}


# ------------------------------------------------------------------ the pages use them
def test_pages_show_dates_not_bare_counts():
    assert "function daySpan(" in APP and "function madeAt(" in APP and "function oldStudy(" in APP
    # no raw YYYY-MM-DD cut to MM-DD and no raw ISO stamps in the tables changed by 3.74
    for bad in ('esc(r.day.slice(5))', 'o.day.slice(5)', 'esc(d.day.slice(5))', 'x.day.slice(5)',
                '(r.at || "").replace("T", " ")', 'esc(v.hold_from)', 'esc(g.from || "")', 'esc(x.session)'):
        assert bad not in LIVE, bad
    for good in ('daySpan(T.dates)', 'daySpan(f.days.map', 'sc.span && sc.span.first', 'labAgeBanner(f)',
                 'oldStudy(r.first)', 'oldStudy(v.first)', '(b.dates || []).length', 'id="lz-mses"',
                 'Peak capture <span class="muted small">${esc(daySpan(xd))}'):
        assert good in LIVE, good
    assert '"research_from": _research_from()' in (ROOT / "webapp" / "server.py").read_text()
    assert '"first_day": min(' in (ROOT / "live" / "paper.py").read_text() and "since ${esc(dayLabel(p.first_day))}" in LIVE
    assert "stock options (1 year)" not in LIVE
    api = (ROOT / "webapp" / "live_api.py").read_text()
    assert '"gapfill_dates"' in api and '"phase"' in api and '"rule_from"' in api
    eng = (ROOT / "live" / "engine.py").read_text()
    assert '"span": span, "recent_span"' in eng and '"fii_date"' in eng


def test_status_says_where_research_starts():
    from lab import histwin
    from webapp import server
    assert server._research_from() == histwin.since().isoformat()


def test_trend_rider_saves_its_span():
    from lab import rider_lab as RL
    t = {"v": [{"date": "2026-12-11", "net": 10.0, "pct": 1.0}, {"date": "2026-12-15", "net": -5.0, "pct": -0.5}]}
    g = RL.grade(t)
    assert g["first"] == "2026-12-11" and g["last"] == "2026-12-15"
    assert "first" not in RL.grade({"v": []})


def test_selfcheck_knows_374():
    from live import selfcheck
    c = [c for c in selfcheck.static_checks() if c.get("id") == "dates_374"]
    assert c and c[0]["ok"], c
