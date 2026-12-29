"""3.85 Dhan as the MAIN live price feed, Upstox kept as the backup (gun; rules/feeds.json "dhan").

Mandeep, 18 Dec 2026: "jo dhan se aa rha hai vo sab main karo or upstox wala backup mein rakho. aur seedha live karo".
Upstox streams ~1,900 options (its 2,000 limit), so most F&O stocks had only their ATM call and put live. Dhan's Live
Market Feed (Data API Pro plan) allows 5 connections x 5,000 instruments: here `connections` of them carry every
instrument the scanner subscribes (indices, stocks, futures, options) plus the extra option strikes Upstox's budget
leaves out (every F&O stock +-stock_strikes, every index +-index_strikes, near expiry - live/engine.py _recenter).

The websockets run in their own process (like the Upstox feed since 2.71, live/feedproc.py): connecting, pings,
reading and the binary decoding never wait for the analysis; the app receives decoded packets through a pipe and
turns them into its own tick format (the same fields the Upstox feed gives). Which feed's tick reaches the app is the
feed router's job (live/feeds.py): Dhan first, Upstox when Dhan is quiet or behind on an instrument.

Instrument ids: an Upstox NSE_FO / NSE_EQ key carries the NSE exchange token, which is Dhan's security id (checked on
the 15 Dec instrument files: NSE_FO|144259 = RELIANCE 29 Dec 1300 CE = Dhan 144259; RELIANCE NSE_EQ token 2885 = Dhan
2885); indices come from the rules file's index map (Dhan's IDX_I ids from its scrip master: Nifty 13, Bank Nifty 25,
Fin Nifty 27, Midcap Select 442, India VIX 21, Next 50 38, Sensex 51).

Dhan's last-trade time comes as epoch seconds; whether it is real UTC or Indian wall-clock time written as UTC (what
the official SDK's reader suggests) is read from the first prices of the session (the gap to the clock is ~0 or
~5.5 h) - until that is known, Dhan's ticks carry no trade time (never a wrong one).

Market data only: no orders, no account data. The access token stays in memory, is never logged and is scrubbed from
every error text.
"""
from __future__ import annotations

from live import session_detail as detail
from lab import market_limits as limits

import json
import multiprocessing as mp
import os
import threading
import time

from . import errlog
from .dhanfeed import REASONS, FATAL, parse
from .fillcheck import LEVELS as FIVE_PRICES

URL = "wss://api-feed.dhan.co?version=2&token={token}&clientId={cid}&authType=2"
SEG_CODE = {"IDX_I": 0, "NSE_EQ": 1, "NSE_FNO": 2, "NSE_CURRENCY": 3, "BSE_EQ": 4, "MCX_COMM": 5, "BSE_CURRENCY": 7,
            "BSE_FNO": 8}
TICKER, QUOTE, FULL = 15, 17, 21
IST_OFF = 19800


def scrub(text, token) -> str:
    s = str(text)
    if token and token in s:
        s = s.replace(token, "***")
    if "token=" in s:
        s = s.split("token=")[0] + "token=***"
    return s[:200]


def dhan_id(key: str, ex_tok: dict, index_map: dict):
    """Upstox instrument key -> (Dhan segment, security id, request code) or None."""
    if key in index_map:
        return "IDX_I", int(index_map[key]), TICKER            # an index streams in ticker mode on Dhan
    if key.startswith("NSE_FO|"):
        t = key.split("|", 1)[1]
        return ("NSE_FNO", int(t), FULL) if t.isdigit() else None
    if key.startswith("NSE_EQ|"):
        t = ex_tok.get(key)
        return ("NSE_EQ", int(t), FULL) if t and str(t).isdigit() else None
    return None


def sub_messages(code: int, items: list) -> list:
    """JSON (un)subscribe requests, 100 instruments a message: items = [(segment, security id), ...]."""
    items = sorted(items)
    return [json.dumps({"RequestCode": int(code), "InstrumentCount": len(items[j:j + 100]),
                        "InstrumentList": [{"ExchangeSegment": s, "SecurityId": str(i)} for s, i in items[j:j + 100]]})
            for j in range(0, len(items), 100)]


