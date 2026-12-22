"""3.89 Dhan CAS Live Feed: the closing auction, recorded (gun; rules/dhan_extra.json "cas").

Since August 2026 NSE closes F&O stocks with a Closing Auction Session after 15:30: orders are collected and matched
at one equilibrium price, the official close. Dhan's Pro plan streams it (CAS Live Feed): for each stock the
indicative equilibrium price (IEP), the buy and sell quantity at it, the imbalance, the reference price and five
levels of the auction book; for each index its indicative close from its stocks. Protocol as the official DhanHQ-py
2.4.0rc1 CASFeed reads it: the Live Market Feed address (version=2), JSON requests (23 subscribe, 24 unsubscribe,
100 a message); binary packets - code 9 (128 bytes: header, IEP f32, buy / sell qty i32, 5 x (bid qty, ask qty i32,
bid / ask orders i16, bid / ask price f32), imbalance i32, reference f32), code 10 (12 bytes: an index's indicative
value f32), 50 (disconnect).

Here one connection (the third of Dhan's 5 Live Market Feed connections; the main feed uses 2) opens from `start`
to `end` (15:28-15:45) on trading days, subscribes every F&O stock (cash) and the indices, and keeps the last packet of
each; every `every_s` one row per instrument goes to data/cas/<day>.parquet. Record only (the 3.62 closes study can
read it later). The token is never logged. Market data only.
"""
from __future__ import annotations

from live import session_detail as detail
from lab import market_limits as limits

import datetime as dt
import json
import struct
import threading
import time
from pathlib import Path

from . import errlog

URL = "wss://api-feed.dhan.co?version=2&token={token}&clientId={cid}&authType=2"
FOLDER = "cas"
CAS, INDEX, DISC = 9, 10, 50
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def parse(buf: bytes) -> list:
    """CAS Live Feed message -> [{"type": "stock"|"index"|"disconnect", "seg", "sid", ...}]; stops on anything else."""
    out, i, n = [], 0, len(buf)
    while i + 8 <= n:
        code, length, seg, sid = struct.unpack_from("<BHBI", buf, i)
        if code == CAS and i + 128 <= n:
            iep, bq, sq = struct.unpack_from("<fii", buf, i + 8)
            b1q, a1q, _bo, _ao, b1, a1 = struct.unpack_from("<iihhff", buf, i + 20)
            imb, ref = struct.unpack_from("<if", buf, i + 120)
            out.append({"type": "stock", "seg": seg, "sid": sid, "iep": iep, "buy_qty": bq, "sell_qty": sq,
                        "imbalance": imb, "reference": ref, "bid1": b1, "ask1": a1, "bid1_qty": b1q, "ask1_qty": a1q})
            i += 128
        elif code == INDEX and i + 12 <= n:
            (v,) = struct.unpack_from("<f", buf, i + 8)
            out.append({"type": "index", "seg": seg, "sid": sid, "iep": v})
            i += 12
        elif code == DISC and i + 10 <= n:
            (r,) = struct.unpack_from("<H", buf, i + 8)
            out.append({"type": "disconnect", "seg": seg, "sid": sid, "reason": r})
            i += 10
        else:
            break
    return out


def requests(code: int, items: list) -> list:
    items = sorted(items)
    return [json.dumps({"RequestCode": int(code), "InstrumentCount": len(items[j:j + 100]),
                        "InstrumentList": [{"ExchangeSegment": s, "SecurityId": str(i)} for s, i in items[j:j + 100]]})
            for j in range(0, len(items), 100)]


