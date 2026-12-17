"""3.85 (Mandeep, 18 Dec 2026: "jo dhan se aa rha hai vo sab main karo or upstox wala backup mein rakho. aur seedha live
karo"): Dhan's Live Market Feed is the main price feed (live/dhanmain.py, its own process), Upstox the backup (live/
feeds.py router). Offline: a local websocket server speaks Dhan's protocol (JSON requests in, binary packets out, built
with the byte layouts the official DhanHQ-py 2.3.0 reads)."""
import asyncio
import json
import struct
import threading
import time
import types

from live import dhanmain as DM
from live import feeds as FD

EX_TOK = {"NSE_EQ|INE002A01018": "2885"}
IMAP = {"NSE_INDEX|Nifty 50": 13, "NSE_INDEX|India VIX": 21}


def test_upstox_keys_map_to_dhan_ids():
    assert DM.dhan_id("NSE_FO|144259", EX_TOK, IMAP) == ("NSE_FNO", 144259, DM.FULL)
    assert DM.dhan_id("NSE_EQ|INE002A01018", EX_TOK, IMAP) == ("NSE_EQ", 2885, DM.FULL)
    assert DM.dhan_id("NSE_INDEX|Nifty 50", EX_TOK, IMAP) == ("IDX_I", 13, DM.TICKER)      # indices: ticker mode
    assert DM.dhan_id("NSE_EQ|UNKNOWN", EX_TOK, IMAP) is None and DM.dhan_id("BSE_FO|1", EX_TOK, IMAP) is None
    ms = DM.sub_messages(21, [("NSE_FNO", i) for i in range(150)] + [("NSE_EQ", 2885)])
    assert len(ms) == 2 and json.loads(ms[0])["InstrumentCount"] == 100
    assert {"ExchangeSegment": "NSE_EQ", "SecurityId": "2885"} in json.loads(ms[0])["InstrumentList"] + json.loads(ms[1])["InstrumentList"]


def full(sid, ltp, ltt, seg=2, vol=1000, oi=5000, bid=None, ask=None):
    body = struct.pack("<fHIfIIIIIIffff", ltp, 75, ltt, ltp - 0.5, vol, 11, 22, oi, oi, oi, ltp - 2, 0.0, ltp + 3, ltp - 4)
    depth = struct.pack("<IIHHff", 600, 700, 3, 4, bid if bid is not None else ltp - 0.05,
                        ask if ask is not None else ltp + 0.05) + b"\0" * 80
    return struct.pack("<BHBI", 8, 162, seg, sid) + body + depth


def ticker(sid, ltp, ltt, seg=0):
    return struct.pack("<BHBI", 2, 16, seg, sid) + struct.pack("<fI", ltp, ltt)


def prevclose(sid, pc, seg=2):
    return struct.pack("<BHBI", 6, 16, seg, sid) + struct.pack("<fI", pc, 0)


def _feed():
    f = DM.DhanMainFeed("1100", lambda: "TOKEN-abc", None, lambda m: None, spawn=False)
    f.subscribe({"NSE_FO|144259": ("NSE_FNO", 144259, 21), "NSE_INDEX|Nifty 50": ("IDX_I", 13, 15)})
    return f


def test_packets_become_the_apps_ticks_and_trade_times_are_read_safely():
    f = _feed()
    now = time.time()
    ist = int(now) + DM.IST_OFF                               # Dhan writing Indian time as epoch
    pk = DM.parse(prevclose(144259, 99.0) + full(144259, 101.2, ist, bid=101.1, ask=101.3) + ticker(13, 26010.5, ist))
    t = f.to_ticks(pk, now)
    o = next(x for x in t if x["key"] == "NSE_FO|144259")
    assert o["ltp"] == 101.2 and o["bid"] == 101.1 and o["ask"] == 101.3 and o["vol"] == 1000 and o["oi"] == 5000
    assert o["ltq"] == 75 and o["cp"] == 99.0 and o["day_h"] == 104.2 and "ltt" not in o    # no trade time until it's known
    ix = next(x for x in t if x["key"] == "NSE_INDEX|Nifty 50")
    assert ix["ltp"] == 26010.5 and "bid" not in ix
    for _ in range(20):                                       # the session's first prices tell the clock
        f.to_ticks(DM.parse(full(144259, 101.2, ist)), now)
    assert f.ltt_off == DM.IST_OFF
    t2 = f.to_ticks(DM.parse(full(144259, 101.4, ist)), now)[0]
    assert abs(t2["ltt"] / 1000 - int(now)) < 1 and "cp" not in t2                     # cp only once
    g = _feed()
    for _ in range(20):
        g.to_ticks(DM.parse(full(144259, 101.2, int(now))), now)
    assert g.ltt_off == 0
    h = _feed()
    for _ in range(30):                                       # an old last trade (yesterday) decides nothing
        h.to_ticks(DM.parse(full(144259, 101.2, int(now) - 86400)), now)
    assert h.ltt_off is None
    assert f.to_ticks(DM.parse(full(999, 1.0, ist)), now) == []                          # not subscribed: ignored


