"""3.83 Dhan options feed, in shadow (live/dhanfeed.py, rules/dhan_feed.json): Dhan's Live Market Feed for the
option strikes Upstox's ~1,900 budget leaves out, recorded next to Upstox's quote; nothing alerts or trades on it.
Packets are built with the byte layouts the official DhanHQ-py 2.3.0 marketfeed reads (offline: no network)."""
import datetime as dt
import json
import struct
import types

import pandas as pd

from live import dhanfeed as DF
from live.clock import IST
from live.universe import Option, Underlying

DEPTH0 = struct.pack("<IIHHff", 750, 900, 4, 6, 101.05, 101.35) + b"\0" * 80


def full(sid, ltp, vol=1000, oi=5000, ltt=1797590000):
    body = struct.pack("<fHIfIIIIIIffff", ltp, 75, ltt, ltp - 0.5, vol, 11, 22, oi, oi + 1, oi - 1, 90.0, 95.0, 110.0, 88.0)
    return struct.pack("<BHBI", 8, 162, 2, sid) + body + DEPTH0


def quote(sid, ltp):
    body = struct.pack("<fHIfIIIffff", ltp, 50, 1797590001, ltp, 3000, 10, 20, 1.0, 2.0, 3.0, 4.0)
    return struct.pack("<BHBI", 4, 50, 2, sid) + body


def test_packets_are_read_with_dhans_byte_layouts():
    buf = (full(144259, 101.2) + struct.pack("<BHBI", 2, 16, 2, 7) + struct.pack("<fI", 55.5, 1797590002)
           + quote(9, 12.5) + struct.pack("<BHBI", 5, 12, 2, 9) + struct.pack("<I", 777)
           + struct.pack("<BHBI", 6, 16, 2, 9) + struct.pack("<fI", 11.0, 700))
    p = DF.parse(buf)
    assert [x["code"] for x in p] == [8, 2, 4, 5, 6]
    f = p[0]
    assert f["sid"] == 144259 and abs(f["ltp"] - 101.2) < 1e-4 and f["ltq"] == 75 and f["vol"] == 1000 and f["oi"] == 5000
    assert abs(f["bid"] - 101.05) < 1e-4 and abs(f["ask"] - 101.35) < 1e-4 and f["bidq"] == 750 and f["askq"] == 900
    assert abs(p[1]["ltp"] - 55.5) < 1e-4 and p[1]["ltt"] == 1797590002
    assert abs(p[2]["ltp"] - 12.5) < 1e-4 and p[2]["vol"] == 3000 and "bid" not in p[2]
    assert p[3]["oi"] == 777 and abs(p[4]["prev_close"] - 11.0) < 1e-4
    assert DF.parse(full(1, 2.0)[:100]) == []                              # cut short: nothing guessed
    assert DF.parse(struct.pack("<BHBI", 99, 8, 2, 1) + full(1, 2.0)) == []  # unknown code: the read stops
    assert DF.parse(struct.pack("<BHBIH", 50, 10, 2, 0, 807))[0]["reason"] == 807


def test_requests_are_dhan_json_100_at_a_time():
    ms = DF.messages(21, list(range(1, 251)))
    assert len(ms) == 3
    m = json.loads(ms[0])
    assert m["RequestCode"] == 21 and m["InstrumentCount"] == 100 and len(m["InstrumentList"]) == 100
    assert m["InstrumentList"][0] == {"ExchangeSegment": "NSE_FNO", "SecurityId": "1"}
    assert json.loads(ms[2])["InstrumentCount"] == 50
    assert DF.messages(22, []) == []


def _und(sym, is_index, strikes, exp, spot_key, base_id):
    u = Underlying(symbol=sym, name=sym, key=spot_key, is_index=is_index, lot=50, expiries=[exp])
    u.chains[exp] = {k: {s: Option(key=f"NSE_FO|{base_id + i * 2 + j}", symbol=sym, kind=s, strike=k, expiry=exp, lot=50)
                         for j, s in enumerate(("CE", "PE"))} for i, k in enumerate(strikes)}
    return u