# ----------------------------------------------------------------------------------------------- the feed process
def _child(cid: str, n_conn: int, cap: int, cmd_q, out_conn, ppid: int, url_fmt: str | None,
           batch_s: float = 0.05, record=False):
    """Its own process: n_conn websockets, (re)subscriptions, decoding. Decoded packets go to the app through out_conn,
    gathered for batch_s (Dhan sends about one instrument a message: one pipe message each would cost the app more
    than the prices themselves)."""
    import queue

    import websocket

    url_fmt = url_fmt or URL
    st = {"stop": False}
    stopped = threading.Event()
    conns = [{"i": i, "ws": None, "connected": False, "subs": {}, "last": 0.0, "dead": None, "permit": queue.Queue()}
             for i in range(n_conn)]
    where: dict = {}                                     # (seg, sid) -> connection index
    lock, out_lock = threading.Lock(), threading.Lock()
    buf: list = []
    frames = []
    buf_lock = threading.Lock()

    def post(kind, payload):
        try:
            with out_lock:
                out_conn.send((kind, payload))
        except Exception:
            os._exit(0)

    def send(c, code, items):
        ws = c["ws"]
        if not (ws and c["connected"]) or not items:
            return
        try:
            for m in sub_messages(code, items):
                ws.send(m)
        except Exception as e:
            post("status", f"Dhan feed: send failed on connection {c['i'] + 1}: {type(e).__name__}")

    def subscribe(items):
        by_c: dict = {}
        with lock:
            for seg, sid, code in items:
                k = (seg, sid)
                ci = where.get(k)
                if ci is None:
                    live = [c for c in conns if not c["dead"]] or conns
                    c = min(live, key=lambda x: len(x["subs"]))
                    if len(c["subs"]) >= cap:
                        continue                         # full: never past Dhan's limit
                    ci = c["i"]
                    where[k] = ci
                conns[ci]["subs"][k] = code
                by_c.setdefault((ci, code), []).append(k)
        for (ci, code), ks in by_c.items():
            send(conns[ci], code, ks)

    def unsubscribe(items):
        by_c: dict = {}
        with lock:
            for seg, sid in items:
                k = (seg, sid)
                ci = where.pop(k, None)
                if ci is None:
                    continue
                code = conns[ci]["subs"].pop(k, FULL)
                by_c.setdefault((ci, code + 1), []).append(k)
        for (ci, code), ks in by_c.items():
            send(conns[ci], code, ks)

    def commands():
        while True:
            try:
                c = cmd_q.get(timeout=1.0)
            except queue.Empty:
                if os.getppid() != ppid:
                    os._exit(0)
                continue
            except Exception:
                os._exit(0)
            if c[0] == "stop":
                st["stop"] = True
                stopped.set()
                for x in conns:
                    x["permit"].put((None, 0))
                    try:
                        x["ws"] and x["ws"].close()
                    except Exception:
                        pass
                return
            if c[0] == "sub":
                subscribe(c[1])
            elif c[0] == "unsub":
                unsubscribe(c[1])
            elif c[0] == "permit":
                conns[c[1]]["permit"].put(c[2:])
    threading.Thread(target=commands, daemon=True, name="dhan-feed-commands").start()

    def flusher():
        while not st["stop"]:
            time.sleep(batch_s)
            with buf_lock:
                if not buf and not frames:
                    continue
                out, buf[:] = list(buf), []
                packets, frames[:] = list(frames), []
            post("pk", (time.time(), out, packets))
    threading.Thread(target=flusher, daemon=True, name="dhan-feed-flush").start()

    def run(c):
        backoff = 2
        while not st["stop"] and not c["dead"]:
            post("permit", c["i"])
            token, delay = c["permit"].get()
            if delay:
                stopped.wait(delay)
                continue
            if st["stop"] or not token:
                break

            def on_open(ws):
                c["connected"] = True
                post("conn", (c["i"], True))
                with lock:
                    snap = list(c["subs"].items())
                by_code: dict = {}
                for k, code in snap:
                    by_code.setdefault(code, []).append(k)
                for code, ks in by_code.items():
                    send(c, code, ks)

            def on_message(ws, msg):
                if not isinstance(msg, (bytes, bytearray)):
                    return
                received = time.time() if record else None
                try:
                    pk = parse(bytes(msg))
                except Exception as e:
                    if record:
                        post("wire", (received, bytes(msg)))
                    post("status", f"Dhan feed: bad message: {e}")
                    return
                out = []
                for p in pk:
                    if p["code"] == 50:
                        r = int(p.get("reason") or 0)
                        post("closed", (c["i"], r))
                        if r in FATAL and r != 809:
                            c["dead"] = REASONS.get(r, f"code {r}")
                        if r in (807, 809):
                            post("refused", (c["i"], r, 0))
                        try:
                            ws.close()
                        except Exception:
                            pass
                        continue
                    out.append(p)
                if out:
                    c["last"] = time.time()
                if out or record:
                    with buf_lock:
                        buf.extend(out)
                        if record:
                            frames.append((received, bytes(msg)))

            def on_close(ws, code, msg):
                c["connected"] = False
                post("conn", (c["i"], False))

            def on_error(ws, e):
                code, retry = limits.handshake_error(e)
                if code in (401, 403, 429):
                    post("refused", (c["i"], code, retry))
                reason = f"HTTP {code}" if code else scrub(e, token)
                post("status", f"Dhan feed connection {c['i'] + 1}: {reason}")

            c["ws"] = websocket.WebSocketApp(url_fmt.format(token=token, cid=cid), on_open=on_open,
                                             on_message=on_message, on_close=on_close, on_error=on_error)
            c["ws"].run_forever(ping_interval=20, ping_timeout=10)
            c["connected"] = False
            post("conn", (c["i"], False))
            if st["stop"] or c["dead"]:
                break
            if c["last"] and time.time() - c["last"] < 60:
                backoff = 2
            c["last"] = 0.0
            stopped.wait(backoff)
            backoff = min(backoff * 2, 60)
            if os.getppid() != ppid:
                break
        if c["dead"]:
            post("dead", (c["i"], c["dead"]))

    ths = [threading.Thread(target=run, args=(c,), daemon=True, name=f"dhan-feed-{c['i'] + 1}") for c in conns]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    post("stopped", True)


