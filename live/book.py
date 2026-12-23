"""3.86 the order book, all of Dhan's depth (gun; rules/depth.json). Mandeep, 18 Dec 2026: "dhan ka pura use karo 200
level wala or baaki sab bhi ... pura fayda lo".

The app used 2 of Dhan's 5 sockets of 200-level depth (Nifty and Bank Nifty futures, live/dhandepth.py) and none of
the 20-level depth. This adds:

- **200 levels, rotating:** the other `slots` (3) sockets follow the stocks with the newest directional alerts (cash
  market book, where a stock's liquidity is), each held at least `hold_min` before it moves to a newer alert's stock.
  Dhan allows one instrument per 200-level socket and 5 sockets.
- **20 levels, a list:** one socket (`d20_connections`, Dhan allows 5 x 50 instruments) carries Nifty / Bank Nifty
  near futures, today's in-play list, the nazar list and the stocks alerted in the last `recent_min`, at most 50,
  rebuilt every `list_every_s` (a new list reconnects the socket, at most once per `min_reconnect_s`).

Per instrument the latest book is kept; every minute one row per book goes to data/book/<day>.parquet (bid vs ask
quantity, the imbalance near the price, the biggest walls: live/dhandepth.py stats), and a directional alert keeps
its stock's book at that moment (`a["data"]["book"]`). Record only: no rule, model or account reads it to trade -
a later, approved change can, after it is tested on the recorded days. Market data only; the token is never logged.
"""
from __future__ import annotations

from live import session_detail as detail
from lab import market_limits as limits

from . import tape

import datetime as dt
import json
import struct
import threading
import time
from pathlib import Path

from . import errlog
from .dhandepth import parse as parse200, stats

URL200 = "wss://full-depth-api.dhan.co/twohundreddepth?token={token}&clientId={cid}&authType=2"
URL20 = "wss://depth-api-feed.dhan.co/twentydepth?token={token}&clientId={cid}&authType=2"
CFG_FILE = Path(__file__).resolve().parents[1] / "rules" / "depth.json"
FOLDER = "book"
SEG_NAME = {1: "NSE_EQ", 2: "NSE_FNO"}
ROW20 = struct.Struct("<" + "dII" * 20)
DEFAULTS = {"on": False, "slots": 3, "hold_min": 15, "d20_connections": 1, "d20_max": 50, "list_every_s": 300,
            "min_reconnect_s": 60, "recent_min": 60, "fresh_s": 30}
_C: dict = {}


def cfg() -> dict:
    try:
        m = CFG_FILE.stat().st_mtime
        if _C.get("m") != m:
            _C.update(m=m, v=json.loads(CFG_FILE.read_text()))
        return {**DEFAULTS, **_C["v"]}
    except Exception:
        return dict(DEFAULTS)


def parse20(buf: bytes) -> list:
    """Dhan 20-level depth messages -> [(segment, security id, 'bid'|'ask', [(price, qty, orders), ...]), ...].
    Header (12 bytes, little-endian): length int16, code u8 (41 bid / 51 ask / 50 disconnect), segment u8,
    security id int32, sequence u32; then 20 rows of float64 price, uint32 quantity, uint32 orders."""
    out, i, n = [], 0, len(buf)
    while i + 12 <= n:
        length, code, seg, sid, _seq = struct.unpack_from("<hBBiI", buf, i)
        if code in (41, 51) and i + 12 + ROW20.size <= n:
            v = ROW20.unpack_from(buf, i + 12)
            lv = [(v[j], v[j + 1], v[j + 2]) for j in range(0, 60, 3) if v[j] > 0 and v[j + 1] > 0]
            out.append((seg, sid, "bid" if code == 41 else "ask", lv))
            i += length if length >= 12 + ROW20.size else 12 + ROW20.size
            continue
        if length <= 0:
            break
        i += length
    return out


def _scrub(text, token) -> str:
    s = str(text)
    if token and token in s:
        s = s.replace(token, "***")
    if "token=" in s:
        s = s.split("token=")[0] + "token=***"
    return s[:160]