class CASRecorder:
    def __init__(self, client_id: str, token_fn, data_dir, items_fn, cfg_fn, log=print, ws_factory=None, now_fn=None):
        """items_fn() -> {(segment, security id): symbol}: what to watch (read when the window opens)."""
        self.cid, self.token_fn, self.items_fn, self.cfg_fn, self.log = str(client_id), token_fn, items_fn, cfg_fn, log
        self.dir = Path(data_dir) / FOLDER
        self.ws_factory, self.now_fn = ws_factory, now_fn or (lambda: dt.datetime.now(IST))
        self.last: dict = {}                         # (seg code, sid) -> latest packet
        self.names: dict = {}                        # (seg code, sid) -> symbol
        self.rows: list = []
        self.stop_ev = threading.Event()
        self.ws = None
        self.state = "waiting for the closing auction"
        self.error = None
        self.dead = None
        self.thread = None
        self._token = None

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True, name="dhan-cas")
        self.thread.start()

    def stop(self):
        self.stop_ev.set()
        try:
            self.ws and self.ws.close()
        except Exception:
            pass
        self.flush()

    def _window(self, now: dt.datetime) -> bool:
        c = self.cfg_fn()
        return now.weekday() < 5 and str(c.get("start", "15:28")) <= now.strftime("%H:%M") < str(c.get("end", "15:45"))

    def _run(self):
        while not self.stop_ev.is_set():
            now = self.now_fn()
            if self.dead or not self._window(now):
                if self.rows:
                    self.flush()
                self.stop_ev.wait(20)
                continue
            self._session()
            # The closing window is short. Back off even on silent disconnects.
            self.stop_ev.wait(15)

    def _session(self):
        items = dict(self.items_fn() or {})
        if not items:
            self.state = "nothing to watch"
            self.stop_ev.wait(60)
            return
        codes = {"IDX_I": 0, "NSE_EQ": 1, "BSE_EQ": 4}
        self.last = {}
        self.names = {(codes.get(s, -1), int(i)): sym for (s, i), sym in items.items()}
        self._token = limits.socket_token(self.token_fn, self.stop_ev)
        if not self._window(self.now_fn()):
            return
        if not self._token:
            self.error = "waiting for Dhan token or cooldown"
            errlog.note("Dhan closing auction", self.error, self.log)     # 3.92: kept for the day
            self.stop_ev.wait(60)
            return
        every = float(self.cfg_fn().get("every_s") or 5)
        stop_rows = threading.Event()

        def on_open(ws):
            self.state = f"live: {len(items)} instruments"
            for m in requests(23, list(items)):
                ws.send(m)

        def on_msg(ws, msg):
            if not isinstance(msg, (bytes, bytearray)):
                return
            now = time.time()
            detail.frame("auction", msg, now)
            for p in parse(bytes(msg)):
                if p["type"] == "disconnect":
                    self.error = f"Dhan closed the CAS feed: code {p['reason']}"
                    errlog.note("Dhan closing auction", self.error, self.log)
                    if p["reason"] in (807, 809):
                        limits.socket_failure(self._token, p["reason"])
                    if p["reason"] in (805, 806, 808):
                        self.dead = self.error
                    ws.close()
                    continue
                k = (p["seg"], p["sid"])
                if k in self.names:
                    self.last[k] = {**p, "at": now}
            if not self._window(self.now_fn()):
                ws.close()

        def on_err(ws, e):
            s = str(e)
            if self._token and self._token in s:
                s = s.replace(self._token, "***")
            self.error = limits.socket_error(self._token, e) or s.split("token=")[0][:160]
            errlog.note("Dhan closing auction", self.error, self.log)

        def rows_loop():
            while not stop_rows.wait(every):
                self._snap()
        th = threading.Thread(target=rows_loop, daemon=True, name="dhan-cas-rows")
        th.start()
        try:
            url = URL.format(token=self._token, cid=self.cid)
            if self.ws_factory is not None:
                self.ws = self.ws_factory(url, on_open, on_msg, on_err)
            else:
                import websocket
                self.ws = websocket.WebSocketApp(url, on_open=on_open, on_message=on_msg, on_error=on_err)
            self.ws.run_forever(ping_interval=20, ping_timeout=10)
        except Exception as e:
            on_err(None, e)
        finally:
            stop_rows.set()
            self._snap()
            self.ws = None
            self.state = "waiting for the closing auction"
            self.flush()

    def _snap(self):
        ts = time.time()
        for k, p in list(self.last.items()):
            self.rows.append({"ts": round(ts, 1), "sym": self.names.get(k), "type": p["type"], "iep": p.get("iep"),
                              "buy_qty": p.get("buy_qty"), "sell_qty": p.get("sell_qty"), "imbalance": p.get("imbalance"),
                              "reference": p.get("reference"), "bid1": p.get("bid1"), "ask1": p.get("ask1"),
                              "age_s": round(ts - p["at"], 1)})

    def flush(self):
        rows, self.rows = self.rows, []
        if not rows:
            return
        try:
            import pandas as pd
            self.dir.mkdir(parents=True, exist_ok=True)
            day = dt.datetime.fromtimestamp(rows[0]["ts"], IST).date().isoformat()
            f = self.dir / f"{day}.parquet"
            df = pd.DataFrame(rows)
            if f.exists():
                df = pd.concat([pd.read_parquet(f), df], ignore_index=True)
            df.to_parquet(f, index=False)
        except Exception as e:
            self.log(f"CAS feed: saving failed: {e}")

    def view(self) -> dict:
        return {"state": self.state, "instruments": len(self.names), "quoted": len(self.last), "error": self.error,
                "stopped": self.dead}
