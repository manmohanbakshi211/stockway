"""Health monitor (gun): makes sure the app is really collecting data during market hours, and says so when it isn't.

Runs in the engine's watcher thread (every ~20 s, whether or not the scanner is running). Thresholds, the keep-awake
window and NSE holidays are bullets in rules/health.json. It only reads: the app's own state, the disk, and on a Mac
the power source (`pmset -g batt`, read-only). The one thing it starts is macOS's built-in `caffeinate -i -w <app>`
during market hours (a temporary "don't sleep while idle" request that ends at the close or when the app quits; no
setting is changed). Notices go to Telegram (if set) and the System page. Nothing here touches trading.
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .clock import CLOSE, IST, OPEN

FILE = Path(__file__).resolve().parents[1] / "rules" / "health.json"
DEFAULTS = {"gap_alert_s": 150, "scanner_down_min": 3, "recording_stall_min": 4, "errors_10min": 12, "disk_warn_gb": 10,
            "battery_warn": True, "keep_awake": True, "keep_awake_from": "08:50", "keep_awake_to": "15:45",
            "daily_summary_at": "15:40", "repeat_min": 30, "holidays": {}, "feed_silent_s": 60, "silent_notify_min": 2}
ERR = re.compile(r"fail|error|rejected|refused|stopped|disconnected|skipped", re.I)
_C: dict = {}


def cfg() -> dict:
    try:
        mt = FILE.stat().st_mtime
        if _C.get("mt") != mt:
            raw = json.loads(FILE.read_text())
            _C.update(mt=mt, cfg={**DEFAULTS, **{k: v for k, v in raw.items() if k in DEFAULTS}}, error=None)
        return _C["cfg"]
    except Exception as e:
        _C.update(cfg=dict(DEFAULTS), error=str(e)[:160])
        return _C["cfg"]


def is_trading_day(day: dt.date, c: dict | None = None) -> bool:
    c = c or cfg()
    hol = set((c.get("holidays") or {}).get(str(day.year)) or [])
    return day.weekday() < 5 and day.isoformat() not in hol


def market_window(day: dt.date) -> tuple[float, float]:
    return (dt.datetime.combine(day, OPEN, IST).timestamp(), dt.datetime.combine(day, CLOSE, IST).timestamp())


def market_overlap(t0: float, t1: float, c: dict | None = None) -> float:
    """Seconds of market time (trading days, 9:15-15:30) between t0 and t1."""
    if t1 <= t0:
        return 0.0
    out, d = 0.0, dt.datetime.fromtimestamp(t0, IST).date()
    last = dt.datetime.fromtimestamp(t1, IST).date()
    while d <= last:
        if is_trading_day(d, c):
            a, b = market_window(d)
            out += max(0.0, min(b, t1) - max(a, t0))
        d += dt.timedelta(days=1)
    return out


def _hm(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, IST).strftime("%H:%M")


class Health:
    def __init__(self, engine):
        self.e = engine
        self.last = None
        self.last_check = None
        self.notices = collections.deque(maxlen=40)
        self.sent: dict = {}                       # notice key -> last time sent
        self.gaps = collections.deque(maxlen=60)   # {"from", "to", "mins"}
        self.awake = None                          # caffeinate process
        self.down_since = None
        self.rec_seen = (None, None)               # (recorder rows, since)
        self.errs = collections.deque(maxlen=500)  # (time, text)
        self.last_line = None
        self.summary_day = None
        self.battery_at = 0.0
        self.silent_from = None                    # 3.21: market time with no price from the feed (internet / feed down)
        self.silent_open: list = []                # 3.72: paper trades open when the feed went silent
        self.state: dict = {}
        self.saved_at = 0.0
        try:                                       # when the app was last seen alive: a restart after a closed app
            ls = engine.store.get("health:last_seen")  # during market hours counts as a gap too
            self.last = float(ls) if ls else None
        except Exception:
            self.last = None

    # ------------------------------------------------------------ notices
    def notify(self, key: str, text: str, every_min: float | None = None, force: bool = False) -> bool:
        from .practice import is_practice
        if is_practice(getattr(self.e, "source", None)):
            return False
        c = cfg()
        rep = float(every_min if every_min is not None else c["repeat_min"]) * 60
        t = time.time()
        if not force and t - self.sent.get(key, -1e18) < rep:
            return False
        self.sent[key] = t
        self.notices.appendleft({"ts": t, "at": _hm(t), "key": key, "text": text})
        try:
            self.e.telegram.send(text)
        except Exception:
            pass
        try:
            self.e.log(f"Health: {text}")
        except Exception:
            pass
        return True

    # ------------------------------------------------------------ the check
    def tick(self, now: dt.datetime | None = None):
        c = cfg()
        t = time.time()
        now = now or dt.datetime.now(IST)
        trading = is_trading_day(now.date(), c)
        o, cl = market_window(now.date())
        in_mkt = trading and o <= t <= cl
        self.state.update(trading_day=trading, market_open=in_mkt)
        self._gap(t, c)
        self.last = t
        self.last_check = t
        if t - self.saved_at >= 60:
            self.saved_at = t
            try:
                self.e.store.put("health:last_seen", t)
            except Exception:
                pass
        for fn in (self._scanner, self._recording, self._errors, self._disk, self._battery, self._keep_awake, self._summary,
                   self._feed_silence, self._login, self._database):
            try:
                fn(now, t, c, trading, in_mkt)
            except Exception as ex:
                self.state[f"err_{fn.__name__}"] = str(ex)[:120]

    def _gap(self, t, c):
        if self.last is None or t - self.last <= float(c["gap_alert_s"]):
            return
        lost = market_overlap(self.last, t, c)
        g = {"from": self.last, "to": t, "mins": round((t - self.last) / 60, 1), "market_mins": round(lost / 60, 1)}
        self.gaps.appendleft(g)
        try:
            day = dt.datetime.fromtimestamp(t, IST).date().isoformat()
            k = f"health:gaps:{day}"
            self.e.store.put(k, (self.e.store.get(k, []) or []) + [g])
        except Exception:
            pass
        if lost >= 60:
            d0, d1 = dt.datetime.fromtimestamp(self.last, IST), dt.datetime.fromtimestamp(t, IST)
            span = f"{_hm(self.last)} to {_hm(t)}" if d0.date() == d1.date() else f"{d0:%d %b %H:%M} to {d1:%d %b %H:%M}"
            self.notify(f"gap:{int(self.last)}", f"⚠️ Stockway was not running from {span} ({g['market_mins']:.0f} market "
                        "minutes): the Mac slept, the app was closed or it froze. Nothing was recorded in that time.", force=True)

    def _scanner(self, now, t, c, trading, in_mkt):
        e = self.e
        lc = e.cfg().get("live") or {}
        from . import session as SESSION            # 2.48: the NSE calendar (special sessions such as the Muhurat too)
        ses = SESSION.session(now.date())
        expected = (ses is not None and ses["open"] + dt.timedelta(minutes=1) <= now < ses["close"] - dt.timedelta(minutes=5)
                    and lc.get("source", "upstox") == "upstox" and lc.get("auto_start", True)
                    and getattr(e, "manual_stop_day", None) != now.date())
        if not expected or e.running:
            self.down_since = None
            self.state["scanner"] = "running" if e.running else ("not expected" if not expected else "?")
            return
        self.down_since = self.down_since or t
        self.state["scanner"] = f"down since {_hm(self.down_since)}"
        if t - self.down_since >= float(c["scanner_down_min"]) * 60:
            st = (e.status or {}).get("state")
            why = (e.status or {}).get("message") or st or "not started"
            hint = "Log in with Upstox in the app (Live page)." if st == "login_needed" else "Open the app: it starts by itself (press Resume on the Live page if you paused it)."
            self.notify("scanner_down", f"⚠️ Stockway: the live scanner is not running ({why}). {hint} Data is not being recorded.")

    def _login(self, now, t, c, trading, in_mkt):
        """3.30.8: before the open on a trading day with no Upstox login yet, say so (4 Dec 2026: nobody logged in, the
        first notice came at 09:19 and the scanner never ran that day)."""
        from . import session as SESSION
        ses = SESSION.session(now.date())
        if ses is None or not (ses["open"] - dt.timedelta(minutes=45) <= now < ses["open"]):
            return
        lc = self.e.cfg().get("live") or {}
        if lc.get("source", "upstox") != "upstox" or getattr(self.e, "running", False):
            return
        tok = getattr(self.e, "tokens", None)
        if tok is not None and not tok.load():
            self.state["login"] = "needed"
            self.notify("login_premarket", f"🔑 Stockway: log in with Upstox before {ses['open']:%H:%M} (Live page), or "
                        "today's scanner, recording and paper trades will not start.", every_min=15)

    def _database(self, now, t, c, trading, in_mkt):
        """3.30.8: the app's database refusing to save (3 Dec 2026: "database disk image is malformed" from 13:08, found
        hours later; the file was fine and a restart fixed it): a notice at once, every 10 minutes while it lasts."""
        recent = [x for x in self.errs if t - x[0] <= 300 and ("malformed" in x[1] or "disk I/O error" in x[1])]
        self.state["database_errors_5min"] = len(recent)
        if len(recent) >= 3:
            self.notify("database", "🛑 Stockway cannot save to its database (" + recent[-1][1][:90] + "). Close the app "
                        "fully and start it again: nothing (alerts, paper trades) is being saved until then.", every_min=10)

    def _recording(self, now, t, c, trading, in_mkt):
        e = self.e
        rec = getattr(e, "recorder", None)
        if not (in_mkt and e.running and rec is not None and now.strftime("%H:%M") >= "09:20"):
            self.rec_seen = (None, None)
            return
        rows = getattr(rec, "rows", None)
        if rows != self.rec_seen[0]:
            self.rec_seen = (rows, t)
            self.state["recording"] = "growing"
            return
        if t - self.rec_seen[1] >= float(c["recording_stall_min"]) * 60:
            self.state["recording"] = f"stuck since {_hm(self.rec_seen[1])}"
            self.notify("recording_stall", f"⚠️ Stockway: today's recording has not grown since {_hm(self.rec_seen[1])}. "
                        "Check the System page (Problems in the last hour).")

    def _errors(self, now, t, c, trading, in_mkt):
        lines = list(getattr(self.e, "logs", []) or [])
        new = []
        for ln in reversed(lines):
            if ln == self.last_line:
                break
            new.append(ln)
        if lines:
            self.last_line = lines[-1]
        for ln in reversed(new):
            if ERR.search(ln) and "Health:" not in ln:
                self.errs.append((t, ln[10:].strip()))
        recent = [x for x in self.errs if t - x[0] <= 600]
        self.state["errors_10min"] = len(recent)
        if in_mkt and len(recent) >= int(c["errors_10min"]):
            top = collections.Counter(re.sub(r"\d+", "#", x[1])[:70] for x in recent).most_common(3)
            self.notify("errors", "⚠️ Stockway: many problems in the last 10 minutes: " +
                        "; ".join(f"{k} ({n}x)" for k, n in top) + ". Details on the System page.")

    def _disk(self, now, t, c, trading, in_mkt):
        free = shutil.disk_usage(Path(self.e.data_dir)).free / 1e9
        self.state["disk_free_gb"] = round(free, 1)
        if free < float(c["disk_warn_gb"]):
            self.notify("disk", f"⚠️ Stockway: only {free:.1f} GB free on the Mac. Recording needs room: free some space "
                        "(old downloads, Trash).", every_min=24 * 60)

    def _battery(self, now, t, c, trading, in_mkt):
        if sys.platform != "darwin" or not c.get("battery_warn") or not trading:
            return
        if not (str(c["keep_awake_from"]) <= now.strftime("%H:%M") <= str(c["keep_awake_to"])) or t - self.battery_at < 600:
            return
        self.battery_at = t
        out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5).stdout
        on_batt = "Battery Power" in out
        self.state["power"] = "battery" if on_batt else "charger"
        if on_batt:
            pct = re.search(r"(\d+)%", out)
            self.notify("battery", f"🔌 Stockway: the Mac is on battery{f' ({pct.group(1)}%)' if pct else ''}. "
                        "Plug in the charger so it doesn't sleep during the market.", every_min=120)

    def _feed_silence(self, now, t, c, trading, in_mkt):
        """3.21: market minutes with the scanner running but no price from the feed for over feed_silent_s (the internet
        or the feed down). Saved per day (health:silent:<day>) for the Trials scoreboard and the day's verdicts."""
        e = self.e
        last = getattr(getattr(e, "state", None), "last_tick", None) if getattr(e, "running", False) else None
        try:                                              # 3.72: a replay / simulation runs on its own clock: its prices
            from .practice import is_practice            # say nothing about the live feed (and never reach Telegram)
            if is_practice(getattr(e, "source", None)):
                last = None
        except Exception:
            pass
        silent = bool(in_mkt and last and t - float(last) > float(c.get("feed_silent_s") or 60))
        if silent and self.silent_from is None:
            self.silent_from = float(last)
            self.silent_open = self._open_trades()        # 3.72
        elif not silent and self.silent_from is not None:
            g = {"from": self.silent_from, "to": t, "mins": round((t - self.silent_from) / 60, 1),
                 "open_trades": getattr(self, "silent_open", None) or []}       # 3.72: trades whose exits waited
            try:
                k = f"health:silent:{dt.datetime.fromtimestamp(t, IST).date().isoformat()}"
                e.store.put(k, (e.store.get(k, []) or []) + [g])
            except Exception:
                pass
            if g["mins"] >= float(c.get("silent_notify_min") or 2):          # 3.72: say it when it is back
                n = len(g["open_trades"])
                self._say(f"silent_back:{int(self.silent_from)}",
                            f"✅ Stockway: prices are back at {_hm(t)} after {g['mins']:.0f} min without the feed (from "
                            f"{_hm(self.silent_from)}). Missing 1-minute candles are refilled from the recording and Upstox; "
                            + (f"{n} paper trade{'s were' if n != 1 else ' was'} open in the gap. Review the recorded exits and quote times." if n else "no paper trade was open in the gap."),
                            force=True)
            self.silent_from = None
        if self.silent_from is not None and t - self.silent_from >= 60 * float(c.get("silent_notify_min") or 2):
            n = len(getattr(self, "silent_open", None) or [])
            self._say(f"silent:{int(self.silent_from)}",                    # 3.72 (15 Dec: 27 min without internet)
                        f"⚠️ Stockway: no prices from the feed since {_hm(self.silent_from)} "
                        f"({(t - self.silent_from) / 60:.0f} min). Prices and paper results may be incomplete" + (f"; {n} paper trade{'s are' if n != 1 else ' is'} open." if n else ".")
                        + " Check the Mac's Wi-Fi and charger.", every_min=15)
        self.state["feed"] = f"silent since {_hm(self.silent_from)}" if self.silent_from else "ok"

    def _say(self, key: str, text: str, **kw):
        """3.72: a notice that can never break the bookkeeping around it."""
        try:
            self.notify(key, text, **kw)
        except Exception:
            pass

    def _open_trades(self) -> list:
        """3.72: the paper trades open right now (every account): [{"id", "source", "sym"}]."""
        try:
            return [{"id": x.get("id"), "source": x.get("source"), "sym": x.get("sym")}
                    for x in self.e.store.trades(status="open", limit=500) or []]
        except Exception:
            return []

    def _keep_awake(self, now, t, c, trading, in_mkt):
        want = (sys.platform == "darwin" and c.get("keep_awake") and trading
                and str(c["keep_awake_from"]) <= now.strftime("%H:%M") <= str(c["keep_awake_to"]))
        alive = self.awake is not None and self.awake.poll() is None
        if want and not alive:
            self.awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.state["keep_awake"] = "on"
        elif not want and alive:
            self.awake.terminate()
            self.awake = None
            self.state["keep_awake"] = "off (outside market hours)"
        elif not want:
            self.state["keep_awake"] = "off" if sys.platform == "darwin" else "not a Mac"

    def _summary(self, now, t, c, trading, in_mkt):
        if not trading or now.strftime("%H:%M") < str(c["daily_summary_at"]) or self.summary_day == now.date():
            return
        try:                                                # 3.76: sent once a day, a restart included (it was sent
            st = getattr(self.e, "store", None)             # again after every evening restart, saying the scanner
            if st is not None and st.get(f"health:summary_sent:{now.date().isoformat()}"):     # had not run)
                self.summary_day = now.date()
                return
        except Exception:
            pass
        try:                                                # 3.09: a sim / replay session is practice: the day's
            from .practice import is_practice               # recording summary is not its to send (found by the
            if is_practice(getattr(self.e, "source", None)):    # replay test run after the summary time)
                return
        except Exception:
            pass
        if now.strftime("%H:%M") > "18:00":                 # app opened late: no stale summary
            self.summary_day = now.date()
            return
        self.summary_day = now.date()
        e = self.e
        day = now.date().isoformat()
        rec = getattr(e, "recorder", None)
        ran = rec is not None and getattr(rec, "day", None) == day and (e.source or "upstox") == "upstox"
        cnt = dict(getattr(rec, "counts", {}) or {}) if ran else {}     # 2.79: never an earlier day's counts
        try:
            from . import vault
            today = next((d for d in vault.days(e.data_dir, e.source or "upstox", 5) if d["day"] == day), None)
        except Exception:
            today = None
        bench = 0
        try:
            bench = sum(v.get("opened", 0) for v in (e.bench.status().get("styles") or {}).values()) if e.bench and ran else 0
        except Exception:
            pass
        gaps = [g for g in (e.store.get(f"health:gaps:{day}", []) or []) if g.get("market_mins", 0) >= 1]
        lost = sum(g["market_mins"] for g in gaps)
        parts = [f"📊 Stockway today: {today['mb'] if today else 0} MB recorded",
                 f"{cnt.get('chains', 0):,} option chains", f"{cnt.get('news', 0):,} headlines",
                 f"{cnt.get('candles', 0):,} candle patterns", f"{bench:,} test-bench trades"]
        txt = ", ".join(parts) + "."
        if not ran and today and today.get("mb"):          # 3.76: a restart after the close: the recording is there
            txt = f"📊 Stockway today: {today['mb']} MB recorded (the day's counts are not known after a restart)."
        elif not ran:
            txt = "📊 Stockway today: the live scanner did not run today, so nothing was recorded."
        txt += f" Gaps: {len(gaps)} ({lost:.0f} market minutes lost)." if gaps else " No minute gaps reported."
        try:
            from . import tape
            txt += " " + tape.summary(e, day)
        except Exception:
            txt += " Tick recording unverified."
        try:                                                # 3.13: the speed guard's word on the day
            sl = e.speed.summary_line() if getattr(e, "speed", None) is not None and ran else ""
            if sl:
                txt += " " + sl
        except Exception:
            pass
        self.notify(f"summary:{day}", txt, force=True)
        try:
            if getattr(e, "store", None) is not None:
                e.store.put(f"health:summary_sent:{day}", True)
        except Exception:
            pass

    # ------------------------------------------------------------ for the System page
    def view(self) -> dict:
        c = cfg()
        day = dt.datetime.now(IST).date().isoformat()
        try:
            gaps = self.e.store.get(f"health:gaps:{day}", []) or []
        except Exception:
            gaps = []
        return {"last_check_s": round(time.time() - self.last_check) if self.last_check else None, "state": dict(self.state),
                "gaps_today": [{**g, "from_hm": _hm(g["from"]), "to_hm": _hm(g["to"])} for g in gaps][-10:],
                "notices": list(self.notices)[:12], "keep_awake": c.get("keep_awake"), "error": _C.get("error"),
                "window": f"{c['keep_awake_from']}-{c['keep_awake_to']}"}
