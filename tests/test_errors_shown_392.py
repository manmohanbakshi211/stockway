"""3.92: an error is shown, never hidden (Mandeep, 18 Dec 2026 13:53: "if there will be any error again ensure the app
should show that not hide it"). The day's error journal (live/errlog.py), every Dhan piece writing to it, the option
chains' last error kept with its time, the System page listing them. Offline."""
import datetime as dt
import re
import time
import types
from pathlib import Path

import pytest

from lab.dhan import DhanError
from live import dhanchain as DC
from live import errlog

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _fresh():
    errlog.reset()
    yield
    errlog.reset()


def test_the_journal_keeps_every_error_of_the_day_with_count_and_times():
    t0 = dt.datetime(2026, 12, 18, 9, 20).timestamp()
    logs = []
    errlog.note("Dhan option chains", "HTTP 429 too many", logs.append, now=t0, detail="SBIN")
    errlog.note("Dhan option chains", "HTTP 429 too many", logs.append, now=t0 + 60, detail="TCS")   # one kind, 2x
    errlog.note("Dhan news", "no answer", logs.append, now=t0 + 120)
    rows = errlog.today(now=t0 + 180)
    assert [r["source"] for r in rows] == ["Dhan news", "Dhan option chains"]                  # newest first
    ch = rows[1]
    assert ch["n"] == 2 and ch["first"] == "09:20:00" and ch["last"] == "09:21:00" and ch["text"].endswith("(last: TCS)")
    assert errlog.today("Dhan option", now=t0 + 180)[0]["n"] == 2
    assert len(logs) == 2 and "error (1x today)" in logs[0]                                     # the repeat is not logged again
    errlog.note("Dhan option chains", "HTTP 429 too many", logs.append, now=t0 + 700, detail="SBIN")   # 10+ minutes later: logged
    assert len(logs) == 3 and "(3x today)" in logs[-1]
    assert errlog.today(now=t0 + 86400) == []                                                   # a new day starts empty


def test_a_note_never_raises_into_the_caller():
    def bad_log(_):
        raise RuntimeError("log down")
    errlog.note("Dhan records", "x", bad_log)
    errlog.note("Dhan records", "x", lambda m: 1 / 0)
    assert errlog.today("Dhan records")[0]["n"] == 2


def _chain_engine():
    from live.clock import IST
    from live.universe import Option, Underlying
    exp = dt.date(2026, 12, 29)
    u = Underlying(symbol="NIFTY", name="NIFTY", key="NSE_INDEX|Nifty 50", is_index=True, lot=75, expiries=[exp])
    u.chains[exp] = {26000.0: {"CE": Option(key="NSE_FO|1", symbol="NIFTY", kind="CE", strike=26000.0, expiry=exp, lot=75)}}
    uni = types.SimpleNamespace(underlyings={"NIFTY": u}, by_key={"NSE_FO|1": ("x", "NIFTY")}, ex_tok={})
    return types.SimpleNamespace(uni=uni, state=types.SimpleNamespace(set_greeks=lambda upd: len(upd)),
                                 clock=types.SimpleNamespace(now=lambda: dt.datetime(2026, 12, 21, 10, 0, tzinfo=IST)),
                                 opt_dhan={"NSE_FO|1"}, inplay={}, alerts_mem=[], running=True)


class _Client:
    def __init__(self, answers):
        self.answers = list(answers)

    def post(self, path, body, tries=None):
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def test_a_chain_error_stays_on_the_page_after_good_answers(monkeypatch):
    ok = {"data": {"oc": {"26000.000000": {"ce": {"greeks": {"delta": 0.5}, "implied_volatility": 12.0}}}}}
    cl = _Client([DhanError("Dhan /optionchain: HTTP 429 805 too many", status=429), ok, ok])
    logs = []
    ch = DC.DhanChains(_chain_engine(), cl, log=logs.append, index_map={"NSE_INDEX|Nifty 50": 13})
    monkeypatch.setattr(DC, "cfg", lambda: {**DC.DEFAULTS, "on": True, "gap_s": 0.0, "cool_s": 0.001,
                                                 "cool_max_s": 0.001})
    turns = []

    def wait(s):
        turns.append(s)
        time.sleep(0.002)
        if ch.n["chains"] >= 2 or len(turns) >= 200:
            ch.stop_ev.set()
        return ch.stop_ev.is_set()
    ch.stop_ev.wait = wait
    monkeypatch.setattr(ch, "next_sym", lambda now: "NIFTY")
    monkeypatch.setattr(ch, "room_in", lambda now, c: 0.0)
    ch._loop()
    assert ch.n["chains"] >= 1                                         # good answers came after the refusal
    v = ch.view()
    assert v["errors_today"] == 1 and "429" in v["error"] and re.match(r"\d\d:\d\d$", v["error_at"])
    assert any("Dhan option chains error" in m and "429" in m for m in logs)   # in the app log too
    midnight = (int(time.time() + 19800) // 86400 + 1) * 86400 - 19800
    v_later = ch.last_error(min(time.time() + 3 * 3600, midnight - 1))  # 3.99: still today, also when the tests run after 21:00
    assert v_later["error"] and v_later["errors_today"] == 1           # hours later: still shown (3.90: 10 minutes)


def test_dhan_news_and_movers_refusals_go_to_the_journal():
    from live.dhanintel import DhanIntel
    it = DhanIntel(None, ROOT / "data" / "_none", log=lambda m: None)
    it._busy("news", DhanError("HTTP 429", status=429))
    rows = errlog.today("Dhan news")
    assert rows and rows[0]["n"] == 1 and "too many" in rows[0]["text"]


def test_every_dhan_piece_writes_its_errors_to_the_journal():
    """Every place a Dhan piece sets an error also notes it (source scan: an error set without a note fails)."""
    files = ["dhanchain", "dhanintel", "dhanrecord", "dhancas", "book", "dhanmain", "dhanfeed", "nextexp"]
    for f in files:
        src = (ROOT / "live" / f"{f}.py").read_text().splitlines()
        sets = [i for i, l in enumerate(src)
                if re.search(r'(self\.errors\[[^\]]+\]|self\.error|self\.status\["error"\]) = (?!None)', l)
                and "_child" not in l]
        assert sets, f
        for i in sets:
            near = "\n".join(src[i:i + 4])
            assert "errlog.note(" in near, f"{f}.py line {i + 1}: an error set without errlog.note: {src[i].strip()}"


def test_the_system_page_lists_the_days_errors():
    src = (ROOT / "webapp" / "server.py").read_text()
    assert 'errors_today=errlog.today("Dhan")' in src and "for r in errlog.today():" in src
    js = (ROOT / "webapp" / "static" / "live.js").read_text()
    assert "function errorsTodayLine(rows)" in js and "errorsTodayLine(dh.errors_today)" in js
    assert "<h3>Problems today</h3>" in js