class _St(dict):
    pass


def _world(exp=dt.date(2026, 12, 29)):
    idx = _und("NIFTY", True, [float(x) for x in range(25000, 27001, 50)], exp, "NSE_INDEX|Nifty 50", 1000)
    stk = _und("RELIANCE", False, [float(x) for x in range(1200, 1401, 20)], exp, "NSE_EQ|RIL", 5000)
    uni = types.SimpleNamespace(underlyings={"NIFTY": idx, "RELIANCE": stk})
    st = _St({"NSE_INDEX|Nifty 50": types.SimpleNamespace(ltp=26010.0), "NSE_EQ|RIL": types.SimpleNamespace(ltp=1305.0)})
    ids = {}
    for u in (idx, stk):
        for k, sides in u.chains[exp].items():
            for s, o in sides.items():
                ids[(u.symbol, exp.isoformat(), round(k, 2), s)] = int(o.key.split("|")[1]) + 100000
    return uni, st, ids


def test_the_wanted_window_is_the_rules_strikes_around_the_price():
    uni, st, ids = _world()
    c = {**DF.DEFAULTS, "index_strikes": 2, "stock_strikes": 1, "max_instruments": 100}
    w = DF.wanted(uni, st, ids, dt.date(2026, 12, 18), c)
    nifty = sorted({v[1] for v in w.values() if v[0] == "NIFTY"})
    ril = sorted({v[1] for v in w.values() if v[0] == "RELIANCE"})
    assert nifty == [25900.0, 25950.0, 26000.0, 26050.0, 26100.0] and ril == [1280.0, 1300.0, 1320.0]
    assert len(w) == 2 * (5 + 3) and all(v[4] == int(k.split("|")[1]) + 100000 for k, v in w.items())
    assert len(DF.wanted(uni, st, ids, dt.date(2026, 12, 18), {**c, "max_instruments": 6})) == 6   # cap: indices first
    st.pop("NSE_EQ|RIL")
    assert {v[0] for v in DF.wanted(uni, st, ids, dt.date(2026, 12, 18), c).values()} == {"NIFTY"}   # no price: skipped


class FakeWS:
    def __init__(self, url, on_open, on_msg, on_err):
        self.url, self.on_open, self.on_msg, self.on_err = url, on_open, on_msg, on_err
        self.sent, self.closed = [], False

    def send(self, m):
        self.sent.append(json.loads(m))

    def close(self):
        self.closed = True

    def run_forever(self, **kw):
        return None


def _feed(tmp_path, monkeypatch, **c):
    uni, st, ids = _world()
    monkeypatch.setattr(DF, "cfg", lambda: {**DF.DEFAULTS, "on": True, "index_strikes": 1, "stock_strikes": 1,
                                            "max_instruments": 100, **c})
    import lab.dhan_token as DT
    monkeypatch.setattr(DT, "latest", lambda: "SECRET-TOKEN-xyz")
    e = types.SimpleNamespace(uni=uni, state=st, opt_subs=set())
    logs = []
    f = DF.DhanOptionFeed(e, "1100", tmp_path, logs.append, ids_loader=lambda: ids, ws_factory=FakeWS)
    f._load_ids()
    f._token = "SECRET-TOKEN-xyz"
    ws = f._connect()
    f.ws = ws
    return f, ws, e, logs