class FakeUpstox:
    def __init__(self):
        self.subs, self.unsubs = {}, []
        self.connected, self.last_msg, self.msgs = True, time.time(), 0
        self.on_ticks = None

    def subscribe(self, keys, mode):
        for k in keys:
            self.subs.setdefault(mode, set()).add(k)

    def unsubscribe(self, keys):
        self.unsubs += list(keys)
        for v in self.subs.values():
            v.difference_update(keys)

    def start(self):
        pass

    def stop(self):
        pass


class FakeDhan:
    def __init__(self):
        self.subs, self.unsubs = {}, []
        self.connected, self.last_msg, self.on_ticks = True, time.time(), None
        self.n_conn = 2

    def subscribe(self, items):
        self.subs.update(items)

    def unsubscribe(self, keys):
        self.unsubs += list(keys)
        for k in keys:
            self.subs.pop(k, None)

    def view(self):
        return {"instruments": len(self.subs)}


def _router():
    up, dh, got = FakeUpstox(), FakeDhan(), []
    r = FD.FeedRouter(up, got.extend, log=lambda m: None, dhan=dh,
                      dhan_map=lambda k: DM.dhan_id(k, EX_TOK, IMAP), is_open=lambda: True)
    return r, up, dh, got


def test_dhan_leads_upstox_backs_up_and_prices_never_go_back_in_time():
    r, up, dh, got = _router()
    K, ONLY_UP = "NSE_FO|144259", "BSE_FO|9"
    r.subscribe([K, "NSE_INDEX|Nifty 50", ONLY_UP], "option_greeks")
    assert set(dh.subs) == {K, "NSE_INDEX|Nifty 50"} and ONLY_UP in up.subs["option_greeks"]
    s0 = 1797590000
    dh.on_ticks([{"key": K, "ltp": 101.2, "ltt": s0 * 1000, "bid": 101.1, "ask": 101.3}])
    assert got[-1]["ltp"] == 101.2
    # Upstox: same trade second -> held back, but its greeks are kept for Dhan's next tick
    up.on_ticks([{"key": K, "ltp": 101.0, "ltt": s0 * 1000 + 300, "delta": 0.52, "iv": 14.1},
                 {"key": ONLY_UP, "ltp": 5.0, "ltt": s0 * 1000}])
    assert [t["key"] for t in got[-1:]] == [ONLY_UP] and r.n["upstox_dropped"] == 1 and r.n["upstox_only"] == 1
    dh.on_ticks([{"key": K, "ltp": 101.25, "ltt": s0 * 1000}])
    assert got[-1]["delta"] == 0.52 and got[-1]["iv"] == 14.1 and got[-1]["ltp"] == 101.25
    # Upstox shows a newer trade first: it passes; Dhan's older tick that follows does not
    up.on_ticks([{"key": K, "ltp": 101.6, "ltt": (s0 + 2) * 1000}])
    assert got[-1]["ltp"] == 101.6 and r.n["upstox_newer"] == 1
    n = len(got)
    dh.on_ticks([{"key": K, "ltp": 101.4, "ltt": (s0 + 1) * 1000}])
    assert len(got) == n and r.n["dhan_older"] == 1
    # Dhan quiet on this one instrument for key_stale_s: Upstox carries it
    r.d_seen[K] = time.time() - 60
    up.on_ticks([{"key": K, "ltp": 101.7, "ltt": (s0 + 2) * 1000}])
    assert got[-1]["ltp"] == 101.7
    # the whole Dhan feed quiet: every Upstox tick passes (the backup), one log line each way
    logs = []
    r.log = logs.append
    r.tick_dhan(time.time())
    dh.last_msg = time.time() - 30
    r.d_seen[K] = time.time()
    up.on_ticks([{"key": K, "ltp": 101.8, "ltt": (s0 + 2) * 1000}])
    assert got[-1]["ltp"] == 101.8 and r.n["upstox_backup"] == 1
    r.tick_dhan(time.time())
    assert logs and "Upstox (backup)" in logs[-1]
    dh.last_msg = time.time()
    r.tick_dhan(time.time())
    assert "back" in logs[-1]
    assert r.connected and r.last_msg >= dh.last_msg and r.view()["main"] == "Dhan"


