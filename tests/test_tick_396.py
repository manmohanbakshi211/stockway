"""3.96: a restart no longer cancels a day's tick replay; nothing is lost in packing; the cloud copy is locked, resumable
and never deletes; the app's own restart no longer raises false "sharp move" alerts."""
import base64
import datetime as dt
import hashlib
import json
import sqlite3
import types

import pyarrow as pa
import pytest

from lab import cloudcopy as CC, tapepack as TP, tapeparts as PARTS, tickreplay as TR
from live import session, tape
from live.clock import IST
from live.record import Recorder
from live.state import Bars, MarketState

DAY = "2026-12-22"
OPEN, CLOSE = map(float, session.bounds(DAY))


def m(i):
    return int(OPEN + 60 * i)


# ------------------------------------------------------------------ the app's own restart
def test_a_hole_after_a_restart_is_not_a_five_minute_move():
    b = Bars()
    b.fill([[m(i), 100, 100, 100, 100, 1] for i in range(20, 30)])        # saved before the app was closed
    b.update(m(290), 97.75, None)                                          # hours later, the first live candle
    assert b.closes(61) == [97.75]                                         # was: 5 minutes ago = 100, "down 2.25%"
    b.fill([[m(i), 98, 98, 98, 98, 1] for i in range(270, 290)])           # the gap fill is done
    assert len(b.closes(61)) == 21 and len(b.closes(6)) == 6
    o = Bars()
    o.fill([[m(-15), 1, 1, 1, 1, 0], [m(-7), 1, 1, 1, 2, 0], [m(0), 1, 1, 1, 3, 0]])   # 09:00, 09:08, 09:15: the opening jump counts
    assert o.closes(61) == [1.0, 2.0, 3.0]
    o = Bars()
    o.fill([[m(-7), 1, 1, 1, 2, 0], [m(120), 1, 1, 1, 3, 0]])
    assert o.closes(61) == [3.0]
    q = Bars()
    q.fill([[m(i), 1, 1, 1, i, 1] for i in (0, 1, 2, 4, 5, 8, 9)])         # quiet minutes are not a hole
    assert q.closes(5) == [2.0, 4.0, 5.0, 8.0, 9.0] and len(q.closes()) == 7


def test_the_first_save_after_a_restart_keeps_the_morning(tmp_path):
    rec = Recorder(tmp_path, "upstox", DAY)
    rec.bars({"NIFTY": [[m(i), 1, 1, 1, 1, 0] for i in range(60)]})
    rec.bars({"NIFTY": [[m(59), 2, 2, 2, 2, 0], [m(90), 2, 2, 2, 2, 0]]})  # a restart at 10:45: it knows two minutes
    got = rec.db.execute("SELECT t, c FROM bars ORDER BY t").fetchall()
    assert len(got) == 61 and got[59][1] == 2.0
    rec.bars_tail({"NIFTY": [[m(89), 3, 3, 3, 3, 0], [m(90), 3, 3, 3, 3, 0], [m(5), 9, 9, 9, 9, 0]]}, m(85))
    got = dict(rec.db.execute("SELECT t, c FROM bars").fetchall())
    assert len(got) == 62 and got[m(90)] == 3.0 and got[m(5)] == 1.0


def test_what_the_gap_fill_puts_in_is_in_the_recording():
    st, seen = MarketState(), []
    st._tape = types.SimpleNamespace(error=None, closing=types.SimpleNamespace(is_set=lambda: False),
                                     put=lambda k, d, at=None: seen.append((k, d)), drops=0)
    assert st.fill_bars("NIFTY", [[m(1), 1, 1, 1, 1, 0]], before=m(5)) == 1
    assert st.fill_hists({"A": [(m(1), 5.0, 1, 1, 1)], "B": [(m(1), 6.0, 1, 1, 1)]}) == 2
    assert [k for k, _ in seen] == ["filled", "filled"] and seen[0][1]["bars"]["NIFTY"][0][0] == m(1)
    assert set(seen[1][1]["hist"]) == {"A", "B"} and {"filled", "begin"} <= tape.INPUT


def test_a_quote_that_came_in_during_the_look_is_fresh():
    from live import paper as PP
    now = dt.datetime(2026, 12, 23, 12, 27, 38, tzinfo=IST)
    ts = now.timestamp()
    ask = lambda age, spot=1: PP._waiting("upstox#five_conviction", now, types.SimpleNamespace(_ask_ts=ts - age, ask=27.2),
                                          types.SimpleNamespace(_price_ts=ts - spot, ltp=2482.0), "K", "ask")
    assert ask(3) is None and ask(-1.2) is None and ask(-1.2, -1.5) is None      # SRF at 12:27:38: its ask came 1 s into the look
    assert ask(11) == "waiting for fresh option ask" == ask(-60) and ask(1, 31) == "waiting for fresh underlying"


# ------------------------------------------------------------------ parts and packs
def line(seq, ts, kind, obj):
    return json.dumps((seq, ts, kind, obj), separators=(",", ":"), default=str).encode()


def packet(seq, ts, b, **more):
    return line(seq, ts, "wire", {"source": "dhan", "state": "saved", "payload": base64.b64encode(b).decode(),
                                  "sha256": hashlib.sha256(b).hexdigest(), **more})


def some_lines(t0, n=400):
    out = [line(1, t0, "initial_news", [{"title": "₹500 crore order", "ts": 1.5}]), line(2, t0, "nazar", {"for_day": DAY})]
    for i in range(n):
        s, t = 10 + i * 10, t0 + i * 1.25
        out += [line(s, t, "applied", [{"key": "NSE_EQ|1", "ltp": 100 + (i % 7) * 0.05, "vol": i, "bid": None},
                                       {"key": "NSE_FO|2", "ltp": 5.0, "oi": 1e6, **({"iv": 12.3456789} if i % 3 else {})}]),
                line(s + 1, t, "applied", []), line(s + 2, t, "dhan", [{"key": "NSE_EQ|1", "ltp": 100}]),
                packet(s + 3, t, bytes([i % 256]) * 40, packets=2),
                line(s + 4, t, "wire", {"source": "dhan", "state": "saved", "payload": "not base64!"}),
                line(s + 5, t, "wire", {"source": "upstox", "state": "dropped"}),
                b'[%d,%s,"applied",[{"key":"NSE_EQ|1", "ltp":1}]]' % (s + 6, str(t).encode()),       # not how json writes it
                line(s + 7, t, "upstox", [{"ltp": 3.0}]), line(s + 8, t, "scan", {"open": True, "ended": False})]
    return out


