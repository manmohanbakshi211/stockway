"""3.89 the rest of Dhan's Data APIs (live/dhancas.py, live/dhanrecord.py, rules/dhan_extra.json): the closing auction
recorded (CAS Live Feed), Dhan's technical values and company info recorded, a first quote for the options only Dhan
streams. Packets built with the layouts the official DhanHQ-py 2.4.0rc1 CASFeed reads. Offline."""
import datetime as dt
import json
import struct
import time
import types

import pandas as pd

from live import dhancas as CA
from live import dhanrecord as DR
from live.state import MarketState

IST = CA.IST


def cas_pkt(sid, iep, seg=1):
    depth = b"".join(struct.pack("<iihhff", 500 - i, 400 - i, 3, 2, iep - 0.05 * (i + 1), iep + 0.05 * (i + 1)) for i in range(5))
    return struct.pack("<BHBI", 9, 128, seg, sid) + struct.pack("<fii", iep, 120000, 90000) + depth + struct.pack("<if", 30000, iep - 1)


def test_closing_auction_packets_are_read_with_dhans_layout():
    buf = cas_pkt(2885, 1301.5) + struct.pack("<BHBIf", 10, 12, 0, 13, 26012.4) + struct.pack("<BHBIH", 50, 10, 1, 0, 807)
    p = CA.parse(buf)
    assert [x["type"] for x in p] == ["stock", "index", "disconnect"]
    s = p[0]
    assert s["sid"] == 2885 and abs(s["iep"] - 1301.5) < 1e-3 and s["buy_qty"] == 120000 and s["sell_qty"] == 90000
    assert s["imbalance"] == 30000 and abs(s["reference"] - 1300.5) < 1e-3 and abs(s["bid1"] - 1301.45) < 1e-3
    assert abs(p[1]["iep"] - 26012.4) < 0.01 and p[2]["reason"] == 807
    assert CA.parse(cas_pkt(1, 1.0)[:100]) == [] and CA.parse(struct.pack("<BHBI", 99, 8, 1, 1)) == []


class FakeWS:
    def __init__(self, url, on_open, on_msg, on_err):
        self.url, self.on_open, self.on_msg, self.on_err = url, on_open, on_msg, on_err
        self.sent, self.closed, self.script = [], False, None

    def send(self, m):
        self.sent.append(json.loads(m))

    def close(self):
        self.closed = True

    def run_forever(self, **kw):
        self.on_open(self)
        if self.script:
            self.script(self)


def test_the_auction_is_recorded_inside_its_window_only(tmp_path):
    clock = [dt.datetime(2026, 12, 21, 15, 29, tzinfo=IST)]
    made = []

    def factory(url, o, m, e):
        ws = FakeWS(url, o, m, e)

        def script(w):
            w.on_msg(w, cas_pkt(2885, 1301.5) + struct.pack("<BHBIf", 10, 12, 0, 13, 26012.4) + cas_pkt(999, 1.0))
            clock[0] = dt.datetime(2026, 12, 21, 15, 46, tzinfo=IST)
            w.on_msg(w, cas_pkt(2885, 1302.0))                   # the window is over: it closes
        ws.script = script
        made.append(ws)
        return ws
    r = CA.CASRecorder("1100", lambda: "TOKEN-q", tmp_path, lambda: {("NSE_EQ", 2885): "RELIANCE", ("IDX_I", 13): "NIFTY"},
                       lambda: {"start": "15:28", "end": "15:45", "every_s": 5}, log=lambda m: None, ws_factory=factory,
                       now_fn=lambda: clock[0])
    assert r._window(clock[0]) and not r._window(dt.datetime(2026, 12, 21, 15, 20, tzinfo=IST))
    assert not r._window(dt.datetime(2026, 12, 19, 15, 30, tzinfo=IST))          # Saturday
    r._session()
    ws = made[0]
    assert ws.sent[0]["RequestCode"] == 23 and ws.sent[0]["InstrumentCount"] == 2 and ws.closed
    assert "token=TOKEN-q" in ws.url
    df = pd.read_parquet(tmp_path / "cas" / f"{dt.datetime.fromtimestamp(time.time(), IST).date().isoformat()}.parquet")
    assert set(df["sym"]) == {"RELIANCE", "NIFTY"} and abs(df[df.sym == "RELIANCE"]["iep"].max() - 1302.0) < 1e-3
    ws.on_msg(ws, struct.pack("<BHBIH", 50, 10, 1, 0, 806))
    assert r.dead and "806" in r.dead


