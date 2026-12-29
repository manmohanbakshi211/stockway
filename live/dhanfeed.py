"""3.83 Dhan options feed, in shadow: record only (rules/dhan_feed.json).

Upstox streams ~1,900 options (its 2,000 limit with greeks), so most F&O stocks have only their ATM call and put live,
and an alert's option a strike or two away often has no live quote. Dhan's Live Market Feed (Data API Pro plan) allows
5 connections of 5,000 instruments. This gun piece streams, on one Dhan connection, the window of strikes the rules
file asks for (every F&O stock +-stock_strikes, every index +-index_strikes, near expiry, re-centred on the price every
recenter_s) and records one row per option a minute in data/dhanfeed/<day>/<HHMM>.parquet: Dhan's last price, best
bid / ask, volume, OI and how old its quote is, next to Upstox's for the same option when Upstox streams it. It feeds
nothing: no alert, paper trade, chart or model reads it, and the app's prices stay Upstox's. The day's coverage (how
many wanted options had a fresh Dhan quote, how many of them Upstox does not stream) and agreement (Dhan vs Upstox on
the options both stream) are kept in data/dhanfeed/<day>/summary.json and shown on System & logins.

Protocol (Dhan v2, as the official DhanHQ-py 2.3.0 marketfeed reads it): wss://api-feed.dhan.co?version=2&token=..
&clientId=..&authType=2; JSON requests {"RequestCode": 15 ticker / 17 quote / 21 full (+1 = unsubscribe),
"InstrumentCount": n <= 100, "InstrumentList": [{"ExchangeSegment": "NSE_FNO", "SecurityId": "id"}]}; binary
little-endian answers, an 8-byte header (code u8, length u16, segment u8, security id u32) and a packet by code:
2 ticker, 4 quote, 5 OI, 6 previous close, 7 market status, 8 full (with 5 levels of depth), 50 disconnect (reason).

The access token is never logged, shown or saved: it is in the connection address only, and every error text is
scrubbed of it. Market data only: no orders, no account data.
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
CFG_FILE = Path(__file__).resolve().parents[1] / "rules" / "dhan_feed.json"
FOLDER = "dhanfeed"
SUB = {"ticker": 15, "quote": 17, "full": 21}
SIZES = {2: 16, 3: 112, 4: 50, 5: 12, 6: 16, 7: 8, 8: 162, 50: 10}
REASONS = {805: "too many connections for this Dhan login", 806: "the Data APIs plan is needed",
           807: "access token expired", 808: "invalid client id", 809: "authentication failed"}
FATAL = (805, 806, 808, 809)                     # no point reconnecting today
SEG_FNO = 2
DEFAULTS = {"on": False, "mode": "full", "index_strikes": 12, "stock_strikes": 3, "max_instruments": 4800,
            "connections": 1, "recenter_s": 60, "fresh_s": 120, "flush_min": 15}
_CFG: dict = {}


def cfg() -> dict:
    try:
        m = CFG_FILE.stat().st_mtime
        if _CFG.get("m") != m:
            _CFG.update(m=m, v=json.loads(CFG_FILE.read_text()))
        return {**DEFAULTS, **_CFG["v"]}
    except Exception:
        return dict(DEFAULTS)


def parse(buf: bytes) -> list:
    """Dhan Live Market Feed binary message -> list of packets (dicts). Unknown codes stop the read (never guessed)."""
    out, i, n = [], 0, len(buf)
    while i + 8 <= n:
        code, _length, seg, sid = struct.unpack_from("<BHBI", buf, i)
        size = SIZES.get(code)
        if size is None or i + size > n:
            break
        p = {"code": code, "seg": seg, "sid": sid}
        b = i + 8
        if code == 8:                                    # full: quote + OI + 5 levels of depth
            (p["ltp"], p["ltq"], p["ltt"], p["atp"], p["vol"], p["tsq"], p["tbq"], p["oi"], _oih, _oil,
             p["open"], p["close"], p["high"], p["low"]) = struct.unpack_from("<fHIfIIIIIIffff", buf, b)
            bq, aq, _bo, _ao, bp, ap = struct.unpack_from("<IIHHff", buf, b + 54)
            p.update(bid=bp, ask=ap, bidq=bq, askq=aq, five=buf[b + 54:b + 154])   # 4.05: all five, unread (live/fillcheck.py)
        elif code == 4:                                  # quote (no depth)
            (p["ltp"], p["ltq"], p["ltt"], p["atp"], p["vol"], p["tsq"], p["tbq"],
             p["open"], p["close"], p["high"], p["low"]) = struct.unpack_from("<fHIfIIIffff", buf, b)
        elif code == 2:                                  # ticker
            p["ltp"], p["ltt"] = struct.unpack_from("<fI", buf, b)
        elif code == 5:
            (p["oi"],) = struct.unpack_from("<I", buf, b)
        elif code == 6:
            p["prev_close"], p["prev_oi"] = struct.unpack_from("<fI", buf, b)
        elif code == 50:
            (p["reason"],) = struct.unpack_from("<H", buf, b)
        out.append(p)
        i += size
    return out


def messages(code: int, sids: list) -> list:
    """Subscribe / unsubscribe messages, at most 100 instruments each (Dhan's limit per message)."""
    sids = sorted(int(s) for s in sids)
    return [json.dumps({"RequestCode": int(code), "InstrumentCount": len(sids[j:j + 100]),
                        "InstrumentList": [{"ExchangeSegment": "NSE_FNO", "SecurityId": str(s)} for s in sids[j:j + 100]]})
            for j in range(0, len(sids), 100)]


def wanted(uni, state, ids: dict, today: dt.date, c: dict) -> dict:
    """Upstox option key -> (sym, strike, side, expiry ISO, Dhan id): every index +-index_strikes and every F&O stock
    +-stock_strikes around its price, near expiry, capped at max_instruments (indices first, then stocks A-Z)."""
    from .universe import atm_window
    out = {}
    cap = int(c.get("max_instruments") or 0)
    unds = sorted(uni.underlyings.values(), key=lambda u: (not u.is_index, u.symbol))
    for u in unds:
        exp = u.near_expiry(today)
        if not exp:
            continue
        inst = state.get(u.key) or (state.get(u.fut_key) if u.fut_key else None)
        spot = getattr(inst, "ltp", None) if inst is not None else None
        if not spot:
            continue
        n = int(c["index_strikes"] if u.is_index else c["stock_strikes"])
        for k in atm_window(u.strikes(exp), spot, n):
            for side in ("CE", "PE"):
                o = u.chains.get(exp, {}).get(k, {}).get(side)
                sid = ids.get((u.symbol, exp.isoformat(), round(float(k), 2), side))
                if o is None or sid is None:
                    continue
                if cap and len(out) >= cap:
                    return out
                out[o.key] = (u.symbol, float(k), side, exp.isoformat(), int(sid))
    return out


class DhanOptionFeed:
    def __init__(self, engine, client_id: str, data_dir, log=print, ids_loader=None, ws_factory=None):
        self.e, self.cid, self.log = engine, str(client_id), log
        self.data_dir = Path(data_dir)
        self.dir = self.data_dir / FOLDER
        self.ids_loader = ids_loader                 # tests: a dict instead of the scrip master
        self.ws_factory = ws_factory                 # tests: a fake socket
        self.ids: dict | None = None
        self.lock = threading.Lock()
        self.want: dict = {}                         # upstox key -> (sym, strike, side, expiry, sid)
        self.by_sid: dict = {}                       # sid -> upstox key
        self.subbed: set = set()                     # sids subscribed on the open socket
        self.q: dict = {}                            # sid -> {ltp, bid, ask, vol, oi, ltt, at}
        self.ws = None
        self.stop_ev = threading.Event()
        self.thread = None
        self.dead = None                             # a fatal disconnect reason: no reconnect today
        self.packets = 0
        self._pk = [time.time(), 0]                  # packets per second, over the last minute
        self.status = {"state": "starting", "error": None, "since": time.time()}
        self.rows: list = []
        self.day = None
        self.last_min = None
        self.last_recenter = 0.0
        self.last_flush_min = None
        self.sum: dict = {}
        self._token = None

    # ------------------------------------------------------------------ connection (its own thread)
    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True, name="dhan-options-feed")
        self.thread.start()

    def stop(self):
        self.stop_ev.set()
        ws = self.ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        self.flush(sync=True)
        self.status["state"] = "stopped"

    def _scrub(self, text) -> str:
        s = str(text)
        tk = self._token
        if tk and tk in s:
            s = s.replace(tk, "***")
        if "token=" in s:
            s = s.split("token=")[0] + "token=***"
        return s[:160]

    def _load_ids(self):
        if self.ids is not None:
            return self.ids
        if self.ids_loader is not None:
            self.ids = self.ids_loader()
        else:
            from lab.dhan_ids import option_ids
            self.ids = option_ids(self.data_dir, fetch=True)
        return self.ids

    def _run(self):
        try:
            ids = self._load_ids()
        except Exception as e:
            self.status.update(state="error", error=f"Dhan's instrument list could not be read: {self._scrub(e)}")
            return
        if not ids:
            self.status.update(state="error", error="Dhan's instrument list has no NSE options")
            return
        backoff = 2
        while not self.stop_ev.is_set() and not self.dead:
            from lab.dhan_token import latest
            self._token = limits.socket_token(latest, self.stop_ev)
            if not self._token:
                self.status.update(state="waiting", error="waiting for Dhan token or cooldown")
                self.stop_ev.wait(15)
                continue
            try:
                ws = self._connect()
                self.ws = ws
                ws.run_forever(ping_interval=20, ping_timeout=10)
            except Exception as e:
                self.status.update(error=limits.socket_error(self._token, e) or self._scrub(e))
            self.ws = None
            with self.lock:
                self.subbed = set()
            if self.stop_ev.is_set() or self.dead:
                break
            self.status["state"] = "reconnecting"
            self.stop_ev.wait(backoff)
            backoff = min(120, backoff * 2)
        if self.dead:
            self.status.update(state="stopped", error=f"Dhan closed the feed: {self.dead}")

    def _connect(self):
        def on_open(ws):
            self.status.update(state="live", error=None, since=time.time())
            with self.lock:
                self.subbed = set()
            self._sync(ws)

        def on_msg(ws, msg):
            if isinstance(msg, (bytes, bytearray)):
                detail.frame("options", msg)
                self._on_packets(parse(bytes(msg)))

        def on_err(ws, err):
            self.status["error"] = limits.socket_error(self._token, err) or self._scrub(err)
            errlog.note("Dhan options feed", self.status["error"], self.log)   # 3.92: kept for the day

        url = URL.format(token=self._token, cid=self.cid)
        if self.ws_factory is not None:
            return self.ws_factory(url, on_open, on_msg, on_err)
        import websocket
        return websocket.WebSocketApp(url, on_open=on_open, on_message=on_msg, on_error=on_err)

    def _on_packets(self, pkts: list):
        now = time.time()
        with self.lock:
            for p in pkts:
                c = p["code"]
                if c == 50:
                    r = int(p.get("reason") or 0)
                    why = REASONS.get(r, f"code {r}")
                    self.status["error"] = f"Dhan closed the feed: {why}"
                    errlog.note("Dhan options feed", self.status["error"], self.log)
                    if r in (807, 809):
                        limits.socket_failure(self._token, r)
                    if r in FATAL and r != 809:
                        self.dead = why
                    continue
                if c not in (2, 4, 5, 8):
                    continue
                self.packets += 1
                q = self.q.get(p["sid"])
                if q is None:
                    q = self.q[p["sid"]] = {}
                for k in ("ltp", "bid", "ask", "vol", "oi", "ltt", "bidq", "askq"):
                    if k in p:
                        q[k] = p[k]
                if c != 5:
                    q["at"] = now
        if self.dead and self.ws is not None:
            try:
                self.ws.close()
            except Exception:
                pass

    def _sync(self, ws=None):
        """Subscribe what is wanted and not subscribed, unsubscribe what is no longer wanted (100 a message)."""
        ws = ws or self.ws
        if ws is None or self.status.get("state") != "live":
            return
        code = SUB.get(str(cfg().get("mode")), 21)
        with self.lock:
            want = set(self.by_sid)
            add, drop = want - self.subbed, self.subbed - want
        try:
            for m in messages(code + 1, drop):
                ws.send(m)
            for m in messages(code, add):
                ws.send(m)
            with self.lock:
                self.subbed = (self.subbed - drop) | add
                for s in drop:
                    self.q.pop(s, None)
        except Exception as e:
            self.status["error"] = self._scrub(e)
            errlog.note("Dhan options feed", self.status["error"], self.log)

    # ------------------------------------------------------------------ the engine's loop
    def recenter(self, now: dt.datetime):
        ids = self.ids
        uni = getattr(self.e, "uni", None)
        if not ids or uni is None:
            return
        w = wanted(uni, self.e.state, ids, now.date(), cfg())
        with self.lock:
            self.want = w
            self.by_sid = {v[4]: k for k, v in w.items()}
        self._sync()

    def tick(self, now: dt.datetime):
        """Every loop: re-centre the strikes every recenter_s, one row per option a minute (09:15-15:30), a part file
        every flush_min minutes."""
        c = cfg()
        if time.time() - self.last_recenter >= float(c["recenter_s"]):
            self.last_recenter = time.time()
            self.recenter(now)
        m = now.replace(second=0, microsecond=0)
        if m == self.last_min or not (dt.time(9, 15) <= m.time() <= dt.time(15, 30)):
            return
        self.last_min = m
        day = m.date().isoformat()
        if self.day != day:
            self.flush(sync=True)
            self.day, self.sum = day, {"minutes": 0, "wanted": 0, "dhan_fresh": 0, "upstox_live": 0, "only_dhan": 0,
                                       "both": 0, "agree_01": 0, "agree_05": 0, "agree_1": 0, "spread_both": 0,
                                       "ever": set()}
        self._record(m, float(c["fresh_s"]))
        fm = int(c["flush_min"] or 15)
        if m.minute % fm == 0 and self.last_flush_min != m:
            self.last_flush_min = m
            self.flush()

    def _record(self, m: dt.datetime, fresh_s: float):
        now = time.time()
        st = self.e.state
        subs = getattr(self.e, "opt_subs", None) or set()
        ts = m.timestamp()
        s = self.sum
        with self.lock:
            items = list(self.want.items())
            qs = {v[4]: dict(self.q.get(v[4]) or {}) for _, v in items}
        s["minutes"] += 1
        s["wanted"] += len(items)
        for key, (sym, k, side, exp, sid) in items:
            q = qs.get(sid) or {}
            age = now - q["at"] if q.get("at") else None
            fresh = age is not None and age <= fresh_s and (q.get("ltp") or 0) > 0
            ui = st.get(key) if key in subs else None
            u_age = now - ui.t if ui is not None and ui.t else None
            u_ok = ui is not None and (ui.ltp or 0) > 0 and u_age is not None and u_age <= fresh_s
            if fresh:
                s["dhan_fresh"] += 1
                s["ever"].add(sid)
                if not u_ok:
                    s["only_dhan"] += 1
            if u_ok:
                s["upstox_live"] += 1
            if fresh and u_ok:
                s["both"] += 1
                d = abs(float(q["ltp"]) - float(ui.ltp)) / float(ui.ltp) * 100
                s["agree_01"] += d <= 0.1
                s["agree_05"] += d <= 0.5
                s["agree_1"] += d <= 1.0
                s["spread_both"] += bool(q.get("bid") and q.get("ask") and ui.bid and ui.ask)
            if not q:
                continue
            self.rows.append((ts, key, sym, k, side, exp, sid, q.get("ltp"), q.get("bid"), q.get("ask"), q.get("vol"),
                              q.get("oi"), q.get("ltt"), round(age, 1) if age is not None else None, key in subs,
                              ui.ltp if ui is not None else None, ui.bid if ui is not None else None,
                              ui.ask if ui is not None else None, round(u_age, 1) if u_age is not None else None))

    COLS = ("ts", "key", "sym", "strike", "side", "expiry", "dhan_id", "d_ltp", "d_bid", "d_ask", "d_vol", "d_oi",
            "d_ltt", "d_age_s", "u_live", "u_ltp", "u_bid", "u_ask", "u_age_s")

    def flush(self, sync=False):
        rows, self.rows = self.rows, []
        summ = self.summary()
        day = self.day
        if not day:
            return

        def write():
            try:
                d = self.dir / day
                d.mkdir(parents=True, exist_ok=True)
                if rows:
                    import pandas as pd
                    df = pd.DataFrame(rows, columns=self.COLS)
                    for col in ("strike", "d_ltp", "d_bid", "d_ask", "d_age_s", "u_ltp", "u_bid", "u_ask", "u_age_s"):
                        df[col] = df[col].astype("float32")
                    name = dt.datetime.fromtimestamp(rows[-1][0]).strftime("%H%M")
                    df.to_parquet(d / f"{name}.parquet", index=False)
                tmp = d / ".summary.tmp"
                tmp.write_text(json.dumps(summ, indent=1))
                tmp.replace(d / "summary.json")
            except Exception as e:
                self.log(f"Dhan options feed: saving failed: {e}")
        if sync:
            write()
        else:
            threading.Thread(target=write, daemon=True, name="dhanfeed-save").start()

    def summary(self) -> dict:
        s = self.sum or {}
        n = s.get("minutes") or 0
        avg = (lambda k: round(s.get(k, 0) / n, 1)) if n else (lambda k: None)
        both = s.get("both") or 0
        return {"day": self.day, "minutes": n, "wanted_avg": avg("wanted"), "dhan_fresh_avg": avg("dhan_fresh"),
                "upstox_live_avg": avg("upstox_live"), "only_dhan_avg": avg("only_dhan"), "both_avg": avg("both"),
                "coverage_pct": round(100 * s["dhan_fresh"] / s["wanted"], 1) if s.get("wanted") else None,
                "ever_quoted": len(s.get("ever") or ()),
                "agree_pct": {k: round(100 * s[k] / both, 1) for k in ("agree_01", "agree_05", "agree_1")} if both else None,
                "both_with_spread_pct": round(100 * s["spread_both"] / both, 1) if both else None,
                "mode": cfg().get("mode"), "saved": time.time()}

    def view(self) -> dict:
        now = time.time()
        with self.lock:
            fresh = sum(1 for q in self.q.values() if q.get("at") and now - q["at"] <= float(cfg()["fresh_s"]))
            n_want, n_sub = len(self.want), len(self.subbed)
        dt_ = now - self._pk[0]
        if dt_ >= 60:
            self._pk = [now, self.packets]
        pps = round((self.packets - self._pk[1]) / dt_, 1) if dt_ > 1 else None
        return {"state": self.status.get("state"), "error": self.status.get("error"), "wanted": n_want, "subscribed": n_sub,
                "fresh": fresh, "packets": self.packets, "per_sec": pps, "today": self.summary() if self.sum else None,
                "shadow": True}
