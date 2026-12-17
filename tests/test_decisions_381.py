"""3.81 (Mandeep, 18 Dec 2026: replay vs live diagnosis of 14-17 Dec): every paper account's answer to each directional
alert is recorded (rules/decision_log.json, live.db's decisions table) - 30% of the trades one side took and the other did
not had no recorded reason. And a replay loads the LIVE day's own 09:20 in-play list (rules/replay_lab.json live_inplay)
instead of ranking the stocks again on the replayed prices (4-6 of 10 names differed on 14-16 Dec), never before its own
09:20, and the Replay Lab trims the replayed day's decisions from its copy like the alerts. Record only: nothing trades
on the decisions, and a live session's in-play list is made exactly as before."""
import collections
import datetime as dt
import json
import types
from pathlib import Path

from lab import replaylab as RL
from live import engine as E
from live import inplay as IP
from live.clock import IST
from live.store import Store

ROOT = Path(__file__).resolve().parents[1]


def _alert(store, kind="orb", direction="up", option=True, day="2026-12-18"):
    a = {"ts": dt.datetime(2026, 12, 18, 9, 40, tzinfo=IST).timestamp(), "day": day, "source": "upstox", "sym": "BPCL",
         "kind": kind, "direction": direction, "severity": 2, "title": "t", "detail": "d", "data": {},
         "option": {"key": "NSE_FO|1", "label": "BPCL 305 PE 29 Dec"} if option else None}
    a["id"] = store.add_alert(a)
    return a


def _eng(store):
    e = object.__new__(E.LiveEngine)
    e.store = store
    e.log = lambda m: None
    e.timers = collections.defaultdict(float)
    return e


def test_every_account_answer_is_recorded_one_row_each(tmp_path):
    s = Store(tmp_path / "live.db")
    a = _alert(s)
    e = _eng(s)
    now = dt.datetime(2026, 12, 18, 9, 40, 16, tzinfo=IST)
    e._log_decisions(a, now, "taken", {"five_conviction": "taken", "five_zones": "technical grade B (needs A or better)"})
    rows = s.decisions("2026-12-18", a["id"])
    assert [(r["book"], r["why"]) for r in rows] == [("main", "taken"), ("five_conviction", "taken"),
                                                      ("five_zones", "technical grade B (needs A or better)")]
    assert all(r["sym"] == "BPCL" and r["kind"] == "orb" and r["direction"] == "up" for r in rows)


def test_alerts_without_a_direction_or_an_option_are_not_recorded(tmp_path):
    s = Store(tmp_path / "live.db")
    e = _eng(s)
    now = dt.datetime(2026, 12, 18, 9, 40, tzinfo=IST)
    for a in (_alert(s, direction="neutral"), _alert(s, option=False)):
        e._log_decisions(a, now, "muted", {"five_index": "x"})
    assert s.decisions("2026-12-18") == []


def test_the_bullet_switches_it_off_and_old_rows_are_pruned_once_a_day(tmp_path, monkeypatch):
    s = Store(tmp_path / "live.db")
    e = _eng(s)
    old = _alert(s, day="2026-10-01")
    e._log_decisions(old, dt.datetime(2026, 10, 1, 10, 0, tzinfo=IST), "taken", {})
    assert len(s.decisions("2026-10-01")) == 1
    a = _alert(s)
    e._log_decisions(a, dt.datetime(2026, 12, 18, 10, 0, tzinfo=IST), "taken", {})
    assert s.decisions("2026-10-01") == []                      # older than keep_days (30): dropped on the new day
    assert len(s.decisions("2026-12-18")) == 1
    monkeypatch.setattr(E, "decision_log_cfg", lambda: {"on": False, "keep_days": 30})
    e._log_decisions(_alert(s), dt.datetime(2026, 12, 18, 10, 1, tzinfo=IST), "taken", {"five_index": "taken"})
    assert len(s.decisions("2026-12-18")) == 1                  # off: nothing more recorded


def test_the_rules_file_is_on_and_the_replay_trims_the_decisions():
    c = json.loads((ROOT / "rules" / "decision_log.json").read_text())
    assert c["on"] is True and int(c["keep_days"]) >= 1
    rl = json.loads((ROOT / "rules" / "replay_lab.json").read_text())
    assert "decisions" in rl["trim_tables"] and "alerts" in rl["trim_tables"]
    assert rl["live_inplay"] is True
    assert rl["redo_before_version"] == "3.81"


def _ip_file(data_dir, day="2026-12-14", at="09:20", syms=("BPCL", "GAIL")):
    p = Path(data_dir) / "inplay" / f"{day}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"day": day, "made": 0, "at": at, "rows": [{"sym": x, "rank": i + 1} for i, x in enumerate(syms)]}))
    return p


def test_the_replay_lab_copies_the_live_day_list_only_when_the_bullet_is_on(tmp_path):
    data, work = tmp_path / "data", tmp_path / "work"
    _ip_file(data)
    assert RL.copy_live_inplay(data, "2026-12-14", work, {"live_inplay": True}) is True
    assert json.loads((work / "inplay" / "2026-12-14.json").read_text())["rows"][0]["sym"] == "BPCL"
    assert RL.copy_live_inplay(data, "2026-12-14", tmp_path / "w2", {"live_inplay": False}) is False
    assert RL.copy_live_inplay(data, "2026-12-15", tmp_path / "w3", {"live_inplay": True}) is False   # no list that day