def _engine():
    st = MarketState()
    st.apply([{"key": "NSE_FO|2", "ltp": 7.0}], 1000.0)                        # already has a live price
    st.apply([{"key": "NSE_FO|1", "oi": 10}], 1000.0)                          # in the state, no price yet
    got = []
    e = types.SimpleNamespace(state=st, _on_ticks=lambda t: (got.extend(t), st.apply(t, 1001.0)))
    return e, got


class FakeClient:
    def __init__(self):
        self.calls = []

    def post(self, path, body, tries=None):
        self.calls.append((path, body))
        if path == "/marketfeed/quote":
            return {"status": "success", "data": {"NSE_FNO": {str(i): {
                "last_price": 12.5 + i, "volume": 900, "oi": 3300,
                "depth": {"buy": [{"price": 12.4 + i, "quantity": 75, "orders": 2}],
                          "sell": [{"price": 12.6 + i, "quantity": 150, "orders": 1}]}} for i in body["NSE_FNO"]}}}
        return {"status": "success", "data": {"echo": body}}


def test_a_first_quote_only_where_the_app_has_no_price():
    e, got = _engine()
    cl = FakeClient()
    r = DR.DhanRecord(e, cl, "/tmp", log=lambda m: None)
    r.want_seed(["NSE_FO|1", "NSE_FO|2", "NSE_FO|3", "NSE_FO|1"])
    assert len(r.seed_q) == 3                                                    # once each
    n = r.seed_once(1000)
    assert cl.calls[0] == ("/marketfeed/quote", {"NSE_FNO": [1, 3]})              # not the one with a live price
    assert n == 2 and {t["key"] for t in got} == {"NSE_FO|1", "NSE_FO|3"}
    t1 = next(t for t in got if t["key"] == "NSE_FO|1")
    assert t1["ltp"] == 13.5 and t1["bid"] == 13.4 and t1["ask"] == 13.6 and t1["oi"] == 3300 and "ltt" not in t1
    assert e.state.get("NSE_FO|2").ltp == 7.0
    assert DR.quote_ticks({"data": {"NSE_FNO": {"5": {"last_price": 0}}}}, {("NSE_FNO", "5"): "K"}) == []


def test_technical_values_and_company_info_are_recorded(tmp_path):
    from tests.test_dhanfeed_383 import _world
    uni, st, ids = _world()
    uni.ex_tok = {"NSE_EQ|RIL": "2885"}
    cl = FakeClient()
    e = types.SimpleNamespace(uni=uni, state=st, inplay={"RELIANCE": 1}, alerts_mem=[], running=True)
    r = DR.DhanRecord(e, cl, tmp_path, log=lambda m: None)
    now = dt.datetime(2026, 12, 21, 10, 0, tzinfo=IST)
    n = r.record_technical(now, {"timeframes": ["5"], "indicators": ["RSI_14"], "max_syms": 5})
    assert n == 2                                                                # NIFTY (index map) + RELIANCE
    bodies = [b for p, b in cl.calls if p == "/data/technical"]
    assert {"securityId": "13", "exchangeSegment": "IDX_I", "instrument": "INDEX", "timeframe": "5", "indicators": ["RSI_14"]} in bodies
    assert any(b["securityId"] == "2885" and b["exchangeSegment"] == "NSE_EQ" for b in bodies)
    rows = [json.loads(x) for x in (tmp_path / "dhan_technical" / "2026-12-21.jsonl").read_text().splitlines()]
    assert {x["sym"] for x in rows} == {"NIFTY", "RELIANCE"}
    assert r.record_company(now, {"refresh_days": 7, "metrics": ["CO"]}) == 1      # one stock in this universe
    assert json.loads((tmp_path / "company" / "RELIANCE.json").read_text())["sym"] == "RELIANCE"
    assert r.record_company(now, {"refresh_days": 7}) == 0                        # fresh: not asked again


def test_rules_wiring_and_limits():
    import inspect
    from live import engine as E
    c = DR.cfg()
    assert all((c.get(k) or {}).get("on") for k in ("cas", "technical", "company", "quote_seed"))
    assert float(c["quote_seed"]["gap_s"]) >= 1.0                                 # Dhan's quote limit: one a second
    src = inspect.getsource(E.LiveEngine)
    assert src.count("self._stop_dhan_extra()") == 2                              # a real stop, and 3.95: before a new start
    assert "_stop_dhan_extra" not in inspect.getsource(E.LiveEngine._end_of_day)  # they run past 15:30
    assert "rec.want_seed(extra)" in inspect.getsource(E.LiveEngine._set_dhan_extra)
    assert "is_practice(self.source)" in inspect.getsource(E.LiveEngine._start_dhan_extra)
