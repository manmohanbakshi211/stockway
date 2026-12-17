"""3.86 the order book, all of Dhan's depth (live/book.py, rules/depth.json): 3 more 200-level sockets that follow the
newest alerts' stocks and one 20-level socket of up to 50 books; minute rows to data/book/, the alert keeps its
stock's book. Record only. Offline: a local websocket server speaks Dhan's depth protocol."""
import asyncio
import datetime as dt
import json
import struct
import threading
import time

import pandas as pd

from live import book as B
from live.clock import IST


def p200(sid, side, levels, seg=1):
    rows = b"".join(struct.pack("<dII", p, q, o) for p, q, o in levels)
    return struct.pack("<hBBiI", 12 + len(rows), 41 if side == "bid" else 51, seg, sid, len(levels)) + rows


def p20(sid, side, levels, seg=1, seq=987654):
    lv = list(levels) + [(0.0, 0, 0)] * (20 - len(levels))
    rows = b"".join(struct.pack("<dII", p, q, o) for p, q, o in lv)
    return struct.pack("<hBBiI", 12 + len(rows), 41 if side == "bid" else 51, seg, sid, seq) + rows


def test_20_level_packets_are_read_with_dhans_layout():
    buf = p20(2885, "bid", [(1300.0, 500, 3), (1299.9, 800, 5)]) + p20(2885, "ask", [(1300.1, 400, 2)]) \
        + p20(11536, "bid", [(400.0, 10, 1)], seg=2)
    out = B.parse20(buf)
    assert [(s, i, side) for s, i, side, _ in out] == [(1, 2885, "bid"), (1, 2885, "ask"), (2, 11536, "bid")]
    assert out[0][3] == [(1300.0, 500, 3), (1299.9, 800, 5)]                       # empty rows dropped
    assert B.parse20(p20(1, "bid", [(1.0, 1, 1)])[:200]) == []                     # cut short: nothing guessed
    assert B.parse20(struct.pack("<hBBiH", 10, 50, 1, 0, 805)) == []               # a disconnect is not a book


def _book(tmp_path, monkeypatch, **c):
    monkeypatch.setattr(B, "cfg", lambda: {**B.DEFAULTS, "on": True, **c})
    return B.OrderBook("1100", lambda: "TOKEN-xyz", tmp_path, log=lambda m: None)


def test_slots_follow_the_newest_alerts_and_hold_their_stock(tmp_path, monkeypatch):
    ob = _book(tmp_path, monkeypatch, hold_min=15)
    t0 = 1_000_000.0
    assert ob.want("RELIANCE", "NSE_EQ", 2885, t0) and ob.want("TCS", "NSE_EQ", 11536, t0 + 60)
    assert ob.want("VBL", "NSE_EQ", 18921, t0 + 120)
    assert not ob.want("INFY", "NSE_EQ", 1594, t0 + 300)                           # all three inside their hold
    assert not ob.want("TCS", "NSE_EQ", 11536, t0 + 400)                           # already held: its hold renews
    ob.books[(200, "RELIANCE")] = {"bid": [(1.0, 1, 1)], "ask": [(1.1, 1, 1)], "ts": time.time()}
    assert ob.want("INFY", "NSE_EQ", 1594, t0 + 15 * 60 + 1)                       # RELIANCE's 15 min are over
    held = sorted(s["inst"][0] for s in ob.slots)
    assert held == ["INFY", "TCS", "VBL"] and (200, "RELIANCE") not in ob.books
    assert next(s for s in ob.slots if s["inst"][0] == "INFY")["gen"] == 2


def test_the_20_level_list_changes_at_most_once_a_minute(tmp_path, monkeypatch):
    ob = _book(tmp_path, monkeypatch, d20_max=3, min_reconnect_s=60)
    lst = {f"S{i}": ("NSE_EQ", i) for i in range(5)}
    assert ob.set_list(lst, 100.0) and list(ob.d20["insts"]) == ["S0", "S1", "S2"]
    assert not ob.set_list({"S9": ("NSE_EQ", 9)}, 130.0)                            # too soon
    assert not ob.set_list(lst, 300.0)                                              # the same list
    ob.books[(20, "S0")] = {"bid": [], "ask": [], "ts": 1.0}
    assert ob.set_list({"S9": ("NSE_EQ", 9)}, 300.0) and (20, "S0") not in ob.books and ob.d20["gen"] == 2