# ----------------------------------------------------------------------------------------------- the app's side
class DhanMainFeed:
    """Starts the feed process, passes subscriptions, turns Dhan's packets into the app's ticks (Upstox keys) and
    hands them to on_ticks. Same attributes the router reads from a feed: connected / msgs / last_msg / error."""

    RESTARTS = 5

    def __init__(self, client_id: str, token_fn, on_ticks, on_status=print, n_conn: int = 2, cap: int = 4800,
                 url_fmt: str | None = None, spawn: bool = True):
        self.cid, self.token_fn, self.on_ticks, self.on_status = str(client_id), token_fn, on_ticks, on_status
        self.n_conn, self.cap, self.url_fmt, self.spawn_proc = max(1, min(4, int(n_conn))), max(1, min(5000, int(cap))), url_fmt, spawn
        self.lock = threading.Lock()
        self.subs: dict = {}                     # upstox key -> (seg, sid, code)
        self.rev: dict = {}                      # (seg code, sid) -> upstox key
        self.conn_up: dict = {}
        self.msgs, self.last_msg, self.error, self.dead = 0, 0.0, None, None
        self.ltt_off = None                      # 0 or 19800 once read from the session's first prices
        self._off_votes: list = []
        self.cp_sent: set = set()
        self.cp: dict = {}
        self.packets = 0
        self.proc = self.cmd_q = None
        self.stop_flag = threading.Event()
        self.restarts: list = []
        self._issued = {}
        self._refused = None

    connected = property(lambda s: any(s.conn_up.values()))

    def start(self):
        self.stop_flag.clear()
        if self.spawn_proc:
            self._spawn()

    def _spawn(self):
        ctx = mp.get_context("spawn")
        self.cmd_q = ctx.Queue()
        r, w = ctx.Pipe(duplex=False)
        self.proc = ctx.Process(target=_child, args=(self.cid, self.n_conn, self.cap, self.cmd_q, w,
                                                     os.getpid(), self.url_fmt), kwargs={"record": detail.active()}, daemon=True, name="dhan-feed")
        self.proc.start()
        w.close()
        with self.lock:
            items = list(self.subs.values())
        if items:
            self.cmd_q.put(("sub", items))
        threading.Thread(target=self._rx_loop, args=(r,), daemon=True, name="dhan-feed-rx").start()

    def stop(self):
        self.stop_flag.set()
        try:
            self.cmd_q and self.cmd_q.put(("stop",))
        except Exception:
            pass
        p = self.proc
        if p is not None:
            p.join(timeout=3)
            if p.is_alive():
                p.terminate()

    def subscribe(self, items: dict):
        """items: {upstox key: (seg, sid, code)}; only the new ones go to the process."""
        new = []
        with self.lock:
            for k, v in items.items():
                if k in self.subs:
                    continue
                if len(self.subs) >= self.n_conn * self.cap:
                    self.error = "Dhan market feed capacity reached"
                    errlog.note("Dhan main feed", self.error)
                    break
                self.subs[k] = v
                self.rev[(SEG_CODE[v[0]], v[1])] = k
                new.append(v)
        if new and self.cmd_q is not None:
            try:
                self.cmd_q.put(("sub", new))
            except Exception as e:
                self.on_status(f"Dhan feed: subscribe failed: {e}")

    def unsubscribe(self, keys):
        gone = []
        with self.lock:
            for k in keys:
                v = self.subs.pop(k, None)
                if v is None:
                    continue
                self.rev.pop((SEG_CODE[v[0]], v[1]), None)
                gone.append((v[0], v[1]))
        if gone and self.cmd_q is not None:
            try:
                self.cmd_q.put(("unsub", gone))
            except Exception as e:
                self.on_status(f"Dhan feed: unsubscribe failed: {e}")

    def _rx_loop(self, r):
        while not self.stop_flag.is_set():
            try:
                kind, p = r.recv()
            except (EOFError, OSError):
                break
            except Exception as e:
                self.on_status(f"Dhan feed: message skipped: {e}")
                continue
            if kind == "wire":
                detail.frame("dhan", p[1], p[0])
            elif kind == "pk":
                recv, pkts = p[:2]
                if len(p) > 2:
                    detail.dhan_frames(p[2])
                if not pkts:
                    continue
                self.msgs += 1
                self.last_msg = time.time()
                self.error = None
                ticks = self.to_ticks(pkts, recv)
                if ticks:
                    try:
                        self.on_ticks(ticks)
                    except Exception as e:
                        self.on_status(f"Dhan feed: ticks skipped: {e}")
            elif kind == "conn":
                self.conn_up[p[0]] = bool(p[1])
            elif kind == "status":
                self.error = scrub(p, None)
                errlog.note("Dhan main feed", self.error)
                self.on_status(self.error)
            elif kind == "closed":
                why = REASONS.get(int(p[1]), f"code {p[1]}")
                self.error = f"Dhan closed connection {p[0] + 1}: {why}"
                errlog.note("Dhan main feed", self.error)
                self.on_status(self.error)
            elif kind == "permit":
                self._permit(p)
            elif kind == "refused":
                i, code, retry = p
                token = self._issued.get(i)
                if code in (401, 807, 809):
                    self._refused = token
                limits.socket_failure(token, code, retry)
            elif kind == "dead":
                self.dead = p[1]
                self.conn_up[p[0]] = False
            elif kind == "stopped":
                break
        self.conn_up = {}
        if self.stop_flag.is_set() or self.dead:
            return
        now = time.time()
        self.restarts = [t for t in self.restarts if now - t < 600] + [now]
        if len(self.restarts) > self.RESTARTS:
            self.error = "the Dhan feed process stopped too often: Upstox only for now"
            errlog.note("Dhan main feed", self.error)
            self.on_status(self.error)
            return
        time.sleep(1)
        try:
            if not self.stop_flag.is_set():
                self._spawn()
        except Exception as e:
            self.error = f"could not restart the Dhan feed process ({e})"
            errlog.note("Dhan main feed", self.error)
            self.on_status(self.error)

    def _permit(self, i):
        """Each reconnect needs a fresh decision from the process that owns the token and budgets."""
        token = self.token_fn()
        delay = 15 if not token or token == self._refused else limits.socket_delay(token)
        if not delay:
            self._issued[i] = token
            self._refused = self._last_wait = None
        elif delay > 1:
            self.error = "Dhan connection waiting for a valid token or cooldown"
            if not self.conn_up.get(i) and self.error != getattr(self, "_last_wait", None):
                errlog.note("Dhan main feed", self.error)
                self._last_wait = self.error
        self.cmd_q.put(("permit", i, None if delay else token, delay))

    # -------------------------------------------------------------------- Dhan packets -> the app's ticks
    def _ltt_ms(self, ltt, recv) -> int | None:
        if not ltt:
            return None
        if self.ltt_off is None:
            d = ltt - recv
            if 16200 <= d <= 23400:
                self._off_votes.append(IST_OFF)
            elif -3600 <= d <= 3600:
                self._off_votes.append(0)
            if len(self._off_votes) >= 20:
                v = max(set(self._off_votes), key=self._off_votes.count)
                if self._off_votes.count(v) >= 16:
                    self.ltt_off = v
                    self.on_status(f"Dhan feed: trade times read as {'Indian time' if v else 'UTC'} epoch")
                else:
                    self._off_votes = []
            return None
        return int((ltt - self.ltt_off) * 1000)

    def to_ticks(self, pkts: list, recv: float) -> list:
        out = []
        with self.lock:
            rev = self.rev
            for p in pkts:
                key = rev.get((p.get("seg"), p.get("sid")))
                if key is None:
                    continue
                c = p["code"]
                self.packets += 1
                if c == 6:
                    if p.get("prev_close"):
                        self.cp[key] = round(float(p["prev_close"]), 2)
                    continue
                t = {"key": key}
                if c in (2, 4, 8) and p.get("ltp"):
                    t["ltp"] = round(float(p["ltp"]), 2)
                if c in (2, 4, 8):
                    lt = self._ltt_ms(p.get("ltt"), recv)
                    if lt:
                        t["ltt"] = lt
                if c in (4, 8):
                    for a, b in (("ltq", "ltq"), ("vol", "vol"), ("tbq", "tbq"), ("tsq", "tsq")):
                        if p.get(a) is not None:
                            t[b] = int(p[a])
                    if p.get("atp"):
                        t["atp"] = round(float(p["atp"]), 2)
                    for a, b in (("open", "day_o"), ("high", "day_h"), ("low", "day_l")):
                        if p.get(a):
                            t[b] = round(float(p[a]), 2)
                if c == 8:
                    if p.get("five") and "_FO|" in key:      # 4.05: an option's five prices, kept as they came
                        FIVE_PRICES[key] = (recv, p["five"])
                    if p.get("oi") is not None:
                        t["oi"] = int(p["oi"])
                    if p.get("bid"):
                        t["bid"], t["bidq"] = round(float(p["bid"]), 2), int(p.get("bidq") or 0)
                    if p.get("ask"):
                        t["ask"], t["askq"] = round(float(p["ask"]), 2), int(p.get("askq") or 0)
                if c == 5 and p.get("oi") is not None:
                    t["oi"] = int(p["oi"])
                if key in self.cp and key not in self.cp_sent:
                    t["cp"] = self.cp[key]
                    self.cp_sent.add(key)
                if len(t) > 1:
                    out.append(t)
        return out

    def view(self) -> dict:
        p = self.proc
        return {"connections": self.n_conn, "up": sum(1 for v in self.conn_up.values() if v), "instruments": len(self.subs),
                "msgs": self.msgs, "packets": self.packets,
                "last_msg_age": round(time.time() - self.last_msg, 1) if self.last_msg else None,
                "ltt": None if self.ltt_off is None else ("Indian time" if self.ltt_off else "UTC"),
                "error": self.error, "stopped": self.dead,
                "alive": bool(p is not None and p.is_alive()), "restarts_10min": len(self.restarts)}