def test_extra_strikes_only_on_dhan_and_the_cross_check():
    r, up, dh, got = _router()
    A, B, C = "NSE_FO|1", "NSE_FO|2", "NSE_FO|3"
    r.subscribe([A], "option_greeks")
    assert r.set_dhan_extra({B, C}) == 2 and {A, B, C} <= set(dh.subs) and B not in up.subs["option_greeks"]
    r.set_dhan_extra({C, A})                                   # B no longer wanted; A is Upstox's too: kept
    assert B in dh.unsubs and A not in dh.unsubs and A in dh.subs
    r.unsubscribe([C])                                         # an Upstox unsubscribe never drops a Dhan-only strike
    assert C in dh.subs
    s = 1797590000
    dh.on_ticks([{"key": A, "ltp": 10.0, "ltt": s * 1000}])
    up.on_ticks([{"key": A, "ltp": 10.01, "ltt": s * 1000}])
    x = r.dhan_cross_check()
    assert x["compared"] == 1 and x["match_pct"] == 100.0


def test_without_dhan_the_router_is_exactly_as_before():
    up, got = FakeUpstox(), []
    r = FD.FeedRouter(up, got.extend, log=lambda m: None)
    r.subscribe(["NSE_FO|1"], "option_greeks")
    up.on_ticks([{"key": "NSE_FO|1", "ltp": 5.0}])
    assert got == [{"key": "NSE_FO|1", "ltp": 5.0}] and r.set_dhan_extra({"NSE_FO|2"}) == 0
    assert r.view()["main"] == "Upstox" and r.view()["dhan"] is None


# ----------------------------------------------------------------------------- the feed process, end to end
class FakeDhanServer:
    """A local websocket server speaking Dhan's v2 feed: JSON requests in, binary packets out."""

    def __init__(self, reason_after=None, reason=806, once=False):
        self.reqs, self.conns, self.port, self.urls = [], 0, None, []
        self.reason_after, self.reason, self.once = reason_after, reason, once
        self.ready = threading.Event()
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self._run, daemon=True).start()
        assert self.ready.wait(10)

    def _run(self):
        import websockets
        asyncio.set_event_loop(self.loop)

        async def handler(ws):
            self.conns += 1
            try:
                self.urls.append(ws.request.path)
            except Exception:
                pass
            async for m in ws:
                d = json.loads(m)
                self.reqs.append(d)
                if d["RequestCode"] in (15, 21):
                    out = b""
                    for x in d["InstrumentList"]:
                        sid = int(x["SecurityId"])
                        out += ticker(sid, 26000.0, int(time.time())) if x["ExchangeSegment"] == "IDX_I" \
                            else full(sid, 100.0 + sid % 7, int(time.time()), seg=2 if x["ExchangeSegment"] == "NSE_FNO" else 1)
                    await ws.send(out)
                    if self.reason_after and len(self.reqs) >= self.reason_after and not (self.once and self.conns > 1):
                        await ws.send(struct.pack("<BHBIH", 50, 10, 2, 0, self.reason))

        async def main():
            async with websockets.serve(handler, "127.0.0.1", 0) as srv:
                self.port = srv.sockets[0].getsockname()[1]
                self.ready.set()
                await asyncio.Future()
        self.loop.run_until_complete(main())