def write_swz(path, lines, each=50, cut=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        for i in range(0, len(lines), each):
            raw = b"".join(x + b"\n" for x in lines[i:i + each])
            c = pa.compress(raw, codec="zstd", asbytes=True)
            f.write(tape.HEADER.pack(len(raw), len(c)) + c)
    if cut:
        b = path.read_bytes()
        path.write_bytes(b[:-cut])
    return path


def part_dir(root, k, t0, n=400, cut=0, manifest=True, day=DAY):
    d = root / tape.ACTIVE / day / f"{int(t0 * 1e9)}-{k:08x}"
    f = write_swz(d / "inputs.swz", some_lines(t0, n), cut=cut)
    a = write_swz(d / "audit.swz", some_lines(t0, 20), cut=cut)
    if manifest:
        (d / "manifest.json").write_text(json.dumps({"version": 1, "day": day, "dropped": 0, "sha256": {
            "inputs.swz": tape.digest(f), "audit.swz": tape.digest(a)}}))
    return d


@pytest.mark.parametrize("block_mb", [0.05, 50])
def test_every_line_comes_back_from_a_pack(tmp_path, block_mb):
    d = part_dir(tmp_path, 1, OPEN)
    r = TP.pack(d / "inputs.swz", block_mb=block_mb)
    swp = d / "inputs.swp"
    want = some_lines(OPEN)
    assert list(TP.lines(swp)) == want and r["lines"] == len(want) == TP.facts(swp)["lines"]
    assert r["first"] == OPEN and r["last_scan"] == OPEN + 399 * 1.25 and r["packed_bytes"] < r["source_bytes"]
    assert list(tape.records(swp)) == list(tape.records(d / "inputs.swz"))
    assert not list(d.glob("*.packing"))


def test_a_damaged_pack_is_noticed(tmp_path):
    d = part_dir(tmp_path, 1, OPEN, n=50)
    TP.pack(d / "inputs.swz")
    swp = d / "inputs.swp"
    good = swp.read_bytes()
    for at in (len(good) // 3, len(good) // 2, len(good) - 200):
        bad = bytearray(good)
        bad[at] ^= 0xFF
        swp.write_bytes(bytes(bad))
        with pytest.raises(Exception):
            list(TP.lines(swp))
    swp.write_bytes(good[:-10])
    with pytest.raises(Exception):
        list(TP.lines(swp))


def test_a_pack_that_differs_is_never_kept(tmp_path, monkeypatch):
    d = part_dir(tmp_path, 1, OPEN, n=30)
    real = TP._rebuild
    monkeypatch.setattr(TP, "_rebuild", lambda parts: (x.replace(b"100", b"101") for x in real(parts)))
    with pytest.raises(ValueError):
        TP.pack(d / "inputs.swz")
    assert (d / "inputs.swz").exists() and not list(d.glob("*.swp")) and not list(d.glob("*.packing"))


def test_a_day_in_parts_with_a_part_cut_short(tmp_path):
    a = part_dir(tmp_path, 1, OPEN - 900, n=1600)
    b = part_dir(tmp_path, 2, OPEN + 1200, n=800, cut=9, manifest=False)            # the app was closed while writing
    part_dir(tmp_path, 3, OPEN + 2300, n=100)
    folder = tmp_path / tape.ACTIVE / DAY
    ps = PARTS.segments(folder)
    assert [p["cut"] for p in ps] == [False, True, False] and ps[0]["dir"] == a and ps[1]["dir"] == b
    assert ps[1]["end"] > ps[1]["start"] and sum(1 for _ in tape.records(b / "inputs.swz", cut=True)) > 100
    with pytest.raises(ValueError):
        list(tape.records(b / "inputs.swz"))
    c = PARTS.coverage(ps, OPEN, CLOSE)
    assert 8 < c["pct"] < 12 and c["gaps"][-1][1] == CLOSE and len(c["gaps"]) == 3
    for p in ps:                                                                     # the same after packing
        TP.pack(p["dir"] / "inputs.swz", cut=p["cut"])
        (p["dir"] / "inputs.swz").unlink()
    again = PARTS.segments(folder)
    assert [(p["start"], p["end"], p["cut"]) for p in again] == [(p["start"], p["end"], p["cut"]) for p in ps]
    PARTS.stage(again[1], tmp_path / "w", DAY, False, False)
    w = tmp_path / "w" / "data" / tape.ACTIVE / DAY / "worker"
    assert {f.name for f in w.iterdir()} == {"inputs.swp", "part.json"} and not json.loads((w / "part.json").read_text())["first"]


def test_a_changed_recording_is_refused(tmp_path):
    d = part_dir(tmp_path, 1, OPEN, n=60)
    write_swz(d / "inputs.swz", some_lines(OPEN, 61))
    with pytest.raises(ValueError):
        PARTS.segments(tmp_path / tape.ACTIVE / DAY)


# ------------------------------------------------------------------ what a part starts with
def store_with(tmp_path):
    from live.store import Store
    from live.record import Tracker
    from live.trials import Trials
    s = Store(tmp_path / "live.db")
    Tracker(s, "upstox")
    Trials(s, "upstox")
    return s


def add_alert(db, ts, sym="ABB", kind="orb", d="up", src="upstox", key="K1", day=DAY):
    return db.execute("INSERT INTO alerts(ts, day, source, sym, kind, direction, severity, title, detail, option) "
                      "VALUES (?,?,?,?,?,?,2,'t','d',?)", (ts, day, src, sym, kind, d, json.dumps({"key": key}))).lastrowid


def add_trade(db, entry_ts, exit_ts, net, src="upstox#five_conviction", sym="ABB", day=DAY, status="closed"):
    db.execute("INSERT INTO paper(source, day, sym, kind, opt_key, label, side, lot, lots, entry_ts, entry, target, stop, peak, last, "
               "exit_ts, exit, reason, status, net, dir) VALUES (?,?,?,'orb','K1','x','CE',10,1,?,100,1,1,140,120,?,?,?,?,?,1)",
               (src, day, sym, entry_ts, exit_ts, 120.0 if exit_ts else None, "target" if exit_ts else None, status, net))


def test_a_part_starts_with_the_apps_own_record_up_to_that_minute(tmp_path):
    s = store_with(tmp_path)
    db, start = s.db, OPEN + 3600
    add_alert(db, OPEN - 86400, day="2026-12-21")
    add_alert(db, OPEN + 60)
    add_alert(db, start + 60)
    add_trade(db, OPEN + 100, OPEN + 900, 50)
    add_trade(db, OPEN + 200, start + 500, 75)                        # open when the app was started again
    add_trade(db, start + 100, start + 200, 10)
    db.commit()
    n = PARTS.seed(db, DAY, start)
    assert [r[0] for r in db.execute("SELECT source FROM alerts ORDER BY ts")] == ["replay", "replay"]
    rows = db.execute("SELECT source, status, net, exit_ts, peak FROM paper ORDER BY entry_ts").fetchall()
    assert [tuple(r)[:4] for r in rows] == [("replay#five_conviction", "closed", 50, OPEN + 900), ("replay#five_conviction", "open", None, None)]
    assert rows[1][4] == 100 and n["reopened"] == 1                   # not the peak it reached later
    from live.replay import prepare_store
    assert s.get("replay:seeded") == DAY
    prepare_store(s, DAY, keep=s.get("replay:seeded") == DAY)
    assert db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 2
    prepare_store(s, DAY)                                             # the page's own replay still starts clean
    assert db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0


def test_an_open_trade_comes_back_as_it_stood_at_the_restart(tmp_path):
    s = store_with(tmp_path)
    db, start = s.db, OPEN + 3600
    plan = {"style": "chand", "s0": 1540.0, "d": 1, "R": 11.0, "entry": 18.0, "t0": OPEN + 200, "best": 18.7}
    for sym in ("CIPLA", "PFC"):
        add_trade(db, OPEN + 200, start + 900, 75, sym=sym)
    db.execute("UPDATE paper SET plan=?, peak=125.85", (json.dumps(plan),))
    db.commit()
    a, b = [r[0] for r in db.execute("SELECT id FROM paper ORDER BY id")]
    rows = [line(1, OPEN, "nazar", {}), line(2, OPEN + 200, "trade", {"id": a, "peak": 18.0, "last": 18.0, "plan": json.dumps(dict(plan, best=0.0)), "status": "open"}),
            line(3, OPEN + 300, "change", [a, {"peak": 19.5, "last": 19.0, "plan": json.dumps(dict(plan, best=4.2))}]),
            line(4, OPEN + 301, "change", [77, {"peak": 1}])]
    d1, d2 = part_dir(tmp_path, 1, OPEN - 100, n=20, manifest=False), part_dir(tmp_path, 2, start, n=20, manifest=False)
    write_swz(d1 / "audit.swz", rows, cut=0)
    write_swz(d2 / "audit.swz", [line(1, start + 5, "change", [a, {"peak": 25.85}])])
    import pandas as pd
    (tmp_path / "recordings").mkdir()
    pd.DataFrame({"sym": "PFC", "t": [OPEN + 180, OPEN + 240, start + 60], "o": 1540.0, "h": [1540, 1546.5, 1558.7], "l": 1500.0, "c": 1540.0,
                  "v": 1.0}).to_parquet(tmp_path / "recordings" / f"upstox_{DAY}_bars.parquet")
    assert PARTS.seed(db, DAY, start, tmp_path)["reopened"] == 2
    got = {r["sym"]: dict(r) for r in db.execute("SELECT * FROM paper")}
    assert got["CIPLA"]["peak"] == 19.5 and json.loads(got["CIPLA"]["plan"])["best"] == 4.2          # the app's own booking
    assert json.loads(got["PFC"]["plan"])["best"] == 6.5 and got["PFC"]["peak"] == 100               # not booked: from the minutes
    assert all(x["status"] == "open" and x["net"] is None and x["exit_ts"] is None for x in got.values())
    db.execute("UPDATE paper SET plan=?, exit_ts=?, source='upstox#five_conviction' WHERE sym='PFC'", (json.dumps(dict(plan, best=3.0)), start + 9))
    PARTS.reopen(db, DAY, start, tmp_path)                                 # the minutes saw 6.5 while the app was closed: it knew 3.0
    assert json.loads(db.execute("SELECT plan FROM paper WHERE sym='PFC'").fetchone()[0])["best"] == 3.0
    TP.pack(d1 / "audit.swz")
    (d1 / "audit.swz").unlink()
    assert PARTS.rows_then(tmp_path / tape.ACTIVE / DAY, {a}, start)[a]["last"] == 19.0


def test_the_conviction_model_is_there_under_the_replays_name(tmp_path):
    (tmp_path / "ranker2_upstox.joblib").write_bytes(b"x")
    (tmp_path / "ranker2_money_upstox.joblib").write_bytes(b"y")
    assert PARTS.models_as_replay(tmp_path) == 2 and (tmp_path / "ranker2_replay.joblib").read_bytes() == b"x"
    assert (tmp_path / "ranker2_money_replay.joblib").exists()


# ------------------------------------------------------------------ prices that came in while the scanner was looking
def feed_of(tmp_path, lines):
    from live import replay as RP
    d = tmp_path / tape.ACTIVE / DAY / "worker"
    write_swz(d / "inputs.swz", lines)
    rec = types.SimpleNamespace(d=dt.date.fromisoformat(DAY), day=DAY, bars={}, open_ts=OPEN, close_ts=CLOSE)
    fast = []
    e = types.SimpleNamespace(data_dir=tmp_path, state=MarketState(), context=types.SimpleNamespace(), news=types.SimpleNamespace(), fast=fast)
    e._fast_exits = lambda now: fast.append(e.state.get("A").ltp)
    f = RP.SessionFeed(rec, RP.ReplayClock(rec.d), types.SimpleNamespace(underlyings={}), lambda rows: e.state.apply(rows, f.clock.ts()), engine=e)
    e.feed, e._session_worker = f, True
    f.start()
    return e, f


def price(seq, ts, px):
    return line(seq, ts, "applied", [{"key": "A", "ltp": px}])


def test_the_replay_takes_in_the_prices_up_to_the_same_step(tmp_path):
    t = OPEN + 10
    e, f = feed_of(tmp_path, [
        line(1, t, "begin", {"fills": True, "steps": True}), price(2, t, 100), line(3, t, "scan", {"open": True, "ended": False}),
        line(4, t, "step", "NIFTY"), price(5, t + .2, 101), line(6, t, "step", "ABB"), price(7, t + .4, 102), line(8, t, "fast", None),
        line(9, t + .5, "step", "alert:ABB:orb:up"), price(10, t + .9, 103), line(11, t + 2, "scan", {"open": True, "ended": False}),
        price(12, t + 2.1, 104), line(13, t + 2.2, "step", "ABB"), line(14, CLOSE + 60, "scan", {"open": False, "ended": True})])
    ltp = lambda: e.state.get("A").ltp
    assert f.advance() and ltp() == 100 and f.has("alert:ABB:orb:up") and not f.has("alert:ABB:orb:down")
    tape.step(e, "NIFTY")
    assert ltp() == 100
    tape.step(e, "RELIANCE")                      # live did not come to it in this look: nothing moves
    assert ltp() == 100
    tape.step(e, "ABB")
    assert ltp() == 101 and e.fast == []
    tape.step(e, "ABB")
    assert ltp() == 101
    tape.step(e, "alert:ABB:orb:up")
    assert ltp() == 102 and e.fast == [102] and f.clock.ts() == t + .5
    assert f.advance() and ltp() == 103 and not f.has("NIFTY") and f.scans == 2
    tape.step(e, "ABB")
    assert ltp() == 104 and f.advance() and f.done and not f.advance()


def test_an_older_recording_without_steps_plays_as_before(tmp_path):
    t = OPEN + 10
    e, f = feed_of(tmp_path, [price(1, t, 100), line(2, t, "scan", {"open": True, "ended": False}), price(3, t + 1, 101),
                              line(4, CLOSE + 60, "scan", {"open": False, "ended": True})])
    assert f.advance() and not f.has("ABB")
    tape.step(e, "ABB")
    assert e.state.get("A").ltp == 100 and f.advance() and e.state.get("A").ltp == 101


def test_an_alert_from_outside_the_feed_comes_again_in_the_replay(tmp_path):
    """3.97: on 23 Dec 2026 five world moves and two filings were alerts live and never in the replay."""
    from live.engine import LiveEngine as E
    cap = tape.Capture(tmp_path / "live", DAY, print, dict(tape.cfg(), reserve_gib=0))
    seen, clock = [], types.SimpleNamespace(now=lambda: dt.datetime.fromtimestamp(m(5), IST), ts=lambda: float(m(5)))
    live = types.SimpleNamespace(_tape=cap, source="upstox", running=True, clock=clock, cfg=lambda: {"live": {}}, metrics={"IOC": {"spot": 141.5}},
                                 uni=types.SimpleNamespace(underlyings={"IOC": 1}))
    def emit(a, now, lc):
        seen.append(dict(a))
        a["score"] = 61                                                    # the engine adds to an alert after it was given
    live._emit_safe = emit
    live._outside_alert = types.MethodType(E._outside_alert, live)
    E._filing_alert(live, {"sym": "IOC", "tone": 1, "severity": 2, "label": "Dividend", "desc": "Dividend", "link": "x"})
    live._outside_alert({"sym": "GLOBAL", "kind": "macro", "direction": "down", "severity": 2, "title": "Nikkei 225 -2.02% today", "price": None, "data": {}})
    cap.close()
    got = list(tape.records(cap.folder / "inputs.swz"))
    assert [k for _, _, k, _ in got] == ["outside", "outside"] and not cap.drops and "score" not in got[0][3]
    e, f = feed_of(tmp_path / "again", [line(1, m(1), "begin", {"fills": True}), *(line(i + 2, m(5) + i, k, d) for i, (_, _, k, d) in enumerate(got)),
                                        line(9, CLOSE + 60, "scan", {"open": False, "ended": True})])
    back = []
    e.running, e.cfg = True, lambda: {"live": {}}
    e._emit_safe = lambda a, now, lc: back.append((a["sym"], a["kind"], a["direction"], a["title"], a["price"], now.timestamp()))
    assert f.advance()
    assert back == [(a["sym"], a["kind"], a["direction"], a["title"], a["price"], float(m(5) + i)) for i, a in enumerate(seen)]


def test_live_notes_each_step_in_the_recording(tmp_path):
    cap = tape.Capture(tmp_path, DAY, print, dict(tape.cfg(), reserve_gib=0))
    e = types.SimpleNamespace(_tape=cap)
    tape.step(e, "NIFTY")
    tape.step(e, tape.alert_step({"sym": "M&M", "kind": "orb", "direction": "up"}))
    cap.close()
    got = list(tape.records(cap.folder / "inputs.swz"))
    assert [(k, d) for _, _, k, d in got] == [("step", "NIFTY"), ("step", "alert:M&M:orb:up")] and not cap.drops


def test_the_facts_beside_the_prices_are_in_the_recording(tmp_path, monkeypatch):
    """3.98: on 24 Dec 2026 the same alert had another conviction in the replay (up to 22 points): Dhan's movers, the world's
    calendar and the official news were not in the recording, and the index order book was there but not read."""
    import threading
    from live import dhanintel as DI
    from live.engine import LiveEngine as E
    cap = tape.Capture(tmp_path / "live", DAY, print, dict(tape.cfg(), reserve_gib=0))
    now = dt.datetime.fromtimestamp(m(20), IST)
    monkeypatch.setattr(tape.time, "time", lambda: now.timestamp())
    bids, asks = [[100.0, 300, 3], [99.9, 100, 1]], [[100.1, 100, 2], [100.2, 100, 1]]
    movers = {"price_gainers": ["ABB", "PFC"], "fut_oi_gainers": ["PFC"]}
    news = [{"id": "a", "ts": m(1), "who": "RBI", "title": "Rate", "impact": "high", "syms": [], "link": "x"},
            {"id": "b", "ts": m(1) - 5 * 86400, "who": "RBI", "title": "Old", "impact": "high", "syms": []}]
    live = types.SimpleNamespace(_tape=cap, feed=None, trading_open=True, gift=None, context=types.SimpleNamespace(**{k: None for k in tape.CONTEXT}),
                                 world=types.SimpleNamespace(corr=None, rows={}, calendar=[{"time": "t", "impact": "High"}]),
                                 dhan_intel=types.SimpleNamespace(movers=movers, movers_at=float(m(19))), events=types.SimpleNamespace(items=news),
                                 state=types.SimpleNamespace(lock=threading.RLock()))
    tape.capture_scan(live, now)
    tape.capture_scan(live, now)                                           # nothing new: nothing written again
    live.dhan_intel.movers = {"price_losers": ["ABB"]}
    tape.capture_scan(live, now)
    cap.close()
    got = [(k, d) for _, _, k, d in tape.records(cap.folder / "inputs.swz")]
    facts = [d for k, d in got if k == "context" and "world" not in d and "nse" not in d]
    assert [list(d) for d in facts] == [["calendar"], ["movers"], ["events"], ["movers"]] and not cap.drops
    assert [x["id"] for x in facts[2]["events"]] == ["a"]
    monkeypatch.undo()
    rows = [("context", facts[0]), ("context", facts[1]), ("context", facts[2]), ("depth", ["NIFTY", 200, "bid", bids]), ("depth", ["NIFTY", 200, "ask", asks])]
    e, f = feed_of(tmp_path / "again", [line(1, m(1), "begin", {"fills": True}), *(line(i + 2, m(20), k, d) for i, (k, d) in enumerate(rows)),
                                        line(9, m(20) + 1, "scan", {"open": True, "ended": False}), line(10, CLOSE + 60, "scan", {"open": False, "ended": True})])
    e.world, e.events = types.SimpleNamespace(calendar=[]), types.SimpleNamespace(items=[], lock=threading.Lock(), _cache={1: 2})
    monkeypatch.setattr(DI.time, "time", lambda: f.clock.ts())
    assert f.advance()
    assert e.world.calendar == live.world.calendar and [x["id"] for x in e.events.items] == ["a"] and not e.events._cache
    from live.dhandepth import stats
    assert f.index_depth() == {"NIFTY": stats(bids, asks)}
    e.__dict__.update(market={}, metrics={}, _mctx={}, _mctx_at=0.0, thread=None, _vix=lambda: None, dhan_intel=None, depth=None,
                      context=None, _own_thread=lambda: True)
    e.news.items, e.world.pressure = [], lambda: {}
    c = E.market_ctx(e, "PFC")
    assert c["mover"] == {"rank": 1, "lists": ["fut_oi_gainers", "price_gainers"]} and c["depth"]["NIFTY"]["imb"] == round(200 / 600, 4)
    assert f.advance() and f.index_depth() == {"NIFTY": None}              # an old book is no book
    assert DI.rank_in(movers, float(m(19)), "PFC") == {}                   # and old lists are no lists


def test_when_the_writer_is_behind_the_replays_inputs_are_kept_and_it_is_said(tmp_path):
    """3.98: 24 Dec 2026, 10:32:51: 39 batches missing, nothing in the log, and the whole day's replay test lost."""
    import queue
    import time
    said = []
    cap = tape.Capture(tmp_path, DAY, said.append, dict(tape.cfg(), reserve_gib=0, queue_units=100, queue_events=1000, audit_share=.5))
    hold = cap.queue.get
    cap.queue.get = lambda timeout=None: (_ for _ in ()).throw(queue.Empty())      # the writer stands still
    time.sleep(.4)
    cap.put("dhan", [{"key": "a", "ltp": 1}] * 60)                          # evidence: more than its half
    assert (cap.drops, cap.lost) == (1, 0) and "1 batch(es) not recorded so far, 0 of them needed" in said[-1]
    cap.put("applied", [{"key": "a", "ltp": 1}] * 90)
    cap.put("applied", [{"key": "a", "ltp": 1}] * 90)
    assert (cap.drops, cap.lost, len(said)) == (2, 1, 1) and cap.last_drop == "applied: the writer was behind"
    cap.queue.get = hold
    cap.close()
    info = json.loads((cap.folder / "manifest.json").read_text())
    assert info["dropped"] == 2 and info["dropped_inputs"] == 1
    part = lambda **k: [{"start": OPEN, "end": CLOSE, "info": k}]
    assert [PARTS.coverage(part(**k), OPEN, CLOSE)["drops"] for k in ({"dropped": 3}, {"dropped": 3, "dropped_inputs": 0}, {})] == [3, 0, 0]


def test_the_jobs_the_next_session_waits_for_run_at_normal_speed(monkeypatch):
    """3.98: the evening of 24 Dec 2026 ended at 10:43 the next morning; in background mode the packing took 9 times as long."""
    from lab import proc
    assert not proc.in_background("replay_lab") and not proc.in_background("tape_cloud")
    assert proc.in_background("multiverse") and proc.in_background("fusion")
    seen = []
    monkeypatch.setattr(proc.sys, "platform", "darwin")
    monkeypatch.setattr(proc.os, "nice", lambda n: seen.append(("nice", n)), raising=False)
    monkeypatch.setattr(proc.os, "setpriority", lambda *a: seen.append("background"), raising=False)
    proc.lower_priority(10, proc.in_background("tape_cloud"))
    assert seen == [("nice", 10)]
    proc.lower_priority(10, proc.in_background("multiverse"))
    assert seen == [("nice", 10), ("nice", 10), "background"]
    monkeypatch.setattr(proc, "ROOT", proc.ROOT / "nowhere")               # no rules file: as before
    assert proc.in_background("tape_cloud")


def test_a_side_thread_never_changes_what_an_alert_sees(monkeypatch):
    import threading
    from live import engine as EN
    clock = [1000.0]
    monkeypatch.setattr(EN.time, "time", lambda: clock[0])
    e = EN.LiveEngine.__new__(EN.LiveEngine)
    e.__dict__.update(thread=threading.current_thread(), _mctx={}, _mctx_at=0.0, market={}, world=None, metrics={"NIFTY": {"n": 1}},
                      depth=None, context=None, news=None, dhan_intel=None, state=None)
    assert e.market_ctx("ABB")["nifty"] == {"n": 1}
    clock[0], e.metrics = 1011.0, {"NIFTY": {"n": 2}}
    got = []
    th = threading.Thread(target=lambda: got.append(e.market_ctx("ABB")["nifty"]))
    th.start()
    th.join()
    assert got == [{"n": 2}] and e._mctx_at == 1000.0                     # it sees the present, and leaves the loop's clock alone
    clock[0], e.metrics = 1012.0, {"NIFTY": {"n": 3}}
    assert e.market_ctx("ABB")["nifty"] == {"n": 3} and e._mctx_at == 1012.0


def test_a_setup_alert_waits_for_the_look_in_which_live_raised_it():
    from live.engine import LiveEngine
    raised = []
    now = dt.datetime.fromtimestamp(OPEN + 1800, IST)
    a, b = {"sym": "ABB", "kind": "setup", "direction": "up"}, {"sym": "PFC", "kind": "setup", "direction": "up"}
    due = [True]
    e = types.SimpleNamespace(charts=types.SimpleNamespace(due=lambda n: due[0], scan=lambda n, out: [out(a), out(b)]),
                              feed=types.SimpleNamespace(has=lambda s: s in there), log=print, _every=lambda *x, **k: True,
                              _emit_safe=lambda x, n, lc: raised.append((x["sym"], n)), _rider_flush=lambda n: None)
    there = set()
    look = lambda s: LiveEngine._scan_as_live(e, now + dt.timedelta(seconds=s), {})
    look(0)
    due[0] = False
    there.add("alert:PFC:setup:up")
    look(3)
    there.clear()
    look(50)
    assert raised == [("PFC", now)]
    look(61)
    assert raised == [("PFC", now), ("ABB", now)] and not e._scan_out


class BarScan:
    """The 5-minute scan of three stocks: it reads the price at each and finds an alert in two of them."""
    def __init__(self, e):
        self.e, self.saw, self.left = e, [], 1

    def due(self, now):
        return self.left > 0

    def scan(self, now, emit):
        self.left -= 1
        for sym in ("ABB", "PFC", "SRF"):
            tape.step(self.e, "bar:setup:" + sym)
            self.saw.append((sym, self.e.state.get("A").ltp))
            if sym != "PFC":
                emit({"sym": sym, "kind": "setup", "direction": "up"})


def test_the_bar_scan_sees_each_stock_at_the_price_live_saw(tmp_path):
    """3.97: live scans in its own thread while prices come in; the replay gives that thread the turn at the recorded moment."""
    from live.engine import LiveEngine as E
    t = m(20)
    begin = {"fills": True, "steps": True, "resumes": True, "bars": True}
    e, f = feed_of(tmp_path, [
        line(1, m(1), "begin", begin), price(2, t - 1, 100), line(3, t, "scan", {"open": True, "ended": False}),
        price(4, t + .1, 101), line(5, t + .2, "step", "bar:setup:ABB"), price(6, t + .3, 102), line(7, t + .4, "step", "ABB"),
        line(8, t + .5, "step", "alert:ABB:setup:up"), price(9, t + .6, 103), line(10, t + .7, "step", "bar:setup:PFC"),
        line(11, t + 3, "scan", {"open": True, "ended": False}), price(12, t + 3.1, 104), line(13, t + 3.2, "step", "bar:setup:SRF"),
        price(14, t + 3.3, 105), line(15, t + 3.4, "step", "bar:end"), line(16, t + 3.5, "step", "alert:SRF:setup:up"),
        line(17, t + 6, "scan", {"open": True, "ended": False}), line(18, CLOSE + 60, "scan", {"open": False, "ended": True})])
    raised = []
    e.charts, e.log, e._every = BarScan(e), print, lambda *x, **k: True
    e._emit_safe = lambda a, now, lc: (tape.step(e, tape.alert_step(a)), raised.append((a["sym"], e.state.get("A").ltp, now.timestamp())))
    e._rider_flush = lambda now: None
    e._scan_turn, look = types.MethodType(E._scan_turn, e), lambda: E._scan_as_live(e, f.clock.now(), {})
    assert f.advance() and f.bars
    look()                                                                 # finds ABB's alert further on in this same look
    assert raised == [("ABB", 102, t)] and e.charts.saw == [("ABB", 101)]
    assert f.advance() and e.charts.saw == [("ABB", 101), ("PFC", 103)]
    look()
    assert e.charts.saw[-1] == ("SRF", 104) and raised[1:] == [("SRF", 105, t)] and e._scan_turns.done
    assert f.advance()
    look()
    assert len(raised) == 2 and not e._scan_out
    e.charts.left = 1                                                      # its end is not in the recording: done after a minute
    look()
    assert len(e.charts.saw) == 3 and not e._scan_turns.done
    E._scan_as_live(e, f.clock.now() + dt.timedelta(seconds=61), {})
    assert len(e.charts.saw) == 6 and e._scan_turns.done
    e.charts.left = 1                                                      # an older recording without these notes: at once, as before
    f.bars = False
    look()
    assert len(e.charts.saw) == 9


def test_live_notes_where_its_bar_scan_is(tmp_path):
    from live.engine import LiveEngine as E
    cap = tape.Capture(tmp_path, DAY, print, dict(tape.cfg(), reserve_gib=0))
    e = E.__new__(E)
    e.__dict__.update(_tape=cap, source="upstox", clock=types.SimpleNamespace(ts=lambda: float(m(20))), status={}, log=print,
                      state=types.SimpleNamespace(get=lambda k: types.SimpleNamespace(ltp=1.0)), _every=lambda *x, **k: False)
    e.charts = BarScan(e)
    e.charts._session_start = lambda d: OPEN
    assert e._scan_bg(dt.datetime.fromtimestamp(m(20), IST), {})
    e._scan_thread.join(5)
    cap.close()
    got = [d for _, _, k, d in tape.records(cap.folder / "inputs.swz") if k == "step"]
    assert got == ["bar:setup:ABB", "bar:setup:PFC", "bar:setup:SRF", "bar:end"] and len(e._scan_out) == 2


# ------------------------------------------------------------------ a restart goes on with the day
def outcome(db, aid, ts, sym="ABB", src="upstox", **more):
    row = dict(alert_id=aid, source=src, day=DAY, ts=ts, sym=sym, kind="orb", direction="up", severity=2, is_index=0, p0=100.0, o0=10.0,
               opt_key="O", thr=0.5, mfe=0.4, mae=-0.1, omax=6.0, omin=-3.0, features="{}")
    row.update(more)
    db.execute(f"INSERT INTO outcomes({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))


def engine_after_restart(tmp_path, store, now_ts, last, source="upstox", **more):
    from live import engine as EN
    from live.record import Tracker
    e = EN.LiveEngine.__new__(EN.LiveEngine)
    sent = []
    e.__dict__.update(source=source, store=store, cool={}, log=lambda x: None, clock=types.SimpleNamespace(ts=lambda: now_ts, now=lambda: dt.datetime.fromtimestamp(now_ts, IST)),
                      tracker=Tracker(store, source), recorder=types.SimpleNamespace(last_minute=lambda: last), sent=sent,
                      uni=types.SimpleNamespace(underlyings={"ABB": types.SimpleNamespace(key="A")}),
                      _tape=types.SimpleNamespace(error=None, drops=0, closing=types.SimpleNamespace(is_set=lambda: False),
                                                  put=lambda k, d, at=None: sent.append((k, d))), **more)
    return e


def test_after_a_restart_an_alert_of_today_does_not_come_again(tmp_path):
    s = store_with(tmp_path)
    t = OPEN + 7000
    add_alert(s.db, t - 4000)
    i = add_alert(s.db, t - 300, kind="iv_spike", d="neutral", sym="PFC")
    s.db.execute("UPDATE alerts SET severity=1, data=? WHERE id=?", (json.dumps({"muted": "weak", "factory": {"id": "r7"}}), i))
    add_alert(s.db, t - 90000, sym="OLD", day="2026-12-21")
    s.db.commit()
    e = engine_after_restart(tmp_path, s, t, t - 40)
    assert e._day_so_far(DAY)["alerts"] == 2
    from live import detectors as D
    assert e.cool[("ABB", "orb", "up")] == (t - 4000, 2, None) and len(e.cool) == 2
    assert e.cool[("PFC", "iv_spike", None if "iv_spike" in D.NO_DIRECTION_COOLDOWN else "neutral")] == (t - 300, 2, "r7")
    old = engine_after_restart(tmp_path, s, t, t - 40, source="replay", _session_worker=True, feed=types.SimpleNamespace(resumes=False))
    assert old._day_so_far(DAY)["alerts"] == 0 and old.cool == {}           # a recording by an app that forgot them


def test_grades_go_on_after_a_short_restart_and_the_replay_gets_the_same(tmp_path):
    s = store_with(tmp_path)
    t = OPEN + 7000
    outcome(s.db, 1, t - 600, r5=0.2, o5=4.0)
    outcome(s.db, 2, t - 3700)                                              # its hour is over: it stays without a result
    outcome(s.db, 3, t - 1200, result="hit", resolved_ts=t - 900, r5=0.3, o5=21.0, r15=0.4, o15=25.0)
    s.db.commit()
    assert engine_after_restart(tmp_path, s, t, t - 900)._day_so_far(DAY)["grades"] == 0      # away too long: prices missed
    e = engine_after_restart(tmp_path, s, t, t - 40)
    assert e._day_so_far(DAY)["grades"] == 2 and [r["alert_id"] for r in e.sent[0][1]["grades"]] == [3, 1]
    st = MarketState()
    st.apply([{"key": "A", "ltp": 101.0}, {"key": "O", "ltp": 12.5}], t + 60)
    e.tracker.update(st, t + 60)
    e.tracker.update(st, t + 3000)
    got = {r["alert_id"]: dict(r) for r in s.db.execute("SELECT * FROM outcomes")}
    assert got[1]["result"] == "hit" and got[1]["omax"] == 25 and got[1]["o5"] == 4.0 and got[1]["o60"] == 25.0
    assert got[3]["resolved_ts"] == t - 900 and got[3]["r60"] is not None and got[2]["result"] is None
    # the evening's replay of the part that began at t: the copy knows the end, the replay must not
    PARTS.seed(s.db, DAY, t)
    row = dict(s.db.execute("SELECT * FROM outcomes WHERE alert_id=1").fetchone())
    assert row["result"] is None and row["r60"] is None and row["o5"] == 4.0 and row["source"] == "replay"
    r = engine_after_restart(tmp_path, s, t, None, source="replay")
    assert r.tracker.resume(json.loads(json.dumps(e.sent[0][1]["grades"])), r.und_key_of) == 2
    assert r.tracker.open[1]["omax"] == 6.0 and s.db.execute("SELECT omax FROM outcomes WHERE alert_id=1").fetchone()[0] == 6.0


# ------------------------------------------------------------------ the comparison
def A(i, ts, sym="ABB", kind="orb", d="up", key="K1"):
    return {"id": i, "ts": ts, "sym": sym, "kind": kind, "dir": d, "key": key}


def T(ts, net, exit_ts=None, sym="ABB", src="upstox"):
    return {"source": src + "#five_conviction", "sym": sym, "side": "CE", "dir": 1, "kind": "orb", "opt_key": "K1", "label": "x", "lot": 1,
            "lots": 1, "entry_ts": ts, "entry": 1, "exit_ts": exit_ts or ts + 60, "exit": 2, "net": net, "reason": "t", "status": "closed", "alert_id": 1}


def test_alerts_are_paired_once_and_by_the_nearest():
    s = TR.score_alerts([A(1, 100), A(2, 110), A(3, 500)], [A(7, 109), A(8, 101), A(9, 900, key="K2"), A(10, 501, d="down")], 15)
    assert (s["live"], s["replay"], s["same"], s["live_pct"], s["replay_pct"]) == (3, 4, 2, 66.7, 50.0)
    assert s["same_option"] == 2 and s["only_live"] == {"orb": 1} and s["only_replay"] == {"orb": 2}


def test_pass_needs_alerts_trades_and_money():
    c, rc = TR.cfg(), {}
    p = [{"start": OPEN - 60, "end": OPEN + 5000, "first": True}, {"start": OPEN + 5100, "end": CLOSE, "first": False}]
    alerts = [A(i, OPEN + 10 * i, sym=f"S{i}") for i in range(20)]
    late = [A(i, OPEN + 6000 + i, sym=f"S{i}") for i in range(20)]
    storm = [A(100 + i, OPEN + 5110, sym=f"Z{i}", kind="sharp_move") for i in range(30)]          # live's false alerts after a restart
    why = {(i, "five_conviction"): "score 61 below 65" for i in range(20)}
    why2 = {(i, "five_conviction"): "score 60 below 65" for i in range(20)}
    live = [{"alerts": alerts, "why": why, "paper": [T(OPEN + 50, 1000)]}, {"alerts": late + storm, "why": {}, "paper": [T(CLOSE - 100, 500, CLOSE + 900)]}]
    rep = [{"alerts": alerts, "why": why2, "paper": [T(OPEN + 60, 950, src="replay")]}, {"alerts": late, "why": {}, "paper": [T(CLOSE - 90, None, CLOSE + 999, src="replay")]}]
    out = TR.compare(live, rep, p, c, rc)
    assert out["why_not"] == [] and out["settled"]["live_pct"] == 100 and out["first_minutes"]["live"] == 30
    assert out["alerts"]["live"] == 70 and out["alerts"]["same"] == 40 and out["answers"]["pct"] == 100
    live[1]["held"] = [T(OPEN + 5, 9, OPEN + 6000)]                       # bought before the restart, sold after it
    rep[1]["held"] = [T(OPEN + 5, 9, OPEN + 6003, src="replay")]
    assert TR.compare(live, rep, p, c, rc)["held"] == {"live": 1, "same_time": 1, "same_price": 1}
    rep[1]["held"] = []
    assert "exits of open trades 0 of 1" in TR.compare(live, rep, p, c, rc)["why_not"][0]
    live[1].pop("held")
    assert out["trades"]["matched"] == 2 and out["trades"]["five_accounts_live_net"] == 1000      # a trade still open at the end has no money yet
    rep[0]["paper"] = [T(OPEN + 60, -4000, src="replay"), T(OPEN + 900, 5, sym="X", src="replay")]
    rep[1]["alerts"] = late[:5]
    out = TR.compare(live, rep, p, c, rc)
    assert len(out["why_not"]) == 3 and "alerts 62.5%" in out["why_not"][0]
    none = [{"alerts": [], "why": {}, "paper": []}] * 2
    assert TR.compare(none, none, p, c, rc)["why_not"] == ["no alerts to compare"]


def test_a_restarted_day_is_played_part_by_part(tmp_path, monkeypatch):
    from lab import replaylab as RL
    data = tmp_path / "data"
    data.mkdir()
    s = store_with(data)
    p1, p2 = OPEN - 100, OPEN + 1200
    part_dir(data, 1, p1, n=960, manifest=False, cut=5)
    part_dir(data, 2, p2, n=800)
    part_dir(data, 3, p2 + 1100, n=8)                                # 10 seconds: too short to play
    for ts, sym in ((OPEN + 30, "A"), (OPEN + 1150, "GAP"), (p2 + 400, "B"), (p2 + 900, "C")):
        i = add_alert(s.db, ts, sym=sym)
        s.db.execute("INSERT INTO decisions(day, ts, alert_id, source, sym, kind, direction, book, why) VALUES (?,?,?,'upstox',?,'orb','up','five_conviction','taken')",
                     (DAY, ts, i, sym))
    s.db.commit()
    monkeypatch.setattr(RL, "ROOT", RL.ROOT)
    seen = []

    def worker(work, day, c, stop, deadline, log):
        con = sqlite3.connect(work / "data" / "live.db")
        part = json.loads((work / "data" / tape.ACTIVE / day / "worker" / "part.json").read_text())
        seen.append((part["first"], part["last"], con.execute("SELECT COUNT(*) FROM alerts WHERE source='replay'").fetchone()[0],
                     con.execute("SELECT v FROM kv WHERE k='nazar:state'").fetchone()[0], sorted(f.name for f in (work / "data" / tape.ACTIVE / day / "worker").iterdir())))
        for ts, sym in ((OPEN + 31, "A"), (p2 + 401, "B")):
            if part["start"] <= ts <= part["end"]:
                add_alert(con, ts, sym=sym, src="replay")
        con.commit()
        con.close()
        return {"status": "closed", "recorded_inputs": True, "seconds": 1, "scan_steps": 5}
    monkeypatch.setattr(TR, "_worker", worker)
    out = TR.run_day(data, DAY, log=lambda x: None)
    assert [x[:3] for x in seen] == [(True, False, 0), (False, False, 2)]           # the app never saw the close that day
    assert json.loads(seen[1][3])["for_day"] == DAY
    assert "audit.swz" not in seen[0][4]                             # the live answers never reach the worker
    assert out["alerts"]["live"] == 3 and out["alerts"]["same"] == 2 and not out["pass"]
    assert len(out["parts"]) == 2 and len(out["too_short"]) == 1 and out["coverage"]["pct"] < 15
    assert any("% of the session" in w for w in out["why_not"]) and TR.results(data)[0]["day"] == DAY
    assert not (data / TR.OUT / "work" / f"{DAY}_1").exists()
    assert s.db.execute("SELECT COUNT(*) FROM alerts WHERE source='upstox'").fetchone()[0] == 4


# ------------------------------------------------------------------ the cloud copy
class Reply:
    def __init__(self, code=200, body=None, content=b"", headers=None):
        self.status_code, self._b, self.content, self.headers = code, body, content, headers or {}

    def json(self):
        return self._b


class Backblaze:
    """Just enough of the service, in memory."""
    can = ["listBuckets", "listFiles", "readFiles", "writeFiles"]

    def __init__(self, public=False, bucket="b1", host="https://x.backblazeb2.com"):
        self.files, self.calls, self.public, self.bucket, self.host = {}, [], public, bucket, host
        self.fail = []

    def request(self, method, url, timeout=None, allow_redirects=None, headers=None, json=None, data=None):
        name = url.rsplit("/", 1)[-1]
        self.calls.append(name)
        if self.fail and name == self.fail[0][0]:
            return Reply(self.fail.pop(0)[1], {"code": "busy"})
        if name == "b2_authorize_account":
            return Reply(body={"apiUrl": self.host, "downloadUrl": self.host, "authorizationToken": "t", "accountId": "a",
                               "allowed": {"bucketId": self.bucket, "bucketName": "ticks" if self.bucket else None, "capabilities": self.can}})
        if name == "b2_list_buckets":
            return Reply(body={"buckets": [{"bucketType": "allPublic" if self.public else "allPrivate"}]})
        if name == "b2_get_upload_url":
            return Reply(body={"uploadUrl": self.host + "/up", "authorizationToken": "u"})
        if name == "up":
            from urllib.parse import unquote
            n = unquote(headers["X-Bz-File-Name"])
            data = data.read()
            assert hashlib.sha1(data).hexdigest() == headers["X-Bz-Content-Sha1"]
            self.files[n] = bytes(data)
            return Reply(body={"fileId": "f" + n, "fileName": n, "contentLength": len(data), "contentSha1": headers["X-Bz-Content-Sha1"]})
        if name == "b2_list_file_names":
            return Reply(body={"files": [{"fileName": n, "contentLength": len(b), "contentSha1": hashlib.sha1(b).hexdigest()}
                                         for n, b in sorted(self.files.items()) if n.startswith(json["prefix"])], "nextFileName": None})
        if "/file/ticks/" in url:
            from urllib.parse import unquote
            b = self.files[unquote(url.split("/file/ticks/")[1])]
            return Reply(content=b, headers={"x-bz-content-sha1": hashlib.sha1(b).hexdigest()})
        raise AssertionError(url)


def b2(srv):
    return CC.B2("id", "secret", http=srv, sleep=lambda s: None).sign_in()


KEY = CC.key_bytes(CC.new_key())
C = {"piece_mb": 0.01, "max_gb": 1, "keep_local_days": 10, "valid_from": "2026-12-22", "on": True}


def packed_day(tmp_path, day=DAY):
    d = part_dir(tmp_path, 1, dt.datetime.fromisoformat(day + "T09:15:00+05:30").timestamp(), n=300, day=day)
    for n in ("inputs", "audit"):
        TP.pack(d / f"{n}.swz")
        (d / f"{n}.swz").unlink()
    (tmp_path / "recordings").mkdir(exist_ok=True)
    (tmp_path / "recordings" / f"upstox_{day}_minutes.parquet").write_bytes(b"minutes" * 5000)
    (tmp_path / "live.db").write_bytes(b"never")
    (tmp_path / "upstox_token.json").write_bytes(b"never")
    return d


def test_a_day_goes_up_locked_and_comes_back_the_same(tmp_path):
    d, srv = packed_day(tmp_path), Backblaze()
    st = CC.upload_day(tmp_path, DAY, b2(srv), KEY, C, log=lambda x: None)
    assert st["done"] and st["files"] == 4 and st["checked"] and len(srv.files) > 5
    blob = b"".join(srv.files.values()) + " ".join(srv.files).encode()
    assert b"minutes" not in blob and b"NSE_EQ" not in blob and b"recordings" not in blob and all(b.startswith(CC.MAGIC) for b in srv.files.values())
    out = tmp_path / "back"
    assert CC.restore(DAY, out, b2(srv), KEY, log=lambda x: None) == 4
    rel = (d / "inputs.swp").relative_to(tmp_path)
    assert (out / rel).read_bytes() == (tmp_path / rel).read_bytes() and list(TP.lines(out / rel)) == some_lines(OPEN, 300)
    assert not (out / "live.db").exists() and not any("delete" in c or "hide" in c for c in srv.calls)
    with pytest.raises(CC.CloudError, match="wrong key"):
        CC.restore(DAY, tmp_path / "b2", b2(srv), CC.key_bytes(CC.new_key()), log=lambda x: None)
    n = next(x for x in srv.files if "contents" not in x)
    srv.files[n] = srv.files[n][:-1] + bytes([srv.files[n][-1] ^ 1])
    with pytest.raises(CC.CloudError, match="wrong key, or the piece was changed"):
        CC.restore(DAY, tmp_path / "b3", b2(srv), KEY, log=lambda x: None)


def test_a_stopped_upload_goes_on_and_a_lost_piece_is_noticed(tmp_path):
    packed_day(tmp_path)
    srv, n = Backblaze(), [0]

    def stop():
        n[0] += 1
        return n[0] > 3
    assert CC.upload_day(tmp_path, DAY, b2(srv), KEY, C, log=lambda x: None, should_stop=stop) is None
    first = dict(srv.files)
    assert len(first) == 3
    srv.fail = [("up", 503), ("up", 401), ("b2_get_upload_url", 500)]
    st = CC.upload_day(tmp_path, DAY, b2(srv), KEY, C, log=lambda x: None)
    assert st["done"] and all(srv.files[k] == v for k, v in first.items())       # not sent again
    p = tmp_path / CC.DIR / f"{DAY}.json"
    x = json.loads(p.read_text())
    x.pop("done")
    p.write_text(json.dumps(x))
    lost = next(k for k in srv.files if "contents" not in k)
    del srv.files[lost]
    with pytest.raises(CC.CloudError, match="missing or different"):
        CC.upload_day(tmp_path, DAY, b2(srv), KEY, C, log=lambda x: None)
    assert CC.upload_day(tmp_path, DAY, b2(srv), KEY, C, log=lambda x: None)["done"] and lost in srv.files
    assert "secret" not in p.read_text()


def test_a_slow_line_still_gets_a_piece_through():
    """3.97: a piece had to leave within the 20 seconds meant for one step, so on Mandeep's line none of 64 MB did."""
    import http.server
    import threading
    import time
    import requests

    class Slow(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            left, h = int(self.headers["Content-Length"]), hashlib.sha1()
            while left:
                b = self.rfile.read(min(left, 65536))
                h.update(b)
                left -= len(b)
                time.sleep(.01)
            o = json.dumps({"fileId": "f", "fileName": "tape/a", "contentLength": int(self.headers["Content-Length"]),
                            "contentSha1": h.hexdigest()}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(o)))
            self.end_headers()
            self.wfile.write(o)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    srv.socket.setsockopt(1, 8, 65536)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    web = requests.Session()
    web.trust_env = False
    send = web.request
    web.request = lambda method, url, timeout=None, **k: send(method, url, timeout=(1, 30), **k)      # 1 s here, 20 s for real
    up = CC.B2("k", "s", http=web, sleep=lambda s: None)
    up._host = lambda u: u
    up._slot = {"uploadUrl": f"http://127.0.0.1:{srv.server_port}/up", "authorizationToken": "u"}
    up._call = lambda *a: pytest.fail("the first try did not go through")
    t, data = time.time(), bytes(20_000_000)
    try:
        assert up.upload("tape/a", data) == {"id": "f", "sha1": hashlib.sha1(data).hexdigest(), "bytes": len(data)}
    finally:
        srv.shutdown()
    assert time.time() - t > 1.5                                           # longer than one step may take


def test_pieces_of_another_size_are_not_counted(tmp_path):
    srv, key = Backblaze(), CC.key_bytes(CC.new_key())
    packed_day(tmp_path)
    sent = CC.upload_day(tmp_path, DAY, b2(srv), key, C)
    st = CC.load(tmp_path, DAY + ".json")
    assert st["piece_bytes"] == 10_000 and sent["done"]
    st.pop("done")
    CC.save(tmp_path, DAY + ".json", dict(st, piece_bytes=64_000_000))       # an upload begun with other cuts
    n = srv.calls.count("up")
    assert CC.upload_day(tmp_path, DAY, b2(srv), key, C)["done"]
    assert srv.calls.count("up") - n == len(st["pieces"]) + 1
    assert CC.restore(DAY, tmp_path / "back", b2(srv), key, print) == st["files"]


def test_what_the_cloud_copy_refuses(tmp_path):
    packed_day(tmp_path)
    with pytest.raises(CC.CloudError, match="whole account"):
        b2(Backblaze(bucket=None))
    with pytest.raises(CC.CloudError, match="not its own"):
        b2(Backblaze(host="https://evil.example.com"))
    with pytest.raises(CC.CloudError, match="not its own"):
        b2(Backblaze(host="https://xbackblazeb2.com"))
    assert not b2(Backblaze(public=True)).private() and b2(Backblaze()).private()
    with pytest.raises(CC.CloudError, match="own limit"):
        CC.upload_day(tmp_path, DAY, b2(Backblaze()), KEY, dict(C, max_gb=0.00001), log=lambda x: None)
    srv = Backblaze()
    srv.fail = [("up", 403)]
    b2(srv).upload("a", b"x")
    part_dir(tmp_path, 9, OPEN + 9000, n=5)
    with pytest.raises(CC.CloudError, match="not packed"):
        CC.files_of(tmp_path, DAY)
    with pytest.raises(CC.CloudError):
        CC.key_bytes("ABCD")
    src = open(CC.__file__).read()
    assert "b2_delete" not in src and "b2_hide" not in src


def test_the_evening_step_packs_uploads_and_only_then_clears(tmp_path, monkeypatch):
    now = dt.datetime(2026, 12, 23, 20, 0, tzinfo=IST)
    raw = part_dir(tmp_path, 1, OPEN, n=80)
    log = []
    rule = {"on": True, "level": 3, "block_mb": 5, "keep_raw_days": None}
    monkeypatch.setattr(TP, "cfg", lambda: rule)
    r = CC.run(tmp_path, now, log.append)
    assert r["ready"] is False and r["error"] is None and r["packed"] == {DAY: ["audit.swz", "inputs.swz"]} and r["uploaded"] == []
    assert {f.name for f in raw.iterdir()} == {"inputs.swp", "audit.swp", "inputs.swz", "audit.swz", "manifest.json"}      # nothing is removed
    assert CC.run(tmp_path, now, log.append)["packed"] == {} and len(CC.files_of(tmp_path, DAY)) == 3
    rule["keep_raw_days"] = 2
    later = part_dir(tmp_path, 1, OPEN + 86400, n=10, day="2026-12-23")
    CC.run(tmp_path, now + dt.timedelta(days=1), log.append)
    assert (raw / "inputs.swz").exists() and (later / "inputs.swz").exists() and (later / "inputs.swp").exists()
    rule["keep_raw_days"] = 1
    good = (raw / "inputs.swp").read_bytes()
    TP.pack(later / "inputs.swz", raw / "inputs.swp")                     # the pack of another recording: the file stays
    CC.run(tmp_path, now + dt.timedelta(days=1), log.append)
    assert (raw / "inputs.swz").exists() and not (raw / "audit.swz").exists() and "another recording" in " ".join(log)
    (raw / "inputs.swp").write_bytes(good)
    CC.run(tmp_path, now + dt.timedelta(days=1), log.append)
    assert {f.name for f in raw.iterdir()} == {"inputs.swp", "audit.swp", "manifest.json"} and (later / "inputs.swz").exists()
    import shutil
    shutil.rmtree(later.parent)
    srv = Backblaze()
    monkeypatch.setattr(CC, "ready", lambda: True)
    monkeypatch.setattr(CC, "connect", lambda: (b2(srv), KEY))
    r = CC.run(tmp_path, now, log.append)
    assert r["uploaded"] == [DAY] and r["removed"] == [] and r["error"] is None and CC.view(tmp_path)["days"][0]["done"]
    conf = dict(CC.cfg(), keep_local_days=3)
    for day in ("2026-12-23", "2026-12-24", "2026-12-28"):
        (tmp_path / tape.ACTIVE / day).mkdir(parents=True)
    keep = dict(srv.files)
    lost = next(k for k in keep if "contents" not in k)
    del srv.files[lost]
    assert CC.rotate(tmp_path, conf, b2(srv), "2026-12-29", log.append) == [] and (raw / "inputs.swp").exists()
    srv.files = keep
    assert CC.rotate(tmp_path, conf, b2(srv), "2026-12-29", log.append) == [DAY]
    assert not (raw / "inputs.swp").exists() and (raw / "manifest.json").exists()
    monkeypatch.setattr(CC, "connect", lambda: (_ for _ in ()).throw(CC.CloudError("The bucket is public")))
    r = CC.run(tmp_path, now, log.append)
    assert r["error"] == "The bucket is public" and CC.view(tmp_path)["last"]["error"]


def test_setup_saves_only_when_everything_worked():
    from radar import vault
    from tools import cloud_setup as S
    said = []
    say = lambda x: said.append(x)
    srv = Backblaze()
    make = lambda k, s: CC.B2(k, s, http=srv, sleep=lambda x: None)

    def run(answers, srv_make=make):
        it = iter(answers)
        last = lambda: next(s.strip().split("-")[-1] for s in reversed(said) if s.startswith("    "))
        return S.main(ask=lambda q: (last() if (a := next(it)) == "LAST" else a), hidden=lambda q: "secret", say=say, make=srv_make)
    assert run(["id", "", "WRONG"]) == 1 and vault.find_secret("tape_box_key") is None
    assert run(["id"], lambda k, s: CC.B2(k, s, http=Backblaze(public=True), sleep=lambda x: None)) == 1 and vault.find_secret("b2_key_id") is None
    assert run(["id", "", "LAST"]) == 0
    box = vault.find_secret("tape_box_key")
    assert vault.find_secret("b2_app_key") == "secret" and len(CC.key_bytes(box)) == 32 and CC.ready()
    assert run(["id2"]) == 0 and vault.find_secret("tape_box_key") == box and vault.find_secret("b2_key_id") == "id2"
    assert not any("secret" in s and "applicationKey" not in s for s in said)


def test_the_2027_holidays_are_known():
    from live import session as S
    days = sorted(S.holidays(2027))
    assert len(days) == 10 and all(dt.date.fromisoformat(d).weekday() < 5 for d in days)
    assert S.session(dt.date(2027, 1, 26)) is None and S.session(dt.date(2027, 1, 27))["kind"] == "regular"