def test_it_subscribes_the_window_records_dhan_next_to_upstox_and_never_touches_prices(tmp_path, monkeypatch):
    f, ws, e, logs = _feed(tmp_path, monkeypatch)
    assert "token=SECRET-TOKEN-xyz" in ws.url and "api-feed.dhan.co" in ws.url
    now = dt.datetime(2026, 12, 18, 10, 0, 5, tzinfo=IST)
    f.recenter(now)                                                   # not live yet: nothing sent
    assert ws.sent == [] and len(f.want) == 2 * (3 + 3)
    ws.on_open(ws)
    assert f.status["state"] == "live" and ws.sent[0]["RequestCode"] == 21 and ws.sent[0]["InstrumentCount"] == 12
    # Upstox streams one of them (the NIFTY 26000 CE); Dhan sends two full packets
    k_both = next(k for k, v in f.want.items() if v[0] == "NIFTY" and v[1] == 26000.0 and v[2] == "CE")
    k_only = next(k for k, v in f.want.items() if v[0] == "RELIANCE" and v[1] == 1320.0 and v[2] == "PE")
    import time as _t
    e.opt_subs.add(k_both)
    up = types.SimpleNamespace(ltp=101.0, bid=100.9, ask=101.2, t=_t.time())
    e.state[k_both] = up
    ws.on_msg(ws, full(f.want[k_both][4], 101.2) + full(f.want[k_only][4], 7.5))
    assert up.ltp == 101.0 and up.bid == 100.9                        # the app's own price is never changed
    f.tick(now.replace(minute=1))
    rows = {r[1]: r for r in f.rows}
    assert set(rows) == {k_both, k_only}
    r = dict(zip(f.COLS, rows[k_both]))
    assert r["u_live"] is True and r["u_ltp"] == 101.0 and abs(r["d_ltp"] - 101.2) < 1e-4 and abs(r["d_ask"] - 101.35) < 1e-4
    assert dict(zip(f.COLS, rows[k_only]))["u_live"] is False
    s = f.summary()
    assert s["minutes"] == 1 and s["wanted_avg"] == 12 and s["dhan_fresh_avg"] == 2 and s["only_dhan_avg"] == 1
    assert s["both_avg"] == 1 and s["agree_pct"]["agree_05"] == 100.0 and s["coverage_pct"] == round(100 * 2 / 12, 1)
    f.flush(sync=True)
    d = tmp_path / "dhanfeed" / "2026-12-18"
    df = pd.concat([pd.read_parquet(p) for p in d.glob("*.parquet")])
    assert len(df) == 2 and set(df.columns) == set(f.COLS)
    assert json.loads((d / "summary.json").read_text())["only_dhan_avg"] == 1
    v = f.view()
    assert v["shadow"] is True and v["fresh"] == 2 and v["wanted"] == 12 and v["subscribed"] == 12
    # the price moves: the window re-centres, the old strikes are unsubscribed (code 22)
    e.state["NSE_EQ|RIL"].ltp = 1361.0
    ws.sent.clear()
    f.recenter(now.replace(minute=2))
    codes = {m["RequestCode"] for m in ws.sent}
    assert codes == {21, 22}
    assert f.want[k_both] and k_only not in f.want


def test_a_fatal_disconnect_stops_for_the_day_and_the_token_never_shows(tmp_path, monkeypatch):
    f, ws, e, logs = _feed(tmp_path, monkeypatch)
    ws.on_open(ws)
    ws.on_msg(ws, struct.pack("<BHBIH", 50, 10, 2, 0, 807))           # token expired: reconnect with a new one
    assert f.dead is None and "token expired" in f.status["error"]
    ws.on_msg(ws, struct.pack("<BHBIH", 50, 10, 2, 0, 806))           # no data plan: no point reconnecting today
    assert f.dead == DF.REASONS[806] and ws.closed
    ws.on_err(ws, Exception("Handshake failed wss://api-feed.dhan.co?version=2&token=SECRET-TOKEN-xyz&clientId=1100"))
    assert "SECRET-TOKEN-xyz" not in f.status["error"] and "***" in f.status["error"]
    assert all("SECRET-TOKEN-xyz" not in str(x) for x in logs + [f.view()])


def test_the_engine_starts_it_only_on_the_real_market_and_the_rules_file():
    import inspect
    from live import engine as E
    st = inspect.getsource(E.LiveEngine._start_dhanfeed)
    assert "is_practice(self.source)" in st and 'c.get("on")' in st and "dhan_client_id" in st
    loop = inspect.getsource(E.LiveEngine)
    assert "self.dhanfeed.tick(now)" in loop and loop.count("self._stop_dhanfeed()") == 2
    c = json.loads((DF.CFG_FILE).read_text())
    assert c["on"] is True and c["mode"] == "full" and c["connections"] == 1 and c["max_instruments"] <= 5000