def _wait(cond, t=20.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_the_feed_process_subscribes_on_its_connections_and_delivers_ticks():
    srv = FakeDhanServer()
    got, status = [], []
    f = DM.DhanMainFeed("1100", lambda: "TOKEN-abc", got.extend, status.append, n_conn=2, cap=3,
                        url_fmt=f"ws://127.0.0.1:{srv.port}/?token={{token}}&clientId={{cid}}")
    f.subscribe({f"NSE_FO|{i}": ("NSE_FNO", i, 21) for i in range(1, 5)})
    f.subscribe({"NSE_INDEX|Nifty 50": ("IDX_I", 13, 15)})
    f.start()
    try:
        assert _wait(lambda: len({t["key"] for t in got}) >= 5), status
        assert {t["key"] for t in got} == {f"NSE_FO|{i}" for i in range(1, 5)} | {"NSE_INDEX|Nifty 50"}
        assert _wait(lambda: f.connected and f.view()["up"] == 2)
        assert srv.conns == 2                                             # two connections, never more
        codes = {d["RequestCode"] for d in srv.reqs}
        assert codes == {15, 21}
        assert all(d["InstrumentCount"] <= 100 for d in srv.reqs)
        assert f.proc.pid != __import__("os").getpid() and f.msgs >= 1
        f.subscribe({"NSE_FO|9": ("NSE_FNO", 9, 21)})                     # 6th: room for 6 (2 x cap 3)
        assert _wait(lambda: any(t["key"] == "NSE_FO|9" for t in got))
        f.subscribe({"NSE_FO|10": ("NSE_FNO", 10, 21)})                   # 7th: both connections full - never sent
        time.sleep(1.0)
        assert not any(x["SecurityId"] == "10" for d in srv.reqs for x in d["InstrumentList"])
        f.unsubscribe(["NSE_FO|1"])
        assert _wait(lambda: any(d["RequestCode"] == 22 and d["InstrumentList"][0]["SecurityId"] == "1" for d in srv.reqs))
    finally:
        f.stop()
    assert _wait(lambda: not f.proc.is_alive(), 10)
    assert all("TOKEN-abc" not in s for s in status)


def test_a_fatal_disconnect_stops_that_connection_for_the_day():
    srv = FakeDhanServer(reason_after=1)
    got, status = [], []
    f = DM.DhanMainFeed("1100", lambda: "TOKEN-abc", got.extend, status.append, n_conn=1, cap=10,
                        url_fmt=f"ws://127.0.0.1:{srv.port}/?token={{token}}&clientId={{cid}}")
    f.subscribe({"NSE_FO|1": ("NSE_FNO", 1, 21)})
    f.start()
    try:
        assert _wait(lambda: f.dead is not None, 20), status
        assert "Data APIs plan" in f.dead and any("Data APIs plan" in s for s in status)
        time.sleep(2.0)
        assert srv.conns == 1                                             # no reconnect hammering
    finally:
        f.stop()


def test_rules_engine_and_system_page_wiring():
    import inspect
    from live import engine as E
    c = FD.dhan_cfg()
    assert c["main"] is True and 1 <= c["connections"] <= 5 and c["max_per_connection"] <= 5000
    assert c["index_map"]["NSE_INDEX|Nifty 50"] == 13 and c["index_map"]["NSE_INDEX|Nifty Bank"] == 25
    src = inspect.getsource(E.LiveEngine)
    assert "dhan=dhan, dhan_map=dmap" in src and "self.opt_dhan = self._dhan_extra(today, want)" in src
    assert "if getattr(self.feed, \"dhan\", None) is not None:\n            return" in inspect.getsource(E.LiveEngine._start_dhanfeed)
    e = types.SimpleNamespace(cfg=lambda: {"lab": {}}, uni=None, log=lambda m: None)
    assert E.LiveEngine._dhan_main(e) == (None, None)                     # no Dhan client id: Upstox only, as before


def test_the_guard_sets_dhan_aside_when_its_prices_disagree_and_brings_it_back():
    r, up, dh, got = _router()
    logs = []
    r.log = logs.append
    keys = [f"NSE_FO|{i}" for i in range(1, 61)]
    r.subscribe(keys, "option_greeks")
    s = 1797590000
    dh.on_ticks([{"key": k, "ltp": 1000.0, "ltt": s * 1000} for k in keys])        # Dhan 100x off (say, paise)
    up.on_ticks([{"key": k, "ltp": 10.0, "ltt": s * 1000} for k in keys])
    x = r.dhan_cross_check()
    assert x["compared"] == 60 and x["match_pct"] == 0.0 and r.dhan_bad and not r.dhan_healthy()
    assert "set aside" in logs[-1]
    n = len(got)
    dh.on_ticks([{"key": keys[0], "ltp": 1001.0, "ltt": (s + 1) * 1000}])           # compared only, never applied
    assert len(got) == n and r.n["dhan_set_aside"] == 1
    up.on_ticks([{"key": keys[0], "ltp": 10.1, "ltt": (s + 1) * 1000}])             # Upstox carries the prices
    assert got[-1]["ltp"] == 10.1
    dh.on_ticks([{"key": k, "ltp": 10.0, "ltt": (s + 2) * 1000} for k in keys])     # agree again
    up.on_ticks([{"key": k, "ltp": 10.0, "ltt": (s + 2) * 1000} for k in keys])
    r.dhan_cross_check()
    assert r.dhan_bad is None and r.dhan_healthy() and "again" in logs[-1]


def test_the_engine_adds_every_stocks_strikes_beyond_upstoxs_budget_to_dhan():
    import datetime as dt
    from live import engine as E
    from tests.test_dhanfeed_383 import _world
    uni, st, ids = _world()
    for u in uni.underlyings.values():
        u.fut_key = None
    got = {}
    e = types.SimpleNamespace(uni=uni, state=st, feed=types.SimpleNamespace(set_dhan_extra=lambda ks: got.update(k=set(ks))))
    e._set_dhan_extra = lambda extra: E.LiveEngine._set_dhan_extra(e, extra)
    nifty_atm = [o.key for k, sides in uni.underlyings["NIFTY"].chains[dt.date(2026, 12, 29)].items() if k == 26000.0
                 for o in sides.values()]
    extra = E.LiveEngine._dhan_extra(e, dt.date(2026, 12, 18), set(nifty_atm))      # Upstox already has NIFTY ATM
    assert got["k"] == extra and not (extra & set(nifty_atm))
    syms = {next(u.symbol for u in uni.underlyings.values() for ch in u.chains.values() for s in ch.values()
                 for o in s.values() if o.key == k) for k in extra}
    assert syms == {"NIFTY", "RELIANCE"}
    ril = [k for k in extra if k.startswith("NSE_FO|5")]
    assert len(ril) == 2 * 7                                                         # RELIANCE +-3 strikes, both sides


def test_a_day_recorded_with_dhan_replays_its_dhan_only_options(monkeypatch):
    """3.88: replay = live - the strikes only Dhan streamed are in the day's recording; the replay feeds them too."""
    import datetime as dt
    import numpy as np
    import pandas as pd
    from live import replay as RP
    monkeypatch.setattr(FD, "dhan_cfg", lambda: {**FD.DEFAULTS["dhan"], "main": True, "valid_from": "2026-12-18"})

    def rec(day):
        r = types.SimpleNamespace(bars={}, close_ts=2_000_000.0, open_ts=1_000_000.0, d=dt.date.fromisoformat(day))
        r.m_ts = np.array([1_000_010.0, 1_000_010.0])
        r.m_key = np.array(["NSE_FO|1", "NSE_FO|2"], dtype=object)
        nan = float("nan")
        r.m_val = [tuple([10.0] + [nan] * (len(RP.COLS) - 1)), tuple([20.0] + [nan] * (len(RP.COLS) - 1))]
        r.c_ts, r.c, r.m_by_key = np.array([]), pd.DataFrame(), {"NSE_FO|1": 0, "NSE_FO|2": 1}
        return r
    uni = types.SimpleNamespace(underlyings={})
    f = RP.RecordingFeed(rec("2026-12-21"), None, uni, lambda t: None)
    f.subscribe(["NSE_FO|1"], "option_greeks")
    assert f.dhan == "recorded" and f.dhan_healthy()
    assert {t["key"] for t in f.ticks(1_000_000.0, 1_000_020.0)} == {"NSE_FO|1"}
    assert f.set_dhan_extra({"NSE_FO|2"}) == 1
    assert {t["key"] for t in f.ticks(1_000_000.0, 1_000_020.0)} == {"NSE_FO|1", "NSE_FO|2"}
    old = RP.RecordingFeed(rec("2026-12-17"), None, uni, lambda t: None)      # recorded before Dhan was the main feed
    assert old.dhan is None and old.set_dhan_extra({"NSE_FO|2"}) == 0 and not old.dhan_healthy()


def test_an_expired_token_is_handed_back_only_when_renewed_or_after_a_wait():
    import queue
    toks = ["OLD"]
    f = DM.DhanMainFeed("1100", lambda: toks[0], None, lambda m: None, spawn=False)
    f._token, f.cmd_q = "OLD", queue.Queue()
    f._hand_token(wait_s=0.2)
    assert f.cmd_q.empty()                                    # the same refused token: not at once
    time.sleep(0.4)
    assert f.cmd_q.get_nowait() == ("token", "OLD")           # only after the wait
    toks[0] = "NEW"
    f._hand_token(wait_s=60)
    assert f.cmd_q.get_nowait() == ("token", "NEW") and f._token == "NEW"


def test_an_expired_token_reconnects_with_the_renewed_one_end_to_end():
    srv = FakeDhanServer(reason_after=1, reason=807, once=True)
    toks = ["TOKEN-old"]
    got, status = [], []
    f = DM.DhanMainFeed("1100", lambda: toks[0], got.extend, status.append, n_conn=1, cap=10,
                        url_fmt=f"ws://127.0.0.1:{srv.port}/?token={{token}}&clientId={{cid}}")
    f.subscribe({"NSE_FO|1": ("NSE_FNO", 1, 21)})
    f.start()
    try:
        assert _wait(lambda: srv.conns >= 1 and any("token expired" in s for s in status), 20), status
        toks[0] = "TOKEN-new"                                  # the app renews it (TOTP)
        assert _wait(lambda: srv.conns >= 2, 90), status        # handed over after the wait at the latest
        assert any("TOKEN-new" in u for u in srv.urls[1:]) and f.dead is None
        assert _wait(lambda: f.connected)
    finally:
        f.stop()
    assert all("TOKEN-old" not in s and "TOKEN-new" not in s for s in status)


def test_your_switch_moves_every_price_to_upstox_without_a_restart():
    """3.88.2: System & logins → Dhan: "Switch to Upstox only" / "Use Dhan as main again" (live.dhan_main)."""
    up, dh, got = FakeUpstox(), FakeDhan(), []
    on = [True]
    r = FD.FeedRouter(up, got.extend, log=lambda m: None, dhan=dh, dhan_map=lambda k: DM.dhan_id(k, EX_TOK, IMAP),
                      is_open=lambda: True, dhan_on_fn=lambda: on[0])
    K = "NSE_FO|144259"
    r.subscribe([K], "option_greeks")
    dh.on_ticks([{"key": K, "ltp": 101.2}])
    up.on_ticks([{"key": K, "ltp": 101.0}])
    assert [t["ltp"] for t in got] == [101.2] and r.dhan_healthy()
    on[0] = False
    r.read_switch()
    assert not r.dhan_healthy() and r.view()["dhan"]["switch"] is False
    dh.on_ticks([{"key": K, "ltp": 101.3}])                                       # compared only
    up.on_ticks([{"key": K, "ltp": 101.1}])
    assert [t["ltp"] for t in got] == [101.2, 101.1]
    on[0] = True
    r.read_switch()
    assert r.dhan_healthy()


def test_the_switch_endpoint_saves_your_setting(monkeypatch):
    import asyncio as _a
    from webapp import live_api as LA
    saved = {}
    import radar.config as RC
    monkeypatch.setattr(RC, "save_user_settings", lambda d: saved.update(d))

    class Req:
        async def body(self):
            return b'{"on": false}'

        async def json(self):
            return {"on": False}
    assert _a.run(LA.live_dhan_main(Req())) == {"ok": True, "on": False} and saved == {"live.dhan_main": False}
    assert RC.EDITABLE["live.dhan_main"] is bool