def _ip_eng(data_dir, source, t):
    e = object.__new__(E.LiveEngine)
    e.data_dir = Path(data_dir)
    e.source = source
    e.log = lambda m: None
    e.timers = collections.defaultdict(float)
    e.clock = types.SimpleNamespace(ts=lambda: t.timestamp())
    e.metrics = {}
    e.inplay, e._inplay_day = {}, None
    return e


def test_a_replay_loads_the_live_list_but_never_before_its_0920(tmp_path):
    IP._CACHE.clear()
    _ip_file(tmp_path)
    t1 = dt.datetime(2026, 12, 14, 9, 16, tzinfo=IST)
    e = _ip_eng(tmp_path, "replay", t1)
    e._inplay_tick(t1, True)
    assert e.inplay == {} and e._inplay_day is None              # live had no list yet at 09:16
    t2 = dt.datetime(2026, 12, 14, 9, 21, tzinfo=IST)
    e.clock = types.SimpleNamespace(ts=lambda: t2.timestamp())
    e._inplay_tick(t2, True)
    assert e.inplay == {"BPCL": 1, "GAIL": 2} and e._inplay_day == "2026-12-14"


def test_a_sim_never_loads_a_saved_list_and_live_loads_it_as_before(tmp_path):
    IP._CACHE.clear()
    _ip_file(tmp_path)
    t = dt.datetime(2026, 12, 14, 9, 25, tzinfo=IST)
    sim = _ip_eng(tmp_path, "sim", t)
    sim._inplay_tick(t, True)
    assert sim._inplay_day is None                               # sim: no metrics -> no list (it never reads the file)
    live = _ip_eng(tmp_path, "upstox", t)
    live._inplay_tick(t, True)
    assert live.inplay == {"BPCL": 1, "GAIL": 2}


def test_a_day_replayed_by_380_code_is_replayed_again(tmp_path):
    c = RL.cfg()
    assert c.get("redo_before_version") == "3.81"
    old = {"day": "2026-12-14", "version": "3.80", "trades": [], "fidelity": {"live_trades": 1}}
    new = {"day": "2026-12-15", "version": "3.81", "trades": [], "fidelity": {"live_trades": 1}}
    assert RL._done_enough(old, c) is False
    assert RL._done_enough(new, c) is True


def test_a_silent_no_keeps_its_exact_reason_and_nothing_else_changes(tmp_path):
    """The 30% 'no recorded reason': try_open said no without counting it (slots full, already holding the stock, the
    day guard, the risk check, no option quote). 3.81 keeps the exact rule in last_why; skipped and the answer (None)
    stay exactly as before."""
    from live.paper import PaperBook
    from tests.test_books import MAIN, _t, _state, DAY
    from tests.test_trail_book import _alert as _al
    pb = PaperBook(Store(tmp_path / "t.db"), "upstox", {**MAIN, "max_open": 1}, log=lambda m: None)
    assert pb.try_open(_al(i=1), _state(O1=10.0), _t(DAY, 10, 0))                      # taken
    assert pb.last_why is None
    assert pb.try_open(_al(i=1), _state(O1=10.0), _t(DAY, 10, 1)) is None
    assert pb.last_why == "already holds this stock"
    assert pb.try_open(_al(i=2, key="O2"), _state(O2=10.0), _t(DAY, 10, 1)) is None
    assert pb.last_why == "all 1 trade slots full"
    assert pb.skipped == {}                                                            # not counted, as before
    pb2 = PaperBook(Store(tmp_path / "t2.db"), "upstox", dict(MAIN), log=lambda m: None)
    a = _al(i=3, key="O3")
    a["data"]["risk"] = {"verdict": "BLOCK", "reasons": ["premium too small"]}
    assert pb2.try_open(a, _state(O3=10.0), _t(DAY, 10, 0)) is None
    assert pb2.last_why == "risk check BLOCK: premium too small"
    assert pb2.try_open(_al(i=4, key="O4"), _state(O1=10.0), _t(DAY, 10, 0)) is None
    assert pb2.last_why == "no option quote yet"
    assert pb2.try_open(_al(i=5, key="O5"), _state(O5=10.0), _t(DAY, 15, 0)) is None
    assert pb2.last_why == "outside the entry time"
    assert pb2.try_open(_al(i=6, key="O6", sev=1), _state(O6=10.0), _t(DAY, 10, 0)) is None
    assert pb2.last_why == "severity 1 under 2"


def test_the_accounts_answer_names_the_rule_but_their_counts_keep_the_old_words(tmp_path, monkeypatch):
    from live import books as B
    from tests.test_books import MAIN, _t, _state, DAY
    from tests.test_trail_book import _alert as _al
    bs = B.Books("upstox", Store(tmp_path / "t.db"), dict(MAIN), None, log=lambda m: None)
    who = next(b for b in ("five_inplay", "nolock", "idxslot") if b in bs.books)     # an account that takes alerts itself
    monkeypatch.setattr(bs, "pick", lambda bid, a, ds: None if bid == who else "not this test")
    monkeypatch.setattr(bs, "_zone_why", lambda *x: None)
    monkeypatch.setattr(bs, "_spread_why", lambda *x: None)
    monkeypatch.setattr(bs, "_risk_lots", lambda *x: (1, None))
    monkeypatch.setattr(bs, "_chart_rr", lambda *x: (None, 495.0))
    bs.books[who].cfg["max_open"] = 0
    out = bs.consider(_al(i=1), _state(O1=10.0), _t(DAY, 10, 0), main=None)
    assert out[who] == "all 0 trade slots full"                                  # the decision log gets the rule
    assert bs.today[who]["why"]["account rules (open trades, trades a day, time)"] == 1   # the page: as before