def test_the_freshest_book_is_read_minute_rows_are_saved_and_the_alert_keeps_it(tmp_path, monkeypatch):
    ob = _book(tmp_path, monkeypatch, fresh_s=30)
    now = time.time()
    ob.books[(20, "TCS")] = {"bid": [(100.0, 900, 9), (99.9, 100, 1)], "ask": [(100.1, 100, 1)], "ts": now}
    v = ob.view("TCS")
    assert v["levels"] == 20 and v["bid_qty"] == 1000 and v["imb"] == 0.8182
    ob.books[(200, "TCS")] = {"bid": [(100.0, 100, 1)], "ask": [(100.1, 300, 3)], "ts": now}
    assert ob.view("TCS")["levels"] == 200 and ob.fact("TCS")["imb"] == -0.5       # 200 levels first
    ob.books[(200, "TCS")]["ts"] = now - 60
    assert ob.view("TCS")["levels"] == 20                                          # stale 200: the 20-level one
    assert ob.view("NONE") is None and ob.fact("NONE") is None
    m = dt.datetime(2026, 12, 21, 10, 16, 5, tzinfo=IST)
    ob.books[(20, "TCS")]["ts"] = time.time()
    ob.tick(m)
    ob.flush(sync=True)
    df = pd.read_parquet(tmp_path / "book" / "2026-12-21.parquet")
    assert list(df["sym"]) == ["TCS"] and df["levels"].iloc[0] == 20


class FakeDepth:
    """A local websocket server speaking Dhan's depth feed: JSON requests in, bid / ask packets out."""

    def __init__(self):
        self.reqs, self.paths, self.port = [], [], None
        self.ready = threading.Event()
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self._run, daemon=True).start()
        assert self.ready.wait(10)

    def _run(self):
        import websockets
        asyncio.set_event_loop(self.loop)

        async def handler(ws):
            path = ws.request.path
            self.paths.append(path)
            async for m in ws:
                d = json.loads(m)
                self.reqs.append((path, d))
                if "InstrumentList" in d:                                       # 20 levels
                    out = b"".join(p20(int(x["SecurityId"]), side, [(100.0, 700 if side == "bid" else 300, 2)])
                                   for x in d["InstrumentList"] for side in ("bid", "ask"))
                else:                                                           # 200 levels, one instrument
                    sid = int(d["SecurityId"])
                    out = p200(sid, "bid", [(50.0, 100, 1)] * 3) + p200(sid, "ask", [(50.1, 100, 1)])
                await ws.send(out)

        async def main():
            async with websockets.serve(handler, "127.0.0.1", 0) as srv:
                self.port = srv.sockets[0].getsockname()[1]
                self.ready.set()
                await asyncio.Future()
        self.loop.run_until_complete(main())


def _wait(cond, t=15.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_the_sockets_subscribe_read_and_move_end_to_end(tmp_path, monkeypatch):
    srv = FakeDepth()
    monkeypatch.setattr(B, "URL200", f"ws://127.0.0.1:{srv.port}/two?token={{token}}&clientId={{cid}}")
    monkeypatch.setattr(B, "URL20", f"ws://127.0.0.1:{srv.port}/twenty?token={{token}}&clientId={{cid}}")
    ob = _book(tmp_path, monkeypatch, slots=3, fresh_s=30, min_reconnect_s=0)
    ob.start()
    try:
        ob.want("RELIANCE", "NSE_EQ", 2885)
        ob.set_list({"TCS": ("NSE_EQ", 11536), "VBL": ("NSE_EQ", 18921)})
        assert _wait(lambda: ob.view("RELIANCE") and ob.view("TCS") and ob.view("VBL"))
        r = ob.view("RELIANCE")
        assert r["levels"] == 200 and r["bid_qty"] == 300 and r["ask_qty"] == 100
        assert ob.view("TCS")["levels"] == 20 and ob.view("TCS")["imb"] == 0.4
        two = [d for p, d in srv.reqs if p.startswith("/two")]
        assert two == [{"RequestCode": 23, "ExchangeSegment": "NSE_EQ", "SecurityId": "2885"}]
        twenty = [d for p, d in srv.reqs if p.startswith("/twenty")]
        assert twenty[0]["RequestCode"] == 23 and twenty[0]["InstrumentCount"] == 2
        for s in ob.slots:                                                     # hold over: the next alert moves a slot
            s["since"] -= 3600
        ob.want("INFY", "NSE_EQ", 1594)
        ob.want("SBIN", "NSE_EQ", 3045)
        ob.want("ITC", "NSE_EQ", 1660)
        assert _wait(lambda: all(ob.view(x) is not None for x in ("INFY", "SBIN", "ITC")))
        assert sorted(s["inst"][0] for s in ob.slots) == ["INFY", "ITC", "SBIN"]
        assert len([p for p in srv.paths if p.startswith("/two")]) >= 4          # one socket per instrument
    finally:
        ob.stop()


def test_limits_wiring_and_rules():
    import inspect
    from live import dhandepth as DD
    from live import engine as E
    c = json.loads(B.CFG_FILE.read_text())
    fixed = 2                                                                   # Nifty and Bank Nifty futures (dhandepth)
    assert c["on"] is True and fixed + c["slots"] <= 5 and 1 <= c["d20_connections"] <= 5 and c["d20_max"] <= 50
    assert "full-depth-api" in B.URL200 and "twentydepth" in B.URL20 and "full-depth-api" in DD.URL
    src = inspect.getsource(E.LiveEngine)
    assert "self._book_alert(a, now)" in src and "self.book.tick(now)" in src and src.count("self._stop_book()") == 2
    assert "self._start_book(lab)" in inspect.getsource(E.LiveEngine._start_depth)