class OrderBook:
    """The rotating 200-level slots and the 20-level list, their latest books, the minute rows and the alert fact."""

    def __init__(self, client_id: str, token_fn, data_dir, log=print, ws_factory=None):
        self.cid, self.token_fn, self.log = str(client_id), token_fn, log
        self.dir = Path(data_dir) / FOLDER
        self.ws_factory = ws_factory                     # tests: a fake socket
        self.lock = threading.Lock()
        self.books: dict = {}                            # (levels, sym) -> {"bid": [...], "ask": [...], "ts": t}
        c = cfg()
        self.slots = [{"i": i, "inst": None, "since": 0.0, "ws": None, "state": "idle", "gen": 0}
                      for i in range(max(0, min(3, int(c["slots"]))))]
        self.d20 = {"insts": {}, "ws": None, "state": "idle", "gen": 0, "changed": 0.0}
        self.d20_by_id: dict = {}                        # (seg code, sid) -> sym
        self.stop_ev = threading.Event()
        self.rows: list = []
        self.last_min = None
        self.last_flush = None
        self.status = {"error": None}
        self.threads: list = []

    # ------------------------------------------------------------------ connections (each its own thread)
    def start(self):
        for s in self.slots:
            t = threading.Thread(target=self._run_slot, args=(s,), daemon=True, name=f"book-200-{s['i'] + 1}")
            t.start()
            self.threads.append(t)
        if int(cfg()["d20_connections"]) > 0:
            t = threading.Thread(target=self._run_20, daemon=True, name="book-20")
            t.start()
            self.threads.append(t)

    def stop(self):
        self.stop_ev.set()
        for ws in [s["ws"] for s in self.slots] + [self.d20["ws"]]:
            try:
                ws and ws.close()
            except Exception:
                pass
        self.flush(sync=True)

    def _ws(self, url, on_open, on_msg, token):
        def on_err(ws, e):
            self.status["at"] = time.time()
            self.status["error"] = limits.socket_error(token, e) or _scrub(e, token)
            errlog.note("Dhan order book", self.status["error"], self.log)   # 3.92: kept for the day
        if self.ws_factory is not None:
            return self.ws_factory(url, on_open, on_msg, on_err)
        import websocket
        return websocket.WebSocketApp(url, on_open=on_open, on_message=on_msg, on_error=on_err)

    def _run_slot(self, s):
        backoff = 2
        while not self.stop_ev.is_set():
            inst = s["inst"]
            if inst is None:
                self.stop_ev.wait(1.0)
                continue
            sym, seg, sid = inst
            gen = s["gen"]
            token = limits.socket_token(self.token_fn, self.stop_ev)
            if not token:
                s["state"] = "waiting for Dhan token or cooldown"
                self.stop_ev.wait(60)
                continue

            def on_open(ws):
                s["state"] = f"live: {sym}"
                ws.send(json.dumps({"RequestCode": 23, "ExchangeSegment": seg, "SecurityId": str(sid)}))

            def on_msg(ws, msg, _sym=sym):
                if not isinstance(msg, (bytes, bytearray)):
                    return
                detail.frame("book200", msg)
                for _sid, side, lv in parse200(bytes(msg)):
                    if _sid == sid:
                        with self.lock:
                            b = self.books.setdefault((200, _sym), {"bid": [], "ask": [], "ts": 0.0})
                            b[side], b["ts"] = lv, time.time()
                            tape.emit(self, "depth", [_sym, 200, side, lv], b["ts"])
                if s["gen"] != gen:                      # moved to another stock: reconnect with it
                    ws.close()
            try:
                ws = s["ws"] = self._ws(URL200.format(token=token, cid=self.cid), on_open, on_msg, token)
                ws.run_forever(ping_interval=20, ping_timeout=10)
            except Exception as e:
                self.status["at"] = time.time()
                self.status["error"] = limits.socket_error(token, e) or _scrub(e, token)
                errlog.note("Dhan order book", self.status["error"], self.log)
            s["ws"] = None
            if self.stop_ev.is_set():
                break
            if s["gen"] != gen:
                backoff = 2
                continue
            s["state"] = "reconnecting"
            self.stop_ev.wait(backoff)
            backoff = min(60, backoff * 2)

    def _run_20(self):
        backoff = 2
        while not self.stop_ev.is_set():
            insts = dict(self.d20["insts"])
            if not insts:
                self.stop_ev.wait(1.0)
                continue
            gen = self.d20["gen"]
            token = limits.socket_token(self.token_fn, self.stop_ev)
            if not token:
                self.d20["state"] = "waiting for Dhan token or cooldown"
                self.stop_ev.wait(60)
                continue
            by_id = {(1 if seg == "NSE_EQ" else 2, sid): sym for sym, (seg, sid) in insts.items()}
            self.d20_by_id = by_id

            def on_open(ws):
                self.d20["state"] = f"live: {len(insts)} books"
                items = sorted(insts.values())
                for j in range(0, len(items), 50):
                    part = items[j:j + 50]
                    ws.send(json.dumps({"RequestCode": 23, "InstrumentCount": len(part),
                                        "InstrumentList": [{"ExchangeSegment": g, "SecurityId": str(i)} for g, i in part]}))

            def on_msg(ws, msg):
                if not isinstance(msg, (bytes, bytearray)):
                    return
                detail.frame("book20", msg)
                now = time.time()
                with self.lock:
                    for seg, sid, side, lv in parse20(bytes(msg)):
                        sym = by_id.get((seg, sid))
                        if sym:
                            b = self.books.setdefault((20, sym), {"bid": [], "ask": [], "ts": 0.0})
                            b[side], b["ts"] = lv, now
                            tape.emit(self, "depth", [sym, 20, side, lv], b["ts"])
                if self.d20["gen"] != gen:
                    ws.close()
            try:
                ws = self.d20["ws"] = self._ws(URL20.format(token=token, cid=self.cid), on_open, on_msg, token)
                ws.run_forever(ping_interval=20, ping_timeout=10)
            except Exception as e:
                self.status["at"] = time.time()
                self.status["error"] = limits.socket_error(token, e) or _scrub(e, token)
                errlog.note("Dhan order book", self.status["error"], self.log)
            self.d20["ws"] = None
            if self.stop_ev.is_set():
                break
            if self.d20["gen"] != gen:
                backoff = 2
                continue
            self.d20["state"] = "reconnecting"
            self.stop_ev.wait(backoff)
            backoff = min(60, backoff * 2)

    # ------------------------------------------------------------------ what to watch
    def want(self, sym: str, seg: str, sid: int, now: float | None = None) -> bool:
        """A directional alert's stock gets a 200-level slot: an idle one, else the one held longest (past hold_min).
        False when every slot is still inside its hold or the stock already has one."""
        now = now or time.time()
        hold = float(cfg()["hold_min"]) * 60
        with self.lock:
            if any(s["inst"] and s["inst"][0] == sym for s in self.slots):
                for s in self.slots:
                    if s["inst"] and s["inst"][0] == sym:
                        s["since"] = now                  # a new alert renews its hold
                return False
            free = [s for s in self.slots if s["inst"] is None] or \
                   sorted([s for s in self.slots if now - s["since"] >= hold], key=lambda s: s["since"])
            if not free:
                return False
            s = free[0]
            old = s["inst"]
            s["inst"], s["since"] = (sym, seg, int(sid)), now
            s["gen"] += 1
            if old:
                self.books.pop((200, old[0]), None)
        ws = s["ws"]
        if ws is not None:
            try:
                ws.close()                               # reconnects with the new stock
            except Exception:
                pass
        return True

    def set_list(self, insts: dict, now: float | None = None) -> bool:
        """The 20-level list: {sym: (segment, security id)}, at most d20_max. A changed list reconnects the socket,
        at most once per min_reconnect_s."""
        now = now or time.time()
        c = cfg()
        insts = dict(list(insts.items())[:int(c["d20_max"])])
        if insts == self.d20["insts"]:
            return False
        if self.d20["insts"] and now - self.d20["changed"] < float(c["min_reconnect_s"]):
            return False
        with self.lock:
            gone = set(self.d20["insts"]) - set(insts)
            for sym in gone:
                self.books.pop((20, sym), None)
            self.d20.update(insts=insts, changed=now)
            self.d20["gen"] += 1
        ws = self.d20["ws"]
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        return True

    # ------------------------------------------------------------------ reading it
    def view(self, sym: str) -> dict | None:
        """The freshest book of a symbol: 200 levels when it has a slot, else 20 levels; None when none is fresh."""
        fresh = float(cfg()["fresh_s"])
        now = time.time()
        with self.lock:
            for lv in (200, 20):
                b = self.books.get((lv, sym))
                if b and now - b["ts"] <= fresh:
                    st = stats(b["bid"], b["ask"])
                    if st:
                        return {"levels": lv, **st, "age_s": round(now - b["ts"], 1)}
        return None

    def fact(self, sym: str) -> dict | None:
        """What a directional alert keeps (record only)."""
        v = self.view(sym)
        if not v:
            return None
        return {k: v.get(k) for k in ("levels", "imb", "imb_near", "spread", "bid_qty", "ask_qty", "wall_bid_pct",
                                      "wall_ask_pct", "age_s")}

    def tick(self, now: dt.datetime):
        m = now.replace(second=0, microsecond=0)
        if m == self.last_min or not (dt.time(9, 15) <= m.time() <= dt.time(15, 30)):
            return
        self.last_min = m
        with self.lock:
            keys = list(self.books)
        for lv, sym in keys:
            v = self.view(sym)
            if v and v.get("levels") == lv:
                self.rows.append({"ts": m.timestamp(), "sym": sym, **v})
        if self.rows and m.minute % 15 == 0 and self.last_flush != m:
            self.last_flush = m
            self.flush()

    def flush(self, sync: bool = False):
        rows, self.rows = self.rows, []
        if not rows:
            return

        def write():
            try:
                import pandas as pd
                self.dir.mkdir(parents=True, exist_ok=True)
                day = dt.datetime.fromtimestamp(rows[0]["ts"]).date().isoformat()
                f = self.dir / f"{day}.parquet"
                df = pd.DataFrame(rows)
                if f.exists():
                    df = pd.concat([pd.read_parquet(f), df], ignore_index=True)
                df.drop_duplicates(["ts", "sym", "levels"]).to_parquet(f, index=False)
            except Exception as e:
                self.log(f"Order book: saving failed: {e}")
        if sync:
            write()
        else:
            threading.Thread(target=write, daemon=True, name="book-save").start()

    def state(self) -> dict:
        now = time.time()
        with self.lock:
            fresh = {f"{lv}:{sym}": round(now - b["ts"], 1) for (lv, sym), b in self.books.items()}
        return {"slots": [{"sym": s["inst"][0] if s["inst"] else None, "state": s["state"],
                           "held_min": round((now - s["since"]) / 60, 1) if s["inst"] else None} for s in self.slots],
                "d20": {"n": len(self.d20["insts"]), "state": self.d20["state"]},
                "books": len(fresh), "error": self.status.get("error"), **self._drop(now)}

    def _drop(self, now: float) -> dict:
        """3.95: when the last connection error was, and whether every socket in use is live again since then (the page
        showed an hour-old "No route to host" in red next to 53 live books)."""
        at = self.status.get("at")
        if not at or not self.status.get("error"):
            return {"error_at": None, "back": None}
        used = [s["state"] for s in self.slots if s["inst"]] + ([self.d20["state"]] if self.d20["insts"] else [])
        with self.lock:
            newest = max((b["ts"] for b in self.books.values()), default=0)
        return {"error_at": dt.datetime.fromtimestamp(at).strftime("%H:%M"),
                "back": bool(used) and all(str(x).startswith("live") for x in used) and newest > at and now - newest < 60}
