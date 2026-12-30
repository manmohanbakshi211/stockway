"""Live engine: feed -> state -> metrics -> alerts -> scoring, notifications, paper trades, briefs."""
from __future__ import annotations

from live import session_detail as detail

from . import tape

from .store import reading                # 2.99: reads off the writer lock

import collections
import datetime as dt
import html
import json
import math
import sys
import threading
import time
import traceback

import numpy as np
from pathlib import Path

from . import briefs, dayreport, detectors, htf, registry
from . import session as SESSION                  # 2.48: the NSE calendar
from .giftnifty import GiftNifty
from .analytics import compute, norm_iv, pct
from .clock import IST, Clock, SimClock, is_market_hours, minutes_since_open
from .context import Context
from .learn import Ranker, features, regime, regime_adjust
from .notify import AI, News, Telegram, alert_prompt, match_symbols, pulse_prompt, rule_pulse, symbol_words, telegram_text
from .paper import PaperBook, PaperSettings
from .practice import is_practice
from .strict import verdict as strict_verdict
from .record import Recorder, Tracker, evidence, levels, outcomes, scorecard, signal_score, size_mb
from .state import MarketState
from .store import Store
from .universe import SENSEX_KEY, VIX_KEY, atm_window
from . import riskgate
from .upstox import TokenStore
from .vol import atm_iv_from_chain, daily_stats, gex, percentile, structure

_LIQUID = ["RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "SBIN", "AXISBANK", "KOTAKBANK", "LT", "ITC",
          "BHARTIARTL", "BAJFINANCE", "MARUTI", "TATAMOTORS", "M&M", "SUNPHARMA", "TITAN", "ADANIENT", "ADANIPORTS",
          "TATASTEEL", "JSWSTEEL", "HCLTECH", "HAL", "BEL", "DIXON", "ETERNAL", "ZOMATO", "TRENT", "BAJAJ-AUTO",
          "HINDALCO", "VEDL", "DLF", "INDUSINDBK", "PNB", "CANBK", "BANKBARODA", "COALINDIA", "ONGC", "NTPC",
          "POWERGRID", "TECHM", "WIPRO", "SWIGGY", "PAYTM", "IRFC", "BSE", "CDSL", "ANGELONE", "MCX", "POLYCAB"]
try:                                          # rules/stocks.json "liquid" (the built-in list is the fallback)
    from lab.rules import stock_list as _sl
    LIQUID = _sl("liquid", _LIQUID)
except Exception:
    LIQUID = _LIQUID

LIVE_DEFAULTS = {
    "source": "upstox",
    "redirect_uri": "http://127.0.0.1:8765/upstox/callback",
    "auto_start": True,
    "sim_speed": 10,
    "option_budget": 1900,
    "index_strikes": 12,
    "top_stock_strikes": 3,
    "cooldown_min": 15,
    "telegram_min_severity": 3,
    "news": True,
    "filings": True,
    "briefs": True,
    "mute_hit_rate": 45,
    "keep_recordings_days": 365,          # alert types below this hit rate (30+ cases) are demoted
    "detectors": {},
    "paper": {},
    "feed_reader": "process",             # 2.71: the Upstox feed in its own process ("thread" = the old in-process reader)
    "paper_watch_ms": 250,                # 2.71: open paper trades checked against their exits this often (0 = off)
    "gil_switch_ms": 1,                   # 2.71: how often Python lets the price threads in (default Python: 5)
}
STORY_GAP_MIN = 30


_CONF_C: dict = {}


def confluence_cfg() -> dict:
    """rules/confluence.json (2.59), re-read when it changes; off if missing or broken."""
    from pathlib import Path as _P
    f = _P(__file__).resolve().parents[1] / "rules" / "confluence.json"
    try:
        mt = f.stat().st_mtime
        if _CONF_C.get("mt") != mt:
            _CONF_C.update(mt=mt, cfg=json.loads(f.read_text()))
        return _CONF_C["cfg"]
    except Exception:
        return {"on": False}


def _offline(e) -> bool:
    """2.79: the error is 'no internet' (a name that does not resolve, a refused or timed-out connection)."""
    try:
        import requests
        if isinstance(e, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
            return True
    except Exception:
        pass
    t = str(e)
    return any(x in t for x in ("NameResolution", "Failed to resolve", "nodename nor servname", "Temporary failure in name"))


def _short_net(e) -> str:
    import re
    m = re.search(r"host='([^']+)'", str(e))
    return f"{m.group(1)} unreachable" if m else type(e).__name__


_PE: dict = {"m": None, "v": {}}


def paper_exit() -> dict:
    """3.09: rules/paper_exit.json, the base exit of every paper trade (re-read when the file changes)."""
    f = Path(__file__).resolve().parents[1] / "rules" / "paper_exit.json"
    try:
        m = f.stat().st_mtime
        if _PE["m"] != m:
            _PE.update(m=m, v=json.loads(f.read_text()))
    except Exception:
        return {}
    return _PE["v"]


_ASC: dict = {"m": None, "v": {}}
_OBC: dict = {"m": None, "v": {}}


def option_budget_cfg() -> dict:
    """3.90: rules/option_budget.json - the options that always stream (open paper trades, pinned, alert options,
    the desks' legs) take their room out of the Upstox budget before the strike windows are widened. A dated bullet:
    sessions from valid_from; the file missing / broken = off (the old count). Re-read when it changes."""
    f = Path(__file__).resolve().parents[1] / "rules" / "option_budget.json"
    d = {"reserve_fixed": False, "valid_from": "9999-12-31"}
    try:
        m = f.stat().st_mtime
        if _OBC.get("m") != m:
            _OBC.update(m=m, v=json.loads(f.read_text()))
        return {**d, **_OBC["v"]}
    except Exception:
        return d


def alert_stream_cfg() -> dict:
    """3.79: rules/alert_stream.json - when a directional alert with an option idea fires, that option's price is
    kept streaming for keep_min minutes (max_extra at once, inside the Upstox option budget). A dated bullet:
    sessions from valid_from; the file missing / broken = off. Re-read when it changes."""
    f = Path(__file__).resolve().parents[1] / "rules" / "alert_stream.json"
    d = {"on": False, "keep_min": 15, "max_extra": 12, "valid_from": "2026-12-18"}
    try:
        m = f.stat().st_mtime
        if _ASC.get("m") != m:
            _ASC.update(m=m, v=json.loads(f.read_text()))
        v = dict(d)
        v.update(_ASC["v"])
        return v
    except Exception:
        return d


_DLC: dict = {}


def decision_log_cfg() -> dict:
    """3.81: rules/decision_log.json - every paper account's answer to each directional alert ("taken" or its reason) is
    kept in live.db's decisions table for keep_days. Record only: nothing reads it to trade. Missing / broken file = on
    with the defaults (it only records). Re-read when it changes."""
    f = Path(__file__).resolve().parents[1] / "rules" / "decision_log.json"
    d = {"on": True, "keep_days": 30}
    try:
        m = f.stat().st_mtime
        if _DLC.get("m") != m:
            _DLC.update(m=m, v=json.loads(f.read_text()))
        v = dict(d)
        v.update(_DLC["v"])
        return v
    except Exception:
        return d


class LiveEngine:
    def __init__(self, get_cfg, data_dir: str | Path):
        self.get_cfg = get_cfg
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.data_dir / "live.db")
        self._void_log: list = []
        try:                                         # 2.88: trades on a day NSE had no session are void (live/voidday.py)
            from . import voidday
            from .bench import db_for
            voidday.run(self.store, log=self._void_log.append, bench_db=db_for(self.store))
        except Exception as e:
            self._void_log.append(f"Void-day check skipped: {e}")
        try:                                         # 3.76: trades filled at a frozen quote are void (live/badfill.py)
            from . import badfill
            badfill.run(self.store, self.data_dir, log=self._void_log.append)
        except Exception as e:
            self._void_log.append(f"Frozen-quote fill check skipped: {e}")
        self.tokens = TokenStore(self.data_dir / "upstox_token.json")
        from .kite import KiteTokenStore
        self.kite_tokens = KiteTokenStore(self.data_dir / "kite_token.json")     # 2.52: Kite backup feed (market data only)
        self.logs = collections.deque(maxlen=400)
        self.lock = threading.RLock()
        for m in self._void_log:
            self.log(m)
        self.telegram = Telegram(get_cfg, self.log)
        self.ai = AI(get_cfg, self.log)
        self.news = News(self.log)
        from .newsradar import NewsRadar
        self.radar_news = NewsRadar(self.ai, self.data_dir, self.log)     # 2.64: the fast AI reads every headline (shadow)
        self.context = Context(self.data_dir, self.log)
        self.context.on_filing = self._filing_alert
        from .brain import Brain
        from .world import World
        self.world = World(self.data_dir, self.log, self.ai)
        self.world.on_macro = self._macro_alert
        self.brain = Brain(self)
        self.thread = None
        self.stop_evt = threading.Event()
        self.manual_stop_day = None
        self.closed_day = None                       # 2.48: the day the session ended (yesterday's 'closed' never blocks today)
        self.reminded_day = None
        try:                                         # 3.76: once-a-day job markers survive a restart (live/jobsdone.py)
            from .jobsdone import DoneSet
            self.brief_done = DoneSet(self.store)
        except Exception:
            self.brief_done = set()
        self.status = {"state": "stopped", "message": "Not started", "source": None, "since": time.time()}
        Tracker(self.store, "init")              # make sure the outcomes table exists
        self._reset()
        from lab.live import StrategyDesk
        self.desk = StrategyDesk(self)
        from lab.expiry_desk import ExpiryDesk
        self.expiry = ExpiryDesk(self)
        try:                                         # 2.33: is the app really collecting data? (live/health.py)
            from .health import Health
            self.health = Health(self)
        except Exception as e:
            self.health = None
            self.log(f"Health monitor off: {e}")
        try:                                         # 2.35: official feeds + event risk on every alert (live/events.py)
            from .events import EventEngine
            self.events = EventEngine(self)
            self.events.start()
        except Exception as e:
            self.events = None
            self.log(f"Event engine off: {e}")
        try:                                         # 2.40: India market indication every 15 min (live/indication.py)
            from .indication import Indication
            self.indication = Indication(self)
        except Exception as e:
            self.indication = None
            self.log(f"Market indication off: {e}")
        self.swing = None                            # 4.07: every share's analysis, swing calls on paper (live/swing.py)
        threading.Thread(target=self._watch_loop, daemon=True, name="live-watch").start()
        threading.Thread(target=self._news_loop, daemon=True, name="live-news").start()
        threading.Thread(target=self.context.run_forever, args=(self._filings_wanted,), daemon=True,
                         name="live-context").start()
        threading.Thread(target=self._world_loop, daemon=True, name="live-world").start()

    # ------------------------------------------------------------ helpers
    def cfg(self) -> dict:
        c = self.get_cfg()
        live = {**LIVE_DEFAULTS, **(c.get("live") or {})}
        return {**c, "live": live}

    def log(self, msg):
        try:                                         # 2.79: no token or key on the screen, the System page or the AI notes
            from .applog import mask
            msg = mask(str(msg))
        except Exception:
            pass
        line = f"{dt.datetime.now(IST):%H:%M:%S}  {msg}"
        self.logs.append(line)
        print(line, flush=True)
        try:                                         # 2.42: kept on disk too (data/logs), so a crash or restart keeps its reason
            from .applog import write
            write(self.data_dir, line)
        except Exception:
            pass

    def set_status(self, state, message):
        self.status.update(state=state, message=message, since=time.time())
        self.log(message)

    def _reset(self):
        self._stop_dhan_workers()                        # 3.95: before the references below are dropped
        self.replay = None                               # 2.76: {day, speed, ...} while a recorded day is replayed
        self.trading_open = False                        # 2.48: set by the loop from the NSE calendar
        self.clock = Clock()
        self.state = None
        self.uni = None
        self.rest = None
        self.feed = None
        self.paper = None
        self.books = None
        self.source = None
        self.recorder = None
        self._tape = None
        self.tracker = None
        self.shadow = None                           # exit styles graded in shadow on every alert (live/shadow.py)
        self.linegrade = None                        # 2.54: smart chart lines graded on every touch (live/linegrade.py)
        self.mind = None                             # 2.70: MindGame buyer / seller scenes, recorded and graded (live/mindgame.py)
        self.trials = None                           # bullets on trial: recorded and graded only (live/trials.py)
        self.bench = None                            # an honest paper trade for every signal (live/bench.py)
        self.coin = None                             # 2.77: coin-flip signals, the strict test's yardstick (bench only)
        self.focuslab = None                         # 2.37: shadow Focus challengers, recorded only (live/focuslab.py)
        self.in_play: set = set()                   # 2.31: stocks the mover sweep tested today (library rules run on them)
        self._facts_cache: dict = {}                 # (sym, direction, minute) -> facts for test-bench trades
        self.mover_last = None                       # the last mover sweep (live/movers.py)
        self.vault_last = None                       # the last stock option-chain sweep (data vault)
        self.cdl = None                              # 2.31: candle patterns on every timeframe (live/mtfcandles.py)
        self.dguard = None                           # 2.33: bad ticks / crossed / stale prices (live/dataguard.py)
        self._run_token = None
        self.depth = None                            # Dhan 200-level order book for index futures (live/dhandepth.py)
        self.dhanfeed = None                         # 3.83: Dhan options feed, shadow: record only (live/dhanfeed.py)
        self.book = None                             # 3.86: Dhan 200-level slots + 20-level list (live/book.py), record only
        self.dhanchain = None                        # 3.87: Dhan option chains -> greeks for Dhan-only options
        self.dhanrec = None                          # 3.89: Dhan technical / company records + first quotes (live/dhanrecord.py)
        self.nextexp = None                          # 4.04: the next expiry recorded next to the nearest (live/nextexp.py)
        self.dhancas = None                          # 3.89: Dhan CAS Live Feed, the closing auction recorded (live/dhancas.py)
        self.dhan_intel = None                       # Dhan news headlines + market movers (live/dhanintel.py)
        self.ranker = None
        self.metrics = {}
        self.prev = {}
        self.cool = {}
        self.alerts_mem = collections.deque(maxlen=500)
        self._perm_err = None                        # 2.72: a login error met by the background network worker
        self._prof: dict = {}                        # 2.72: seconds each part of the current analysis pass took
        self._loop_hist = collections.deque(maxlen=300)
        self.paper_ver = 0                           # 2.72: bumps when a paper trade opens / closes (pages refresh at once)
        self.windows = {}
        self.opt_subs = set()
        self.opt_dhan: set = set()                   # 3.85: options only Dhan streams (beyond Upstox's budget)
        self.full_chains = {}
        self.next_chains = {}
        self.chain_cache = {}
        self.gex = {}
        self.temperature = None                      # 3.32: market temperature (live/temperature.py)
        self.regimes = {}
        self.open_marks = collections.defaultdict(dict)
        self.avg_vol = {}
        self.daily = {}
        self.vix_prev = None
        self.pulse = {"lines": [], "ai": None, "ts": None}
        self._explaining = threading.Lock()
        self.pinned: set = set()                     # option keys you traded by hand: kept streaming
        self._alert_stream_holds: dict = {}          # 3.79: option key -> the time its alert's stream must end (kept live, inside the budget)
        self.gift = GiftNifty(self.log)
        self.fact_bars: dict = {}                    # (sym, day) -> {bar: (atm iv, straddle %)} for Strategy Lab rules
        self.fact_fired: dict = {}                   # (rule, sym, day) -> times fired
        self._fact_rules = (0.0, [])
        self.VIX_KEY = VIX_KEY
        self.focus_last = {}
        self._mctx, self._mctx_at = {}, 0.0
        self.market = {}
        self.words = {}
        self.timers = collections.defaultdict(float)
        self.stories = {}
        self.stats = {}
        self.prints_seen = 0
        self.watch = {"stalled": False, "since": None}
        from .chartdata import ChartData
        self.charts = ChartData(self)
        from .rider import Rider                     # 2.84: Trend Rider indicators for every index and F&O stock (on trial)
        self.rider = Rider(self)
        from .early import Early                     # 3.08: 09:20-09:30 breakouts for Pro v2 (on trial)
        self.early = Early(self)
        from .edgebook import EdgeBook
        self.edge = EdgeBook(self.data_dir)
        from .analog import Scenarios
        self.scenarios = Scenarios(self)
        from .edgebook import PatternBook
        self.patterns = PatternBook(self.data_dir)
        from .timemachine import TimeMachine
        self.tm = TimeMachine(self)
        from .insiders import Insiders
        self.insiders = Insiders(self)

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def _filings_wanted(self):
        now = dt.datetime.now(IST)
        if not self.cfg()["live"].get("filings"):
            return False
        # 4.01: every evening, night and weekend too: the next session's list is made from them
        return 60 if now.weekday() < 5 and dt.time(7, 30) <= now.time() <= dt.time(20, 0) else 900

    # ------------------------------------------------------------ control
    def start(self, source: str | None = None) -> dict:
        with self.lock:
            if self.running:
                return self.status
            c = self.cfg()["live"]
            source = source or c["source"]
            self.stop_evt.clear()
            self._reset()
            self.source = source
            self.status.update(source=source)
            if source != "replay":
                self.replay = None
            self.thread = threading.Thread(target=self._run_safe, daemon=True, name="live-engine")
            self.thread.start()
            return self.status

    def stop(self, manual=True):
        if manual and self.source != "replay":           # 2.76: stopping a replay never pauses the live scanner
            self.manual_stop_day = dt.datetime.now(IST).date()
        self.stop_evt.set()
        if self.feed:
            self.feed.stop()
        if self.depth:
            try:
                self.depth.stop()
            except Exception:
                pass
            self.depth = None
        self._stop_dhanfeed()
        self._stop_book()
        if self.dhanchain is not None:
            self.dhanchain.stop()
            self.dhanchain = None
        self._stop_dhan_extra()                          # 3.89 (only here: they run on after the close)
        if self.thread:
            self.thread.join(timeout=15)
        if self.status["state"] in ("running", "starting"):
            self.set_status("stopped", "Live scanner stopped")

    def _run_safe(self):
        try:
            self._run()
        except PermissionError as e:
            self.tokens.clear()
            self.set_status("login_needed", str(e))
        except Exception as e:
            if _offline(e):                          # 2.79: no internet: one short line (not a traceback every 20 s)
                n, last = (getattr(self, "_start_fail", None) or (0, 0.0, 0.0))[1:]
                msg = "No internet: the live scanner could not start. It tries again by itself every few minutes."
                self.status.update(state="error", message=msg, since=time.time())
                if n == 0 or time.time() - last > 600:
                    self.log(f"{msg} ({_short_net(e)})")
                    last = time.time()
                self._start_fail = (time.time(), n + 1, last)
            else:
                self.log(traceback.format_exc())
                self.set_status("error", f"Live scanner error: {e}")
        finally:
            if self.feed:
                self.feed.stop()
            rec = getattr(self, "_tape", None)
            if rec:
                self.store._tape = self._tape = None
                rec.close(self.status.get("state") == "closed")
            if self.source == "replay" and getattr(self, "_news_saved", None) is not None:
                self.news.items, self._news_saved = self._news_saved, None    # 2.76: today's headlines back
            # 3.96: stopped in the middle of the session, the open alerts are not "flat": they stay open for the next start
            if self.tracker and (is_practice(self.source) or not SESSION.is_open(self.clock.now())):
                try:
                    self.tracker.update(self.state, self.clock.ts(), force=True)
                    if self.shadow:
                        self.shadow.update(self.state, self.clock.ts(), force=True)
                    if self.trials is not None:
                        self.trials.update(self.state, self.clock.ts(), force=True)
                except Exception:
                    pass

    # ------------------------------------------------------------ startup
    RESUME_S = 180.0

    def und_key_of(self, sym) -> str | None:
        u = self.uni.underlyings.get(sym) if self.uni else None
        return u.key if u else None

    def _day_so_far(self, day: str) -> dict:
        """3.96: a restart in the session goes on with the day. Which alerts were given (their repeat limits: an opening-range
        break is an alert once a day, and came again after every restart), and the grades still open when the app was away
        for at most RESUME_S (longer: the prices in between are not known, so those stay without a result)."""
        out = {"alerts": 0, "grades": 0}
        worker = getattr(self, "_session_worker", False)
        if self.source == "sim" or (worker and not self.feed.resumes):       # recorded by an app that forgot them, as live did
            return out
        with self.store.lock:
            rows = self.store.db.execute("SELECT ts, sym, kind, direction, severity, json_extract(data, '$.muted'), "
                                         "json_extract(data, '$.factory.id') FROM alerts WHERE day=? AND source=? ORDER BY ts, id",
                                         (day, self.source)).fetchall()
        for ts, sym, kind, direction, sev, muted, rid in rows:
            key = (sym, kind, None if kind in detectors.NO_DIRECTION_COOLDOWN else direction)
            self.cool[key] = (ts, sev + (1 if muted else 0), rid)            # a demoted alert is stored one step weaker
        out["alerts"] = len(rows)
        if worker or is_practice(self.source) or self.recorder is None or self.tracker is None:
            return out                                                       # a worker reads the grades from the recording
        now_ts, last = self.clock.ts(), self.recorder.last_minute()
        if last is not None and now_ts - last <= self.RESUME_S:
            open_ = self.tracker.waiting(day, now_ts)
            if open_:
                tape.emit(self, "filled", {"grades": open_})
                out["grades"] = self.tracker.resume(open_, self.und_key_of)
        if rows:
            self.log(f"Going on with the day: {len(rows):,} alerts of today remembered, {out['grades']} still being graded")
        return out

    def _paper_start(self, lc, day):
        """The offline lab can replay dated accounts. Interactive practice keeps its own books."""
        lab_day = getattr(self, "_lab_replay_day", None)
        if lab_day is not None and (self.source != "replay" or lab_day != day):
            raise ValueError("Replay Lab day does not match the recording")
        legacy = is_practice(self.source) and lab_day is None
        self.paper = (PaperBook(self.store, self.source, lc.get("paper"), self.log, on_open=self._keep_live)
                      if legacy else PaperSettings(lc.get("paper")))
        self._trial_grades = ()
        if not legacy:
            try:
                from . import buyer_trial
                policy = buyer_trial.config()
                if day >= policy["valid_from"]:
                    self._trial_grades = tuple(policy["grades"])
            except Exception as exc:
                self.log(f"Buyer trial disabled: {exc}")
        if not (lc.get("paper") or {}).get("exit_style"):  # 3.09: the base exit of every paper trade is on the chart
            pe = paper_exit()
            if pe.get("style"):
                self.paper.cfg["exit_style"] = pe["style"]
        try:                                         # 2.49: extra paper accounts (Best only, 3% a day); never block the main one
            from .books import Books, cfg as book_rules
            # An invalid selection disables all live entries. Never fall back to the main book.
            selected = None if legacy else (book_rules().get("entry_only") or "")
            self.books = Books(self.source, self.store, self.paper.cfg, lc.get("books"), self.log, on_open=self._keep_live,
                               risk_for=self.risk_for, data_dir=self.data_dir, entry_only=selected, replay_day=lab_day)
            if selected is not None and selected not in self.books.books:
                self.log("No eligible paper account. New entries are blocked.")
            self.books.rank_ok = True                # 3.08: Pro v2's ranked signals are opened after each scan (_rider_flush)
            self.books.record_ranked = lambda a, now, bid, why: self._log_decisions(a, now, None, {bid: why})
            if legacy:
                self.paper.after_open = self.books.followed    # 3.26: the main account's trades go to the follower accounts too
            from . import portfolio
            self.books.opening = lambda sym, at: portfolio.opening(self, sym, at)
            self.books.bars = lambda sym: self.charts.today_bars(sym)   # 3.99: V · Opening Volume (live/openvol.py)
            self.books.option = self._suggest
            self.books.stock = lambda sym: next((u for u in (self.uni.underlyings.get(sym),) if u and not u.is_index), None)
            self.books.facts = lambda sym: self.metrics.get(sym)   # 3.27: the profit keeper's stall check
            self.books.zones = self._zones_of                      # 3.29: first-hour range / last hour's box gates
            try:                                                   # 3.72: a trend-day call must still agree with the price
                from lab import daytype as _dt72
                _dt72.BARS = lambda s: self.charts.today_bars(s) if getattr(self, "charts", None) is not None else None
                _dt72.LOG = self.log
            except Exception:
                pass
        except Exception as e:
            self.books = None
            self.log(f"Extra paper accounts not loaded: {e}")
        if not is_practice(self.source):                 # 4.05: every paper trade's second result, at the real quantity
            try:
                from . import fillcheck
                fillcheck.start(self.data_dir, self.log)
            except Exception as e:
                self.log(f"Real quantity record not started: {e}")
        try:                                         # 3.30.5: trades left open on an earlier day are closed as of that day
            now0, n0 = self.clock.now(), 0
            ledgers = [self.paper] if legacy else []
            for bk in ledgers + (list(self.books.books.values()) if self.books is not None else []):
                bk.price_at = self._recorded_price
                n0 += bk.settle_stale(now0)
            if n0:
                self.log(f"Closed {n0} paper trade(s) left open on an earlier day, at that day's recorded prices")
        except Exception as e:
            self.log(f"Paper trades left open on an earlier day not closed: {e}")

    def _run(self):
        c = self.cfg()
        lc = c["live"]
        msg = "Starting live scanner" + (" (simulator)" if self.source == "sim" else
                                         " (replay of a recorded day)" if self.source == "replay" else "")
        quiet = bool(getattr(self, "_start_fail", None))     # 2.79: retrying without internet: no line per try
        if quiet:
            self.status.update(state="starting", message=msg, since=time.time())
        else:
            self.set_status("starting", msg)
        if self.source == "sim":
            from .sim import SimFeed, SimMarket, SimREST
            self.store.clear_source("sim")
            with self.store.lock:
                self.store.db.execute("DELETE FROM outcomes WHERE source='sim' AND day=?",
                                      (dt.datetime.now(IST).date().isoformat(),))
                self.store.db.commit()
            self.clock = SimClock(speed=float(lc.get("sim_speed") or 10))
            market = SimMarket(self.clock)
            self.uni = market.uni
            self.rest = SimREST(market)
            self.status["user"] = "Simulator"
            make_feed = lambda: SimFeed(market, self._on_ticks, self.log)
        elif self.source == "replay":                    # 2.76: a recorded day through the same scanner (live/replay.py)
            from . import replay as RP
            req = dict(getattr(self, "replay_req", None) or {})
            rday, speed = str(req.get("day") or ""), RP.speed_of(req.get("speed"))
            if rday not in {d["day"] for d in RP.days(self.data_dir)}:
                self.set_status("error", f"No finished recording of {rday or 'that day'} to replay")
                return
            self.set_status("starting", f"Loading the recorded day {rday}")
            part = RP.session_part(self.data_dir, rday) if getattr(self, "_session_worker", False) else None    # 3.96
            prep = RP.prepare_store(self.store, rday, self.data_dir, self.log, keep=self.store.get("replay:seeded") == rday)
            rec = RP.Recording(self.data_dir, rday, daily=self.store.get(f"daily:upstox:{rday}"),
                               log=self.log, scan_replay=self._scan_replay_active())
            self._rec = rec                             # 3.77: the day's recording, so the loop feeds its real order flow
            self.clock = RP.ReplayClock(rec.d, 1 if getattr(self, "_session_worker", False) else speed)
            if part:                                    # charts, daily history and books start at the part's own minute
                self.clock.t = float(part["start"])
            self.uni = RP.universe_for(self.data_dir, rec, log=self.log)
            self.rest = RP.RecordingREST(rec, self.clock, self.uni)
            if getattr(self, "_session_worker", False):
                self.rest.quotes = lambda keys: {}
                self.gift.get = lambda *a, **kw: self.gift.row
            self.status["user"] = f"Replay {rday}"
            self.replay = {"day": rday, "speed": speed, "news": len(rec.news), "daily": prep.get("daily"),
                           "prev_day": rec.prev_day.isoformat() if rec.prev_day else None, "prev_closes": len(rec.prev)}
            self._news_saved = list(self.news.items)
            self.news.items = []                         # the replayed day's headlines only (restored at the end)
            self.log(f"Replay of {rday} at {speed:g}x: {len(rec.bars)} symbols' candles, {len(rec.m_by_key):,} instruments, "
                     f"{len(rec.news)} headlines" + ("" if prep.get("daily") else "; that morning's daily history was not saved"))
            replay_feed = RP.ScanFeed if rec.scan_replay else RP.RecordingFeed
            make_feed = lambda: replay_feed(rec, self.clock, self.uni, self._on_ticks, self.log,
                                                 on_news=self._replay_news, gate=lambda: getattr(self, "loop_n", 0))
            if getattr(self, "_session_worker", False):
                make_feed = lambda: RP.SessionFeed(rec, self.clock, self.uni, self._on_ticks, self.log,
                                                   on_news=self._replay_news, engine=self)
        else:
            from . import universe
            from .upstox import UpstoxFeed, UpstoxREST
            tok = self.tokens.load()
            if not tok:
                self.set_status("login_needed", "Log in with Upstox to start (needed once a day)")
                return
            n0 = dt.datetime.now(IST)                # 2.48: no NSE session today (holiday / weekend) or it is over
            ses = SESSION.session(n0.date())
            if ses is None or n0 >= ses["close"]:
                nxt = SESSION.next_session(n0 + dt.timedelta(minutes=1))
                self.closed_day = n0.date()
                why = "NSE holiday today" if SESSION.is_holiday(n0.date()) else "No NSE session today" if ses is None \
                    else "Today's session is over"
                self.set_status("closed", why + (f". Next: {nxt['name'].lower()} {nxt['open']:%a %d %b %H:%M}, the scanner "
                                                 f"starts by itself at {nxt['start_scanner']:%H:%M}." if nxt else "."))
                return
            self.clock = Clock()
            tape.start(self, self.clock.now().date().isoformat(), lc)
            self.uni = universe.load(str(self.data_dir), log=(lambda m: None) if quiet else self.log)
            if getattr(self, "_start_fail", None):       # 2.79: the internet is back
                self.log(f"Internet is back: starting (after {self._start_fail[1]} tries without it)")
                self._start_fail = None
            self.rest = UpstoxREST(tok["access_token"])
            prof = self.rest.profile() or {}
            self.status["user"] = prof.get("user_name") or tok.get("user")
            make_feed = lambda: self._make_router(tok)       # 2.52: Upstox main + Kite backup / cross-check
        day = self.clock.now().date().isoformat()
        self._paper_start(lc, day)
        self.state = MarketState()
        self.state.clock = self.clock
        if self._tape:
            self.state._tape = self._tape
        try:                                         # 3.76: a bid / ask left behind by the price is dropped (rules/quotes.json)
            from .state import quote_max_age_for
            self.state.quote_max_age = quote_max_age_for(self.clock.now().date().isoformat())
        except Exception as e:
            self.log(f"Quote freshness rule not loaded (bid / ask are used as they come): {e}")
        try:                                         # 3.13: speed guard (live/speedguard.py): every live part against its budget
            from .speedguard import Guard as _SpeedGuard
            self.speed = _SpeedGuard(self)
        except Exception as e:
            self.speed = None
            self.log(f"Speed guard off: {e}")
        try:                                         # 3.12: footprint chart (live/footprint.py): each trade by price, display only
            from . import footprint as _fpm
            self.fp = _fpm.Book()
            self.state.fp = self.fp
        except Exception as e:
            self.fp = None
            self.log(f"Footprint chart off: {e}")
        try:                                         # 3.11: each index's volume from its member stocks (shown, recorded; nothing trades on it)
            from lab import idxflow as _ixf
            self.ixlive, self.ixflow = _ixf.Live(self.data_dir), {}
        except Exception as e:
            self.ixlive, self.ixflow = None, {}
            self.log(f"Index volume from stocks off: {e}")
        self.xreads = {}                             # 3.14: the 11:00 check per index (lab/extremes.py; information only)
        self.inplay, self._inplay_day = {}, None     # 3.27: today's in-play stocks (live/inplay.py), sym -> rank
        self.state.und_keys = {u.key: s for s, u in self.uni.underlyings.items()}
        self.state.flow_keys = {u.key for u in self.uni.stocks} | {u.fut_key for u in self.uni.underlyings.values() if u.fut_key}
        if self.source == "replay" and not getattr(self, "_session_worker", False):
            # 3.77: a replayed day's order flow is the recording's own buy / sell split (live/replay.py flow_at), not
            # the synthetic price path's - so the tick classification of those instruments is switched off here; the
            # split is fed straight into the state at each completed minute (feed_recorded_flow, in _loop)
            self._flow_keys = self.state.flow_keys
            self.state.flow_keys = set()
        else:
            self._flow_keys = set()
        if getattr(self, "fp", None) is not None:   # 3.12: a stock's own trades; an index's near-month futures
            try:
                from .footprint import market_map as _fp_market
                mk_names, self.state.fpx, mk_cover = _fp_market(self.uni, day)   # 3.17: each index's "current market"
                self.fp.set_keys({**{u.key: (s, s) for s, u in self.uni.underlyings.items() if not u.is_index},
                                  **{u.fut_key: (s, f"{s} futures (near month)") for s, u in self.uni.underlyings.items()
                                     if u.is_index and u.fut_key}, **mk_names})
                if mk_cover:
                    self.log("Footprint current market (weight of the index's stocks live): "
                             + ", ".join(f"{k} {v:g}%" for k, v in mk_cover.items()))
                if not is_practice(self.source):     # a restart in the day: today's trades so far come back
                    got = self.fp.restore(self.data_dir, day)
                    if got:
                        self.log(f"Footprint: {got:,} trades of today restored")
            except Exception as e:
                self.log(f"Footprint set-up failed: {e}")
        self.recorder = Recorder(Path(self.data_dir) / "replay" if self.source == "replay" else self.data_dir,
                                 self.source, day)        # 2.76: a replay never writes into the real recordings
        self.tracker = Tracker(self.store, self.source)
        from .shadow import ShadowExits
        self.shadow = ShadowExits(self.store, self.source, self.log)
        try:                                         # 2.54: smart chart lines, graded in shadow (display only)
            from .linegrade import LineGrader
            self.linegrade = LineGrader(self, self.store, self.source, self.log)
        except Exception as e:
            self.linegrade = None
            self.log(f"Smart lines grading off: {e}")
        try:                                         # 2.70: MindGame (on trial, display only)
            from .mindgame import MindGame
            self.mind = MindGame(self, self.store, self.source, self.log)
        except Exception as e:
            self.mind = None
            self.log(f"MindGame off: {e}")
        try:
            from .trials import Trials
            self.trials = Trials(self.store, self.source, self.log)
        except Exception as e:
            self.log(f"Trial alerts off: {e}")
        try:
            from .bench import Bench
            self.bench = Bench(self.store, self.source, self.log)
        except Exception as e:
            self.log(f"Test bench off: {e}")
        try:                                         # 2.77: the strict test's yardstick: coin-flip signals, bench only
            from .bench import Bench
            self.coin = Bench(self.store, f"{self.source}#coin", self.log)
            self._coin_rng = None
        except Exception as e:
            self.coin = None
            self.log(f"Coin-flip yardstick off: {e}")
        try:                                         # 2.37: shadow Focus (recorded next to every alert, changes nothing)
            from .focuslab import FocusLab
            self.focuslab = FocusLab(self.store, self.source, self.log)
            self.focuslab.warm(day)
        except Exception as e:
            self.focuslab = None
            self.log(f"Shadow Focus off: {e}")
        self.in_play, self._facts_cache, self.mover_last = set(), {}, None
        try:
            from .dataguard import DataGuard
            self.dguard = DataGuard(self)
        except Exception as e:
            self.dguard = None
            self.log(f"Data quality guard off: {e}")
        try:
            from .mtfcandles import CandleScanner
            self.cdl = CandleScanner(self)
        except Exception as e:
            self.cdl = None
            self.log(f"Candle scanner off: {e}")
        self.ranker = Ranker(self.data_dir, self.source, self.log)
        if self.source != "sim":
            self.context.set_fo(self.uni.underlyings)
            if not is_practice(self.source):
                try:                                     # 3.06: corporate actions as soon as the F&O list is known
                    self.context.corp_refresh()          # (its own thread; at most every refresh_hours)
                except Exception as e:
                    self.log(f"Corporate actions not started: {e}")
        self.words = symbol_words(self.uni)
        for n in self.news.items:
            n["syms"] = match_symbols(n["title"], self.words)
        self._refresh_stats()

        base_keys = [u.key for u in self.uni.underlyings.values()] + \
                    [u.fut_key for u in self.uni.underlyings.values() if u.fut_key] + [VIX_KEY]
        self.log(f"Loading starting prices for {len(base_keys)} instruments")
        self._seed(self.rest.quotes(base_keys))
        self.feed = make_feed()
        if self._tape:
            self.feed._tape = self._tape
        self.feed.start()
        self.feed.subscribe(base_keys, "full")
        self._start_depth()
        self._start_dhanfeed(self.cfg().get("lab") or {})     # 3.83: shadow, record only
        self._start_dhanchain(self.cfg().get("lab") or {})    # 3.87: greeks for the options only Dhan streams
        self._start_dhan_extra(self.cfg().get("lab") or {})   # 3.89: CAS, technical, company, first quotes
        try:                                     # 2.74: a late start or a restart fills the day's earlier candles
            from . import gapfill
            gapfill.start(self)
        except Exception as e:
            self.log(f"Filling today's earlier candles not started: {e}")
        if self.source != "sim":                  # Sensex, live from Upstox (BSE index); optional, never blocks the start
            try:
                self._seed(self.rest.quotes([SENSEX_KEY]))
                self.feed.subscribe([SENSEX_KEY], "ltpc")
            except Exception as e:
                self.log(f"Sensex live price not available ({e}); using Yahoo")
        self.daily = self.store.get(f"daily:{self.source}:{day}", {}) or {}
        if getattr(self, "_session_worker", False):
            self.daily = {}
        self.avg_vol = {s: d.get("avg_vol") for s, d in self.daily.items() if d.get("avg_vol")}
        stale = self.source != "sim" and not self._daily_fresh(self.daily, self.clock.now().date())
        if len(self.daily) < len(self.uni.underlyings) * 0.8 or stale or \
                sum(1 for d in self.daily.values() if isinstance(d, dict) and d.get("d_ohlc")) < len(self.uni.underlyings) * 0.8:
            if not getattr(self, "_session_worker", False):
                threading.Thread(target=self._load_daily, kwargs={"force": stale}, daemon=True, name="daily-history").start()
        self._attach_iv_history()
        tape.emit(self, "daily", self.daily)
        try:
            self._day_so_far(day)
        except Exception as e:
            self.log(f"Today's earlier alerts not read ({type(e).__name__}): some may come again")
        self.desk.load_plan()
        self._recenter()
        self.set_status("running", f"Live: {len(self.uni.indices)} indices, {len(self.uni.stocks)} stocks, "
                                   f"{len(self.opt_subs)} options streaming"
                                   + (f" (+{len(self.opt_dhan)} more on Dhan)" if self.opt_dhan else ""))
        token = self._run_token = object()
        try:                                         # 2.71: price threads get their turn sooner (default 5 ms)
            sw = float((self.cfg().get("live") or {}).get("gil_switch_ms") or 0)
            if sw > 0:
                sys.setswitchinterval(max(0.0005, min(0.005, sw / 1000)))
        except Exception:
            pass
        if self._scan_replay_active():
            self._warm_charts(token)
        else:
            threading.Thread(target=self._paper_watch, args=(token,), daemon=True, name="paper-watch").start()
            threading.Thread(target=self._warm_charts, args=(token,), daemon=True, name="chart-warmup").start()
        threading.Thread(target=self.situation_learn, args=(False,), daemon=True, name="situation-first").start()
        threading.Thread(target=self.daytype_first, daemon=True, name="daytype-first").start()
        threading.Thread(target=self._vault_loop, args=(token,), daemon=True, name="data-vault").start()
        threading.Thread(target=self._nextcandle_loop, args=(token,), daemon=True, name="next-candle").start()
        self._loop()

    # ------------------------------------------------------------ 2.72: network work off the analysis loop
    def _bg(self, name: str, fn, *args) -> bool:
        """Upstox REST work the analysis loop used to wait for (option chains, quote seeds for new subscriptions) runs
        in one background worker, so a slow answer or a busy rate limit never holds up alerts and paper exits. The same
        job is never queued twice."""
        if self._scan_replay_active():
            self._guard(name, fn, *args)
            return True
        import queue as _q
        if not hasattr(self, "_bg_q"):
            self._bg_q, self._bg_lock, self._bg_pending = _q.Queue(), threading.Lock(), set()
            threading.Thread(target=self._bg_worker, daemon=True, name="net-worker").start()
        with self._bg_lock:
            if name in self._bg_pending:
                return False
            self._bg_pending.add(name)
        self._bg_q.put((name, fn, args))
        return True

    def _bg_worker(self):
        while True:
            name, fn, args = self._bg_q.get()
            t0 = time.time()
            try:
                fn(*args)
            except PermissionError as e:
                self._perm_err = e                       # the loop raises it (log in again), as before
            except Exception as e:
                if self._every(f"bg_err:{name.split(':')[0]}", 300, clock_time=False):
                    self.log(f"{name.split(':')[0].replace('_', ' ').capitalize()} {name.split(':')[1] if ':' in name else ''} "
                             f"failed (background): {e}")
            finally:
                with self._bg_lock:
                    self._bg_pending.discard(name)
                self.status["net_worker"] = {"last": name.split(":")[0], "ms": round((time.time() - t0) * 1000),
                                             "queued": self._bg_q.qsize()}

    def _seed_later(self, keys, why: str):
        """Quotes for newly streamed instruments, fetched in the background; a price the live feed already sent after the
        request is never overwritten by the (older) REST quote."""
        keys = sorted(k for k in keys if k)
        if not keys or self.rest is None:
            return
        t_req = self.clock.ts()
        self._bg(f"seed:{why}:{hash(tuple(keys))}", lambda: self._seed(self.rest.quotes(keys), newer_than=t_req))

    def _seed(self, quotes: dict, newer_than: float | None = None):
        ticks, base = [], {}
        for k, q in quotes.items():
            cp = q.get("prev_close_price") or ((q.get("last_price") or 0) - (q.get("net_change") or 0)) or None
            base[k] = {"prev_oi": q.get("previous_oi"), "cp": cp}
            o = q.get("ohlc") or {}
            t = {"key": k, "ltp": q.get("last_price"), "cp": cp, "vol": q.get("volume"), "oi": q.get("oi") or None,
                 "atp": q.get("average_price") or None}
            ltt = str(q.get("last_trade_time") or "")
            if ltt.isdigit():                            # 2.48: the exchange's last-trade time (ms)
                t["ltt"] = int(ltt)
            if is_market_hours(self.clock.now()):
                t.update(day_o=o.get("open"), day_h=o.get("high"), day_l=o.get("low"))
            if newer_than is not None:                   # 2.72: the live feed already sent a newer price: keep it
                i = self.state.get(k)
                if i is not None and getattr(i, "t", None) and i.t >= newer_than:
                    continue
            ticks.append(t)
        self.state.set_baselines(base)
        self.state.apply(ticks, self.clock.ts())

    @staticmethod
    def _daily_fresh(daily: dict, day: dt.date) -> bool:
        """2.42: the daily history must end on the last trading day before `day`. Built at night it can miss yesterday
        (the broker publishes a day's daily candle hours later): the Mac's 5 Nov copy, made at 00:46, had 3 Nov as its
        'previous day', so the previous high / low / close, gaps, the daily trend and daily patterns were a day old."""
        from .health import is_trading_day
        want = day - dt.timedelta(days=1)
        for _ in range(12):
            if is_trading_day(want):
                break
            want -= dt.timedelta(days=1)
        p = ((daily or {}).get("NIFTY") or {}).get("prev") or {}
        return bool(p.get("date")) and str(p["date"]) >= want.isoformat()

    def _load_daily(self, force: bool = False):
        """One year of daily candles per symbol: average volume, realised volatility and its percentile.
        force (2.42): load every symbol again (the cached copy missed the last trading day)."""
        out = dict(self.daily)
        for u in list(self.uni.indices) + self._rank_stocks():
            if self.stop_evt.is_set():
                return
            if not force and u.symbol in out and out[u.symbol].get("d_ohlc"):
                continue
            try:
                cs = self.rest.daily_candles(u.key, 400)
                out[u.symbol] = daily_stats(cs)
                # 2.31: the last 80 daily candles, for daily / weekly candle patterns (live/mtfcandles.py)
                out[u.symbol]["d_ohlc"] = [[str(c[0])[:10], c[1], c[2], c[3], c[4], c[5]] for c in sorted(cs, key=lambda c: str(c[0]))[-80:]]
                try:                                     # the bigger picture (daily / weekly trend), finished days only
                    out[u.symbol]["htf"] = htf.daily(cs, self.clock.now().date())
                except Exception:
                    pass
            except PermissionError:
                raise
            except Exception as e:
                self.log(f"History for {u.symbol} failed: {e}")
            if len(out) % 25 == 0:
                # Publish the same batch the tape sees. Further REST results stay private
                # until their next publication instead of leaking into the running scan.
                self.daily = dict(out)
                tape.emit(self, "daily", self.daily)
                self.avg_vol = {s: d.get("avg_vol") for s, d in out.items() if d.get("avg_vol")}
        try:
            cs = sorted(self.rest.daily_candles(VIX_KEY, 400), key=lambda c: c[0])
            out["_vix"] = {"closes": [c[4] for c in cs]}
        except PermissionError:
            raise
        except Exception as e:
            self.log(f"VIX history failed: {e}")
        out = {k: v.copy() if isinstance(v, dict) else v for k, v in out.items()}
        self._attach_iv_history(out)
        self.daily = out
        self.avg_vol = {s: d.get("avg_vol") for s, d in out.items() if d.get("avg_vol")}
        tape.emit(self, "daily", self.daily)
        self.store.put(f"daily:{self.source}:{self.clock.now().date()}", out)
        self.log(f"One-year history ready for {len(out)} symbols")
        if not is_practice(self.source) and not self._daily_fresh(out, self.clock.now().date()) and not getattr(self, "_daily_retry", None):
            p = ((out.get("NIFTY") or {}).get("prev") or {}).get("date")
            self.log(f"Daily history ends on {p}: the broker has not published the last trading day yet; trying again in 30 minutes")
            token = self._run_token

            def again():
                self._daily_retry = None
                if self.running and self._run_token is token:
                    self._load_daily(force=True)
            self._daily_retry = threading.Timer(1800, again)
            self._daily_retry.daemon = True
            self._daily_retry.start()

    def _attach_iv_history(self, daily=None):
        target = self.daily if daily is None else daily
        hist = self.store.get(f"ivhist:{self.source}", {}) or {}
        for sym, rows in hist.items():
            target.setdefault(sym, {})["iv_hist"] = [iv for _, iv in rows][-250:]

    def _save_iv_history(self):
        hist = self.store.get(f"ivhist:{self.source}", {}) or {}
        day = self.clock.now().date().isoformat()
        for sym, m in self.metrics.items():
            iv = (m.get("opt") or {}).get("atm_iv")
            if iv:
                rows = [r for r in hist.get(sym, []) if r[0] != day] + [[day, round(iv, 2)]]
                hist[sym] = rows[-300:]
        self.store.put(f"ivhist:{self.source}", hist)

    def _make_router(self, tok):
        """2.52: the Upstox feed inside the feed router (live/feeds.py). Kite is the backup and the cross-check; without
        Kite keys or today's Kite login the router is the Upstox feed exactly as before."""
        from .feeds import FeedRouter
        from .upstox import UpstoxFeed                # 2.56.1: was only imported inside _run, so the router crashed
        if (self.cfg().get("live") or {}).get("feed_reader", "process") == "process":   # 2.71: the feed in its own process
            from .feedproc import ProcFeed
            up = ProcFeed(tok["access_token"], self._on_ticks, self._feed_status)
        else:
            up = UpstoxFeed(tok["access_token"], self._on_ticks, self._feed_status)
        dhan, dmap = self._dhan_main()
        return FeedRouter(up, self._on_ticks, self.log, backup_factory=self._kite_backup,
                          state_get=lambda k: self.state.get(k) if self.state is not None else None,
                          is_open=lambda: SESSION.is_open(dt.datetime.now(IST)),
                          by_key=self.uni.by_key if self.uni else {},
                          mode_fn=lambda: (self.cfg().get("live") or {}).get("feeds_failover"),
                          dhan=dhan, dhan_map=dmap,
                          dhan_on_fn=lambda: (self.cfg().get("live") or {}).get("dhan_main", True) is not False)

    def _dhan_main(self):
        """3.85: Dhan as the main live feed (rules/feeds.json "dhan"; Mandeep 18 Dec: "dhan ... main, upstox backup,
        seedha live"). Returns (DhanMainFeed, key map) or (None, None): no Dhan client id, the rules switch off or
        before valid_from - then Upstox is the only feed exactly as before."""
        try:
            from .feeds import dhan_cfg
            dc = dhan_cfg()
            lab = self.cfg().get("lab") or {}
            today = dt.datetime.now(IST).date().isoformat()
            if not dc.get("main") or today < str(dc.get("valid_from") or "9999-12-31") or not lab.get("dhan_client_id"):
                return None, None
            from lab.dhan_token import latest
            from .dhanmain import DhanMainFeed, dhan_id
            ex_tok = dict(getattr(self.uni, "ex_tok", None) or {})
            imap = dict(dc.get("index_map") or {})
            feed = DhanMainFeed(lab["dhan_client_id"], latest, None, self.log, n_conn=int(dc.get("connections") or 2),
                                cap=int(dc.get("max_per_connection") or 4800))
            return feed, (lambda k: dhan_id(k, ex_tok, imap))
        except Exception as e:
            self.log(f"Dhan feed not set up: {e}; prices from Upstox")
            return None, None

    def _kite_backup(self, on_ticks, on_status):
        """The Kite feed and the Upstox key -> Kite token map (called in the router's own thread). Market data only."""
        from . import kite as K
        from .feeds import BackupNotReady, cfg as fcfg
        lc = self.cfg()["live"]
        if not lc.get("kite_api_key"):
            raise BackupNotReady("off", "Kite not set up: add the Kite Connect API key in Live setup (optional)")
        tok = self.kite_tokens.load()
        if not tok:
            raise BackupNotReady("login_needed", "Log in with Kite (once a day, Live setup) to start the backup feed")
        idx = K.kite_index(lc["kite_api_key"], tok["access_token"], self.data_dir)
        keys = list(self.uni.by_key) + [SENSEX_KEY]
        mapping = K.build_map(keys, self.uni.ex_tok, idx, fcfg().get("index_map"))
        if not mapping:
            raise RuntimeError("no instrument matched between Upstox and Kite")
        self.log(f"Kite backup: {len(mapping):,} instruments matched (market data only)")
        return K.KiteFeed(lc["kite_api_key"], tok["access_token"], on_ticks, on_status,
                          mode=(fcfg().get("kite") or {}).get("mode", "full")), mapping

    def _feed_status(self, msg):
        if getattr(self, "_tape", None):
            # Deliberately do not persist raw error text or connection URLs.
            tag = next((k for k in ("reconnect", "closed", "connected", "error", "expired")
                        if k in str(msg).lower()), "status")
            tape.emit(self, "feed_status", tag)
        self.log(msg)
        if "rejected the token" in msg:
            self.tokens.clear()
            self.stop_evt.set()
            self.set_status("login_needed", "Upstox login expired. Log in again.")

    def _on_ticks(self, ticks):
        st = self.state
        if st is not None:
            t0 = time.perf_counter()
            st.apply(ticks, self.clock.ts())
            d_ = time.perf_counter() - t0              # 3.13: the slowest batch and the total, for the speed guard
            w = self.__dict__.get("_apply_win")
            if w is None:
                w = self.__dict__["_apply_win"] = [0.0, 0, 0.0]
            if d_ > w[0]:
                w[0] = d_
            w[1] += 1
            w[2] += d_

    # ------------------------------------------------------------ option windows
    def _option_lock(self):
        return self.__dict__.setdefault("_option_stream_lock", threading.RLock())

    def _recenter(self):
        with self._option_lock():
            self._refresh_windows()

    def _refresh_windows(self):
        lc = self.cfg()["live"]
        from lab.market_limits import MODES
        budget = min(int(lc["option_budget"]), MODES["option_greeks"])
        today = self.clock.now().date()
        plan = {}
        def strikes_for(u, n):
            exp = u.near_expiry(today)
            if not exp:
                return None, []
            und = self.state.get(u.key) or self.state.get(u.fut_key)
            spot = und.ltp if und and und.ltp else None
            if not spot:
                return exp, []
            return exp, atm_window(u.strikes(exp), spot, n)
        used = 0
        fixed = set(getattr(self, "desk", None).needed_keys() if getattr(self, "desk", None) else ())
        if getattr(self, "expiry", None):
            fixed |= self.expiry.needed_keys()
        fixed |= self._kept_option_keys()               # open paper trades, pinned, and alert options in their keep window
        for u in self.uni.indices:
            exp, ks = strikes_for(u, int(lc["index_strikes"]))
            plan[u.symbol] = (exp, ks)
            used += 2 * len(ks)
        stocks = self._rank_stocks()
        for u in stocks:
            exp, ks = strikes_for(u, 0)
            plan[u.symbol] = (exp, ks)
            used += 2 * len(ks)
        n_top = int(lc["top_stock_strikes"])
        ob = option_budget_cfg()
        if ob.get("reserve_fixed") and today.isoformat() >= str(ob.get("valid_from") or "9999-12-31"):
            def keys_of(sym, exp, ks):                   # 3.90: the always-streamed options take their room first
                ch = self.uni.underlyings[sym].chains.get(exp, {})   # (18 Dec: 1,940 streamed of a 1,900 budget);
                return {o.key for k in ks for o in (ch.get(k, {}).get("CE"), ch.get(k, {}).get("PE")) if o}
            have = set(fixed)                            # every option is counted once, in a window or not
            for sym, (exp, ks) in plan.items():
                have |= keys_of(sym, exp, ks)
            for u in stocks:
                exp, ks = strikes_for(u, n_top)
                new = keys_of(u.symbol, exp, ks) - have
                if len(have) + len(new) > budget:
                    break
                have |= new
                plan[u.symbol] = (exp, ks)
        else:
            for u in stocks:
                extra = 2 * (2 * n_top)
                if used + extra > budget:
                    break
                exp, ks = strikes_for(u, n_top)
                used += 2 * (len(ks) - len(plan[u.symbol][1]))
                plan[u.symbol] = (exp, ks)
        want, windows = set(fixed), {}
        ordered = []
        for sym, (exp, ks) in plan.items():
            u = self.uni.underlyings[sym]
            windows[sym] = ks
            for k in ks:
                for side in ("CE", "PE"):
                    o = u.chains.get(exp, {}).get(k, {}).get(side)
                    if o:
                        if o.key not in want:
                            ordered.append(o.key)
                            want.add(o.key)
        if len(want) > budget and getattr(self, "source", None) == "upstox":
            # Fixed positions and pins before the outer strikes. Never evict an existing
            # fixed subscription to make room for a lower priority alert.
            first = sorted(fixed & self.opt_subs) + sorted(fixed - self.opt_subs)
            want = set((first + ordered)[:budget])
        add, drop = want - self.opt_subs, self.opt_subs - want
        if drop:
            self.feed.unsubscribe(sorted(drop))
            self.opt_subs.difference_update(drop)
        if add:
            self.feed.subscribe(sorted(add), "option_greeks")
            self.opt_subs.update(add)
            self._seed_later(add, "options")
        self.windows = windows
        if getattr(self.feed, "dhan", None) is not None:      # 3.85: the strikes only Dhan streams
            try:
                self.opt_dhan = self._dhan_extra(today, want)
            except Exception as e:
                if self._every("dhan_extra_err", 600, clock_time=False):
                    self.log(f"Dhan option strikes skipped: {e}")

    def _dhan_extra(self, today, want: set) -> set:
        """3.85: every index +-index_strikes and every F&O stock +-stock_strikes around its price, near expiry, that
        Upstox's budget left out: streamed by Dhan only (rules/feeds.json "dhan"), indices first, at most max_extra."""
        from .feeds import dhan_cfg
        dc = dhan_cfg()
        cap = int(dc.get("max_extra") or 3000)
        extra: set = set()
        for u in sorted(self.uni.underlyings.values(), key=lambda x: (not x.is_index, x.symbol)):
            exp = u.near_expiry(today)
            und = self.state.get(u.key) or (self.state.get(u.fut_key) if u.fut_key else None)
            spot = und.ltp if und is not None and und.ltp else None
            if not exp or not spot:
                continue
            n = int(dc.get("index_strikes", 12) if u.is_index else dc.get("stock_strikes", 3))
            for k in atm_window(u.strikes(exp), spot, n):
                for side in ("CE", "PE"):
                    o = u.chains.get(exp, {}).get(k, {}).get(side)
                    if o is not None and o.key not in want:
                        if len(extra) >= cap:
                            return self._set_dhan_extra(extra)
                        extra.add(o.key)
        return self._set_dhan_extra(extra)

    def _set_dhan_extra(self, extra: set) -> set:
        self.feed.set_dhan_extra(extra)
        rec = getattr(self, "dhanrec", None)
        if rec is not None:                              # 3.89: a first price for the new ones (Dhan quote)
            try:
                rec.want_seed(extra)
            except Exception:
                pass
        return extra

    def _paper_watch(self, token):
        """2.71 (Mandeep: paper trading caught price moves slowly): the open paper trades of every account are checked
        against their stop / target / trail on every fresh price, every paper_watch_ms (0.25 s), not once per full
        analysis pass (which can take seconds). Only open trades are read; nothing else runs here."""
        while self._run_token is token and not self.stop_evt.is_set():
            ms = float((self.cfg().get("live") or {}).get("paper_watch_ms") or 0)
            if ms <= 0:
                self.stop_evt.wait(5)
                continue
            t0 = time.time()
            if self.trading_open and self.state is not None:
                now = self.clock.now()
                tape.emit(self, "fast", None, now.timestamp())
                self._fast_exits(now)
                self.status["paper_watch_ms"] = round((time.time() - t0) * 1000, 1)
            self.stop_evt.wait(max(0.05, ms / 1000 - (time.time() - t0)))

    def _fast_exits(self, now):
        if self.paper and not isinstance(self.paper, PaperSettings):
            self._guard("Paper fast exits", self.paper.update, self.state, now, False, True)
        if self.books is not None:
            self._guard("Paper accounts fast exits", self.books.update_fast, self.state, now)

    def situation_learn(self, force: bool = True) -> dict:
        """2.73: learn the market situation picker now (its own low-priority process); without force only when it has
        never run here (the nightly Lab keeps it fresh after that)."""
        from lab import proc
        if not force and (self.data_dir / "situation.json").exists():
            return {"skipped": "already learned"}
        if getattr(self, "_sit_busy", False):
            return {"busy": True}
        self._sit_busy = True
        try:
            return proc.run("situation", self.data_dir, log=lambda m: self.log(f"Strategy Lab: {m}")) or {}
        except Exception as e:
            self.log(f"Situation picker failed: {e}")
            return {"error": str(e)[:160]}
        finally:
            self._sit_busy = False

    def daytype_first(self) -> dict:
        """3.10: the day-type reads at 10:15-12:15 need the forecaster learnt with checkpoints; a model file from before
        3.10 has none, so it learns once now (its own low-priority process) instead of waiting for the nightly Lab."""
        from lab import proc
        from .practice import is_practice
        if is_practice(self.source) or getattr(self, "_dt_busy", False):
            return {"skipped": True}
        self._dt_busy = True
        out = {}
        try:
            for d in (self.data_dir,):                    # 3.47: one Lab (the 5-year Lab is cut)
                try:
                    info = json.loads((Path(d) / "daytype.json").read_text())
                except Exception:
                    info = None
                if info and "checkpoints" in info:
                    continue
                if not (Path(d) / "lab" / "factory_bars.parquet").exists():
                    continue
                out[str(d)] = proc.run("daytype", d, log=lambda m: self.log(f"Day type: {m}")) or {}
            try:                                     # 3.16: the direction read's sources and model, once, if missing
                from lab import disha_facts as _df16
                if not (_df16.hist(self.data_dir) / _df16.PART_FILE).exists():
                    out["disha_data"] = proc.run("disha_data", self.data_dir, log=lambda m: self.log(f"Disha data: {m}")) or {}
                for d in (self.data_dir,):
                    if (Path(d) / "lab" / "factory_bars.parquet").exists() and not (Path(d) / "disha.json").exists():
                        out[f"disha:{Path(d).name}"] = proc.run("disha", d, log=lambda m: self.log(f"Disha: {m}")) or {}
            except Exception as e:
                self.log(f"Disha first learning failed: {e}")
            try:                                     # 3.14: the 11:00 check's odds, once, when the study is not there yet
                from lab import extremes
                if not (Path(self.data_dir) / "lab" / extremes.OUT).exists() and any(
                        (Path(self.data_dir) / "history" / s / "minutes.parquet").exists() for s in extremes.cfg()["syms"]):
                    out["extremes"] = proc.run("extremes", self.data_dir, log=lambda m: self.log(f"11:00 check: {m}")) or {}
            except Exception as e:
                self.log(f"11:00 check study failed: {e}")
            try:                                     # 3.31: big move ahead, once, when it has never learnt here
                from lab import bigmove as _bm
                if not (Path(self.data_dir) / _bm.OUT).exists() and _bm.sources(self.data_dir):
                    out["bigmove"] = proc.run("bigmove", self.data_dir, log=lambda m: self.log(f"Big move: {m}")) or {}
            except Exception as e:
                self.log(f"Big move first learning failed: {e}")
            try:                                     # 3.31: the expected move, once, when it has never learnt here
                from lab import expmove as _em31
                if not (Path(self.data_dir) / _em31.OUT).exists() and (Path(self.data_dir) / "history" / "NIFTY" / "minutes.parquet").exists():
                    out["expmove"] = proc.run("expmove", self.data_dir, log=lambda m: self.log(f"Expected move: {m}")) or {}
            except Exception as e:
                self.log(f"Expected move first learning failed: {e}")
            for job32, out32 in (("reach", "reach.json"), ("nextopen", "nextopen.json")):   # 3.32, once
                try:
                    if not (Path(self.data_dir) / out32).exists() and (Path(self.data_dir) / "bigmove.json").exists():
                        out[job32] = proc.run(job32, self.data_dir, log=lambda m: self.log(f"{job32}: {m}")) or {}
                except Exception as e:
                    self.log(f"{job32} first run failed: {e}")
            try:                                     # 3.31: the correlation map, once
                from lab import peers as _pe31
                if not (Path(self.data_dir) / _pe31.OUT).exists() and (Path(self.data_dir) / "bigmove.json").exists():
                    out["peers"] = proc.run("peers", self.data_dir, log=lambda m: self.log(f"Correlation map: {m}")) or {}
            except Exception as e:
                self.log(f"Correlation map failed: {e}")
            try:                                     # 3.31: the news reaction book, once, when it has never run here
                from lab import newsreact as _nr31
                if not (Path(self.data_dir) / _nr31.OUT).exists() and (Path(self.data_dir) / "bigmove.json").exists():
                    out["newsreact"] = proc.run("newsreact", self.data_dir, log=lambda m: self.log(f"News reactions: {m}")) or {}
            except Exception as e:
                self.log(f"News reaction book failed: {e}")
        except Exception as e:
            self.log(f"Day-type first learning failed: {e}")
        finally:
            self._dt_busy = False
        return out

    def _warm_charts(self, token):
        """2.72: earlier days' bars for the Lab rules check, fetched before the first scan (see ChartData.warm)."""
        try:
            t0 = time.time()
            n = self.charts.warm(self.clock.now().date(), stop=lambda: self._run_token is not token)
            if n:
                self.log(f"Chart history ready for {n} symbols in {time.time() - t0:.0f} s (before the first scan)")
        except Exception as e:
            self.log(f"Chart history warm-up skipped: {e}")

    def _rank_stocks(self):
        stocks = self.uni.stocks
        if self.avg_vol:
            def turnover(u):
                i = self.state.get(u.key)
                return (self.avg_vol.get(u.symbol) or 0) * ((i.cp or i.ltp or 0) if i else 0)
            return sorted(stocks, key=turnover, reverse=True)
        rank = {s: i for i, s in enumerate(LIQUID)}
        return sorted(stocks, key=lambda u: rank.get(u.symbol, 999))

    # ------------------------------------------------------------ full chains (REST)
    def chain(self, sym: str, max_age=20.0, expiry=None, keep=True) -> dict | None:
        u = self.uni.underlyings.get(sym) if self.uni else None
        if not u:
            return None
        exp = expiry or u.near_expiry(self.clock.now().date())
        if not exp:
            return None
        ck = (sym, exp)
        hit = self.chain_cache.get(ck)
        if getattr(self, "_session_worker", False):
            return hit
        if hit and time.time() - hit["fetched"] < max_age:
            return hit
        rows = self.rest.option_chain(u.key, exp)
        oi, out_rows = {}, []
        for r in rows:
            k = float(r["strike_price"])
            ce, pe = r.get("call_options") or {}, r.get("put_options") or {}
            cm, pm = ce.get("market_data") or {}, pe.get("market_data") or {}
            oi[k] = {"CE": cm.get("oi") or 0, "PE": pm.get("oi") or 0}
            def side(o, md):
                g = o.get("option_greeks") or {}
                prev = md.get("prev_oi")
                return {"key": o.get("instrument_key"), "ltp": md.get("ltp"), "cp": md.get("close_price"),
                        "chg_pct": pct(md.get("ltp"), md.get("close_price")), "oi": md.get("oi"),
                        "oi_chg": (md.get("oi") - prev) if md.get("oi") is not None and prev else None,
                        "oi_chg_pct": pct(md.get("oi"), prev), "vol": md.get("volume"), "iv": norm_iv(g.get("iv")),
                        "delta": g.get("delta"), "gamma": g.get("gamma"), "bid": md.get("bid_price"),
                        "ask": md.get("ask_price")}
            out_rows.append({"strike": k, "CE": side(ce, cm), "PE": side(pe, pm)})
        ce_t = sum(v["CE"] for v in oi.values())
        pe_t = sum(v["PE"] for v in oi.values())
        res = {"sym": sym, "expiry": exp.isoformat(), "oi": oi, "pcr": (pe_t / ce_t) if ce_t else None,
               "rows": out_rows, "fetched": time.time(), "expiries": [e.isoformat() for e in u.expiries],
               "spot": rows[0].get("underlying_spot_price") if rows else None}
        if self.recorder is not None:                    # 2.31 data vault: every full chain the app fetches
            try:
                self.recorder.chain(int(self.clock.ts()), res)
            except Exception:
                pass
        if not keep:                                     # the vault's sweep: recorded only, nothing the scanner uses changes
            return res
        tape.emit(self, "chain", res)
        return self._cache_chain(res, exp)

    def _cache_chain(self, res, exp):
        sym = res["sym"]
        u = self.uni.underlyings.get(sym)
        if u is None:
            raise ValueError(f"Option chain outside the current universe: {sym}")
        self.chain_cache[sym, exp] = res
        near = u.near_expiry(self.clock.now().date())
        if getattr(self, "_session_worker", False) and near and exp > near:
            nxt = min((x for x in u.expiries if x > near), default=None)
            if exp == nxt and sym in ("NIFTY", "BANKNIFTY"):
                self.next_chains[sym] = res
        if exp == near:
            self.full_chains[sym] = res
            m = self.metrics.get(sym)
            spot = (m or {}).get("spot") or res["spot"]
            if spot:
                g = gex(res, spot, self.clock.now())
                if g:
                    self.gex[sym] = g
        return res

    def _next_expiry_chain(self, sym):
        u = self.uni.underlyings.get(sym)
        exps = [e for e in u.expiries if e > self.clock.now().date()] if u else []
        near = u.near_expiry(self.clock.now().date()) if u else None
        nxt = next((e for e in exps if e != near), None)
        if nxt:
            self.next_chains[sym] = self.chain(sym, max_age=0, expiry=nxt)

    # ------------------------------------------------------------ main loop
    def _every(self, name, seconds, clock_time=True):
        now = self.clock.ts() if clock_time or getattr(self, "_session_worker", False) else time.time()
        if now - self.timers[name] >= seconds:
            self.timers[name] = now
            return True
        return False

    def _scan_replay_active(self):
        return bool(getattr(self, "_scan_replay", False) and self.source == "replay")

    def _loop(self):
        lc = self.cfg()["live"]
        last_minute = None
        stepped = self._scan_replay_active()
        while not self.stop_evt.is_set():
            if stepped and not self.feed.advance():
                return
            t0 = time.time()
            self._prof = {}
            if self._perm_err is not None:               # 2.72: the background worker met an expired login
                e_, self._perm_err = self._perm_err, None
                raise e_
            now = self.clock.now()
            mins = minutes_since_open(now)
            if is_practice(self.source):
                ended = mins >= 375
            else:                                        # 2.48: by the NSE calendar (holidays, special sessions)
                ses = SESSION.session(now.date())
                ended = ses is None or now >= ses["close"] + dt.timedelta(minutes=1)
            if getattr(self, "_session_worker", False):
                ended = self.feed.done
                self.trading_open = self.feed.market_open
            else:
                self.trading_open = self._trading_open(now)
            tape.capture_scan(self, now, ended)
            try:                                         # 2.69: seconds candles for the chart (live/secbars.py)
                from . import secbars
                secbars.SB.sample(self, now)
            except Exception as e:
                if self._every("secbars_err", 600, clock_time=False):
                    self.log(f"Seconds candles skipped: {e}")
            if ended:
                if self._after_close_until(now) is not None:    # 3.48: F&O still trades (closing auction): record only
                    if getattr(self, "_ac_day", None) != now.date():
                        self._ac_day = now.date()
                        self._end_of_day(now, mins, finish=False)   # the trading day closes now, exactly as before
                        self.set_status(self.status.get("state") or "running",
                                        f"Alerts and paper trades closed at {now:%H:%M}; recording F&O prices until "
                                        f"{self._after_close_until(now):%H:%M} (closing auction)")
                    self._record_after_close(now)
                    self.stop_evt.wait(1.0)
                    continue
                if getattr(self, "_ac_day", None) == now.date():
                    self._end_of_day_finish(now)
                else:
                    self._end_of_day(now, mins)
                return
            minute = int(now.timestamp() // 60) * 60
            if minute != last_minute:
                self.state.snapshot_minute(minute)
                if self.source == "replay" and getattr(self, "_rec", None) is not None and self._flow_keys:
                    try:                                            # 3.77: the recording's own buy / sell split, per minute
                        self._feed_recorded_flow(minute)
                    except Exception as e:
                        self.log(f"Replay flow feed failed: {e}")
                if last_minute is not None and self.metrics:
                    try:
                        self.recorder.snapshot(minute, self.state, self.metrics, self.record_view)
                    except Exception as e:
                        self.log(f"Recording failed: {e}")
                last_minute = minute
                lc = self.cfg()["live"]       # pick up settings changes once a minute
                if self.paper:
                    self.paper.cfg.update(lc.get("paper") or {})
                if getattr(self, "books", None) is not None and self.paper:
                    self.books.load(self.paper.cfg, lc.get("books"))
                    if self.books.ranked is not None:
                        self._guard("GPT minute selection", self.books.ranked.flush, self.state, now)
                    if self.books.openvol is not None:
                        self._guard("Opening Volume entries", self.books.openvol.flush, self.state, now)
            if self._every("recenter", 120):
                try:
                    self._recenter()
                except PermissionError:
                    raise
                except Exception as e:
                    self.log(f"Re-centering failed: {e}")
            for u in self.uni.indices:                   # 2.72: fetched in the background worker (never holds up the loop)
                if self._every(f"chain:{u.symbol}", 180 if u.symbol in ("NIFTY", "BANKNIFTY") else 360):
                    self._bg(f"option_chain:{u.symbol}", self.chain, u.symbol, 0)
            for sym in ("NIFTY", "BANKNIFTY"):
                if not getattr(self, "_session_worker", False) and sym in self.uni.underlyings and self._every(f"next:{sym}", 600):
                    self._bg(f"next_expiry_chain:{sym}", self._next_expiry_chain, sym)
            if self.dguard is not None:              # before the alerts: a suspect price holds its symbol's alerts
                self._guard("Data quality guard", self.dguard.check, now)
            open_ = self.trading_open                # 2.48: no alert, paper or bench trade outside an open session
            self._ixflow_tick(now)                   # 3.11: before the metrics, so the index cards carry it
            self._extremes_tick(now)                 # 3.14: the 11:00 check (has today's low / high been made?)
            self._inplay_tick(now, open_)            # 3.27: today's in-play stocks, picked at 09:20
            self._opengap_tick(now)                  # 3.28: where Nifty opens (GIFT Nifty), graded at 9:15
            self._expmove_tick(now)                  # 3.31: how big today's day should be, graded after the close
            t1 = time.perf_counter()
            self._compute_all(now, mins, emit=open_, lc=lc)
            self._prof["Analysis of every symbol"] = time.perf_counter() - t1
            self._temperature_tick(now)              # 3.32: which side has the heat, and how hot (live/temperature.py)
            self._moments_tick(now)                  # 3.35: every 5 minutes, every read kept (live/moments.py)
            self._nazar_tick(now)                    # 3.43: the Nazar list, movements of its names (live/nazar.py)
            if open_ and self._scan_in_background():
                self._scan_bg(now, lc)                       # 2.81: its own thread (it held the loop 5-8 s every 5 minutes)
                self._scan_drain()                           # its alerts are raised here, in the loop, as before
            elif open_ and stepped and getattr(self.feed, "steps", False):
                self._scan_as_live(now, lc)                  # 3.96: its alerts at the look in which live raised them
            elif open_:
                t1 = time.perf_counter()
                try:
                    self.charts.scan(now, lambda a, now=now, lc=lc: self._emit_safe(a, now, lc))
                except Exception as e:
                    if self._every("setup_err", 300, clock_time=False):
                        self.log(f"Setup scan error: {e}")
                self._rider_flush(now)
                self._prof["Setup / Lab rules scan"] = time.perf_counter() - t1
            if open_ and getattr(self, "early", None) is not None:   # 3.08: 09:20-09:30 breakouts (on trial)
                try:
                    self.early.on_minute(now, lambda a, now=now, lc=lc: self._emit_safe(a, now, lc))
                except Exception as e:
                    if self._every("early_err", 600, clock_time=False):
                        self.log(f"Early breakout check failed: {e}")
            if self.cdl is not None and open_:
                self._guard("Candle scanner", self.cdl.tick, now)
            if self._every("vault_bars", 1800):              # 2.96: its own thread (it held the loop 11.7 s after a restart)
                self._save_bars_bg()
            elif open_ and not is_practice(self.source) and self._every("vault_bars_tail", 120):      # 3.96: the last minutes, for a restart's gap fill
                self._save_bars_bg(tail_s=900)
            if getattr(self, "fp", None) is not None and not is_practice(self.source) and \
                    self._every("fp_save", self._fp_every()):      # 3.12: the footprint's day so far, in its own thread
                self._save_fp_bg()
            if getattr(self, "speed", None) is not None and open_ and self._every("speed_guard", self._speed_every(), clock_time=False):
                self._guard("Speed guard", self._speed_check, now)
            try:
                if open_:
                    self.desk.tick(now)
            except Exception as e:
                if self._every("desk_err", 300, clock_time=False):
                    self.log(f"Strategy desk error: {e}")
            try:
                if open_ and self._every("expiry_desk", 10, clock_time=False):
                    self.expiry.tick(now)
            except Exception as e:
                if self._every("expiry_err", 300, clock_time=False):
                    self.log(f"Expiry desk error: {e}")
            if open_:
                self._guard("Big prints", self._big_prints, now, lc)
            if self.linegrade is not None and open_ and self._every("line_grade", 60):   # 2.54: grade line touches
                self._guard("Smart lines grading", self.linegrade.tick, now)
            if self.mind is not None and open_ and self._every("mind_tick", 60):     # 2.70: MindGame (own thread)
                self._guard("MindGame", self.mind.tick, now)
            tape.step(self, "trackers")                  # 3.96
            self._guard("Alert tracker", self.tracker.update, self.state, self.clock.ts())
            if self.depth:
                try:
                    self.depth.tick(now)
                except Exception:
                    pass
            if self.book is not None:                    # 3.86: Dhan depth, record only; a failure never stops the loop
                try:
                    self.book.tick(now)
                    from . import book as _bk
                    if self._every("book_list", float(_bk.cfg()["list_every_s"]), clock_time=False):
                        self._book_list(now)
                except Exception as e:
                    if self._every("book_err", 600, clock_time=False):
                        self.log(f"Order book (3.86) skipped: {e}")
            if self.dhanfeed is not None:                # 3.83: shadow, record only; a failure never stops the loop
                try:
                    self.dhanfeed.tick(now)
                except Exception as e:
                    if self._every("dhanfeed_err", 600, clock_time=False):
                        self.log(f"Dhan options feed (shadow) skipped: {e}")
            try:
                self.shadow.update(self.state, self.clock.ts())
            except Exception as e:
                if self._every("shadow_err", 300, clock_time=False):
                    self.log(f"Shadow exits error: {e}")
            tape.step(self, "paper")                     # 3.96
            if not isinstance(self.paper, PaperSettings):
                self._guard("Paper trades", self.paper.update, self.state, now)
            if self.books is not None:
                self._guard("Extra paper accounts", self.books.update, self.state, now)
            if self.trials is not None:
                self._guard("Trial alerts", self.trials.update, self.state, self.clock.ts())
            if self.bench is not None:
                self._guard("Test bench", self.bench.update, self.state, self.clock.ts(), (self.paper.cfg if self.paper else {}).get("exit_time") or "15:15",
                            False, self.dguard.is_bad if self.dguard is not None else None)
                self._guard("Mover sweep", self._mover_sweep, now)
            if getattr(self, "coin", None) is not None:      # 2.77: the strict test's yardstick (bench only)
                self._guard("Coin-flip yardstick", self.coin.update, self.state, self.clock.ts(),
                            (self.paper.cfg if self.paper else {}).get("exit_time") or "15:15", False,
                            self.dguard.is_bad if self.dguard is not None else None)
                if open_:
                    self._guard("Coin-flip yardstick", self._coin_tick, now)
            self._guard("Data vault", self._vault_context, now)
            self._guard("Flat-by reminder", self._flat_by_reminder, now, lc)
            if self._every("last_session", 60, clock_time=False):
                self._guard("Last session save", self.save_last_session)
            if tape.market_pulse(self, now):
                self._guard("Market view", self._market_view)
                self._guard("Rule pulse", self._rule_pulse)
                self._guard("Watchdog", self._watchdog, now)
            if self._every("stats", 300, clock_time=False):
                if is_practice(self.source):                 # a replay stays step by step (same results every run)
                    self._guard("Stats", self._refresh_stats)
                else:
                    self._refresh_stats_bg()                 # 2.81: off the live loop (it took 2-6 s every 5 minutes)
            aic = self.cfg().get("ai") or {}
            pro = aic.get("provider") == "claude_pro"          # Pro plan: spread the few automatic notes over the day
            every = int(aic.get("brain_every_min") or 10) * 60 if self.ai.enabled() else 300
            pulse_every = int(aic.get("pulse_every_min") or 15) * 60
            if pro and self.ai.enabled():
                every, pulse_every = max(every, 3600), max(pulse_every, 3600)
            if mins >= 3 and self._every("brain", every, clock_time=False):
                threading.Thread(target=self._brain_safe, kwargs={"rules_only": self.source == "replay"}, daemon=True).start()
            elif mins >= 3 and every > 300 and self._every("brain_rules", 300, clock_time=False):
                threading.Thread(target=self._brain_safe, kwargs={"rules_only": True}, daemon=True).start()   # fresh note every 5 min, no AI call
            if self._every("ai_pulse", pulse_every, clock_time=False) \
                    and self.ai.enabled() and mins >= 5 and self.source != "replay":
                threading.Thread(target=self._ai_pulse, daemon=True).start()
            tape.analysis(self, now)
            self._loop_done(time.time() - t0)
            if not stepped:
                self.stop_evt.wait(max(0.2, 1.0 - (time.time() - t0)))

    def _eod(self, what: str, fn, *a, **k):
        """3.30.8: one end-of-day step; its failure is logged and the next steps still run (3 Dec 2026: the database fault
        made the first step, closing the paper trades, raise, and the whole close stopped there: the day's recording was
        not saved, the model not trained, no post-market review, the feed left open)."""
        try:
            return fn(*a, **k)
        except Exception as e:
            self.log(f"End of day: {what} failed: {e}")
            return None

    def _after_close_until(self, now):
        """3.48: the end of the record-only window after the close (rules/market_calendar.json after_close_recording, the
        era's fo_close: 15:45 from 7 Dec 2026), or None (practice sources, other days, no recorder, past the window)."""
        if is_practice(self.source) or getattr(self, "recorder", None) is None or getattr(self.recorder, "closed", False):
            return None
        try:
            ses = SESSION.session(now.date())
        except Exception:
            return None
        if not ses or ses["record_until"] <= ses["close"] or not (ses["close"] <= now < ses["record_until"] + dt.timedelta(minutes=1)):
            return None
        return ses["record_until"]

    def _feed_recorded_flow(self, minute: int):
        """3.77 (replay only): put the recording's own buy / sell split of the minute just completed straight into the
        instruments' flow, so the funnel's flow check and the order-flow / absorption alerts read the day's real order
        flow - not the split the replay's few synthetic price points per minute would classify. Trade counts are the
        recording's when it carries them ('ntrd'), else the stated fallback (one per minute that traded) and the flow is
        marked 'approximate' for the day (state.feed_recorded_flow). Nothing else the scanner does changes."""
        got = self._rec.flow_at(minute, self._flow_keys)
        for k, (lab, buy, sell, trades, approx) in got.items():
            self.state.feed_recorded_flow(k, lab, buy, sell, trades, approx)

    def _record_after_close(self, now):
        """3.48: once a minute, every instrument's price into the recording's after_close part (no analysis, no alert)."""
        minute = int(now.timestamp() // 60) * 60
        if getattr(self, "_ac_last", None) == minute:
            return
        self._ac_last = minute
        try:
            self.recorder.snapshot_after_close(minute, self.state)
        except Exception as e:
            if self._every("ac_rec_err", 300, clock_time=False):
                self.log(f"After-close recording failed: {e}")

    def _end_of_day(self, now, mins, finish=True):
        self._eod("waiting for the last scan", self._scan_wait)   # 2.81: a 15:25 scan still running finishes first
        self._run_token = None                       # stops the data-vault chain sweep before the recording is closed
        if not isinstance(self.paper, PaperSettings):
            self._eod("closing the paper trades", self.paper.update, self.state, now, force_close=True)
        if getattr(self, "_moments", None) is not None:
            self._eod("saving the moment record", self._moments.flush)
        if getattr(self, "books", None) is not None:
            try:
                self.books.update(self.state, now, force_close=True)
            except Exception as e:
                self.log(f"Extra paper accounts end of day: {e}")
        try:
            self.save_last_session()
        except Exception:
            pass
        if not is_practice(self.source):                 # 3.20: the session's 1-minute bars, for an evening restart
            try:
                self.log(f"Chart: saved today's 1-minute bars ({self.charts.save_session_bars()} rows) for after-hours restarts")
            except Exception as e:
                self.log(f"Chart: today's bars not saved: {e}")
        try:
            self.desk.end_of_day(now)
        except Exception as e:
            self.log(f"Strategy desk close failed: {e}")
        self._eod("the last scan", self._compute_all, now, mins, emit=False)
        self._eod("the market view", self._market_view)
        self._eod("saving the footprint", self._save_fp_bg, prune=True)   # 3.12: the footprint's whole day, older days removed
        if getattr(self, "speed", None) is not None and not is_practice(self.source):
            try:                                     # 3.13: the day's speed numbers
                self.speed.save(self.data_dir)
            except Exception as e:
                self.log(f"Saving the speed numbers failed: {e}")
        self._eod("grading the alerts", self.tracker.update, self.state, self.clock.ts(), force=True)
        try:
            self.shadow.update(self.state, self.clock.ts(), force=True)
        except Exception:
            pass
        try:
            if self.trials is not None:
                self.trials.update(self.state, self.clock.ts(), force=True)
        except Exception:
            pass
        try:
            if self.bench is not None:
                self.bench.update(self.state, self.clock.ts(), force=True)
            if getattr(self, "coin", None) is not None:
                self.coin.update(self.state, self.clock.ts(), force=True)
        except Exception:
            pass
        try:
            self.recorder.snapshot(int(now.timestamp() // 60) * 60, self.state, self.metrics, self.record_view)
        except Exception:
            pass
        self._eod("saving the IV history", self._save_iv_history)
        self._eod("refreshing the stats", self._refresh_stats)
        try:
            self._save_bars()
        except Exception:
            pass
        if getattr(self, "expiry", None) is not None and not is_practice(self.source):   # 3.48: expiring trades settle today
            from . import settlement as _stl
            self._eod("settling the expiry desk", self.expiry.settle_today, now, lambda sym: _stl.estimate(self, sym, now.date()))
        if finish:
            self._end_of_day_finish(now)

    def _closing_prices(self, now):
        """3.62 (live/closes.py): each underlying's last price after the closing auction becomes the day's close for the
        Live page's last session and the chart's saved bars (the app used the last trade before 15:30)."""
        from . import closes as _cl
        day = now.date().isoformat()
        n = _cl.snapshot(self, day, now)
        if not n:
            return
        p = _cl.patch_metrics(self, day)
        self.save_last_session()
        rows = self.charts.save_session_bars()
        nf = _cl.close_for(self.data_dir, day, "NIFTY")
        self.log(f"Closing prices after the auction: {n} symbols ({p} on the Live page, {rows} chart rows)"
                 + (f"; Nifty {nf:,.2f}" if nf else ""))

    def _end_of_day_finish(self, now):
        """The close's second half (3.48: after the record-only window when there is one): the recording saved, the model
        trained, the post-market review, the feed stopped."""
        if not is_practice(self.source):                 # 3.62: the closes after the closing auction, before the feed stops
            self._eod("taking the closing prices", self._closing_prices, now)
        self._eod("saving the recording", self.recorder.finalize, int(self.cfg()["live"].get("keep_recordings_days") or 365), self.log)
        try:
            if self.source != "replay":                  # 2.76: no model learns from a replayed day
                self.ranker.train(outcomes(self.store, self.source, limit=200000))
        except Exception as e:
            self.log(f"Model training failed: {e}")
        if self.cfg()["live"].get("briefs"):
            try:
                self.make_brief("post", send=not is_practice(self.source))
            except Exception as e:
                self.log(f"Post-market review failed: {e}")
        if not is_practice(self.source):
            if getattr(self, "_trial_grades", ()):
                from . import buyer_trial
                self._eod("buyer trial", buyer_trial.after_close, self, now)
            self.closed_day = now.date()
        self.set_status("closed", "Simulation day finished" if self.source == "sim" else
                        f"Replay of {(getattr(self, 'replay', None) or {}).get('day')} finished" if self.source == "replay"
                        else "Market closed for today")
        if self.feed:
            self.feed.stop()
        if self.depth:
            self.depth.stop()
            self.depth = None
        self._stop_dhanfeed()
        self._stop_book()
        if self.dhanchain is not None:
            self.dhanchain.stop()
            self.dhanchain = None

    def _watchdog(self, now):
        if not self.feed or is_practice(self.source) or not is_market_hours(now):
            return
        try:                                             # 2.72: prices behind Upstox, or the analysis passes slow
            self._delay_watch()
        except Exception:
            pass
        age = time.time() - self.feed.last_msg if self.feed.last_msg else None
        if age is not None and age > 20 and not self.watch["stalled"]:
            self.watch.update(stalled=True, since=time.time())
            self.status["warning"] = f"No live data for {int(age)} seconds. Reconnecting…"
            self.telegram.send("⚠️ Stockway: live data stopped. Check your internet or log in to Upstox again.")
        elif self.watch["stalled"] and age is not None and age < 5:
            self.watch.update(stalled=False, since=None)
            self.status.pop("warning", None)
            self.telegram.send("✅ Stockway: live data is back.")

    def _delay_watch(self):
        """2.72 (Mandeep: "aisi delays dobara na aaye"): a warning on the System page, in the log and on Telegram (once)
        when live prices fall more than 5 s behind Upstox for 30 s, or when the analysis passes are slow (95% of the last
        5 minutes above 5 s); and an all-clear when it is back."""
        w = self.watch
        lag = getattr(self.feed, "lag_ms", None)
        now = time.time()
        if lag is not None and lag > 5000:
            w.setdefault("lag_since", now)
            if now - w["lag_since"] >= 30 and not w.get("lag_warned"):
                w["lag_warned"] = True
                msg = f"Live prices are {lag / 1000:.0f} s behind Upstox"
                self.status["warning"] = msg
                self.log(f"Delay: {msg} (System & logins: Live speed)")
                self.telegram.send(f"⚠️ Stockway: {msg}. Paper exits and alerts use these prices.")
        else:
            w.pop("lag_since", None)
            if w.get("lag_warned") and lag is not None and lag < 2000:
                w["lag_warned"] = False
                if str(self.status.get("warning", "")).startswith("Live prices are"):
                    self.status.pop("warning", None)
                self.log("Delay: live prices are on time again")
                self.telegram.send("✅ Stockway: live prices are on time again.")
        p95 = self.status.get("loop_p95_ms")
        if p95 and p95 > 5000 and len(self._loop_hist) >= 60 and self._every("slow_p95_log", 600, clock_time=False):
            sp = self.status.get("slow_parts") or {}
            self.log(f"Delay: analysis passes slow (95% within {p95 / 1000:.1f} s); slowest parts: "
                     + ", ".join(f"{n} {v / 1000:.1f} s" for n, v in sp.get("parts") or []))

    def _vix(self):
        v = self.state.get(VIX_KEY) if self.state else None
        if not v or not v.ltp:
            return None
        return {"ltp": v.ltp, "cp": v.cp, "chg_pct": pct(v.ltp, v.cp), "day_h": v.day_h, "day_l": v.day_l}

    def _compute_all(self, now, mins, emit=True, lc=None):
        lc = lc or self.cfg()["live"]
        dcfg = lc.get("detectors") or {}
        vix = self._vix()
        new_alerts = []
        for sym, u in self.uni.underlyings.items():
            tape.step(self, sym)                         # 3.96: which prices this symbol's look saw
            try:
                m = compute(u, self.state, now, self.windows.get(sym, []), self.full_chains.get(sym),
                            self.avg_vol.get(sym), self.open_marks[sym], vix["ltp"] if vix else None,
                            self.daily.get(sym))
            except Exception as e:
                if self._every(f"merr:{sym}", 600, clock_time=False):
                    self.log(f"Metrics failed for {sym}: {e}")
                continue
            if not m:
                continue
            if u.is_index:
                g = self.gex.get(sym)
                if g:
                    m["gex"] = g
                nc = self.next_chains.get(sym)
                if nc and m["opt"].get("atm_iv"):
                    nxt = atm_iv_from_chain(nc, m["spot"])
                    m["vol"]["term"] = round(nxt - m["opt"]["atm_iv"], 2) if nxt else None
                    m["vol"]["next_iv"] = nxt
                if vix:
                    m["vol"]["vix_pct"] = percentile(vix["ltp"], (self.daily.get("_vix") or {}).get("closes") or [])
                m["regime"] = self.regimes[sym] = regime(m, mins, self.open_marks[sym], vix["chg_pct"] if vix else None)
                ixr = (getattr(self, "ixflow", None) or {}).get(sym)
                if ixr:                               # 3.11: volume, breadth and flow from the index's stocks
                    m["ixflow"] = ixr
                xr = (getattr(self, "xreads", None) or {}).get(sym)
                if xr:                                # 3.14: the 11:00 check (information only)
                    m["xread"] = xr
            if emit:
                try:
                    new_alerts += detectors.run(m, self.prev.get(sym), dcfg, mins)
                except Exception as e:
                    if self._every(f"deterr:{sym}", 600, clock_time=False):
                        self.log(f"Alert check failed for {sym}: {e}")
            self.prev[sym] = m
            self.metrics[sym] = m
        if vix and emit:
            try:
                new_alerts += detectors.vix_alerts(vix["ltp"], self.vix_prev, vix["cp"], dcfg)
            except Exception as e:
                if self._every("vixerr", 600, clock_time=False):
                    self.log(f"VIX alert check failed: {e}")
            self.vix_prev = vix["ltp"]
        for a in sorted(new_alerts, key=lambda a: -a["severity"]):
            self._emit_safe(a, now, lc)

    def _ixflow_tick(self, now):
        """3.11 (Mandeep, 28 Nov): each index's volume, breadth and buyer / seller flow made from its member stocks
        (lab/idxflow.py, the same code as the Lab), every 30 seconds. Shown on the Live page and the chart, recorded
        on index alerts; nothing trades on it."""
        if getattr(self, "ixlive", None) is None or not self.uni or not self.state or not self._every("ixflow", 30):
            return
        t1 = time.perf_counter()
        try:
            from lab import idxflow
            keys = {s: u.key for s, u in self.uni.underlyings.items() if not u.is_index}
            for sym in idxflow.indexes():
                if sym not in self.uni.underlyings:
                    continue
                x = self.ixlive.compute(self.state, sym, now.date(), now.timestamp(), keys)
                if x:
                    self.ixflow[sym] = x
        except Exception as e:
            if self._every("ixflow_err", 600, clock_time=False):
                self.log(f"Index volume from stocks skipped: {e}")
        self._prof["Index volume from its stocks"] = time.perf_counter() - t1
        st_ = getattr(self, "status", None)          # 3.13: for the speed guard
        if isinstance(st_, dict):
            st_["ixflow_ms"] = round((time.perf_counter() - t1) * 1000, 1)

    def _zones_of(self, sym: str) -> dict | None:
        """3.29: today's zones of a symbol from its 1-minute bars (live/zones.py)."""
        try:
            from . import zones as _zn
            return _zn.compute(self.charts.today_bars(sym), sym) if getattr(self, "charts", None) is not None else None
        except Exception:
            return None

    def opengap_now(self, now=None) -> dict | None:
        """3.28: the opening gap estimate right now (live/opengap.py): GIFT Nifty's move since Nifty's previous close,
        or Nifty's own pre-open value from 09:05 to 09:14."""
        from . import opengap as _og
        now = now or self.clock.now()
        day = now.date().isoformat()
        c = _og.cfg()
        g = dict(self.gift.get() or {}) if getattr(self, "gift", None) is not None else {}
        prevd = ((self.daily or {}).get("NIFTY") or {}).get("prev") or {}
        prev_close = prevd.get("c") if isinstance(prevd, dict) and str(prevd.get("date") or "") < day else None
        ref_day = str(prevd.get("date") or "") if isinstance(prevd, dict) else ""
        cache = getattr(self, "_og_cache", None) or {}
        if cache.get("day") == day and cache.get("prev_close") and cache.get("gref"):   # 3.29.2: read the files once a day
            prev_close, ref_day, gref0 = cache["prev_close"], cache["ref_day"], cache["gref"]
        else:
            gref0 = None
        if not prev_close:
            try:
                import pandas as _pd
                rec = sorted(p.name.split("_")[1] for p in (Path(self.data_dir) / "recordings").glob(
                    f"{self._real_source()}_????-??-??_metrics.parquet") if p.name.split("_")[1] < day)
                if rec:
                    ref_day = rec[-1]
                    x = _pd.read_parquet(Path(self.data_dir) / "recordings" / f"{self._real_source()}_{ref_day}_metrics.parquet",
                                         columns=["ts", "sym", "data"], filters=[("sym", "==", "NIFTY")]).sort_values("ts")
                    if len(x):
                        prev_close = (json.loads(x.data.iloc[-1] or "{}") or {}).get("spot")
            except Exception:
                prev_close = None
        gref = gref0 or (self.store.get(f"gift:close:{ref_day}") if ref_day else None)
        if not gref and ref_day:
            gref = _og.gift_ref_from_recording(self.data_dir, self._real_source(), ref_day, str(c["ref_from"]))
        if prev_close and gref:
            self._og_cache = {"day": day, "prev_close": prev_close, "ref_day": ref_day, "gref": gref}
        pre = None
        hm = now.strftime("%H:%M")
        if "09:05" <= hm < "09:15" and getattr(self, "running", False):
            pre = ((self.metrics or {}).get("NIFTY") or {}).get("spot")
        est = _og.estimate(g.get("spot"), gref, prev_close, pre, c)
        if est:
            est.update(at=hm, day=day, ref_day=ref_day)
            try:                                       # 3.29.1: when GIFT last traded (its night session ends ~02:45)
                est["gift_at"] = dt.datetime.fromtimestamp(float(g["ts"]), IST).strftime("%H:%M") if g.get("ts") else None
            except Exception:
                est["gift_at"] = None
        return est

    def expmove_now(self, now=None) -> dict:
        """3.31: expected size of today's Nifty / Bank Nifty day (lab/expmove.py), from the facts known before the open.
        Cached for 5 minutes; after 09:15 the last forecast made before the open is kept (that is what gets graded)."""
        from lab import expmove as _em
        now = now or self.clock.now()
        day = now.date()
        hm = now.strftime("%H:%M")
        cache = getattr(self, "_em_cache", None) or {}
        if cache.get("day") == day.isoformat() and (hm >= "09:15" or time.time() - cache.get("at", 0) < 300):
            return cache.get("out") or {}
        obj = _em.load(self.data_dir)
        if not obj:
            return {}
        try:
            import pandas as _pd
            gp = Path(self.data_dir) / "history" / "global_daily.parquet"
            glob = _pd.read_parquet(gp) if gp.exists() else None
        except Exception:
            glob = None
        og = None
        try:
            og = (self.opengap_now(now) or {}).get("gap_pct")
        except Exception:
            og = None
        out = {}
        for sym in _em.SYMS:
            d = (self.daily or {}).get(sym) or {}
            u = self.uni.underlyings.get(sym) if self.uni else None
            near = u.near_expiry(day) if u else None
            f, med20, prev = _em.facts_now(day, sym, d.get("d_ohlc"), ((self.daily or {}).get("_vix") or {}).get("closes"),
                                           og, glob, near == day)
            if not f or not med20:
                continue
            out[sym] = {**_em.predict(obj, f, med20, prev), "prev": prev, "gap_known": og is not None}
        if out:
            self._em_cache = {"day": day.isoformat(), "at": time.time(), "out": out}
        return out

    def _moments_tick(self, now):
        if self.source == "sim":
            return
        try:
            if getattr(self, "_moments", None) is None:
                from .moments import Moments
                self._moments = Moments(self)
            self._moments.tick(now)
        except Exception as e:
            if self._every("moments_err", 600, clock_time=False):
                self.log(f"Moment record skipped: {e}")

    def _names_ready(self):
        """4.01: the F&O names before the scanner has started, from the public instrument file: without them the evening's
        and the morning's headlines had no stock on them and the filings were not cut to F&O names."""
        if self.words or self.running or not self._every("names_ready", 600, clock_time=False):
            return
        try:
            from .universe import load
            uni = load(self.data_dir, log=lambda m: None)
            self.context.set_fo(uni.underlyings)
            words = symbol_words(uni)
            for n in self.news.items:
                n["syms"] = sorted(set(n.get("syms") or []) | set(match_symbols(n["title"], words)))[:5]
            self.words = words
        except Exception as e:
            self.log(f"F&O names before the start not loaded: {e}")

    def swing_account(self):
        """4.07: the swing pages' object, made once (its thread is started by the watcher)."""
        if self.swing is None:
            from .swing import Swing
            self.swing = Swing(self)
        return self.swing

    def _nazar_tick(self, now=None):
        """3.43: the Nazar list (live/nazar.py): built after the close for the next session, refreshed before the open,
        and during the session each listed name is checked for a movement. Never for a practice source."""
        from .practice import PRACTICE
        if self.source in PRACTICE:
            return
        self._names_ready()
        try:
            if getattr(self, "nazar", None) is None:
                from .nazar import Nazar
                self.nazar = Nazar(self)
            self.nazar.tick(now)
        except Exception as e:
            if self._every("nazar_err", 600, clock_time=False):
                self.log(f"Nazar list skipped: {e}")

    def _temperature_tick(self, now):
        """3.32: the market's temperature (red / green side, heat) every minute, with today's readings kept for the chart."""
        from . import temperature as _tp
        c = _tp.cfg()
        if not self._every("temperature", float(c.get("every_s", 60))):
            return
        try:
            r = _tp.compute(self.metrics, self.market, self.state.bars if self.state else {}, self.daily,
                            (self._vix() or {}).get("chg_pct"), self.context.sector_of if self.context else None, c)
            if not r:
                return
            day = now.date().isoformat()
            h = getattr(self, "_temp_hist", None)
            if not h or h.get("day") != day:
                h = self._temp_hist = {"day": day, "pts": []}
            h["pts"].append([now.strftime("%H:%M"), r["temp"], r["heat"]])
            h["pts"] = h["pts"][-int(c.get("keep_points", 400)):]
            # A worker may process hours in minutes. Stamp this observation with the scan.
            self.temperature = dict(r, at=now.timestamp())
        except Exception as e:
            if self._every("temperature_err", 600, clock_time=False):
                self.log(f"Market temperature skipped: {e}")

    def nextopen_now(self, now=None) -> dict:
        """3.32: where each F&O stock and sector should open (lab/nextopen.py): Nifty's estimated gap x the stock's beta,
        with the evening's company news flagged (lab/newsreact.py history)."""
        from lab import nextopen as _no
        v = _no.view(self.data_dir)
        if not v.get("ok"):
            return {"ok": False, "why": v.get("why")}
        og = None
        try:
            og = self.opengap_now(now) or {}
        except Exception:
            og = {}
        news = {}
        try:                                       # official items since yesterday's close, matched to a stock
            prevd = ((self.daily or {}).get("NIFTY") or {}).get("prev") or {}
            since = dt.datetime.fromisoformat(str(prevd.get("date")) + "T15:30:00").replace(tzinfo=IST).timestamp() \
                if prevd.get("date") else time.time() - 18 * 3600
            for x in list(getattr(self.events, "items", []) or [])[:300] if getattr(self, "events", None) is not None else []:
                if x.get("ts", 0) >= since and x.get("kind") and x.get("syms"):
                    for s in x["syms"]:
                        if s not in news:
                            hist = (x.get("history") or {}).get("word")
                            news[s] = f"{x['kind'].replace('_', ' ')}" + (f": {hist}" if hist else "")
        except Exception:
            news = {}
        out = _no.map_now(v, og.get("gap_pct") if og else None, {}, news,
                          self.context.sector_of if getattr(self, "context", None) else None)
        out.update(ok=True, src=(og or {}).get("src"), at=(og or {}).get("at"), test=v.get("test"))
        return out

    def _expmove_tick(self, now):
        """3.31: keep the forecast made before the open and grade it after the close (data/expmove_live.json)."""
        if not self._every("expmove", 60) or is_practice(self.source):
            return
        try:
            from lab import expmove as _em
            hm, day = now.strftime("%H:%M"), now.date().isoformat()
            if "08:30" <= hm < "09:15":
                out = self.expmove_now(now)
                if out:
                    self.store.put(f"expmove:fc:{day}", out)
                if getattr(self, "_em_back", None) != day:          # yesterday's forecast vs yesterday's daily candle
                    self._em_back = day
                    for sym in _em.SYMS:
                        done = [r for r in (((self.daily or {}).get(sym) or {}).get("d_ohlc") or []) if str(r[0])[:10] < day]
                        if not done:
                            continue
                        last = done[-1]
                        fc = (self.store.get(f"expmove:fc:{str(last[0])[:10]}") or {}).get(sym)
                        if fc and float(last[1]):
                            act = round(100 * (float(last[2]) - float(last[3])) / float(last[1]), 2)
                            _em.live_add(self.data_dir, {"day": str(last[0])[:10], "sym": sym, "pct": fc["pct"], "lo_pct": fc["lo_pct"],
                                                         "hi_pct": fc["hi_pct"], "normal_pct": fc["normal_pct"], "word": fc["word"],
                                                         "actual_pct": act,
                                                         "actual_x": round(act / fc["normal_pct"], 2) if fc["normal_pct"] else None})
            elif hm >= "15:31" and getattr(self, "_em_graded", None) != day:
                fc = (getattr(self, "_em_cache", None) or {})
                if fc.get("day") != day:
                    return
                for sym, r in (fc.get("out") or {}).items():
                    bars = [b for b in (self.charts.today_bars(sym) if getattr(self, "charts", None) is not None else [])
                            if dt.datetime.fromtimestamp(b[0], IST).date().isoformat() == day]
                    if len(bars) < 300:
                        continue
                    o, h, l = float(bars[0][1]), max(float(b[2]) for b in bars), min(float(b[3]) for b in bars)
                    act = round(100 * (h - l) / o, 2)
                    _em.live_add(self.data_dir, {"day": day, "sym": sym, "pct": r["pct"], "lo_pct": r["lo_pct"],
                                                 "hi_pct": r["hi_pct"], "normal_pct": r["normal_pct"], "word": r["word"],
                                                 "actual_pct": act, "actual_x": round(act / r["normal_pct"], 2) if r["normal_pct"] else None})
                self._em_graded = day
        except Exception as e:
            if self._every("expmove_err", 600, clock_time=False):
                self.log(f"Expected move skipped: {e}")

    def _opengap_tick(self, now):
        """3.28: keep GIFT Nifty's value at Nifty's close (15:15-15:35), the last estimate before 9:15, and grade it
        against the real open once the first Nifty bar is in. Every 30 seconds; information only."""
        if not self._every("opengap", 30):
            return
        if is_practice(self.source):
            # The isolated worker can recompute the estimate from recorded market inputs.
            # Never write a close or grade the day in practice.
            if not getattr(self, "_session_worker", False) or now.strftime("%H:%M") >= "09:15":
                return
        try:
            from . import opengap as _og
            hm, day = now.strftime("%H:%M"), now.date().isoformat()
            if "15:15" <= hm <= "15:35":
                g = (self.gift.get() or {}) if getattr(self, "gift", None) is not None else {}
                if g.get("spot"):
                    self.store.put(f"gift:close:{day}", float(g["spot"]))
            if hm < "09:15":
                est = self.opengap_now(now)
                if est:
                    self._opengap_last = est
                    if est.get("src") == "GIFT Nifty":
                        self._opengap_gift = est           # 3.29.2: graded too, next to the pre-open one
            elif hm <= "10:00" and getattr(self, "_opengap_graded", None) != day:
                est = getattr(self, "_opengap_last", None)
                bars = self.charts.today_bars("NIFTY") if getattr(self, "charts", None) is not None else []
                if est and est.get("day") == day and bars and \
                        dt.datetime.fromtimestamp(bars[0][0], IST).date().isoformat() == day:
                    ge = getattr(self, "_opengap_gift", None)
                    r = _og.grade(self.store, day, est, float(bars[0][1]), ge if ge and ge.get("day") == day else None)
                    self._opengap_graded = day
                    if r:
                        self.log(f"Opening estimate {est.get('open'):,} ({est.get('src')}) vs open {r['open']:,}: "
                                 f"missed by {r['miss_pts']:+} points"
                                 + (f"; GIFT at {r.get('gift_at')} said {r['gift_open']:,} ({r['gift_miss_pts']:+})" if r.get("gift_open") else ""))
        except Exception as e:
            if self._every("opengap_err", 600, clock_time=False):
                self.log(f"Opening estimate skipped: {e}")

    def _inplay_tick(self, now, open_: bool):
        """3.27: at 09:20 (rules/inplay.json) the F&O stocks most likely to make today's big moves (live/inplay.py), once
        a day; kept with their alerts as data.inplay. A practice source keeps its list in memory only."""
        if not open_ or not self._every("inplay", 30):
            return
        try:
            from . import inplay as _ip
            day = now.date().isoformat()
            if getattr(self, "_inplay_day", None) == day:
                return
            if not is_practice(self.source) or self.source == "replay":
                # 3.81: a replay loads the live day's own list when the Replay Lab put it in its folder (live_inplay)
                x = _ip.load(self.data_dir, day)
                if x and self.source == "replay" and now.strftime("%H:%M") < str(x.get("at") or _ip.cfg()["at"]):
                    return                             # live had it only from its own time (09:20)
                if x:
                    self.inplay, self._inplay_day = {r["sym"]: r["rank"] for r in x.get("rows") or []}, day
                    if self.source == "replay":
                        self.log("In play today (the live day's 09:20 list): "
                                 + ", ".join(r["sym"] for r in x.get("rows") or []))
                    return
            if now.strftime("%H:%M") < str(_ip.cfg()["at"]):
                return
            rows = _ip.rank(self.metrics)
            if len(rows) < int(_ip.cfg()["top_n"]):
                return                                 # the stocks' facts are not in yet
            if not is_practice(self.source):
                _ip.save(self.data_dir, day, rows, now.strftime("%H:%M"))
            self.inplay, self._inplay_day = {r["sym"]: r["rank"] for r in rows}, day
            self.log("In play today: " + ", ".join(r["sym"] for r in rows))
        except Exception as e:
            if self._every("inplay_err", 600, clock_time=False):
                self.log(f"In-play list skipped: {e}")

    def _extremes_tick(self, now):
        """3.14 (Mandeep, 29 Nov, the 11:00 reel): at 10:00 / 11:00 / 12:00 the index's move from the open says how often
        today's low (or high) was already made by then on our 1-minute history (lab/extremes.py). Every 30 seconds;
        shown on the index card and page, kept with index alerts. Nothing trades on it."""
        if not self.uni or not self.state or not self._every("extremes", 30):
            return
        t1 = time.perf_counter()
        try:
            from lab import extremes
            for sym in extremes.cfg()["syms"]:
                if sym not in self.uni.underlyings:
                    continue
                m0 = self.metrics.get(sym) or {}
                x = extremes.read(self.data_dir, sym, self.charts.today_bars(sym), m0.get("day_o"), now)
                if x:
                    self.xreads[sym] = x
                else:
                    self.xreads.pop(sym, None)
        except Exception as e:
            if self._every("extremes_err", 600, clock_time=False):
                self.log(f"11:00 check skipped: {e}")
        self._prof["11:00 check"] = time.perf_counter() - t1

    def _trading_open(self, now) -> bool:
        """2.48: alerts and trades only while an NSE session is open (calendar: holidays, special sessions) and the
        exchange has not told the feed that F&O is closed. The simulator always trades."""
        if is_practice(self.source):
            return True
        if not SESSION.is_open(now):
            return False
        st = (getattr(self.feed, "market_status", None) or {}).get("NSE_FO") if self.feed else None
        return st not in ("NORMAL_CLOSE", "CLOSING_END")

    def _emit_safe(self, a, now, lc):
        """One alert that fails (a bad fact, a model, a plan) is skipped and logged; the scanner and the other alerts go on."""
        if not getattr(self, "trading_open", True):
            detail.trace(self, a, now, "market closed")
            return                                       # 2.48: never an alert outside an open session
        try:
            tape.step(self, tape.alert_step(a))          # 3.96: which quotes its option and its paper trades saw
            self._emit(a, now, lc)
        except PermissionError:
            raise
        except Exception as e:
            detail.trace(self, a, now, "alert error")
            if self._every(f"emiterr:{a.get('kind')}", 300, clock_time=False):
                self.log(f"Alert {a.get('kind')} {a.get('sym')} skipped: {e}")

    def _loop_done(self, dur: float):
        """2.72: how long one analysis pass took, its slow-pass rate and, when slow, which parts took the time (shown on
        the System page; logged at most every 5 minutes). Nothing about the analysis changes."""
        self.status["loop_ms"] = round(dur * 1000)
        self.loop_n = getattr(self, "loop_n", 0) + 1          # 2.76: the replay waits for one pass per minute
        self._loop_hist.append(dur)
        h = sorted(self._loop_hist)
        self.status["loop_p95_ms"] = round(h[int(0.95 * (len(h) - 1))] * 1000) if h else None
        if dur >= 2.0:
            top = sorted(self._prof.items(), key=lambda x: -x[1])[:3]
            self.status["slow_parts"] = {"at": time.time(), "ms": round(dur * 1000), "parts": [[n, round(v * 1000)] for n, v in top]}
            if self._every("slow_pass_log", 300, clock_time=False):
                self.log(f"Slow analysis pass: {dur:.1f} s (slowest: " + ", ".join(f"{n} {v:.1f} s" for n, v in top) + ")")

    def _guard(self, name, fn, *args):
        """Run one part of the loop; if it fails, log it (at most every 5 min) and keep the scanner running."""
        t0 = time.perf_counter()
        try:
            return fn(*args)
        except PermissionError:
            raise
        except Exception as e:
            if self._every(f"guard:{name}", 300, clock_time=False):
                self.log(f"{name} error (scanner keeps running): {e}")
        finally:
            if threading.current_thread().name == "live-engine":      # 2.72: time per part of the analysis pass
                self._prof[name] = self._prof.get(name, 0.0) + time.perf_counter() - t0

    def _big_prints(self, now, lc):
        prints = list(self.state.prints)
        new = prints[self.prints_seen:] if len(prints) >= self.prints_seen else prints
        self.prints_seen = len(prints)
        for ts, key, qty, px, side in new:
            kind, sym, _ = self.uni.by_key.get(key, (None, None, None))
            if not sym or not side:
                continue
            u = self.uni.underlyings[sym]
            val = qty * px
            if (u.is_index and val < 25e7) or (not u.is_index and val < 5e7):
                continue
            m = self.metrics.get(sym) or {"sym": sym, "spot": px}
            what = "futures" if kind == "FUT" else "shares"
            a = {"sym": sym, "kind": "big_print", "direction": "up" if side > 0 else "down",
                 "severity": 2 if val >= (1e9 if u.is_index else 2.5e8) else 1,
                 "title": f"₹{val / 1e7:,.1f} cr single {'buy' if side > 0 else 'sell'} in {sym} {what}",
                 "detail": f"{qty:,.0f} {'units' if kind == 'FUT' else 'shares'} at {px:,.2f}, {'hitting the ask' if side > 0 else 'hitting the bid'}. "
                           "One large player acting in a hurry.", "price": m.get("spot"), "data": {"qty": qty, "px": px}}
            self._emit_safe(a, now, lc)

    def _suggest(self, sym, direction, strike: str | None = None):
        """The option an alert suggests: the ATM call / put of the nearest expiry, or (2.57) the strike a Strategy Lab
        rule asks for (rules/strikes.json: n strikes away, or the out-of-the-money strike nearest a premium)."""
        if direction not in ("up", "down"):
            return None
        u = self.uni.underlyings.get(sym)
        m = self.metrics.get(sym)
        if not u or not m:
            return None
        exp = u.near_expiry(self.clock.now().date())
        if not exp:
            return None
        chain = u.chains.get(exp, {})
        if not chain:
            return None
        k = min(chain, key=lambda s: abs(s - m["spot"]))
        side = "CE" if direction == "up" else "PE"
        if strike:
            try:
                k = self._strike_for(chain, k, side, float(m["spot"]), strike) or k
            except Exception:
                pass
        o = chain[k].get(side)
        i = self.state.get(o.key) if o else None
        if not o or not i or not i.ltp:
            return None
        res = {"key": o.key, "label": f"{sym} {k:g} {side} {exp:%d %b}", "side": side, "strike": k,
               "expiry": exp.isoformat(), "lot": o.lot, "ltp": i.ltp, "ask": i.ask, "iv": norm_iv(i.iv),
               "delta": i.delta, "cost_per_lot": round((i.ask or i.ltp) * o.lot, 2)}
        try:                                       # 3.63: the Greek check at this moment, recorded only (live/greekcheck.py)
            from . import greekcheck as _gk
            g = _gk.live(m, res, i, self.clock.now())
            if g:
                res["greek"] = g
        except Exception:
            pass
        return res

    def _strike_for(self, chain: dict, k_atm: float, side: str, spot: float, name: str):
        """2.57: the strike a choice means right now (None = keep ATM): n steps away (+ = out of the money) or the
        out-of-the-money strike whose live price is nearest premium_pct of the index."""
        from lab.factory import strikes_cfg
        ch = strikes_cfg()["choices"].get(name)
        if not ch:
            return None
        ks = sorted(chain)
        sgn = 1 if side == "CE" else -1
        if ch.get("steps"):
            i = ks.index(k_atm) + sgn * int(ch["steps"])
            return ks[i] if 0 <= i < len(ks) and chain[ks[i]].get(side) else None
        want = spot * float(ch["premium_pct"]) / 100
        best, err = None, None
        for kk in ks:
            o = chain[kk].get(side)
            if not o or (kk - k_atm) * sgn <= 0:
                continue
            i = self.state.get(o.key)
            if not i or not i.ltp or i.ltp <= 0.5:
                continue
            e = abs(i.ltp - want)
            if err is None or e < err:
                best, err = kk, e
        return best

    def trade_plan(self, a, m, now):
        """Entry, stop-loss and targets for an alert, set on the chart the way pro traders do (lab/exits.py), plus the
        risk in each exit style for shadow grading. 3.09: the risk of the base style (rules/paper_exit.json) is the stop of
        the paper trades; the swing stop and levels (data.chart) are the booked half's exit in "Half book · half trail"."""
        from lab import exits
        if not m or a.get("direction") not in ("up", "down") or not m.get("spot"):
            return None, None, None
        b = self.charts.five_min(a["sym"], now.date())
        t0 = self.charts._session_start(now.date())
        n = max(0, min(len(b["c"]), int((now.timestamp() - t0) // 300))) if b else 0     # closed 5-minute bars only
        if n < 3:
            # 3.09: before three 5-minute bars: the ATR of the 1-minute bars so far x sqrt(5), so the first trades of the
            # day also get a chart stop (rules/paper_exit.json "early_atr_from_1min")
            rows = [r for r in (self.charts.today_bars(a["sym"]) or []) if t0 <= r[0] and r[0] + 60 <= now.timestamp() + 1]
            if not paper_exit().get("early_atr_from_1min", True) or len(rows) < 5:
                return None, None, None
            r1 = np.asarray(rows, float)
            h1, l1, c1 = r1[:, 2], r1[:, 3], r1[:, 4]
            pc1 = np.r_[c1[0], c1[:-1]]
            atr = float(np.mean(np.maximum(h1 - l1, np.maximum(abs(h1 - pc1), abs(l1 - pc1)))[-14:])) * math.sqrt(5)
            h, l, c = np.array([h1[-5:].max()]), np.array([l1[-5:].min()]), np.array([c1[-1]])
        else:
            h, l, c = (np.asarray(b[k][:n], float) for k in ("h", "l", "c"))
            atr = exits.atr14(h, l, c)[-1]
            if not np.isfinite(atr):                     # before 10:25: average true range of the bars so far
                pc = np.r_[c[0], c[:-1]]
                atr = float(np.nanmean(np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))))
        d = 1 if a["direction"] == "up" else -1
        s0 = float(m["spot"])
        R = {st: exits.risk_pts(st, s0, d, atr, l[-1], h[-1]) for st in exits.STYLES}
        try:                                             # 3.09: a swing-structure stop and the levels, for chart exits
            from lab.chart_exit import swing_stop
            ss = swing_stop(list(h), list(l), d, s0, float(atr), paper_exit().get("swing"))
            a["data"] = {**(a.get("data") or {}), "chart": {"stop": ss, "atr": round(float(atr), 4),
                                                            "named": self._chart_named(a["sym"], now)}}
        except Exception:
            pass
        o = a.get("option") or {}
        style = self.best_style()
        pc = self.paper.cfg if self.paper else {}       # 2.48: your capital and risk (was a fixed ₹40K account)
        p = exits.plan(style, s0, d, atr, o.get("ask") or o.get("ltp"), o.get("delta"), o.get("lot"), l[-1], h[-1],
                       capital=float(pc.get("capital") or 500000), risk_pct=float(pc.get("risk_pct") or 1.0))
        if p:
            p["status"] = "testing"
        return p, {k: v for k, v in R.items() if np.isfinite(v)}, s0

    def best_style(self) -> str:
        """The chart-exit style shown on alerts: the paper trades' base exit (3.09, rules/paper_exit.json), else the Lab's
        best on holdout (random entries), else ATR 2R."""
        from lab import exits as _ex
        base = (self.paper.cfg.get("exit_style") if self.paper else None) or paper_exit().get("style")
        if base in _ex.STYLES:
            return base
        c = getattr(self, "_best_style", None)
        if c and time.time() - c[1] < 600:
            return c[0]
        try:
            from lab import factory
            st = (factory.load(self.data_dir).get("exit_board") or {}).get("best_style") or "atr2r"
        except Exception:
            st = "atr2r"
        self._best_style = (st, time.time())
        return st

    def factory_rules(self) -> list:
        """Promoted Strategy Lab rules that are switched on (re-read every 10 minutes)."""
        at, rules = self._fact_rules
        if time.time() - at > 600:
            try:
                from lab import factory
                rules = factory.promoted(self.data_dir)
            except Exception:
                rules = []
            try:
                from lab import mlstrat                  # model-based strategies that passed the same test
                rules = rules + mlstrat.live_rules(self.data_dir)
            except Exception:
                pass
            self._fact_rules = (time.time(), rules)
        return rules

    def signal_facts(self, sym, direction, now) -> dict:
        """2.31: the facts at this moment for a test-bench trade, the same ones an alert records (live/learn.py
        features: the stock, its options, the index, breadth, sector, world, VIX, news, order book, movers; plus the
        bigger picture: daily / weekly trend, results and events ahead). Cached per symbol, direction and minute."""
        k = (sym, direction, int(now.timestamp() // 60))
        hit = self._facts_cache.get(k)
        if hit is not None:
            return hit
        if len(self._facts_cache) > 4000:
            self._facts_cache.clear()
        m = self.metrics.get(sym)
        reg = self.regimes.get(sym) or self.regimes.get("NIFTY")
        ev = evidence(m, direction, self.metrics.get("NIFTY")) if m else []
        ctx = self._ctx_for(sym, m)
        try:
            ctx["mkt"] = self.market_ctx(sym)
        except Exception:
            ctx["mkt"] = {}
        a = {"sym": sym, "kind": "mover", "direction": direction, "severity": 0, "option": self._suggest(sym, direction)}
        f = features(a, m, ev, reg, minutes_since_open(now), ctx)
        try:
            f.update(self.bigger_picture(sym, direction, m, now).get("facts") or {})
        except Exception:
            pass
        v = self._vix() or {}
        dly = (self.daily.get(sym) or {}).get("htf") or {}
        f.update(vix=v.get("ltp"), atr_pct=dly.get("atr_pct"), spot=(m or {}).get("spot"), dow=now.weekday(),
                 in_play=int(sym in self.in_play))
        if self.cdl is not None:                     # which way the latest candle on each timeframe points
            try:
                f.update(self.cdl.facts(sym, direction))
            except Exception:
                pass
        if getattr(self, "events", None) is not None:   # 2.35: the event risk at that moment
            try:
                f.update(self.events.risk(sym, now).get("facts") or {})
            except Exception:
                pass
        try:                                         # 2.42: the newer readings, recorded for a later honest-label model
            f.update(self.forecast_facts(sym, direction, now))
        except Exception:
            pass
        try:                                         # 2.46: how many named strategies agree right now
            f.update(self.confluence_facts(sym, direction, now))
        except Exception:
            pass
        out = {x: y for x, y in f.items() if x not in ("kind", "severity", "direction") and y is not None}
        if self._own_thread():
            self._facts_cache[k] = out
        return out

    CONF_WINDOW_S = 900

    def note_confluence(self, sym, d, who, ts):
        """2.46: a named strategy (library / book / file setup) fired on `sym` in direction d (+1 / -1) at ts."""
        q = self.__dict__.setdefault("_conf", {}).setdefault(sym, [])
        q.append((float(ts), int(d), str(who)))
        cut = float(ts) - self.CONF_WINDOW_S
        while q and q[0][0] < cut:
            q.pop(0)

    def confluence_facts(self, sym, direction, now) -> dict:
        """2.46: how many different named strategies fired with / against this direction on `sym` in the last 15
        minutes (this signal's own setup included). Recorded with every bench signal; nothing decides on it."""
        sgn = 1 if direction == "up" else -1 if direction == "down" else 0
        if not sgn:
            return {}
        ts = now.timestamp()
        q = [x for x in (self.__dict__.get("_conf") or {}).get(sym, []) if ts - self.CONF_WINDOW_S <= x[0] <= ts + 1]
        return {"conf_al": len({w for _t, d, w in q if d == sgn}), "conf_against": len({w for _t, d, w in q if d == -sgn})}

    IND_WORDS = {"gap up": 1.0, "positive": 0.5, "neutral": 0.0, "negative": -0.5, "gap down": -1.0}

    def forecast_facts(self, sym, direction, now) -> dict:
        """2.42: what the candle forecast (2.41), the next-candle cascade (2.39), the India indication (2.40) and the data
        guard (2.34) said at this moment, aligned with the trade's direction (+ = with it). Only recorded with the signal
        (bench, alerts) for a later challenger to learn from: nothing here decides anything.
        fc5_al / fc15_al: the symbol's forming 5m / 15m candle forecast, strength signed (fc*_pakka: 1 at PAKKA);
        mfc*: the same for Nifty (the market); nc*_al / mnc*_al: the cascade's chance of green, -1..+1;
        ind_al: today's India indication word, -1..+1; dq_bad: 1 when the symbol's own price is suspect or stale."""
        sgn = 1 if direction == "up" else -1 if direction == "down" else 0
        out = {}
        ts = now.timestamp()
        nc = getattr(self, "nextc", None)
        if nc is not None and sgn:
            from .nextcandle import TF_MIN
            cast = getattr(nc, "_cast", None)
            for who, tag in ((sym, ""), ("NIFTY", "m")):
                if tag and sym == "NIFTY":
                    continue
                for tf in ("5m", "15m"):
                    n = tf[:-1]
                    c = cast.cur.get((who, tf)) if cast is not None else None
                    if c and c.get("stages") and c["start"] <= ts < c["start"] + TF_MIN[tf] * 60:
                        p = c["stages"][max(c["stages"])]
                        out[f"{tag}fc{n}_al"] = round(sgn * (1 if p["dir"] == "up" else -1) * float(p["strength"]) / 100, 3)
                        out[f"{tag}fc{n}_pakka"] = int(bool(p.get("pakka")))
                    k = nc.cur.get((who, tf))
                    if k and k.get("pred") and k["start"] <= ts < k["start"] + TF_MIN[tf] * 60:
                        out[f"{tag}nc{n}_al"] = round(sgn * (float(k["pred"]["p_green"]) - 50) / 50, 3)
        ind = getattr(self, "indication", None)
        lat = getattr(ind, "latest", None) if ind is not None else None
        if sgn and lat and lat.get("day") == now.date().isoformat():
            w = self.IND_WORDS.get(str(lat.get("word") or "").strip().lower())
            if w is not None:
                out["ind_al"] = sgn * w
        dg = getattr(self, "dguard", None)
        if dg is not None:
            try:
                out["dq_bad"] = int(bool(dg.symbol_problem(sym)))
            except Exception:
                pass
        fn = getattr(self, "_radar_today", None)    # 2.56: the Daily Radar's call for today (recorded only)
        if fn is not None:
            try:
                out.update(fn(now) or {})
            except Exception:
                pass
        return out

    def _radar_today(self, now) -> dict:
        """2.56: the Daily Radar (Bank Nifty big-move model) forecast for today, if it was made for today:
        radar_big = its chance of a big-range day (0-1), radar_flag = 1 when it flagged the day. Recorded with bench
        signals so the credibility check can show whether trades on flagged days do better; decides nothing."""
        c = getattr(self, "_radar_c", None)
        if c is None or time.time() - c[0] > 600:
            fc = {}
            try:
                f = Path(self.data_dir).parent / (self.cfg().get("output_dir") or "output") / "forecast_latest.json"
                if f.exists():
                    fc = json.loads(f.read_text())
            except Exception:
                fc = {}
            c = self._radar_c = (time.time(), fc)
        fc = c[1]
        if not fc or str(fc.get("for_date") or "")[:10] != now.date().isoformat() or fc.get("demo"):
            return {}
        try:
            return {"radar_big": round(float(fc["prob_big"]), 3), "radar_flag": int(bool(fc.get("flag")))}
        except Exception:
            return {}

    def _mover_sweep(self, now):
        """2.31: every few minutes the F&O stocks (and indices) moving most get an honest paper test on the bench in
        every style, with the move and against it (live/movers.py, rules/bench_movers.json): the yardstick every
        strategy has to beat. Test bench only: no alert, no paper account, no broker."""
        from . import movers
        c = movers.cfg()
        if self.bench is None or not self.metrics or not self._every("mover_sweep", float(c["every_min"]) * 60):
            return
        if not (str(c["start"]) <= now.strftime("%H:%M") <= str(c["end"])):
            return
        picks = movers.pick(self.metrics, self.daily, c)
        n = 0
        for p in picks:
            tag = "idx_" if p["is_index"] else ""
            what = "index" if p["is_index"] else "stock"
            n += self.bench_signal(p["sym"], p["direction"], now, "mover", tag + "with", f"Mover ({what}): with the move")
            if c.get("both_ways"):
                n += self.bench_signal(p["sym"], "down" if p["direction"] == "up" else "up", now, "mover", tag + "fade",
                                       f"Mover ({what}): against the move")
            if not p["is_index"] and len(self.in_play) < int(c["in_play_max"]):
                self.in_play.add(p["sym"])
        self.mover_last = {"ts": now.timestamp(), "at": now.strftime("%H:%M"), "picks": picks[:20], "opened": n,
                           "in_play": sorted(self.in_play)}

    def _vault_context(self, now):
        """2.31 data vault: the market around everything, every few minutes (breadth, sectors, day types, VIX, GIFT
        Nifty, world markets, index option facts), saved with the day's recording for backtests."""
        from . import vault
        if self.recorder is None or not self.metrics or not self._every("vault_ctx", float(vault.cfg()["context_every_min"]) * 60):
            return
        mk = self.market or {}
        idx = {}
        for s, m in self.metrics.items():
            if m.get("is_index"):
                o = m.get("opt") or {}
                idx[s] = {"spot": m.get("spot"), "chg_pct": m.get("chg_pct"), "vwap": m.get("vwap"), "pcr": o.get("pcr"),
                          "atm_iv": o.get("atm_iv"), "max_pain": o.get("max_pain"), "straddle": o.get("straddle"),
                          "regime": (self.regimes.get(s) or {}).get("code"), "gex": (self.gex.get(s) or {}).get("net_cr")}
        try:
            world = {t: {k: r.get(k) for k in ("last", "chg_pct", "name") if r.get(k) is not None}
                     for t, r in (getattr(self.world, "rows", None) or {}).items()}
            pressure = self.world.pressure()
        except Exception:
            world, pressure = {}, None
        self.recorder.context(int(now.timestamp()), "market", {
            "breadth": mk.get("breadth"), "sectors": [{"sector": x.get("sector"), "chg": x.get("chg")} for x in mk.get("sectors") or []],
            "indices": idx, "vix": self._vix(), "gift": self.gift.row if self.gift else None, "world": world,
            "pressure": pressure, "regimes": {s: r.get("code") for s, r in self.regimes.items() if r},
            "in_play": sorted(self.in_play), "movers": (self.mover_last or {}).get("picks"),
            "events": (self.events.risk("NIFTY", now).get("items") if getattr(self, "events", None) is not None else None)})

    def next_candle(self):
        """2.39: the Fortune chart's next-candle cascade (live/nextcandle.py), kept for the app's life."""
        if getattr(self, "nextc", None) is None:
            from .nextcandle import NextCandle
            self.nextc = NextCandle(self)
        return self.nextc

    def _nextcandle_loop(self, token):
        """2.39: every few seconds, predict the forming 5m / 15m / 1H / 1D candles from their closed small candles and
        grade the ones that finished (in its own thread: never slows the scanner)."""
        time.sleep(5)
        while self._run_token is token and not self.stop_evt.is_set():
            try:
                self.next_candle().tick()
            except Exception as e:
                if self._every("nextcandle_err", 600, clock_time=False):
                    self.log(f"Next-candle tracker: {e}")
            self.stop_evt.wait(max(2.0, 10.0 / max(1.0, float(getattr(self.clock, "speed", 1) or 1))))

    def _vault_loop(self, token):
        """2.31 data vault: a full option chain for every F&O stock every few minutes (rules/vault.json), spread over the
        interval and only with spare Upstox calls (it waits while the app's 30-minute budget is busy). Index chains are
        recorded by chain() whenever the scanner fetches them."""
        from . import vault
        from .upstox import RateLimiter
        time.sleep(30)
        while self._run_token is token and not self.stop_evt.is_set():
            c = vault.cfg()
            every = max(5.0, float(c["stock_chains_every_min"])) * 60
            t0 = time.time()
            now = self.clock.now()
            hm = now.strftime("%H:%M")
            if not is_practice(self.source) and str(c["start"]) <= hm <= str(c["end"]) and self.uni:
                stocks = [u.symbol for u in self._rank_stocks()]
                gap = every * 0.6 / max(1, len(stocks))
                done = waited = 0
                cap = RateLimiter.WINDOWS[-1][1] * float(c["max_upstox_share"])
                lim = getattr(self.rest, "limiter", None)
                for sym in stocks:
                    if self._run_token is not token or self.stop_evt.is_set():
                        return
                    while lim is not None and lim.used(1800) >= cap and self._run_token is token:
                        waited += 1
                        self.stop_evt.wait(5)
                    try:
                        self.chain(sym, max_age=60, keep=False)
                        done += 1
                    except PermissionError:
                        return
                    except Exception as e:
                        if self._every("vault_err", 600, clock_time=False):
                            self.log(f"Data vault: chain {sym} failed: {e}")
                    self.stop_evt.wait(gap)
                self.vault_last = {"at": now.strftime("%H:%M"), "stocks": done, "of": len(stocks), "waits": waited,
                                   "secs": round(time.time() - t0)}
            self.stop_evt.wait(max(10.0, every - (time.time() - t0)))

    def vault_view(self) -> dict:
        from . import vault
        out = vault.view(self)
        out["bench"] = self.bench.status() if self.bench is not None else None
        out["movers"] = self.mover_last
        out["candles"] = self.cdl.status() if self.cdl is not None else None
        out["quality"] = self.dguard.view() if self.dguard is not None else None
        try:                                             # 3.96: the packed ticks and their copy in the private bucket
            from lab import cloudcopy
            out["cloud"] = cloudcopy.view(self.data_dir)
        except Exception as e:
            out["cloud"] = {"error": type(e).__name__}
        return out

    def _save_bars(self, tail_s: float | None = None):
        """2.31: today's 1-minute candles of every index and stock into the day's recording (the candle scanner joins
        them to the next day's, and they are backtest data)."""
        if self.recorder is None or self.state is None:
            return
        with self.state.lock:                                # 2.96: only the quick copy under the price lock
            raw = {s: tuple(b.bars) for s, b in list(self.state.bars.items()) if b.bars}
        # 3.96: not the minute that is still running: after a restart it would be taken for a whole one
        cur = int(self.clock.ts() // 60) * 60 if getattr(self, "trading_open", False) and not is_practice(self.source) else 1e18
        snap = {s: [list(x) for x in rows if x[0] < cur] for s, rows in raw.items()}
        if snap and tail_s:
            self.recorder.bars_tail(snap, int((self.clock.ts() - tail_s) // 60) * 60)
        elif snap:
            self.recorder.bars(snap)

    def _speed_every(self) -> float:
        try:
            from .speedguard import cfg as _sgc
            return float(_sgc().get("check_every_s") or 30)
        except Exception:
            return 30.0

    def _speed_check(self, now):
        """3.13: the speed guard's look (Telegram through the health monitor; never for a sim / replay); the day's
        numbers saved every 10 minutes (real market only)."""
        hm = getattr(self, "health", None)
        notify = None if is_practice(self.source) or hm is None else (lambda k, txt: hm.notify(k, txt, every_min=0))
        self.speed.check(now, notify)
        if not is_practice(self.source) and self._every("speed_save", 600, clock_time=False):
            try:
                self.speed.save(self.data_dir)
            except Exception as e:
                self.log(f"Saving the speed numbers failed: {e}")

    def _fp_every(self) -> float:
        try:
            from .footprint import cfg as _fpc
            return float(_fpc()["save_every_s"])
        except Exception:
            return 600.0

    def _save_fp_bg(self, prune: bool = False):
        """3.12: the footprint's day so far to data/footprint/<day>.npz in its own thread (one at a time); a sim / replay
        never saves (its trades are not the market's)."""
        th = getattr(self, "_fp_th", None)
        if getattr(self, "fp", None) is None or is_practice(self.source) or (th is not None and th.is_alive()):
            return

        def go():
            t0 = time.time()
            try:
                self.fp.save(self.data_dir)
                if prune:
                    from .footprint import prune as _prune
                    _prune(self.data_dir)
            except Exception as e:
                self.log(f"Saving the footprint failed: {e}")
            self.status["fp_save_ms"] = round((time.time() - t0) * 1000)
        self._fp_th = threading.Thread(target=go, daemon=True, name="footprint-save")
        self._fp_th.start()

    def _save_bars_bg(self, tail_s: float | None = None):
        """2.96: the 30-minute save of the day's candles in its own thread, never inside the analysis pass; one at a time."""
        th = getattr(self, "_bars_th", None)
        if th is not None and th.is_alive():
            return

        def go():
            t0 = time.time()
            for i in range(3):                           # 2.99: a reader holding the recording ("database is locked"
                try:                                     # at 15:08 on 23 Nov, during the restart's gap fill): try again
                    self._save_bars(tail_s) if tail_s else self._save_bars()
                    break
                except Exception as e:
                    if "locked" in str(e).lower() and i < 2 and not self.stop_evt.wait(10):
                        continue
                    self.log(f"Saving 1-minute candles failed: {e}")
                    break
            self.status["bars_save_ms"] = round((time.time() - t0) * 1000)
        self._bars_th = threading.Thread(target=go, daemon=True, name="save-bars")
        self._bars_th.start()

    def candles_now(self, sym) -> dict:
        if self.cdl is None or not self.running:
            return {"sym": sym, "rows": [], "note": "Starts with the live scanner."}
        return self.cdl.now_view(sym)

    def _data_hold(self, a) -> bool:
        """2.33: hold a price-based alert while its symbol's own price is suspect (a jump being checked, a crossed
        quote) or stale (live/dataguard.py). News and other information alerts are never held."""
        if self.dguard is None or registry.get(a.get("kind") or "").get("family") == "info":
            return False
        try:
            return self.dguard.hold(a)
        except Exception:
            return False

    def bench_signal(self, sym, direction, now, kind, variant, name):
        """A signal that is only paper-tested on the bench (Lab library / book rules live): no alert, no paper account."""
        if self.bench is None:
            return 0
        if self.dguard is not None and self.dguard.symbol_problem(sym):
            return 0
        a = {"sym": sym, "kind": kind, "direction": direction, "option": self._suggest(sym, direction), "data": {}}
        return self._bench_add(a, now, name=name, variant=variant)

    def pattern_quality(self, a, variant, ctx, why=False):
        """2.93: a candle pattern's quality 0-100 from the pattern learner (lab/pattern_learn.py; shadow: only recorded
        on its test-bench record and shown, never used to alert or trade). None until the learner has run."""
        pl = getattr(self, "_pq_live", None)
        if pl is None:
            from lab import pattern_learn as PL
            pl = self._pq_live = PL.Live(self.data_dir)
        return pl.score(a.get("kind"), variant, a.get("direction"), ctx, why=why)

    def pack_signal(self, sym, direction, now, r):
        """2.69: a strategy-file signal for the paper accounts that take strategy files (rules/paper_books.json "pack"),
        e.g. the Ghanshyam account on Nifty and Bank Nifty. No alert, no main account. Paper only."""
        bs = getattr(self, "books", None)
        if bs is None or not self.paper or not getattr(bs, "has_pack", lambda: False)():
            return {}
        if self.dguard is not None and self.dguard.symbol_problem(sym):
            return {}
        a = {"sym": sym, "kind": "pack", "direction": direction, "severity": 2, "title": str(r.get("_name") or "")[:200],
             "option": self._suggest(sym, direction), "data": {}}
        try:
            u = self.uni.underlyings.get(sym) if self.uni else None
            a["und_key"] = getattr(u, "key", None)
        except Exception:
            pass
        return bs.offer_pack(a, self.state, now, r)

    def _coin_tick(self, now):
        """2.77: the strict test's yardstick. Every few minutes of market time (rules/strict.json) a coin picks a
        symbol whose at-the-money option is streaming and a direction; the test bench trades it in every style under
        source "<feed>#coin". Never an alert, never a paper account, never in the bench's own results."""
        from . import strict as ST
        c = ST.cfg()
        hm = now.strftime("%H:%M")
        if not (str(c["coin_start"]) <= hm < str(c["coin_end"])) or not self.uni or self.state is None:
            return
        if not self._every("coin_flip", float(c["coin_every_min"]) * 60):
            return
        day = now.date().isoformat()
        if self._coin_rng is None or self._coin_rng[0] != day:
            import random
            self._coin_rng = (day, random.Random(f"coin|{self.source}|{day}"))
        rng = self._coin_rng[1]
        syms = sorted(s for s in self.uni.underlyings if s in self.metrics)
        for _ in range(5):                           # a symbol whose option has a live price
            if not syms:
                return
            sym, d = rng.choice(syms), rng.choice(("up", "down"))
            opt = self._suggest(sym, d)
            if opt:
                u = self.uni.underlyings[sym]
                a = {"sym": sym, "kind": ST.COIN, "direction": d, "severity": 0, "title": "Coin flip (yardstick)",
                     "option": opt, "und_key": u.key, "data": {}}
                self.coin.add(a, self, now, self.paper.cfg if self.paper else {})
                return

    def _bench_add(self, a, now, **kw):
        """2.58: every test-bench signal (alerts, ideas on trial, Lab rules) is also offered to the "Multiverse pick" paper
        account, which takes it when it matches one of the multiverse's live picks (lab/multiverse.py). The bench itself
        is called exactly as before."""
        out = self.bench.add(a, self, now, self.paper.cfg if self.paper else {}, **kw)
        bs = getattr(self, "books", None)
        if bs is not None and getattr(bs, "has_multiverse", lambda: False)() and a.get("direction") in ("up", "down"):
            try:
                from lab.multiverse import _facts_of
                ad = a.get("data") or {}
                tag = {"sev": a.get("severity"), "score": ad.get("score"), "conv": ad.get("conviction"), "focus": ad.get("focus")}
                facts = _facts_of(self.signal_facts(a["sym"], a["direction"], now),
                                  {k: v for k, v in tag.items() if v is not None}, a)
                try:                                 # 3.35: the Fusion Lab's fact families, made the same way as in the Lab
                    from lab import fusionlab as _fl
                    from .moments import live_facts as _mlf
                    facts.update(_fl.metric_facts(self.metrics, a["sym"], a["direction"]))
                    facts.update(_fl.alert_facts(ad))
                    facts.update(_mlf(self, a["sym"], a["direction"], now))
                    with self.state.lock:            # 3.36: transcript votes from today's 1-minute bars (as in the Lab)
                        _b = self.state.bars.get(a["sym"])
                        _rows = [list(x) for x in tuple(_b.bars)] if _b and _b.bars else []
                    _prv = ((getattr(self, "daily", None) or {}).get(a["sym"]) or {}).get("prev")
                    facts.update(_fl.vote_facts(_rows, a["direction"], now.timestamp(), _prv))
                except Exception:
                    pass
                bs.offer_multiverse(a, self.state, now, facts,
                                    lambda strike, a=a: self._suggest(a["sym"], a["direction"], None if strike == "atm" else strike))
            except Exception as e:
                if self._every("mv_offer_err", 600, clock_time=False):
                    self.log(f"Multiverse pick account skipped a signal: {e}")
        return out

    def factory_live_record(self) -> list:
        """Paper results of Strategy Lab rules, for demotion: [{'rule', 'net'}]."""
        out = []
        for t in self.store.trades(source="upstox", limit=5000):
            if t["kind"] == "factory" and t["status"] == "closed":
                rid = t["mode"][8:] if str(t.get("mode") or "").startswith("factory:") else None
                if not rid and t.get("alert_id"):
                    a = self.store.alert(t["alert_id"])
                    rid = (((a or {}).get("data") or {}).get("factory") or {}).get("id")
                if rid:
                    out.append({"rule": rid, "net": t["net"]})
        return out

    def find_option(self, key: str):
        """(underlying, Option) for an option instrument key, from the loaded universe."""
        for u in (self.uni.underlyings.values() if self.uni else []):
            for exp, ch in u.chains.items():
                for k, sides in ch.items():
                    for side, o in sides.items():
                        if o.key == key:
                            return u, o
        return None, None

    def _hold_stream(self, key):
        """Swap out one unprotected strike when an open paper option needs a slot."""
        from lab.market_limits import MODES
        with self._option_lock():
            if key in self.opt_subs:
                return True
            cap = MODES["option_greeks"]
            if getattr(self, "source", None) == "upstox":
                cap = min(cap, int(self.cfg()["live"]["option_budget"]))
            if len(self.opt_subs) >= cap:
                protected = self._kept_option_keys()
                for service in (self.desk, self.expiry):
                    if service:
                        protected.update(service.needed_keys())
                free = self.opt_subs - protected
                if not free:
                    self.log("Option stream at capacity. All slots are protected.")
                    return False
                # Prefer a key already covered by a Dhan subscription.
                victim = min(free & set(getattr(self, "opt_dhan", ())) or free)
                self.feed.unsubscribe([victim])
                self.opt_subs.remove(victim)
            self.feed.subscribe([key], "option_greeks")
            self.opt_subs.add(key)
            return True

    def ensure_live(self, key: str):
        """Start streaming an option that is outside the scanned strikes (seeded with a REST quote first)."""
        if key in self.opt_subs or (self.state.get(key) and self.state.get(key).ltp and key in self.pinned):
            return
        with self._option_lock():
            self.pinned.add(key)
        try:
            self._seed(self.rest.quotes([key]))
        except Exception as e:
            self.log(f"Quote for {key} failed: {e}")
        try:
            self._hold_stream(key)
        except Exception as e:
            self.log(f"Subscribe {key} failed: {e}")

    def _keep_live(self, key: str, und_key: str | None = None):
        """2.48: a new paper trade's option streams from the first second (before, it waited for the next strike-window
        refresh, so an open trade's price could lag). Kept while the trade is open (the window adds open trades)."""
        if not key or key in self.opt_subs or not self.feed:
            return
        self._hold_stream(key)
        self._seed_later([key], "paper")                     # 2.72: in the background (the trade's own price is live)

    def _log_decisions(self, a, now, main_why, book_why):
        """3.81 (Mandeep, 18 Dec 2026: replay vs live - 30% of the trades one side took and the other did not had no
        recorded reason): every paper account's answer to a directional alert with an option - "taken" or the reason it
        said no - one row per account in live.db's decisions table (rules/decision_log.json). Record only. A replay keeps
        its own in its own folder's live.db, so live and replay answers can be compared alert by alert. Rows older than
        keep_days are dropped once a day."""
        c = decision_log_cfg()
        if not c.get("on") or a.get("direction") not in ("up", "down") or not a.get("option") or not a.get("id"):
            return
        rows = []
        if main_why is not None:
            rows.append(("main", main_why))
        rows += [(bid, why) for bid, why in (book_why or {}).items()]
        self.store.add_decisions(a, rows)
        day = now.date().isoformat()
        if getattr(self, "_decisions_pruned", None) != day:
            self._decisions_pruned = day
            keep = max(1, int(c.get("keep_days") or 30))
            self.store.prune_decisions((now.date() - dt.timedelta(days=keep)).isoformat())

    def _alert_stream(self, a, now, lc):
        """3.79: a directional alert with an option idea keeps that option streaming for keep_min minutes
        (rules/alert_stream.json). The option's quote in the state may be a REST seed or a stale price - _suggest
        returns any option with an ltp, not only a live one (17 Dec: the VBL options were not streaming, its 420 CE
        frozen at 7.65 for 30 min while the stock went 418 -> 438) - so this SUBSCRIBES the option and seeds it in
        the background, which is what makes its price live from the first second of the alert. It is held for
        keep_min minutes, then the next strike-window recenter drops it - unless a paper trade holds it, in which
        case the paper account keeps it live on its own. Two bullets: at most max_extra alert options stream at once,
        and the cap is inside the Upstox option budget (over the cap / over the budget: the option waits, it is never
        force-added past the limit). A background seed - never a pin (a pinned key would stay live all session and the
        alert options would grow toward the option limit), never a synchronous REST quote (that would block the alert
        path and spend the REST budget on every alert). The old alert is NOT re-offered to a paper account when its
        quote arrives: offers fire only on a new alert (self.cool dedupes), this only keeps a price live. Shadow: the
        whole thing is off when the rules file is missing / broken, and sessions before valid_from replay as traded."""
        c = alert_stream_cfg()
        if not c.get("on") or now.date().isoformat() < str(c.get("valid_from") or "9999-12-31"):
            return
        if a.get("direction") not in ("up", "down"):
            return
        key = (a.get("option") or {}).get("key")
        if not key:
            return
        hold = now.timestamp() + int(float(c.get("keep_min") or 15)) * 60
        stream = {k: e for k, e in (getattr(self, "_alert_stream_holds", None) or {}).items() if e > now.timestamp()}
        self._alert_stream_holds = stream
        if key in self.opt_subs or (key in (getattr(self, "opt_dhan", None) or ())
                                    and getattr(self.feed, "dhan_healthy", lambda: False)()):
            stream[key] = hold                                # already streaming (3.85: or Dhan streams it): keep it
            return
        if len(stream) >= int(c.get("max_extra") or 12):
            return                                             # 3.79: at most max_extra alert options kept at once
        from lab.market_limits import MODES
        with self._option_lock():
            if len(self.opt_subs) + 1 > min(int((lc or {}).get("option_budget") or 1900), MODES["option_greeks"]):
                return
            if self.feed:
                self.feed.subscribe([key], "option_greeks")
                self.opt_subs.add(key)
                self._seed_later([key], "alert")
            stream[key] = hold

    def _alert_stream_want(self) -> set:
        """3.79: the alert-stream options that are still in their keep window (live/engine.py _recenter keeps them;
        the ones whose keep-time is over are pruned - the recenter's drop line un-subscribes them, a paper trade's
        option is not pruned this way, it stays live on its own until the trade closes)."""
        holds = getattr(self, "_alert_stream_holds", None) or {}
        if not holds:
            return set()
        now_ts = self.clock.ts()
        still = {k: e for k, e in holds.items() if e > now_ts}
        for k in list(holds):
            if k not in still:
                del holds[k]
        return set(still)

    def _kept_option_keys(self) -> set:
        """The options that always keep a live price regardless of the strike window: the open paper trades (main
        account and the extra accounts), the options you traded by hand, and (3.79) the alert options still inside
        their keep window. Everything else is dropped by the recenter's `opt_subs - want` line."""
        out = set()
        if self.paper and not isinstance(self.paper, PaperSettings):
            out |= {t["opt_key"] for t in self.paper.open_trades()}
        if getattr(self, "books", None) is not None:
            out |= self.books.open_keys()
        out |= self.pinned
        out |= self._alert_stream_want()
        return out

    def paper_open(self, key: str, direction: int, lots: int = 1) -> dict:
        """Paper Buy/Sell of one option from the option chain or the chart. Paper only: nothing reaches a broker."""
        if not self.running or not self.paper:
            raise ValueError("The live scanner is not running (it starts by itself before every NSE session).")
        if isinstance(self.paper, PaperSettings):
            raise ValueError("Only automatic paper entries in A, F and GPT are enabled.")
        u, o = self.find_option(key)
        if not o:
            raise ValueError("Option not found in today's contracts.")
        self.ensure_live(key)
        opt = {"key": o.key, "label": f"{u.symbol} {o.strike:g} {o.kind} {o.expiry:%d %b}", "side": o.kind, "lot": o.lot}
        und_key = u.key if self.state.get(u.key) and self.state.get(u.key).ltp else u.fut_key
        return self.paper.open_manual(self.state, self.clock.now(), sym=u.symbol, opt=opt, direction=1 if direction > 0 else -1,
                                      lots=lots, und_key=und_key)

    def paper_quick(self, sym: str, side: str) -> dict:
        """Chart buttons: Buy = at-the-money call, Sell = at-the-money put (both bought), nearest expiry."""
        o = self._suggest(sym, "up" if side == "buy" else "down")
        if not o:
            raise ValueError(f"No live at-the-money option for {sym} right now.")
        return {**self.paper_open(o["key"], 1, 1), "label": o["label"]}

    def underlying_view(self, sym: str) -> dict:
        m = self.metrics.get(sym) if self.metrics else None
        return {"spot": m.get("spot"), "chg_pct": m.get("chg_pct")} if m else {}

    def _ctx_for(self, sym, m):
        v = (m or {}).get("vol") or {}
        return {"iv_hv": v.get("iv_hv"), "iv_pct": v.get("iv_pct") if v.get("iv_pct") is not None else v.get("vix_pct"),
                "gex": self.gex.get(sym),
                "regime": (self.regimes.get(sym) or self.regimes.get("NIFTY") or {}).get("label"), "now": self.clock.now()}

    def _start_depth(self):
        """Dhan 200-level order book for Nifty and Bank Nifty futures (needs Dhan keys with the Pro data plan).
        Optional: any problem here only logs; the scanner never depends on it."""
        if is_practice(self.source) or self.depth:
            return
        lab = self.cfg().get("lab") or {}
        if not (lab.get("dhan_client_id") and lab.get("dhan_token")) or lab.get("dhan_depth") is False:
            return
        try:
            from .dhandepth import DepthFeed, futures_ids
            ids = futures_ids(self.data_dir)
            if not ids:
                self.log("Order book (Dhan): index futures not found in Dhan's scrip master")
                return
            self.depth = DepthFeed(lab["dhan_client_id"], lab["dhan_token"], ids, self.data_dir, self.log)
            self.depth._tape = getattr(self, "_tape", None)
            self.depth.start()
            self.log(f"Order book (Dhan 200-level): {', '.join(ids)} futures")
        except Exception as e:
            self.depth = None
            self.log(f"Order book (Dhan) not started: {e}")
        self._start_book(lab)
        if not self.dhan_intel:
            try:
                from lab.dhan import Dhan
                from .dhanintel import DhanIntel
                self.dhan_intel = DhanIntel(Dhan(lab["dhan_client_id"], lab["dhan_token"], per_sec=2.0), self.data_dir, self.log)
                threading.Thread(target=self._movers_loop, args=(self.dhan_intel,), daemon=True, name="dhan-movers").start()
                self.log("Dhan news headlines and market movers: on")
            except Exception as e:
                self.dhan_intel = None
                self.log(f"Dhan news / movers not started: {e}")

    def _start_book(self, lab: dict):
        """3.86: the rest of Dhan's depth (rules/depth.json): 3 more 200-level sockets that follow the newest alerts'
        stocks and one 20-level socket of up to 50 books (in-play, nazar, recent alerts). Record only."""
        if is_practice(self.source) or self.book is not None:
            return
        try:
            from . import book as _bk
            c = _bk.cfg()
            if not c.get("on") or not lab.get("dhan_client_id"):
                return
            from lab.dhan_token import latest
            self.book = _bk.OrderBook(lab["dhan_client_id"], latest, self.data_dir, self.log)
            self.book._tape = getattr(self, "_tape", None)
            self.book.start()
            self.log(f"Order book (Dhan): {len(self.book.slots)} more 200-level sockets follow the alerts' stocks, "
                     f"one 20-level socket for up to {c.get('d20_max')} stocks (record only)")
        except Exception as e:
            self.book = None
            self.log(f"Order book (Dhan, 3.86) not started: {e}")

    def _stop_book(self):
        if self.book is not None:
            try:
                self.book.stop()
            except Exception:
                pass
            self.book = None

    def _book_list(self, now):
        """3.86: the 20-level list: in-play, nazar and the stocks alerted in the last recent_min (Dhan ids)."""
        from . import book as _bk
        from .dhanmain import dhan_id
        c = _bk.cfg()
        syms: list = []
        def add(x):
            if x and x not in syms:
                syms.append(x)
        for x in sorted((getattr(self, "inplay", None) or {}).items(), key=lambda kv: kv[1]):
            add(x[0])
        cut = now.timestamp() - float(c["recent_min"]) * 60
        for a in reversed(list(self.alerts_mem)):
            if a.get("ts", 0) >= cut and a.get("direction") in ("up", "down"):
                add(a.get("sym"))
        try:                                             # 4.01: by the stock's name (its list key, "stock:X", never matched)
            for x in list(((getattr(self, "nazar", None).state or {}).get("items") or {}).values()) if getattr(self, "nazar", None) else []:
                add(x.get("sym"))
        except Exception:
            pass
        ex_tok = getattr(self.uni, "ex_tok", None) or {}
        insts = {}
        for sym in syms:
            u = self.uni.underlyings.get(sym) if self.uni else None
            if u is None or u.is_index:
                continue
            d = dhan_id(u.key, ex_tok, {})
            if d:
                insts[sym] = (d[0], d[1])
            if len(insts) >= int(c["d20_max"]):
                break
        self.book.set_list(insts, now.timestamp())

    def _book_alert(self, a, now):
        """3.86: a directional alert keeps its stock's book at that moment, and the stock gets a 200-level slot."""
        sym = a.get("sym")
        u = self.uni.underlyings.get(sym) if self.uni else None
        if u is None or u.is_index or a.get("direction") not in ("up", "down"):
            return
        f = self.book.fact(sym)
        if f:
            a["data"]["book"] = f
        from .dhanmain import dhan_id
        d = dhan_id(u.key, getattr(self.uni, "ex_tok", None) or {}, {})
        if d:
            self.book.want(sym, d[0], d[1], now.timestamp())

    def _start_dhanfeed(self, lab: dict):
        """3.83: Dhan's Live Market Feed for the options Upstox can't stream, in shadow (rules/dhan_feed.json): one
        connection, recorded to data/dhanfeed/<day>/, read by nothing that alerts or trades. Real market only."""
        if is_practice(self.source) or self.dhanfeed is not None:
            return
        if getattr(self.feed, "dhan", None) is not None:
            return                                       # 3.85: Dhan is the main feed - the shadow's comparison is in it
        try:
            from . import dhanfeed as _df
            c = _df.cfg()
            if not c.get("on") or not lab.get("dhan_client_id"):
                return
            self.dhanfeed = _df.DhanOptionFeed(self, lab["dhan_client_id"], self.data_dir, self.log)
            self.dhanfeed.start()
            self.log(f"Dhan options feed (shadow, record only): {c.get('mode')} mode, stocks +-{c.get('stock_strikes')}, "
                     f"indices +-{c.get('index_strikes')} strikes, at most {c.get('max_instruments')} options")
        except Exception as e:
            self.dhanfeed = None
            self.log(f"Dhan options feed (shadow) not started: {e}")

    def _start_dhanchain(self, lab: dict):
        """3.87: Dhan's option chain, one underlying every ~3 s, puts greeks / IV on the options only Dhan streams
        (rules/dhan_chain.json). Real market only, while Dhan is the main feed (3.85)."""
        if is_practice(self.source) or self.dhanchain is not None or getattr(self.feed, "dhan", None) is None:
            return
        try:
            from . import dhanchain as _dc
            c = _dc.cfg()
            if not c.get("on") or not lab.get("dhan_client_id"):
                return
            from lab.dhan import Dhan
            from lab.dhan_token import latest
            from .feeds import dhan_cfg
            cl = Dhan(lab["dhan_client_id"], latest() or lab.get("dhan_token"), per_sec=1.0 / float(c.get("gap_s") or 14.0))
            cl.tries = 2
            self.dhanchain = _dc.DhanChains(self, cl, self.log, index_map=dhan_cfg().get("index_map"))
            self.dhanchain.start()
            self.log("Dhan option chains: greeks and IV for the options only Dhan streams (at most 9 chains in 2 minutes; Dhan refuses the eleventh)")
        except Exception as e:
            self.dhanchain = None
            self.log(f"Dhan option chains (3.87) not started: {e}")

    def _start_dhan_extra(self, lab: dict):
        """3.89: the rest of Dhan's Data APIs (rules/dhan_extra.json): the closing auction recorded, Dhan's technical
        values and company info recorded, and a first quote for the options only Dhan streams. Real market only; kept
        running after the close (the auction is 15:30-15:40, company info after 15:45), stopped with the app."""
        if is_practice(self.source) or not lab.get("dhan_client_id"):
            return
        try:
            from lab.dhan import Dhan
            from lab.dhan_token import latest
            from . import dhanrecord as _dr
            c = _dr.cfg()
            tok = latest() or lab.get("dhan_token")
            if self.dhanrec is None and any((c.get(k) or {}).get("on") for k in ("technical", "company", "quote_seed")):
                q = Dhan(lab["dhan_client_id"], tok, per_sec=1.0 / max(1.0, float((c.get("quote_seed") or {}).get("gap_s") or 1.1)))
                q.tries = 2
                bg = Dhan(lab["dhan_client_id"], tok, per_sec=2.0)
                bg.background, bg.tries = True, 2
                self.dhanrec = _dr.DhanRecord(self, q, self.data_dir, self.log, bg_client=bg)
                self.dhanrec.start()
            if self.dhancas is None and (c.get("cas") or {}).get("on"):
                from . import dhancas as _dcas
                self.dhancas = _dcas.CASRecorder(lab["dhan_client_id"], latest, self.data_dir, self._cas_items,
                                                 lambda: _dr.cfg().get("cas") or {}, self.log)
                self.dhancas.start()
            self.log("Dhan: closing auction recorder, technical / company records and first quotes for Dhan-only options on")
        except Exception as e:
            self.log(f"Dhan extras (3.89) not started: {e}")
        try:                                             # 4.04: its own try: a fault here stops nothing above
            from lab.dhan import Dhan
            from lab.dhan_token import latest
            from . import nextexp as _ne
            if self.nextexp is None and _ne.cfg()["on"]:
                cl = Dhan(lab["dhan_client_id"], latest() or lab.get("dhan_token"), per_sec=1.0)
                cl.background, cl.tries = True, 1
                self.nextexp = _ne.NextExpiry(self, cl, self.data_dir, self.log)
                self.nextexp.start()
        except Exception as e:
            self.log(f"Next expiry recorder (4.04) not started: {e}")

    def _cas_items(self) -> dict:
        """3.89: what the closing auction recorder watches: every F&O stock (cash id) and the indices (Dhan ids)."""
        from .feeds import dhan_cfg
        imap = dhan_cfg().get("index_map") or {}
        ex = getattr(self.uni, "ex_tok", None) or {}
        out = {}
        for sym, u in (self.uni.underlyings.items() if self.uni else []):
            if u.is_index and imap.get(u.key):
                out[("IDX_I", int(imap[u.key]))] = sym
            elif not u.is_index and str(ex.get(u.key) or "").isdigit():
                out[("NSE_EQ", int(ex[u.key]))] = sym
        return out

    def _stop_dhan_workers(self):
        """3.95: every Dhan worker of the last run is stopped before a new run starts. Until 3.94 the auction, technical /
        company, first-quote and movers workers of yesterday kept running next to today's when the app stayed open
        overnight (23 Dec 2026: two of each from 09:00, three after the 09:35 restart), and together they passed Dhan's
        limit. Safe on the very first call, when nothing exists yet."""
        for name in ("depth", "book", "dhanfeed", "dhanchain"):
            x = getattr(self, name, None)
            if x is not None:
                try:
                    x.stop()
                except Exception:
                    pass
                setattr(self, name, None)
        self._stop_dhan_extra()
        intel = getattr(self, "dhan_intel", None)
        if intel is not None and getattr(intel, "stop_ev", None) is not None:
            intel.stop_ev.set()

    def _stop_dhan_extra(self):
        for name in ("dhanrec", "dhancas", "nextexp"):
            x = getattr(self, name, None)
            if x is not None:
                try:
                    x.stop()
                except Exception:
                    pass
                setattr(self, name, None)

    def _stop_dhanfeed(self):
        if self.dhanfeed is not None:
            try:
                self.dhanfeed.stop()
            except Exception:
                pass
            self.dhanfeed = None

    def _movers_loop(self, intel):
        """Market movers every minute in market hours (stock options / futures OI and volume, F&O stock price).
        3.95: the loop belongs to one DhanIntel; a new start replaces it and this one ends."""
        while self.dhan_intel is intel and not intel.stop_ev.is_set():
            now = dt.datetime.now(IST)
            if now.weekday() < 5 and dt.time(9, 15) <= now.time() <= dt.time(15, 30) and self.running:
                try:
                    exp = None
                    for u in (self.uni.stocks if self.uni else []):
                        exp = u.near_expiry(now.date())
                        if exp:
                            break
                    intel.refresh_movers(exp)
                except PermissionError as e:
                    self.log(f"Dhan movers: {e}")
                    intel.stop_ev.wait(1800)
                except Exception as e:
                    if self._every("movers_err", 600, clock_time=False):
                        self.log(f"Dhan movers failed: {e}")
            intel.stop_ev.wait(60)

    def _own_thread(self) -> bool:
        """3.96: is this the analysis loop? Only the loop keeps what it shares (the market context, a signal's facts), so what
        an alert sees never depends on when a side thread happened to look, and a replay gives the same answer every time."""
        return self.thread is None or threading.current_thread() is self.thread

    def market_ctx(self, sym) -> dict:
        """Everything outside the stock itself that an alert's strength may depend on: the index, breadth, its sector,
        global markets, VIX and fresh news. Used as model features (cached ~10 s)."""
        now = time.time()
        ctx = self._mctx
        if now - self._mctx_at > 10:
            mk = self.market or {}
            secs = {x["sector"]: x["chg"] for x in (mk.get("sectors") or [])}
            try:
                gp = (self.world.pressure() or {}).get("implied_pct")
            except Exception:
                gp = None
            v = self._vix() or {}
            ctx = {"nifty": self.metrics.get("NIFTY") or {}, "bank": self.metrics.get("BANKNIFTY") or {},
                   "breadth": mk.get("breadth") or {}, "sectors": secs, "global": gp, "vix_chg": v.get("chg_pct"),
                   "depth": self.feed.index_depth() if getattr(self, "_session_worker", False)      # 3.98: from the recording
                   else {k: self.depth.view(k) for k in self.depth.ids} if self.depth else {}}
            if self._own_thread():                       # 3.96: the next-candle thread moved the 10 seconds at random moments
                self._mctx_at, self._mctx = now, ctx
        c = dict(ctx)
        c["sector_chg"] = c["sectors"].get(self.context.sector_of(sym)) if self.context else None
        news = [n for n in (self.news.items if self.news else []) if sym in n.get("syms", []) and n.get("ts", 0) > now - 3600]
        c["news_n"] = len(news)
        if getattr(self, "_session_worker", False):      # 3.98
            from .dhanintel import rank_in
            mv = self.feed.movers
            c["mover"] = rank_in(mv["lists"], mv["at"], sym) if mv else {}
        else:
            c["mover"] = self.dhan_intel.mover_rank(sym) if self.dhan_intel else {}
        c["news_tone"] = sum(n.get("tone") or 0 for n in news) / len(news) if news else 0.0
        return c

    def _trial(self, a, now, lc):
        """A bullet on trial ("shadow" in live/registry.py): recorded and graded only (live/trials.py). It never reaches
        the feed, Telegram, Focus, AI notes, stories, the scorecard, the conviction model or the paper account."""
        if self.trials is None or self._data_hold(a):
            return
        u = self.uni.underlyings.get(a["sym"]) if self.uni else None
        i = self.state.get(u.key) if u and self.state is not None else None
        und = (u.key if i and i.ltp else u.fut_key) if u else None
        a.update(day=now.date().isoformat(), source=self.source)
        cool = registry.get(a["kind"]).get("cooldown") or float(lc["cooldown_min"])
        self.trials.add(a, und, self.clock.ts(), float(cool))
        if self.bench is not None and a.get("direction") in ("up", "down"):     # ideas on trial get an honest paper trade too
            try:
                self._bench_add({**a, "option": self._suggest(a["sym"], a["direction"])}, now)
            except Exception as e:
                if self._every("bench_err", 600, clock_time=False):
                    self.log(f"Test bench skipped a trial: {e}")
        if a.get("kind") == "trend_rider":           # 2.85: its own paper account (rules/paper_books.json "rider")
            try:
                self._rider_offer(a, now)
            except Exception as e:
                if self._every("rider_paper_err", 600, clock_time=False):
                    self.log(f"Trend Rider paper account skipped a signal: {e}")
        if a.get("kind") == "early_breakout":        # 3.08: Pro v2 · Early (rules/paper_books.json "pro2_early")
            try:
                self._early_offer(a, now)
            except Exception as e:
                if self._every("early_paper_err", 600, clock_time=False):
                    self.log(f"Early breakout paper account skipped a signal: {e}")

    def _rider_offer(self, a, now):
        """2.85: a Trend Rider signal for the paper accounts with pick.rider. The stop is on the index / stock price the
        setup's 5-minute bars are built from (the spot key), so the trade follows that same price. Paper only."""
        bs = getattr(self, "books", None)
        if bs is None or not self.paper or not getattr(bs, "has_rider", lambda: False)():
            return {}
        if a.get("direction") not in ("up", "down"):
            return {}
        if self.dguard is not None and self.dguard.symbol_problem(a["sym"]):
            return {}
        u = self.uni.underlyings.get(a["sym"]) if self.uni else None
        i = self.state.get(u.key) if u and self.state is not None else None
        a2 = {**a, "option": self._suggest(a["sym"], a["direction"]), "is_index": bool(u and u.is_index),
              "und_key": u.key if i is not None and i.ltp else None}
        if getattr(bs, "has_chart", lambda: False)():
            a2["chart_named"] = self._chart_named(a["sym"], now)
        return bs.offer_rider(a2, self.state, now)

    def _seller_offer(self, a, now):
        """3.15: the expiry-day straddle sell for the accounts with pick.seller (live/books.py offer_seller). Paper only."""
        bs = getattr(self, "books", None)
        if bs is None or not self.paper or not getattr(bs, "has_seller", lambda: False)():
            return {}
        if self.dguard is not None and self.dguard.symbol_problem(a["sym"]):
            return {}
        u = self.uni.underlyings.get(a["sym"]) if self.uni else None
        i = self.state.get(u.key) if u and self.state is not None else None
        a2 = {**a, "is_index": bool(u and u.is_index), "und_key": (u.key if i is not None and i.ltp else u.fut_key) if u else None}
        try:
            r = bs.offer_seller(a2, self.state, now)
        except Exception as e:
            if self._every("seller_paper_err", 600, clock_time=False):
                self.log(f"Seller accounts skipped a signal: {e}")
            return {}
        if r:
            self.log(f"Seller engine {a['sym']}: " + "; ".join(f"{k}: {v}" for k, v in r.items()))
        return r

    def _router_offer(self, a, now):
        """3.16: the Day Router's play for the accounts with pick.router (live/books.py offer_router). Paper only."""
        bs = getattr(self, "books", None)
        if bs is None or not self.paper or not getattr(bs, "has_router", lambda: False)():
            return {}
        if self.dguard is not None and self.dguard.symbol_problem(a["sym"]):
            return {}
        u = self.uni.underlyings.get(a["sym"]) if self.uni else None
        i = self.state.get(u.key) if u and self.state is not None else None
        a2 = {**a, "is_index": bool(u and u.is_index), "und_key": (u.key if i is not None and i.ltp else u.fut_key) if u else None}
        try:
            r = bs.offer_router(a2, self.state, now)
        except Exception as e:
            if self._every("router_paper_err", 600, clock_time=False):
                self.log(f"Day Router accounts skipped a read: {e}")
            return {}
        if r:
            self.log(f"Day Router {a['sym']}: " + "; ".join(f"{k}: {v}" for k, v in r.items()))
        return r

    def _chart_named(self, sym, now) -> list:
        """3.08: the support / resistance known now for Pro v2's chart exit (lab/chart_exit.named_levels)."""
        try:
            from lab.chart_exit import named_levels
            return named_levels((self.daily or {}).get(sym), self.charts.five_min(sym, now.date()), now.timestamp(),
                                now.date().isoformat())
        except Exception:
            return []

    def _early_offer(self, a, now):
        """3.08: an early-breakout signal for the accounts with pick.early. Paper only."""
        bs = getattr(self, "books", None)
        if bs is None or not self.paper or not getattr(bs, "has_early", lambda: False)():
            return {}
        if a.get("direction") not in ("up", "down"):
            return {}
        if self.dguard is not None and self.dguard.symbol_problem(a["sym"]):
            return {}
        u = self.uni.underlyings.get(a["sym"]) if self.uni else None
        i = self.state.get(u.key) if u and self.state is not None else None
        a2 = {**a, "option": self._suggest(a["sym"], a["direction"]), "is_index": bool(u and u.is_index),
              "und_key": u.key if i is not None and i.ltp else None, "chart_named": self._chart_named(a["sym"], now)}
        return bs.offer_early(a2, self.state, now)

    def _ep(self, name: str, t0: float) -> float:
        """3.13: time one part of raising an alert (shown on the System page and checked by the speed guard)."""
        t = time.perf_counter()
        d = self.__dict__.setdefault("_emit_prof", {})
        x = d.get(name)
        dt_ = t - t0
        if x is None:
            d[name] = [dt_, 1, dt_]
        else:
            x[0] += dt_
            x[1] += 1
            if dt_ > x[2]:
                x[2] = dt_
        return t

    def _trial_timed(self, a, now, lc):
        """3.13: an idea on trial (recorded and graded only), timed for the speed guard."""
        detail.trace(self, a, now, "shadow")
        _t = time.perf_counter()
        try:
            return self._trial(a, now, lc)
        finally:
            self._ep("Trial alerts (Trend Rider, Pro, candles)", _t)

    def _emit(self, a, now, lc):
        if registry.is_shadow(a.get("kind")):
            return self._trial_timed(a, now, lc)
        _t = time.perf_counter()
        if self._data_hold(a):                       # 2.33: its own price is suspect or stale right now
            detail.trace(self, a, now, "data hold")
            return
        ts = now.timestamp()
        key = (a["sym"], a["kind"], None if a["kind"] in detectors.NO_DIRECTION_COOLDOWN else a["direction"])
        last = self.cool.get(key)
        cool = detectors.COOLDOWN.get(a["kind"], float(lc["cooldown_min"]))
        rid = ((a.get("data") or {}).get("factory") or {}).get("id")
        if last and ts - last[0] < cool * 60 and a["severity"] <= last[1]:
            if rid and len(last) > 2 and rid != last[2]:
                self._bench_only(a, rid, now)        # 2.68.1: another Lab rule, same side: still measured on the bench
            detail.trace(self, a, now, "cooldown")
            return
        detail.trace(self, a, now, "passed cooldown")
        self.cool[key] = (ts, a["severity"], rid)
        u = self.uni.underlyings.get(a["sym"]) if self.uni else None
        m = self.metrics.get(a["sym"])
        mins = minutes_since_open(now)
        a["is_index"] = bool(u and u.is_index)
        a["und_key"] = (u.key if self.state.get(u.key) and self.state.get(u.key).ltp else u.fut_key) if u else None
        a.update(ts=ts, day=now.date().isoformat(), source=self.source,
                 option=self._suggest(a["sym"], a["direction"], ((a.get("data") or {}).get("factory") or {}).get("strike")))
        # evidence, levels, structure, track record, score
        reg = self.regimes.get(a["sym"]) or self.regimes.get("NIFTY")
        ev = evidence(m, a["direction"], self.metrics.get("NIFTY")) if m else []
        ctx = self._ctx_for(a["sym"], m)
        st = self.stats.get((a["kind"], int(a["is_index"]))) or self.stats.get((a["kind"],))
        try:
            ctx["mkt"] = self.market_ctx(a["sym"])
        except Exception:
            ctx["mkt"] = {}
        feats = features(a, m, ev, reg, mins, ctx)
        _t = self._ep("Facts and evidence", _t)
        big = {}
        try:                                  # recorded with the alert; only a challenger model may use them (learn.py)
            big = self.bigger_picture(a["sym"], a["direction"], m, now)
            feats.update(big.pop("facts", {}))
        except Exception as e:
            if self._every("bigpic_err", 600, clock_time=False):
                self.log(f"Bigger-picture facts skipped: {e}")
        _t = self._ep("Bigger picture", _t)
        evr = None
        if getattr(self, "events", None) is not None:   # 2.35: event risk (information and warnings only)
            try:
                evr = self.events.risk(a["sym"], now)
                feats.update(evr.get("facts") or {})
            except Exception as e:
                evr = None
                if self._every("event_risk_err", 600, clock_time=False):
                    self.log(f"Event risk skipped: {e}")
        _t = self._ep("Event risk", _t)
        p = self.ranker.predict(feats) if self.ranker else None
        try:                                         # 3.64 shadow: the money challenger's chance, recorded only
            pmo = self.ranker.predict_money(feats) if self.ranker else None
        except Exception:
            pmo = None
        sc = signal_score(a["severity"], ev, st, regime_adjust((reg or {}).get("code"), a["kind"], a["direction"]), p)
        sev0 = a["severity"]                         # before any scorecard demotion (the shadow Focus judges it too)
        muted = None
        if st and a["direction"] in ("up", "down") and st.get("hit_rate") is not None and (
                (st.get("decided", 0) >= 20 and st["hit_rate"] < float(lc["mute_hit_rate"])) or
                (st.get("n", 0) >= 40 and (st.get("avg_o60") or 0) < -2.0)):
            muted = (f"Demoted: on the live scorecard this alert type worked {st['hit_rate']}% of {st['decided']} decided cases, "
                     f"option {st.get('avg_o60') or 0:+.1f}% after an hour on average.")
            a["severity"] = max(1, a["severity"] - 1)
        # focus: what deserves your eyes. Strong (act-now) directional alerts that are not demoted, at most one per
        # symbol per hour. Everything else is still recorded and graded, and shown under "All".
        conv = self.ranker.conviction(p) if self.ranker else None
        trusted = conv is not None
        focus = False
        strong_enough = (conv >= int(lc.get("focus_min_conviction") or 85) and a["severity"] >= 2) if trusted \
            else a["severity"] >= int(lc.get("focus_min_severity") or 3)
        if a["direction"] in ("up", "down") and not muted and strong_enough:
            lastf = self.focus_last.get(a["sym"])
            if not lastf or ts - lastf >= float(lc.get("focus_gap_min") or 60) * 60:
                focus = True
                self.focus_last[a["sym"]] = ts
        elif a["direction"] not in ("up", "down") and a["severity"] >= 3:
            focus = True                      # market-wide news / macro events
        fch = None
        if getattr(self, "focuslab", None) is not None:   # 2.37: challengers judge the same alert; saved with it, read by nothing else
            try:
                fch = self.focuslab.decide(a, sev0=sev0, muted=bool(muted), strong=bool(strong_enough), ts=ts, day=a["day"])
            except Exception as e:
                fch = None
                if self._every("focuslab_err", 600, clock_time=False):
                    self.log(f"Shadow Focus skipped: {e}")
        _t = self._ep("Score and Focus", _t)
        lv_setup = (a.get("data") or {}).get("setup_levels")
        tp_plan, tp_R, tp_s0 = None, None, None
        try:
            tp_plan, tp_R, tp_s0 = self.trade_plan(a, m, now)
        except Exception as e:
            self.log(f"Trade plan failed: {e}")
        a["data"] = {**(a.get("data") or {}), "evidence": ev,
                     "levels": lv_setup or (levels(m, a["direction"], self.state) if m else {}),
                     "structure": structure(a["direction"], m, ctx) if m else None,
                     "track": st, "score": sc, "model_p": round(p * 100) if p is not None else None, "muted": muted, "focus": focus,
                     **({"model_money_p": round(pmo * 100)} if pmo is not None else {}),
                     **({"focus_ch": fch} if fch else {}),
                     "conviction": conv, "regime": (reg or {}).get("label"),
                     "plan": tp_plan,
                     "plan_R": {k: round(float(v), 2) for k, v in (tp_R or {}).items()} or None,   # 2.56: risk per chart exit
                     "bigger": big or None,
                     "event_risk": {k: evr.get(k) for k in ("level", "line", "items", "warnings")} if evr and evr.get("items") else None,
                     "fits_small": bool(a.get("option") and (a["option"].get("cost_per_lot") or 1e9) <= float(lc.get("small_lot_max") or 10000)),
                     "context": {k: feats.get(k) for k in ("nifty_al", "sector_al", "global_al", "breadth_al", "news_n", "news_al")}}
        _t = self._ep("Trade plan and levels", _t)
        # risk gate: PASS / BLOCK with reasons and lots, before anything can become a paper trade
        try:
            if a.get("option") and self.paper:
                a["data"]["risk"] = self.risk_for(a, now)
        except Exception as e:
            self.log(f"Risk gate failed: {e}")
        _t = self._ep("Risk check", _t)
        try:                                         # 2.61: what the multiverse says about signals like this one
            if a.get("direction") in ("up", "down"):
                mvv = self._mv_verdict(a, now)
                if mvv:
                    a["data"]["mv"] = mvv
        except Exception as e:
            if self._every("mv_verdict_err", 600, clock_time=False):
                self.log(f"Multiverse verdict skipped: {e}")
        _t = self._ep("Multiverse verdict", _t)
        try:                                         # 2.77: the strict test's word on this alert type (live/strict.py)
            sv = strict_verdict(a, self.data_dir)
            if sv:
                a["data"]["strict"] = sv
        except Exception as e:
            if self._every("strict_err", 600, clock_time=False):
                self.log(f"Strict test verdict skipped: {e}")
        _t = self._ep("Strict test verdict", _t)
        try:                                         # 3.27: on today's in-play list (live/inplay.py)
            ipr = (getattr(self, "inplay", None) or {}).get(a.get("sym"))
            if ipr and getattr(self, "_inplay_day", None) == a.get("day"):
                a["data"]["inplay"] = ipr
        except Exception:
            pass
        if getattr(self, "_session_worker", False) and a.get("direction") in ("up", "down"):
            fact = self.feed.book_fact(a.get("sym"))
            if fact:
                a["data"]["book"] = fact
        if self.book is not None:                    # 3.86: the stock's order book at the alert (record only)
            try:
                self._book_alert(a, now)
            except Exception as e:
                if self._every("book_alert_err", 600, clock_time=False):
                    self.log(f"Order book at the alert skipped: {e}")
        try:                                         # 3.19: the alert quality score (live/quality.py), shadow for Telegram
            from .quality import verdict as quality_verdict
            if not is_practice(self.source):
                qv = quality_verdict(a, self.data_dir, self.source or "upstox", self.log,
                                     vs_vwap_pct=(self.metrics.get(a.get("sym")) or {}).get("vs_vwap_pct"),
                                     nifty=self.metrics.get("NIFTY"))
                if qv:
                    a["data"]["quality"] = qv
        except Exception as e:
            if self._every("quality_err", 600, clock_time=False):
                self.log(f"Alert quality skipped: {e}")
        _t = self._ep("Alert quality", _t)
        try:                                         # 3.11: the index's volume / breadth / flow from its stocks, kept with the alert
            ixr = (getattr(self, "ixflow", None) or {}).get(a["sym"]) if a.get("is_index") else None
            if ixr and ts - float(ixr.get("as_of") or 0) <= 300:
                from lab.idxflow import slim as _ix_slim
                a["data"]["ixflow"] = _ix_slim(ixr)
        except Exception:
            pass
        try:                                         # 3.14: with / against the morning move at the last checkpoint (grading only)
            if m and a.get("direction") in ("up", "down"):
                from lab import extremes as _xt
                iv_ = (m.get("opt") or {}).get("atm_iv") or m.get("atm_iv")
                mo = _xt.morning(self.charts.today_bars(a["sym"]), m.get("day_o"), now, iv_, a["direction"])
                if mo:
                    xr = (getattr(self, "xreads", None) or {}).get(a["sym"])
                    if xr and xr.get("kind") in ("low_in", "high_in"):
                        mo["read"] = {k: xr.get(k) for k in ("kind", "odds", "n", "level", "threshold", "close_beyond")}
                    a["data"]["morning"] = mo
        except Exception:
            pass
        try:                                         # 3.31: big move ahead (lab/bigmove.py), shadow: kept on the alert, read
            if a.get("direction") in ("up", "down") and self.source != "sim":   # only by the account best_buy_bm
                if getattr(self, "_bigmove", None) is None:
                    from .bigmove import BigMove
                    self._bigmove = BigMove(self)
                bm = self._bigmove.score(a["sym"], now)
                if bm:
                    a["data"]["bigmove"] = bm
        except Exception as e:
            if self._every("bigmove_err", 600, clock_time=False):
                self.log(f"Big move reading skipped: {e}")
        try:                                         # 3.31: how many of its closest peers and Nifty moved its way (lab/peers.py)
            if a.get("direction") in ("up", "down") and not a.get("is_index") and self.source != "sim":
                from lab import peers as _pe
                net = (_pe.view(self.data_dir) or {}).get("net") or {}
                rec = net.get(a["sym"])
                if rec:
                    r10 = {}
                    for s in [p for p, _ in rec.get("peers") or []] + ["NIFTY"]:
                        b = self.state.bars.get(s) if self.state else None
                        cl = b.closes(11) if b else []
                        if len(cl) >= 11 and cl[0]:
                            r10[s] = (cl[-1] / cl[0] - 1) * 100
                    pa = _pe.agree(net, a["sym"], a["direction"], r10)
                    if pa:
                        a["data"]["peers"] = pa
        except Exception as e:
            if self._every("peers_err", 600, clock_time=False):
                self.log(f"Peer agreement skipped: {e}")
        try:                                         # 3.32: target / stop within the hour, day's high / low already in
            if a.get("direction") in ("up", "down") and self.source != "sim":
                from .optmap import target_odds
                rr = target_odds(self, a, now)
                if rr:
                    a["data"]["reach"] = rr
        except Exception as e:
            if self._every("reach_err", 600, clock_time=False):
                self.log(f"Target odds skipped: {e}")
        _t = self._ep("Big move ahead", _t)
        try:                                            # 3.56: the technical funnel's grade (live/funnel.py; chart facts only)
            from . import funnel as _funnel
            _ta = _funnel.grade(a)
            if _ta:
                a["data"] = {**(a.get("data") or {}), "ta": _ta}
        except Exception as e:
            if self._every("ta_err", 600, clock_time=False):
                self.log(f"Technical grade skipped: {e}")
        if getattr(self, "_trial_grades", ()):
            try:
                from . import buyer_trial
                buyer_trial.capture(self, a, now)
            except Exception as exc:
                if self._every("buyer_trial_context", 600, clock_time=False):
                    self.log(f"Buyer trial missed context: {exc}")
        # stories: alerts on the same symbol within 30 minutes are one developing story
        s = self.stories.get(a["sym"])
        new_story = not s or ts - s["last"] > STORY_GAP_MIN * 60
        a["id"] = self.store.add_alert(a)
        if new_story:
            s = self.stories[a["sym"]] = {"id": a["id"], "first": ts, "last": ts, "n": 0}
        s["last"] = ts
        s["n"] += 1
        a["story"], a["story_n"] = s["id"], s["n"]
        self.store.set_alert_story(a["id"], s["id"])
        a["ai"] = None
        self.alerts_mem.appendleft(a)
        if not muted and self.source != "replay" and (                 # 2.76: a replayed day never reaches your phone
                (a["severity"] >= int(lc["telegram_min_severity"]) and (focus or not lc.get("telegram_focus_only", True)))
                or (a.get("data") or {}).get("notify")):     # 2.59: a "Signals agree" alert always tells you
            self.telegram.send(telegram_text(a))
        aic = self.cfg().get("ai") or {}
        if self.ai.enabled() and a["severity"] >= int(aic.get("explain_min_severity") or 3) and self._auto_explain_ok(a, aic) \
                and self.source != "replay":                 # 2.76: a replay spends no AI calls
            threading.Thread(target=self._explain_one, args=(a["id"],), daemon=True).start()
        _t = self._ep("Save and notify", _t)
        try:
            self.tracker.add(a, m, self.state, self.clock.ts(), feats)
        except Exception as e:
            self.log(f"Tracking failed: {e}")
        try:
            if tp_R and self.shadow:
                pc = self.paper.cfg if self.paper else {}
                self.shadow.add(a, tp_s0, tp_R, (float(pc.get("target_pct") or 20), float(pc.get("stop_pct") or 15),
                                                 float(pc.get("max_hold_min") or 60)), self.clock.ts(),
                                float(lc.get("small_lot_max") or 10000))
        except Exception as e:
            self.log(f"Shadow exits failed: {e}")
        _t = self._ep("Tracker and shadow exits", _t)
        main_trade = None
        main_why = "muted" if muted else None           # 3.81: the main account's answer, for the decision log
        if not getattr(self.paper, "allow_entries", True):
            main_why = None
        elif not muted:
            try:
                before = dict(getattr(self.paper, "skipped", None) or {})
                tid = self.paper.try_open(a, self.state, now)
                if tid:                                 # 2.56.2: what the main account took, for accounts that mirror it
                    main_trade = next(({"id": t["id"], "lots": t["lots"]} for t in self.paper.open_trades() if t["id"] == tid),
                                      {"id": tid, "lots": 1})
                    main_why = "taken"
                else:
                    new = [k for k, v in (getattr(self.paper, "skipped", None) or {}).items() if v > before.get(k, 0)]
                    main_why = new[0] if new else (getattr(self.paper, "last_why", None)
                                                   or "account rules (open trades, trades a day, time)")
            except Exception as e:
                main_why = f"error: {e}"
                self.log(f"Paper trade failed: {e}")
        _t = self._ep("Main paper trade", _t)
        try:                                         # 3.79: keep the alert's option streaming a while (shadow: price only, nothing trades on it)
            self._alert_stream(a, now, lc)
        except Exception as e:
            if self._every("alert_stream_err", 600, clock_time=False):
                self.log(f"Alert option stream skipped: {e}")
        book_why = {}
        if getattr(self, "books", None) is not None:   # 2.49: Best only / 3% a day look at the same alert
            try:
                book_why = self.books.consider(a, self.state, now, main=main_trade) or {}
                ranked = getattr(self.books, "ranked", None)
                if ranked is not None:
                    # Immediate decisions share the existing write. Queued candidates answer at flush.
                    why = "muted" if muted else self._guard("GPT candidate", ranked.offer, a, self.charts, now)
                    if why:
                        book_why[ranked.id] = why
            except Exception as e:
                if self._every("books_err", 600, clock_time=False):
                    self.log(f"Extra paper accounts skipped an alert: {e}")
        _t = self._ep("Other paper accounts", _t)
        try:                                         # 3.81: every account's answer to this alert (record only)
            self._log_decisions(a, now, main_why, book_why)
        except Exception as e:
            if self._every("decisions_err", 600, clock_time=False):
                self.log(f"Decision log skipped: {e}")
        if self.bench is not None:                   # every directional alert, Focus or not, demoted or not
            try:
                self._bench_add(a, now)
            except Exception as e:
                if self._every("bench_err", 600, clock_time=False):
                    self.log(f"Test bench skipped an alert: {e}")
        _t = self._ep("Test bench", _t)
        try:                                         # 2.59: several alert types agree on this symbol right now
            self._confluence_check(a, now, lc)
        except Exception as e:
            if self._every("confluence_err", 600, clock_time=False):
                self.log(f"Signals-agree check skipped: {e}")
        self._ep("Signals agree", _t)

    def _bench_only(self, a, rid, now):
        """2.68.1: a Strategy Lab rule whose alert was held back because a DIFFERENT Lab rule just fired the same side on
        the same symbol (the feed's cooldown is per alert type). Nothing you see or trade changes: no alert, no Focus, no
        Telegram, no paper trade. Only the test bench records it, so each rule keeps its own complete live record."""
        if self.bench is None or a.get("direction") not in ("up", "down"):
            return 0
        try:
            return self.bench_signal(a["sym"], a["direction"], now, a["kind"], rid, a.get("title"))
        except Exception as e:
            if self._every("bench_only_err", 600, clock_time=False):
                self.log(f"Test bench skipped a held-back Lab rule: {e}")
            return 0

    def _mv_verdict(self, a, now) -> dict | None:
        """2.61: the multiverse's verdict on this alert (lab/multiverse.py verdict), from the same facts the test bench
        records (signal_facts) and the alert's own strength. Information only: nothing decides on it."""
        from lab.multiverse import _facts_of, verdict
        ad = a.get("data") or {}
        tag = {"sev": a.get("severity"), "score": ad.get("score"), "conv": ad.get("conviction"), "focus": ad.get("focus")}
        facts = _facts_of(self.signal_facts(a["sym"], a["direction"], now), {k: v for k, v in tag.items() if v is not None}, a)
        v = verdict(self.data_dir, a["kind"], facts)
        try:                                         # 2.63: the learned brain's expectation (on trial until proven)
            from lab.mvbrain import predict
            b = predict(self.data_dir, a["kind"], facts)
            if b:
                v = dict(v or {}, brain=b)
        except Exception:
            pass
        return v

    def _confluence_check(self, a, now, lc):
        """2.59 (rules/confluence.json): when `min_kinds` different alert types point the same way on the same symbol
        within `window_s`, one "Signals agree" alert (pop-up, sound, Telegram) that names them. Its own cooldown is the
        registry's; it changes no Focus, risk check or paper rule; the bench records it for the multiverse to grade."""
        c = confluence_cfg()
        if not c.get("on") or a.get("direction") not in ("up", "down") or a.get("kind") in set(c.get("ignore_kinds") or []):
            return
        q = self.__dict__.setdefault("_agree", {}).setdefault((a["sym"], a["direction"]), [])
        ts = now.timestamp()
        q.append((ts, a["kind"], str(a.get("title") or "")[:80]))
        win = float(c.get("window_s") or 180)
        q[:] = [x for x in q if ts - x[0] <= win]
        kinds = {}
        for t, k, title in q:
            kinds.setdefault(k, title)
        if len(kinds) < int(c.get("min_kinds") or 3):
            return
        q.clear()                                    # these alerts are spent: the next confluence needs new ones
        from . import registry as _reg
        m = self.metrics.get(a["sym"]) or {}
        names = [_reg.label(k) for k in kinds]
        word = "up" if a["direction"] == "up" else "down"
        self._emit_safe({"sym": a["sym"], "kind": "confluence", "direction": a["direction"],
                         "severity": int(c.get("severity") or 2),
                         "title": f"{a['sym']}: {len(kinds)} signals agree {word} ({', '.join(names[:4])})",
                         "detail": " · ".join(kinds.values())[:400], "price": m.get("spot"),
                         "data": {"notify": bool(c.get("notify", True)), "parts": list(kinds), "window_s": win}}, now, lc)

    @staticmethod
    def open_files() -> dict:
        """How many files and connections this process has open, and the system's limit (macOS default is 256)."""
        import os
        import resource
        n = None
        for d in ("/dev/fd", "/proc/self/fd"):
            try:
                n = len(os.listdir(d))
                break
            except OSError:
                continue
        soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
        return {"open": n, "limit": soft}

    def _health_check(self):
        try:
            h = self.open_files()
            if h["open"] and h["limit"] and h["open"] > 0.6 * h["limit"]:
                self.log(f"Warning: {h['open']} open files (limit {h['limit']}). Restart the app if it slows down.")
        except Exception:
            pass

    def bigger_picture(self, sym, direction, m, now) -> dict:
        """Daily / weekly trend, room to the 20-day high / low, the stock's next board meeting (results) and index
        events today. {"line", "daily", "event", "index_event", "facts"}; facts are signed with the alert."""
        d = (self.daily.get(sym) or {}).get("htf") or {}
        out = {"line": htf.words(d, direction), "daily": {k: d.get(k) for k in ("trend", "w_trend", "st", "rsi", "pos20",
                                                                                 "hi20", "lo20", "ema20", "ema50", "asof")} if d else None}
        facts = htf.aligned(d, direction, (m or {}).get("spot"))
        u = self.uni.underlyings.get(sym) if self.uni else None
        today = now.date()
        if u and not u.is_index and self.context is not None:
            ev = self.context.next_event(sym, today)
            if ev and ev["days"] <= 10:
                out["event"] = ev
                facts["res_days"] = ev["days"] if ev.get("results") else None
                facts["event_days"] = ev["days"]
            try:                                         # 3.06: the stock's next corporate action (shown, not a fact)
                from . import corpact
                ca = corpact.near(self.data_dir, sym, today, days=10)
                if ca:
                    out["corp"] = {**ca[0], **corpact.words(ca[0], (m or {}).get("spot"))}
            except Exception:
                pass
        if u and u.is_index:
            try:
                from lab.rules import events_named
                names = [n for dd, n in events_named() if dd == today.isoformat()]
                if names:
                    out["index_event"] = ", ".join(names)
                    facts["index_event"] = 1
            except Exception:
                pass
        out["facts"] = facts
        return out

    def risk_for(self, a: dict, now, book=None, capital=None) -> dict:
        """The risk gate on an idea with live option prices, today's paper book and the ban list, right now.
        2.49: book / capital = an extra paper account (live/books.py) judged with its own money and open trades."""
        if book is None:
            book = self.display_paper() if isinstance(self.paper, PaperSettings) else self.paper
        if book is None:
            return {"verdict": "BLOCK", "reasons": ["Paper A unavailable"]}
        opt = dict(a.get("option") or {}) or None
        if opt:
            inst = self.state.get(opt["key"])
            if inst:
                opt["bid"], opt["ask"] = inst.bid, inst.ask or opt.get("ask")
                opt["ltp"] = inst.ltp or opt.get("ltp")
        ban = (self.context.view().get("ban") or []) if self.context else []
        lc = self.cfg().get("live") or {}
        pcfg = {**book.cfg, "capital": float(capital)} if capital else book.cfg
        out = riskgate.check(a, opt, now=now, paper_cfg=pcfg, guard=book.guard(now),
                             open_syms={t["sym"] for t in book.open_trades()}, ban=ban, cfg=(lc.get("risk") or {}),
                             sim=is_practice(self.source), bigger=(a.get("data") or {}).get("bigger"))
        er = (a.get("data") or {}).get("event_risk") or {}
        if er.get("warnings"):                       # 2.35: event risk, warnings only
            out["warnings"] = (out.get("warnings") or []) + list(er["warnings"])
        try:                                         # tilt coach: a warning (never a block) after two losses in a row
            from .coach import streak_warning
            day = now.date().isoformat()
            hist = self._coach_hist()
            w = streak_warning([t for t in hist if t.get("day") == day], hist)
            if w:
                out["warnings"] = (out.get("warnings") or []) + [w]
        except Exception:
            pass
        return out

    def _coach_hist(self) -> list:
        hit = getattr(self, "_coach_cache", None)
        if hit and time.time() - hit[0] < 60:
            return hit[1]
        from .books import primary_source
        rows = self.store.trades(source=primary_source(self.source), limit=3000) if self.store else []
        self._coach_cache = (time.time(), rows)
        return rows

    BRAIN_RESERVE = 8          # automatic AI calls kept for the hourly market notes on the Pro plan

    def _auto_explain_ok(self, a, aic) -> bool:
        """Automatic 'Why?' notes: on the Pro plan (a small daily allowance) only for the strongest alerts the risk
        check passed, never while another one is being written, and never eating the market notes' reserve."""
        if aic.get("provider") != "claude_pro":
            return True
        risk = (a.get("data") or {}).get("risk") or {}
        if a["severity"] < 3 or risk.get("verdict") != "PASS" or (a.get("data") or {}).get("muted"):
            return False
        cap = int(aic.get("pro_auto_per_day") or 12)
        return self.ai.used_auto < cap - self.BRAIN_RESERVE and not self._explaining.locked()

    def _explain_one(self, alert_id):
        if not self._explaining.acquire(blocking=False):
            return
        try:
            self.explain(alert_id)
        except Exception as e:
            self.log(f"Auto note failed: {e}")
        finally:
            self._explaining.release()

    def explain(self, alert_id, auto=True) -> str | None:
        """'Why?' on an alert: a short written explanation from the alert, its metrics and related news (cached)."""
        a = next((x for x in self.alerts_mem if x["id"] == alert_id), None) or self.store.alert(alert_id)
        if not a:
            return None
        if a.get("ai"):
            return a["ai"]
        news = [n for n in self.news.items if a["sym"] in n.get("syms", [])]
        text = self.ai.ask(alert_prompt(a, self.metrics.get(a["sym"]), news), 300, auto=auto, task="alert_why")
        if text:
            self.store.set_alert_ai(alert_id, text)
            for x in self.alerts_mem:
                if x["id"] == alert_id:
                    x["ai"] = text
        return text

    def _refresh_stats(self):
        try:
            self.stats = scorecard(self.store, self.source)
        except Exception as e:
            self.log(f"Scorecard failed: {e}")

    def _scan_in_background(self) -> bool:
        """2.81: the 5-minute setup / Lab rules scan runs in its own thread on the live market (config.yaml
        live.scan_in_background, default on). A practice run (sim, replay) keeps it inside the loop, step by step."""
        return not is_practice(self.source) and bool((self.cfg().get("live") or {}).get("scan_in_background", True))

    def _scan_bg(self, now, lc) -> bool:
        """2.81: the scan of the 5-minute bar that just closed runs in a short thread: the same scan, the same bar and the
        same time (now), while the loop goes on with prices, the alert tracker and the test bench. The alerts it finds
        are queued and raised by the loop itself (_scan_drain, within a second), in the order found, exactly as before:
        nothing new ever raises an alert from another thread. Never two scans at once."""
        if getattr(self, "_scan_busy", False) or not self.charts.due(now):
            return False
        self._scan_busy = True
        out = self.__dict__.setdefault("_scan_out", collections.deque())
        try:                                             # 3.13: bar close -> last alert / paper trade (speed guard)
            t0s = self.charts._session_start(now.date())
            bar_end = t0s + int((now.timestamp() - t0s) // 300) * 300
            late = 0.0 if is_practice(self.source) else max(0.0, self.clock.ts() - bar_end)
        except Exception:
            late = 0.0
        self._scan_wall0, self._scan_n = time.time() - late, 0

        def job():
            t0 = time.perf_counter()
            try:
                self.charts.scan(now, lambda a, now=now, lc=lc: out.append((a, now, lc)))
            except Exception as e:
                if self._every("setup_err", 300, clock_time=False):
                    self.log(f"Setup scan error: {e}")
            finally:
                tape.step(self, "bar:end")               # 3.97
                dur = time.perf_counter() - t0
                self.status["scan_ms"] = round(dur * 1000)
                self._scan_busy = False
                if dur >= 5 and self._every("slow_scan_log", 300, clock_time=False):
                    self.log(f"Setup / Lab rules scan took {dur:.1f} s (in its own thread: the analysis loop did not wait)")
        self._scan_thread = threading.Thread(target=job, daemon=True, name="scan-worker")
        self._scan_thread.start()
        return True

    def _scan_as_live(self, now, lc, wait_s: float = 60.0):
        """3.96, tick replay only: live scans the closed 5-minute bar in its own thread and raises what it found a few looks
        later, at the prices of that moment. Here the scan is done at once and each alert waits for the look in which the
        recording has it; one live never raised is raised after wait_s."""
        out, raised = self.__dict__.setdefault("_scan_out", collections.deque()), []

        def job(now=now, lc=lc):
            try:
                self.charts.scan(now, lambda a, now=now, lc=lc: out.append((a, now, lc)))
            except Exception as e:
                if self._every("setup_err", 300, clock_time=False):
                    self.log(f"Setup scan error: {e}")
        scan = getattr(self, "_scan_turns", None)
        if scan is not None and not scan.done and now.timestamp() - scan.at > wait_s:
            scan.finish()                                # its end is not in the recording
        if (scan is None or scan.done) and self.charts.due(now):
            if getattr(self.feed, "bars", False):        # 3.97: stock by stock, when live came to it
                from .replay import Turns
                self._scan_turns = Turns(job, now.timestamp())
                self._scan_turns.turn()
            else:
                job()
        if getattr(self.feed, "bars", False):            # 3.97: live raises an alert as soon as the scan has found it, also one
            while (left := self.feed.names()):           # found later in this same look
                k = next((i for i, s in enumerate(left) if s.startswith("alert:")), None)
                before = [s for s in left[:k] if s.startswith("bar:")] if k is not None else []
                hit = next((x for x in out if tape.alert_step(x[0]) == left[k]), None) if k is not None else None
                if hit is not None:
                    out.remove(hit)
                    raised.append(hit[1])
                    self._emit_safe(*hit)
                elif before:
                    self.feed.step(before[-1])
                else:
                    break
        ready = [x for x in out if self.feed.has(tape.alert_step(x[0])) or now.timestamp() - x[1].timestamp() > wait_s]
        for x in ready:
            out.remove(x)
            raised.append(x[1])
            self._emit_safe(*x)
        if raised:
            self._rider_flush(raised[-1])

    def _scan_turn(self, name: str):
        """3.97, tick replay only: the recording says live's bar scan came to this stock now, or that it ended ("bar:end")."""
        scan = getattr(self, "_scan_turns", None)
        if scan is not None:
            scan.finish() if name == "bar:end" else scan.turn(name)

    def _scan_drain(self) -> int:
        """2.81: raises the alerts the background scan found (in the loop thread, in order, with the scan's own time).
        3.13: times each part of raising them (status "alert_parts"), for the speed guard and the System page."""
        out = getattr(self, "_scan_out", None)
        n = 0
        t1 = time.perf_counter()
        if out:
            self._emit_prof = {}
        while out:
            a, now, lc = out.popleft()
            self._emit_safe(a, now, lc)
            n += 1
        if n:
            t2 = time.perf_counter()
            self._rider_flush(now)
            self._ep("Pro v2 ranked signals", t2)
            self._scan_n = getattr(self, "_scan_n", 0) + n
            if getattr(self, "_scan_wall0", None):
                self.status["bar_to_trade"] = {"at": time.time(), "ms": round((time.time() - self._scan_wall0) * 1000),
                                               "n": self._scan_n}
            dur = time.perf_counter() - t1
            self._prof["Setup / Lab rules alerts"] = dur
            parts = sorted(((k, v) for k, v in (self._emit_prof or {}).items()), key=lambda x: -x[1][0])
            self.status["alert_drain"] = {"at": time.time(), "n": n, "ms": round(dur * 1000),
                                          "parts": [[k, round(v[0] * 1000), v[1], round(v[2] * 1000)] for k, v in parts[:8]]}
            if dur >= 2.0 and self._every("slow_drain_log", 300, clock_time=False):
                self.log(f"Raising {n} alerts of the 5-minute scan took {dur:.1f} s (slowest: "
                         + ", ".join(f"{k} {v[0]:.1f} s" for k, v in parts[:3]) + ")")
        return n

    def _rider_flush(self, now):
        """3.08: Pro v2's signals of the bar just scanned, best score first, opened while the money lasts. Paper only."""
        bs = getattr(self, "books", None)
        if bs is None or not getattr(bs, "pending", None):
            return {}
        try:
            return bs.flush_rider(self.state, now)
        except Exception as e:
            if self._every("rider_flush_err", 600, clock_time=False):
                self.log(f"Pro v2 ranked signals skipped: {e}")
            return {}

    def _scan_wait(self, timeout: float = 30.0):
        """2.81: lets a running scan finish and raises what it found (end of day: before the day is closed)."""
        t = getattr(self, "_scan_thread", None)
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout)
        self._scan_turn("bar:end")
        self._scan_drain()

    def _refresh_stats_bg(self) -> bool:
        """2.81: the 5-minute scorecard refresh in its own short thread, so alerts and paper exits never wait for it.
        The finished scorecard replaces the old one in one step; a refresh still running is not started twice."""
        if getattr(self, "_stats_busy", False):
            return False
        self._stats_busy = True

        def job():
            t0 = time.perf_counter()
            try:
                self._refresh_stats()
            finally:
                self.status["stats_ms"] = round((time.perf_counter() - t0) * 1000)
                self._stats_busy = False
        threading.Thread(target=job, daemon=True, name="stats-worker").start()
        return True

    def _brain_safe(self, rules_only=False):
        try:
            note = self.brain.run(force_rules=rules_only)
            if note and note.get("by") == "AI" and int((self.cfg().get("ai") or {}).get("brain_telegram") or 0):
                e_ = lambda x: html.escape(str(x), quote=False)      # 2.79: the AI's words are text, not HTML
                self.telegram.send(f"🧠 <b>{e_(note.get('headline'))}</b>\n" + "\n".join("• " + e_(x) for x in note.get("summary", [])[:4]))
        except Exception as e:
            self.log(f"Market brain failed: {e}")

    def _macro_alert(self, a):
        now = dt.datetime.now(IST)
        if not is_practice(self.source) and (now.weekday() >= 5 or not (dt.time(8, 0) <= now.time() <= dt.time(15, 30))):
            return                                   # 2.42: a world move at night is not an alert of the next day (India indication covers it)
        if self.running and not is_practice(self.source):
            self._outside_alert(a)
        elif self.running and self.source == "sim":      # 2.76: a replayed day gets no world move of today
            a["title"] = "[real market] " + a["title"]
            self._emit_safe(a, self.clock.now(), self.cfg()["live"])

    def _outside_alert(self, a):
        """3.97: an alert from outside the market feed (a world move, an event ahead, a filing, an insider trade). The tick
        recording has no source for it, so what came in is written there: the replay gives it again at the same moment."""
        tape.emit(self, "outside", a)
        self._emit_safe(a, self.clock.now(), self.cfg()["live"])

    def _world_loop(self):
        time.sleep(8)
        t = collections.defaultdict(float)
        while True:
            now = time.time()
            hour = dt.datetime.now(IST).hour
            awake = 6 <= hour <= 23
            def due(k, sec):
                if now - t[k] >= sec:
                    t[k] = now
                    return True
                return False
            live_every = max(20, int(((self.cfg().get("world") or {}).get("live_every_sec")) or 30))
            if self.world.errors.get("live"):
                live_every = min(600, live_every * 4)          # Yahoo pushing back: slow down
            for k, sec, fn in (("live", live_every, self.world.refresh_live), ("prices", 900, self.world.refresh_prices),
                               ("corr", 6 * 3600, self.world.refresh_correlations),
                               ("extremes", 6 * 3600, self.world.refresh_extremes),
                               ("calendar", 2 * 3600, self._world_calendar), ("results", 6 * 3600, self._world_results),
                               ("news", 300, self.world.refresh_news)):
                if (awake or not self.world.updated.get(k) or k == "live") and due(k, sec):
                    try:
                        fn()
                        self.world.errors.pop(k, None)
                    except Exception as e:
                        self.world.errors[k] = str(e)[:160]
            try:
                self.world.check_events()
            except Exception:
                pass
            if due("scenario_hist", 3 * 3600):
                threading.Thread(target=self._scenario_refresh, daemon=True).start()
            if due("health", 600):
                self._health_check()
            if 7 <= hour <= 22 and due("insiders", 3 * 3600):
                threading.Thread(target=self._insiders_refresh, daemon=True).start()
            time.sleep(5)

    def _flat_by_reminder(self, now, lc):
        """Five minutes before the square-off time: say what is still open (once a day)."""
        ex = (self.paper.cfg.get("exit_time") if self.paper else None) or "15:15"
        h, m = map(int, ex.split(":"))
        warn_at = (dt.datetime.combine(now.date(), dt.time(h, m)) - dt.timedelta(minutes=5)).strftime("%H:%M")
        day = now.date().isoformat()
        if now.strftime("%H:%M") < warn_at or getattr(self, "_flat_warned", None) == day:
            return
        self._flat_warned = day
        opens = self.paper.open_trades() if self.paper and not isinstance(self.paper, PaperSettings) else []
        if getattr(getattr(self, "books", None), "entry_only", None):
            opens = [t for bk in self.books.books.values() for t in bk.open_trades()]
        desk_open = []
        try:
            desk_open = [t for t in self.desk.view()["today"] if t["status"] == "open"]
        except Exception:
            pass
        if not opens and not desk_open:
            return
        names = ", ".join([t["label"] for t in opens][:6] + [f"{t['family']} {t['sym']}" for t in desk_open][:3])
        self._emit_safe({"sym": "PORTFOLIO", "kind": "flat_by", "direction": "neutral", "severity": 2,
                    "title": f"Square-off at {ex}: {len(opens) + len(desk_open)} paper position(s) still open",
                    "detail": f"Open: {names}. Intraday positions close at {ex}; nothing is carried overnight.",
                    "price": None, "data": {}}, now, lc)

    def _scenario_refresh(self, force=False):
        """Keep the scenario engine's 1-minute index history current (needs an Upstox login) and re-test it daily."""
        tok = self.tokens.load()
        sc = self.scenarios
        try:
            if tok:
                before = {s: sc._file(s).exists() for s in ("NIFTY", "BANKNIFTY")}
                sc.ensure_history(tok["access_token"], log=self.log, force=force)
                ev_age = time.time() - ((sc.eval or {}).get("_ts") or 0)
                if force or not sc.eval or ev_age > 20 * 3600 or not all(before.values()):
                    sc.run_eval(log=self.log, pause=None if force else self.lab_paused)    # 3.00: own process
        except Exception as ex:
            self.log(f"Scenario engine refresh failed: {ex}")

    def _world_calendar(self):
        from lab.rules import events_named
        today = dt.datetime.now(IST).date()
        extra = [(dt.date.fromisoformat(d), f"India: {name}") for d, name in events_named()
                 if today <= dt.date.fromisoformat(d) <= today + dt.timedelta(days=7)]
        if self.uni:
            exps = sorted({u.near_expiry(today) for u in self.uni.indices if u.near_expiry(today)})
            extra += [(d, "Index option expiry") for d in exps if d <= today + dt.timedelta(days=7)]
        self.world.refresh_calendar(extra_events=extra)

    def _world_results(self):
        fo = set(self.uni.underlyings) if self.uni and self.source != "sim" else \
            set(((self.context.mwpl or {}).get("symbols") or {}).keys())
        self.world.refresh_results(self.context.nse, fo)

    def _insiders_refresh(self):
        fo = set(self.uni.underlyings) if self.uni and self.source != "sim" else \
            set(((self.context.mwpl or {}).get("symbols") or {}).keys())
        if not fo and self.uni:
            fo = set(self.uni.underlyings)
        fo = {x for x in fo if x not in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")}
        if not fo:
            self.log("Insider trades: the F&O stock list is not loaded yet; will try again.")
            return
        try:
            new = self.insiders.refresh(fo, log=self.log) or []
        except Exception as e:
            self.log(f"Insider trades refresh failed: {e}")
            return
        for x in new:
            buy = x["side"] == "Buy"
            cr = x["value"] / 1e7
            a = {"sym": x["sym"], "kind": "insider", "direction": "up" if buy else "down",
                 "severity": 3 if ("promoter" in x["category"].lower() and buy and cr >= 10) else 2,
                 "title": f"{x['sym']}: {x['category'].lower()} {'bought' if buy else 'sold'} ₹{cr:,.1f} cr of shares",
                 "detail": f"{x['person']} ({x['category']}), {x['mode'].lower()}, traded {x['traded']}, disclosed {x['days_to_file']} day(s) later. "
                           f"Holding {x['before_pct']:.2f}% → {x['after_pct']:.2f}%. Public disclosure under SEBI's insider-trading rules.",
                 "price": (self.metrics.get(x["sym"]) or {}).get("spot"), "data": {"link": x.get("xbrl")}}
            self._macro_alert(a)

    def _filing_alert(self, f):
        if not self.running or is_practice(self.source) or not self.uni or f["sym"] not in self.uni.underlyings:
            return
        m = self.metrics.get(f["sym"]) or {}
        d = "up" if f["tone"] > 0 else "down" if f["tone"] < 0 else "neutral"
        a = {"sym": f["sym"], "kind": "filing", "direction": d, "severity": f["severity"],
             "title": f"{f['sym']} filing: {f['label']}", "detail": (f.get("text") or f.get("desc") or "")[:220],
             "price": m.get("spot"), "data": {"link": f.get("link"), "desc": f.get("desc")}}
        self._outside_alert(a)

    # ------------------------------------------------------------ market-wide views
    def _market_view(self):
        st = [m for m in self.metrics.values() if not m["is_index"]]
        if not st:
            return
        adv = sum(1 for m in st if (m.get("chg_pct") or 0) > 0)
        dec = sum(1 for m in st if (m.get("chg_pct") or 0) < 0)
        above = sum(1 for m in st if (m.get("vs_vwap_pct") or 0) > 0)
        bu = collections.Counter((m.get("fut") or {}).get("buildup") for m in st)
        highs = sum(1 for m in st if m.get("day_h") and m["spot"] >= m["day_h"] * 0.999)
        lows = sum(1 for m in st if m.get("day_l") and m["spot"] <= m["day_l"] * 1.001)
        sectors = {}
        for m in st:
            sec = self.context.sector_of(m["sym"])
            x = sectors.setdefault(sec, {"sector": sec, "n": 0, "sum": 0.0, "up": 0, "best": None, "worst": None})
            c = m.get("chg_pct") or 0
            x["n"] += 1
            x["sum"] += c
            x["up"] += c > 0
            if x["best"] is None or c > x["best"][1]:
                x["best"] = (m["sym"], c)
            if x["worst"] is None or c < x["worst"][1]:
                x["worst"] = (m["sym"], c)
        secs = sorted([{**x, "chg": round(x["sum"] / x["n"], 2)} for x in sectors.values()], key=lambda x: -x["chg"])
        contrib = {}
        for idx, w in self.context.weights.items():
            im = self.metrics.get(idx)
            if not im or not im.get("cp"):
                continue
            tot = sum(v for s, v in w.items() if s in self.metrics) or 1
            rows = []
            for s, wt in w.items():
                sm = self.metrics.get(s)
                if sm and sm.get("chg_pct") is not None:
                    rows.append({"sym": s, "weight": round(wt / tot * 100, 1), "chg_pct": sm["chg_pct"],
                                 "points": round(wt / tot * sm["chg_pct"] / 100 * im["cp"], 1)})
            rows.sort(key=lambda r: -abs(r["points"]))
            contrib[idx] = {"rows": rows[:10], "explained": round(sum(r["points"] for r in rows), 1),
                            "actual": round(im["spot"] - im["cp"], 1)}
        self.market = {"breadth": {"adv": adv, "dec": dec, "n": len(st), "above_vwap": above,
                                   "long_buildup": bu.get("long_buildup", 0), "short_buildup": bu.get("short_buildup", 0),
                                   "short_covering": bu.get("short_covering", 0), "long_unwinding": bu.get("long_unwinding", 0),
                                   "at_high": highs, "at_low": lows},
                       "sectors": secs, "contrib": contrib, "regime": self.regimes.get("NIFTY")}

    def _movers(self):
        st = [m for m in self.metrics.values() if not m["is_index"]]
        def k(f):
            return lambda m: (m.get(f) if m.get(f) is not None else -1e9)
        return {"gainers": [self.slim(m) for m in sorted(st, key=k("chg_pct"), reverse=True)[:8]],
                "losers": [self.slim(m) for m in sorted(st, key=lambda m: m.get("chg_pct") if m.get("chg_pct") is not None else 1e9)[:8]],
                "hot": [self.slim(m) for m in sorted(st, key=k("heat"), reverse=True)[:8]]}

    def _indices(self):
        order = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"]
        return [self.metrics[s] for s in order if s in self.metrics]

    def _rule_pulse(self):
        lines = rule_pulse(self._indices(), list(self.alerts_mem)[:5], self._movers(), self._vix())
        r = self.regimes.get("NIFTY")
        if r and r.get("code") != "opening":
            lines.insert(1, f"Day type: {r['label']}. {r['detail']}")
        b = (self.market or {}).get("breadth")
        if b:
            lines.insert(2, f"Breadth: {b['adv']} up, {b['dec']} down; {b['above_vwap']} of {b['n']} above VWAP.")
        self.pulse["lines"] = lines
        self.pulse["rule_ts"] = time.time()

    def _ai_pulse(self):
        snap = {"time": self.clock.now().strftime("%H:%M"), "vix": self._vix(),
                "indices": [self._slim_for_ai(m) for m in self._indices()],
                "regime": self.regimes.get("NIFTY"), "breadth": (self.market or {}).get("breadth"),
                "sectors": [{k: s[k] for k in ("sector", "chg")} for s in (self.market or {}).get("sectors", [])[:4]],
                "gamma": {s: {k: g.get(k) for k in ("net_cr", "flip", "regime")} for s, g in self.gex.items()},
                "top_movers": [{k: m.get(k) for k in ("sym", "chg_pct", "rel_vol", "score")} for m in self._movers()["hot"][:6]],
                "recent_alerts": [a["title"] for a in list(self.alerts_mem)[:10]],
                "headlines": [n["title"] for n in self.news.items[:8]]}
        text = self.ai.ask(pulse_prompt(snap), 350, task="pulse")
        if text:
            self.pulse.update(ai=text, ts=time.time())

    def _slim_for_ai(self, m):
        from .notify import _slim_metrics
        return _slim_metrics(m)

    # ------------------------------------------------------------ briefs
    def _last_levels(self) -> dict:
        if self.metrics and not is_practice(self.source):
            src = {s: self.index_view(self.metrics[s]) for s in ("NIFTY", "BANKNIFTY") if s in self.metrics}
        else:
            src = self.store.get("last_levels:upstox", {}) or {}      # the morning brief only uses real-market levels
        return {s: {"name": v.get("name"), "spot": v.get("spot"), "day_h": v.get("day_h"), "day_l": v.get("day_l"),
                    "opt": {k: (v.get("opt") or {}).get(k) for k in ("support", "resistance", "max_pain", "pcr")}}
                for s, v in src.items()}

    def session_day(self, now=None) -> dt.date:
        """The trading session the current data belongs to: before 15:30 (or on a weekend) on the live feed,
        that is the previous weekday's session; the simulator's clock is its own session."""
        now = now or (self.clock.now() if self.running or self.metrics else dt.datetime.now(IST))
        d = now.date()
        if is_practice(self.source):
            return d
        if now.weekday() >= 5 or now.time() < dt.time(15, 30):
            if now.weekday() < 5 and now.time() >= dt.time(9, 15) and self.running:
                return d                                   # market open now: today's session, still running
            d -= dt.timedelta(days=1)
            while d.weekday() >= 5:
                d -= dt.timedelta(days=1)
        return d

    def make_brief(self, kind: str, send=True) -> dict:
        day = (self.clock.now() if self.running or self.metrics else dt.datetime.now(IST)).date().isoformat()
        if kind == "post":
            day = self.session_day().isoformat()
        if kind == "pre":
            facts = briefs.premarket_facts(self.context.view(), self._last_levels())
        else:
            shown = self.display_paper()
            ps = shown.summary(self.state) if shown else {}
            facts = briefs.postmarket_facts(self._indices(), self.regimes.get("NIFTY"),
                                            outcomes(self.store, self.source, day=day), ps, self._movers(),
                                            [a for a in self.alerts_mem if a["day"] == day])
            self.store.put(f"last_levels:{self.source}", {s: self.index_view(self.metrics[s])
                                                          for s in ("NIFTY", "BANKNIFTY") if s in self.metrics})
            try:
                rep = self.day_report(day)
                facts["day_report"] = {"paper": {k: rep["paper"][k] for k in ("n", "net", "win_rate", "by_gate", "outside_window")},
                                       "alerts": {k: rep["alerts"][k] for k in ("total", "focus", "graded", "focus_graded", "best_kinds", "worst_kinds")},
                                       "lessons": rep["lessons"]}
            except Exception as e:
                rep = None
                self.log(f"Day report failed: {e}")
        b = briefs.make(kind, facts, self.ai)
        if kind == "post" and rep:
            b["lines"] = [l for l in b["lines"] if not l.startswith(("Alerts:", "Paper trading:"))] + dayreport.text(rep)
        b["day"] = day
        b["source"] = self.source if kind == "post" else "market"
        key = kind if not (kind == "post" and is_practice(self.source)) else f"post_{self.source}"   # a simulator day never replaces the real review
        self.store.put(f"brief:{day}:{key}", b)
        days = self.store.get("brief_days", []) or []
        if day not in days:
            self.store.put("brief_days", ([day] + days)[:60])
        if send:
            self.telegram.send(briefs.telegram_text(b))
        return b

    def day_report(self, day: str | None = None, save=True) -> dict:
        """End-of-day report from the app's own records (live/dayreport.py). Real-market days only are saved."""
        src = self.source or self.cfg()["live"]["source"]
        day = day or self.session_day().isoformat()
        idx = self._indices() if self.metrics and (self.session_day().isoformat() == day) else []
        rep = dayreport.build(self.store, src, day, idx)
        if save and not is_practice(src):
            self.store.put(f"report:{day}", rep)
        return rep

    def _pro_learn_due(self, now: dt.datetime, source: str) -> bool:
        """3.01: once a market day, after rules/pro.json learn.at (16:05); never for a practice source."""
        from . import pro
        at = str((pro.cfg().get("learn") or {}).get("at") or "16:05")
        today = now.date().isoformat()
        if now.strftime("%H:%M") < at or is_practice(source) or not SESSION.session(now.date()):
            return False
        if ("prolearn", today) in self.brief_done:
            return False
        self.brief_done.add(("prolearn", today))
        return True

    def _review_due(self, now: dt.datetime, source: str) -> bool:
        """3.05: once a market day after the close (rules/paper_books.json review.at); never for a practice source."""
        from .books import active_names, review_cfg
        if active_names(source):
            return False  # the legacy scorecard compared every account against Main
        today = now.date().isoformat()
        if now.strftime("%H:%M") < str(review_cfg()["at"]) or is_practice(source) or not SESSION.session(now.date()):
            return False
        if ("review", today) in self.brief_done:
            return False
        self.brief_done.add(("review", today))
        return True

    def accounts_review(self, day: str | None = None) -> list:
        from . import books as B
        day = day or self.clock.now().date().isoformat()
        if B.active_names(self._real_source()):
            return []
        rows = B.scorecard(self.store, self._real_source(), day)
        new = B.apply_review(self.data_dir, rows, day, log=self.log)
        if new and getattr(self, "books", None) is not None and self.paper:
            self.books.load(self.paper.cfg, self.cfg()["live"].get("books"))
        return new

    def pro_learn(self, day: str | None = None) -> dict:
        from . import pro
        return pro.learn(self.store, self._real_source(), self.data_dir, day, log=self.log)

    def _finalize_leftover_recordings(self, today: str) -> int:
        """3.30.7: a real-market recording of an earlier day still in its sqlite file (3 Dec 2026: the database fault
        broke the end of the day, so the 3 Dec recording was never saved to Parquet, and the charts, Time Machine and
        tests that read the Parquet files never saw that day): saved now, the way the close would have (Recorder.finalize).
        Never today's file, never the one being recorded, never the simulator's."""
        from .record import Recorder
        base = Path(self.data_dir) / "recordings"
        if not base.exists():
            return 0
        cur = getattr(getattr(self, "recorder", None), "path", None)
        n = 0
        for f in sorted(base.glob("*_????-??-??.sqlite")):
            src, day = f.stem.rsplit("_", 1)
            if day >= today or src == "sim" or is_practice(src) or (cur is not None and Path(cur) == f):
                continue
            Recorder(self.data_dir, src, day).finalize(log=self.log)
            n += 1
        return n

    def _settle_stale_all(self, now: dt.datetime) -> int:
        """3.30.5: every paper account of the real market (the main one and each "<source>#<account>") with a trade still
        open from an earlier day: closed as of that day (PaperBook.settle_stale), also when no session runs (4 Dec 02:55:
        after a night restart the 3 Dec trades still showed open until the next session). Never a practice source."""
        src = self._real_source()
        rows = self.store.trades(status="open", limit=100000)
        today = now.date().isoformat()
        srcs = sorted({t["source"] for t in rows if str(t.get("day") or "") < today
                       and (t["source"] == src or str(t["source"]).startswith(src + "#"))})
        n = 0
        for s in srcs:
            pb = PaperBook(self.store, s, self.cfg()["live"].get("paper"), self.log)
            pb.price_at = self._recorded_price
            n += pb.settle_stale(now)
        return n

    def _recorded_price(self, key: str, day: str, hm: str, d: int = 1):
        """3.30.5: an option's price in a day's recording at hh:mm (the last minute at or before it): the bid for a buy
        (what closing would get), the ask for a short, else the last traded price. The day's parquet if written, else its
        sqlite (this app's own file). None if the day or the option is not recorded."""
        import sqlite3 as _sq
        import pandas as pd
        base = Path(self.data_dir) / "recordings"
        src = self._real_source()
        t = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(int(hm[:2]), int(hm[3:5])), IST).timestamp()
        row = None
        pq = base / f"{src}_{day}_minutes.parquet"
        if pq.exists():
            df = pd.read_parquet(pq, columns=["ts", "ltp", "bid", "ask"], filters=[("key", "==", key), ("ts", "<=", t)])
            if len(df):
                r = df.sort_values("ts").iloc[-1]
                row = (r["ltp"], r["bid"], r["ask"])
        elif (base / f"{src}_{day}.sqlite").exists():
            con = _sq.connect(f"file:{base / f'{src}_{day}.sqlite'}?mode=ro", uri=True)
            try:
                row = con.execute("SELECT ltp, bid, ask FROM minutes WHERE key=? AND ts<=? ORDER BY ts DESC LIMIT 1",
                                  (key, t)).fetchone()
            finally:
                con.close()
        if not row:
            return None
        ltp, bid, ask = (float(x) if x is not None and x == x else 0.0 for x in row)
        px = (bid if d > 0 else ask) or ltp
        return px if px > 0 else None

    def _real_source(self) -> str:
        src = self.source or self.cfg()["live"]["source"]
        return self.cfg()["live"]["source"] if is_practice(src) else src

    def day_book(self, day: str | None = None, open_pnl: dict | None = None, accounts: list | None = None) -> dict:
        """2.98: one day's trades of every paper account, why each made or lost money, what was missed (live/daybook.py).
        Today: the live 1-minute candles and the health monitor's gaps (the app not running)."""
        from . import daybook
        base = self._real_source()
        sday = self.session_day().isoformat()
        day = day or sday
        live_bars, gaps, now_ts = None, [], None
        if day == sday and self.state is not None and self.source == base:
            t0 = dt.datetime.fromisoformat(day + "T09:15:00").replace(tzinfo=IST).timestamp()
            with self.state.lock:
                raw = {sym: tuple(b.bars) for sym, b in list(self.state.bars.items())}
            ses_ = SESSION.session(dt.date.fromisoformat(day))      # 3.48: the session's bars, not the after-close auction
            t1 = ses_["close"].timestamp() if ses_ else dt.datetime.fromisoformat(day + "T15:30:00").replace(tzinfo=IST).timestamp()
            live_bars = {sym: [x for x in rows if t0 <= x[0] <= t1] for sym, rows in raw.items()}
            live_bars = {k: v for k, v in live_bars.items() if v}
            now_ts = time.time()
            try:
                gaps = [(g["from"], g["to"]) for g in (self.health.view().get("gaps_today") or []) if g.get("market_mins")]
            except Exception:
                gaps = []
        return daybook.build(self.store, self.data_dir, base, day, live_bars=live_bars, gaps=gaps, now_ts=now_ts,
                             open_pnl=open_pnl, accounts=accounts)

    def _day_review_slot(self, now: dt.datetime, source: str) -> str | None:
        """2.98: the review slot due now ('1330', '1545'), once a day each; a late start runs only the latest slot.
        Market days only, never for a practice source, never twice when the file is already written."""
        from . import daybook
        today = now.date().isoformat()
        hm_now = now.strftime("%H:%M")
        due = sorted(str(hm) for hm in (daybook.cfg().get("times") or []) if hm_now >= str(hm))
        if not due or is_practice(source) or not SESSION.session(now.date()):
            return None
        if ("dayreview", today, due[-1]) in self.brief_done:
            return None
        for hm in due:
            self.brief_done.add(("dayreview", today, hm))
        slot = due[-1].replace(":", "")
        if (Path(self.data_dir) / "dayreview" / f"{today}_{slot}.json").exists():
            return None
        return slot

    def day_review_run(self, day: str, slot: str, book: dict | None = None) -> dict | None:
        """2.98: the AI day review (one at a time); saved to data/dayreview/<day>_<HHMM>.json."""
        from . import daybook
        lk = self.__dict__.setdefault("_day_review_lock", threading.Lock())
        if not lk.acquire(blocking=False):
            return None
        try:
            return daybook.review(self, self.data_dir, day, slot, book=book, log=self.log)
        except Exception as e:
            self.log(f"Day review failed: {e}")
            return None
        finally:
            lk.release()

    def briefs_view(self, day=None) -> dict:
        days = self.store.get("brief_days", []) or []
        day = day or (days[0] if days else dt.datetime.now(IST).date().isoformat())
        return {"day": day, "days": days, "pre": self.store.get(f"brief:{day}:pre"),
                "post": self.store.get(f"brief:{day}:post") or self.store.get(f"brief:{day}:post_sim"),
                "report": self.store.get(f"report:{day}")}

    # ------------------------------------------------------------ background: watcher + news
    def _watch_loop(self):
        """Auto-start at 9:00 on market days when logged in; remind to log in; briefs at 8:45 and 15:40.
        2.40: was named _watch, and a later `_watch` (the Sensex / Nasdaq list, 2.11) replaced it inside the class, so
        this loop never started (no 9:00 auto-start, health monitor, keep-awake or nightly Lab). Renamed; a test now
        fails on any method defined twice in a class."""
        while True:
            time.sleep(20)
            if getattr(self, "health", None) is not None:
                try:
                    self.health.tick()
                except Exception as e:
                    self.log(f"Health monitor error: {e}")
            if getattr(self, "indication", None) is not None:      # 2.40: starts its own thread when a slot is due
                try:
                    self.indication.tick()
                except Exception as e:
                    self.log(f"Market indication error: {e}")
            try:                                     # 2.42: candle-forecast models trained by themselves (child process)
                self.next_candle().cast().ensure()
            except Exception as e:
                if self._every("cast_ensure_err", 3600, clock_time=False):
                    self.log(f"Candle forecast training check: {e}")
            try:                                     # 2.54: your line book (smart chart lines), rebuilt while the scanner rests
                if not self.running and self._every("line_book_watch", 1800, clock_time=False):
                    from .linegrade import maybe_rebuild as _line_book
                    _line_book(self.data_dir, False, self.log)
            except Exception as e:
                if self._every("line_book_err", 3600, clock_time=False):
                    self.log(f"Line book rebuild: {e}")
            try:                                     # 3.43: the Nazar list while the scanner rests (closed / before the open)
                if not self.running and self._every("nazar_watch", 60, clock_time=False):
                    self._nazar_tick(dt.datetime.now(IST))
            except Exception as e:
                if self._every("nazar_watch_err", 3600, clock_time=False):
                    self.log(f"Nazar list: {e}")
            try:                                     # 4.07: daily candles, every share's analysis, the 15:18 look (its own thread)
                self.swing_account().start()
            except Exception as e:
                if self._every("swing_err", 3600, clock_time=False):
                    self.log(f"Swing: {e}")
            try:                                     # 2.42: a safe copy of the databases once a day after the close
                from . import backup
                backup.tick(self)
            except Exception as e:
                if self._every("backup_err", 3600, clock_time=False):
                    self.log(f"Backup error: {e}")
            try:
                c = self.cfg()["live"]
                now = dt.datetime.now(IST)
                today = now.date().isoformat()
                if now.weekday() < 5 and c.get("briefs"):
                    if dt.time(8, 45) <= now.time() < dt.time(9, 15) and ("pre", today) not in self.brief_done:
                        self.brief_done.add(("pre", today))
                        self.context.refresh_daily()
                        self.context.refresh_global()
                        self.make_brief("pre")
                if now.time() >= dt.time(15, 50) and ("badfill", today) not in self.brief_done and not self.running \
                        and not is_practice(self.source or c["source"]):
                    self.brief_done.add(("badfill", today))       # 3.76: today's fills at a frozen quote (live/badfill.py)
                    try:
                        from . import badfill as _bf
                        _bf.run(self.store, self.data_dir, log=self.log)
                    except Exception as e:
                        self.log(f"Frozen-quote fill check failed: {e}")
                if now.time() >= dt.time(15, 50) and ("paths", today) not in self.brief_done and not self.running:
                    self.brief_done.add(("paths", today))          # 2.45: trade journeys from today's recording
                    threading.Thread(target=self._trade_paths, daemon=True, name="trade-paths").start()
                try:                                       # 2.77: the strict test on the day's bench trades (live/strict.py)
                    from . import strict as _st
                    if now.weekday() < 5 and now.strftime("%H:%M") >= str(_st.cfg()["run_after"]) \
                            and ("strict", today) not in self.brief_done and not self.running:
                        self.brief_done.add(("strict", today))
                        threading.Thread(target=self.strict_run, daemon=True, name="strict-test").start()
                except Exception as e:
                    self.log(f"Strict test not started: {e}")
                try:                                       # 3.22: the decision score re-checked against the quality score alone
                    if now.weekday() < 5 and now.time() >= dt.time(15, 50) and not self.running \
                            and ("decision", today) not in self.brief_done and not is_practice(self.source or c["source"]):
                        self.brief_done.add(("decision", today))
                        from .decision import run as _drun
                        threading.Thread(target=_drun, args=(self.data_dir, self.source or c["source"], self.log), daemon=True,
                                         name="decision-check").start()
                except Exception as e:
                    self.log(f"Decision score check not started: {e}")
                try:                                       # 3.26: the excursion book (each closed trade's peak), once a day
                    from . import excursion as _exc
                    if _exc.due(now, self.brief_done) and not self.running and not is_practice(self.source or c["source"]):
                        self.brief_done.add(("excursion", today))
                        threading.Thread(target=_exc.build, args=(self.data_dir, self.source or c["source"], self.log, today),
                                         daemon=True, name="excursion-book").start()
                except Exception as e:
                    self.log(f"Excursion book not started: {e}")
                try:                                       # 3.69: what the system knows this morning, for unseen replays
                    from . import snapshots as _sn
                    ses69 = SESSION.session(now.date())
                    if ses69 and not is_practice(self.source or c["source"]) and ("model_snapshot", today) not in self.brief_done \
                            and now < ses69["close"]:
                        self.brief_done.add(("model_snapshot", today))
                        n_sn = _sn.take(self.data_dir, today)
                        if n_sn:
                            self.log(f"Model snapshot for unseen replays: {n_sn} files as of this morning")
                except Exception as e:
                    self.log(f"Model snapshot not taken: {e}")
                try:                                       # 3.62: recorded days' closes after the auction, once a day
                    from . import closes as _cls
                    if self.uni and not is_practice(self.source or c["source"]) and ("closes_backfill", today) not in self.brief_done:
                        self.brief_done.add(("closes_backfill", today))
                        n_bf = _cls.backfill(self)
                        if n_bf:
                            self.log(f"Closing prices after the auction filled from {n_bf} recorded day(s)")
                except Exception as e:
                    self.log(f"Closing prices from the recordings not filled: {e}")
                try:                                       # 3.62: yesterday's official closes from the feed's previous close
                    from . import closes as _cls
                    if not is_practice(self.source or c["source"]) and _cls.due_official(now, self.brief_done, self.running):
                        nifty = self.uni.underlyings.get("NIFTY") if self.uni else None
                        ii = self.state.get(nifty.key) if (nifty is not None and self.state) else None
                        t915 = now.replace(hour=9, minute=15, second=0, microsecond=0).timestamp()
                        if ii is not None and ii.cp and (ii.t or 0) >= t915:
                            self.brief_done.add(("closes_official", today))
                            n_off = _cls.capture_official(self, now.date())
                            self.log(f"Official closes of the last session saved for {n_off} symbols")
                except Exception as e:
                    self.log(f"Official closes not saved: {e}")
                try:                                       # 3.59 / 3.60: the shadow tests after the close (live/exitshadow.py:
                    from . import exitshadow as _xs        # opening doors, effort vs result, then the exit shadow)
                    if _xs.due(now, self.brief_done) and not self.running and not is_practice(self.source or c["source"]):
                        self.brief_done.add(("exit_shadow", today))
                        threading.Thread(target=_xs.build_all, args=(self.data_dir, self.source or c["source"], self.log, today),
                                         daemon=True, name="exit-shadow").start()
                except Exception as e:
                    self.log(f"Exit shadow not started: {e}")
                try:                                       # 3.30.7: an earlier day's recording still sqlite (its close failed)
                    if ("rec_fix", today) not in self.brief_done and not self.running:
                        self.brief_done.add(("rec_fix", today))
                        n_rf = self._finalize_leftover_recordings(today)
                        if n_rf:
                            self.log(f"Saved {n_rf} earlier day(s) recording that the close had not saved")
                except Exception as e:
                    self.log(f"Earlier days' recordings not saved: {e}")
                try:                                       # 3.30.5: trades left open on an earlier day, also with no session
                    if ("stale", today) not in self.brief_done and not self.running:
                        self.brief_done.add(("stale", today))
                        n_st = self._settle_stale_all(now)
                        if n_st:
                            self.log(f"Closed {n_st} paper trade(s) left open on an earlier day, at that day's recorded prices")
                except Exception as e:
                    self.log(f"Paper trades left open on an earlier day not closed: {e}")
                try:                                       # 3.19 / 3.20: today's alert quality score learned before the first alert
                    if now.weekday() < 5 and not self.running and ("quality", today) not in self.brief_done:
                        self.brief_done.add(("quality", today))
                        from .quality import model as _qmodel
                        _qmodel(self.data_dir, self.source or c["source"], self.log)
                except Exception as e:
                    self.log(f"Alert quality not learned: {e}")
                try:                                       # 2.98: the AI day review at the set times (13:30, after the close)
                    slot = self._day_review_slot(now, self.source or c["source"])
                    if slot:
                        threading.Thread(target=self.day_review_run, args=(today, slot), daemon=True,
                                         name="day-review").start()
                except Exception as e:
                    if self._every("day_review_err", 3600, clock_time=False):
                        self.log(f"Day review not started: {e}")
                try:                                       # 3.05: the accounts' scorecard against the main account
                    if self._review_due(now, self.source or c["source"]):
                        threading.Thread(target=self.accounts_review, args=(today,), daemon=True, name="accounts-review").start()
                except Exception as e:
                    if self._every("review_err", 3600, clock_time=False):
                        self.log(f"Accounts scorecard not started: {e}")
                try:                                       # 3.01: Pro learns from the day, after the close, once
                    if self._pro_learn_due(now, self.source or c["source"]):
                        threading.Thread(target=self.pro_learn, args=(today,), daemon=True, name="pro-learn").start()
                except Exception as e:
                    if self._every("pro_learn_err", 3600, clock_time=False):
                        self.log(f"Pro learning not started: {e}")
                lab_on = (self.cfg().get("lab") or {}).get("nightly", True)
                if lab_on and now.time() >= dt.time(16, 15) and ("lab", today) not in self.brief_done and not self.running:
                    self.brief_done.add(("lab", today))
                    threading.Thread(target=self._nightly_lab, daemon=True).start()
                if c["source"] != "upstox" or not c.get("auto_start"):
                    continue
                ses = SESSION.session(now.date())        # 2.48: the NSE calendar (special sessions too)
                if not ses or not (ses["start_scanner"] <= now < ses["close"] - dt.timedelta(minutes=5)):
                    continue
                if self.manual_stop_day == now.date() or self.closed_day == now.date():
                    continue
                if self.running and self.source == "replay" and self.tokens.load():
                    self.log("The live market is starting: the replay stops")     # 2.76: the real market comes first
                    self.stop(manual=False)
                if self.running:
                    continue
                sf = getattr(self, "_start_fail", None)     # 2.79: no internet last time: wait 1, 2, ... up to 5 minutes
                if sf and time.time() - sf[0] < min(300, 60 * sf[1]):
                    continue
                if self.tokens.load():
                    if not sf:
                        self.log(f"Auto-starting live scanner: {ses['name']} {ses['open']:%H:%M}-{ses['close']:%H:%M}")
                    self.start("upstox")
                elif self.reminded_day != now.date():
                    self.reminded_day = now.date()
                    self.status.update(state="login_needed", message="Log in with Upstox to start today's live scanner")
                    self.telegram.send("🔑 Stockway: log in with Upstox to start today's live scanner (open the app → Live).")
            except Exception as e:
                self.log(f"Watcher error: {e}")

    def strict_run(self) -> dict:
        """2.77: the strict test (live/strict.py) on every closed test-bench trade of the real market."""
        from . import strict as _st
        try:
            return _st.run(self.data_dir, "upstox", log=self.log)
        except Exception as e:
            self.log(f"Strict test failed: {e}")
            return {"error": str(e)}

    def _trade_paths(self):
        """2.45: every bench signal of the recorded days held to 15:15 (live/paths.py), in a low-priority child process."""
        try:
            from lab import proc
            proc.run("paths", self.data_dir, log=lambda m: self.log(f"Journeys: {m}"), pause=self.lab_paused)
        except Exception as e:
            self.log(f"Trade journeys failed: {e}")
        try:                                             # 2.58: then the multiverse on every recorded day (incl. today)
            from lab import proc
            proc.run("multiverse", self.data_dir, log=lambda m: self.log(m), pause=self.lab_paused)
        except Exception as e:
            self.log(f"Multiverse failed: {e}")
        try:                                             # 2.65: then the evening AI analyst reads the whole day
            if (self.cfg().get("ai") or {}).get("analyst", True):
                from .analyst import run as _analyst
                _analyst(self, self.data_dir, log=self.log)
        except Exception as e:
            self.log(f"Evening analyst failed: {e}")

    def lab_paused(self) -> bool:
        """2.80: automatic Lab work (the nightly chain, journeys, multiverse) waits or is frozen from 15 minutes before an
        NSE session opens to 5 minutes after it closes (config.yaml lab: pause_in_market, pause_before_min,
        resume_after_min), so the live scanner has the Mac to itself. Runs started by hand are never paused."""
        lab = self.cfg().get("lab") or {}
        if not lab.get("pause_in_market", True):
            return False
        now = dt.datetime.now(IST)
        ses = SESSION.session(now.date())
        if not ses:
            return False
        a = ses["open"] - dt.timedelta(minutes=int(lab.get("pause_before_min", 15)))
        b = ses["close"] + dt.timedelta(minutes=int(lab.get("resume_after_min", 5)))
        return a <= now < b

    def _recorded_research(self, log):
        """3.47 (Mandeep, 11 Dec 2026: "bas live recorded days, jisme barik se barik information analysis ke liye hogi"):
        the research on the app's own recorded days runs every night, whether or not the Lab's option history is on
        this Mac: the Fusion Lab (every alert type x every recorded fact, judged on days it never saw; the AI's new
        combos on the training days first). Before 3.47 it sat behind the history check and never ran without it.
        4.00 (Mandeep, 27 Dec 2026: "set-up kam hon but proven"): then Proof: the few written setups judged on the days
        after they were written; once a week the AI looks for new ones instead of joining old alerts every evening."""
        try:
            from lab import fusionlab as _fl35, proc, proof as _pf40
            if _pf40.cfg()["ai"].get("fusion_combos", True) and self.ai.enabled() and (Path(self.data_dir) / _fl35.OUT).exists():
                q35 = _fl35.ask_ideas(self.data_dir, self.ai)
                log(f"Fusion Lab: the AI proposed {q35.get('queued', 0)} new combos")
            proc.run("fusion", self.data_dir, log=log, pause=self.lab_paused)
        except Exception as e:
            log(f"Fusion Lab failed: {e}")
        try:
            from lab import proc as _p40, proof as _pf40b
            if _pf40b.cfg()["on"]:
                _p40.run("proof", self.data_dir, log=log, pause=self.lab_paused)
                if self.ai.enabled() and _pf40b.ask_ideas(self.data_dir, self.ai, log=lambda m: log(f"Proof: {m}"))["new"]:
                    _p40.run("proof", self.data_dir, log=log, pause=self.lab_paused)
        except Exception as e:
            log(f"Proof failed: {e}")
        try:                                             # 3.70: the AI's new stacks from the replayed days, before tonight's
            from lab import replaylab as _rl70           # replays (so those are unseen for them); one call, after a new day
            if self.ai.enabled() and (self.cfg().get("lab") or {}).get("replay_ideas", True):
                q70 = _rl70.ask_ideas(self.data_dir, self.ai, log=log)
                if q70.get("why"):
                    log(f"Replay Lab: no new AI stacks ({q70['why']})")
        except Exception as e:
            log(f"Replay Lab AI stacks failed: {e}")
        try:                                             # 3.69: the recorded days replayed unseen through the whole system
            from lab import proc as _p69
            _p69.run("replay_lab", self.data_dir, log=log, pause=self.lab_paused)
        except Exception as e:
            log(f"Replay Lab failed: {e}")
        try:                                             # 3.96: the replayed day's ticks packed (every line checked), then a
            from lab import proc as _p96                 # locked copy in Mandeep's own private bucket, when that is set up
            _p96.run("tape_cloud", self.data_dir, log=log, pause=self.lab_paused)
        except Exception as e:
            log(f"Packing / cloud copy failed: {e}")

    def _nightly_lab(self):
        """Every evening: the research on the recorded days (3.47: always), then, when the Lab's option history is on
        this Mac, fetch new expiries (if logged in), switch off rules losing money live, ask Claude for a few new ideas
        and a research round on the history. Results on the Fusion Lab and Strategy Lab pages. Paper only."""
        from lab import factory
        log = lambda m: self.log(f"Strategy Lab: {m}")
        self._recorded_research(log)
        try:
            hist = self.data_dir / "history"
            if not any(hist.glob("*/raw_*.parquet")):
                return
            tok = (self.tokens.load() or {}).get("access_token")
            if tok:
                try:
                    from lab.upstox_hist import download
                    end = dt.date.today() - dt.timedelta(days=1)
                    download(tok, self.data_dir, start=end - dt.timedelta(days=45), end=end, log=lambda m: None)
                except Exception as e:
                    log(f"new history not fetched ({e})")
            off = factory.apply_live_record(self.data_dir, self.factory_live_record())
            if off:
                log(f"switched off {len(off)} rule(s) that lost money in live paper trading: {', '.join(off)}")
            if self.ai.enabled() and (self.cfg().get("lab") or {}).get("claude_ideas", True):
                try:
                    q = factory.ask_ideas(self.data_dir, self.ai, auto=True)
                    log(f"Claude proposed {q['queued']} new rules")
                except Exception as e:
                    log(f"no Claude ideas tonight ({e})")
            try:                                          # library / book setups this Lab has not tested yet
                from lab import library
                q = factory.queue_untested(self.data_dir, library.rules(), source="library")
                if q["queued"]:
                    log(f"{q['queued']} untested library / book rules queued")
            except Exception as e:
                log(f"library not queued ({e})")
            from lab import proc                          # 2.38: in its own low-priority process (the app stays quick)
            try:                                          # 2.60: mass search first; its best go to tonight's exams
                proc.run("mass", self.data_dir, log=log, pause=self.lab_paused)
            except Exception as e:
                log(f"Mass search failed: {e}")
            try:                                          # 2.66: the day-type forecaster learns from the same bar table
                proc.run("daytype", self.data_dir, log=log, pause=self.lab_paused)
            except Exception as e:
                log(f"Day-type forecaster failed: {e}")
            try:                                          # 3.14: the 11:00 check's odds from the 1-minute history
                proc.run("extremes", self.data_dir, log=log, pause=self.lab_paused)
            except Exception as e:
                log(f"11:00 check study failed: {e}")
            try:                                          # 3.31: big move ahead from the option history (shadow)
                proc.run("bigmove", self.data_dir, log=log, pause=self.lab_paused)
            except Exception as e:
                log(f"Big move model failed: {e}")
            for job32 in ("reach", "nextopen"):           # 3.32: target odds / day's high-low in, the next-day opening map
                try:
                    proc.run(job32, self.data_dir, log=log, pause=self.lab_paused)
                except Exception as e:
                    log(f"{job32} failed: {e}")
            try:                                          # 3.31: the correlation map (which stocks move together)
                proc.run("peers", self.data_dir, log=log, pause=self.lab_paused)
            except Exception as e:
                log(f"Correlation map failed: {e}")
            try:                                          # 3.31: expected size of the next index day (pre-open facts)
                proc.run("expmove", self.data_dir, log=log, pause=self.lab_paused)
            except Exception as e:
                log(f"Expected move failed: {e}")
            try:                                          # 3.31: news reaction book (NSE announcements x the option history)
                proc.run("newsreact", self.data_dir, log=log, pause=self.lab_paused)
            except Exception as e:
                log(f"News reaction book failed: {e}")
            cap16 = float((self.paper.cfg if self.paper else {}).get("capital") or 500000)    # the capital set in the app
            for job16 in ("disha_data", "disha", "router_lab"):    # 3.16: sources, direction read, the Day Router's test
                try:
                    proc.run(job16, self.data_dir, log=log, pause=self.lab_paused, **({"capital": cap16} if job16 == "router_lab" else {}))
                except Exception as e:
                    log(f"{job16} failed: {e}")
            try:                                          # 3.58: on too few recorded days it waits; the rest still run
                proc.run("factory", self.data_dir, log=log, n_random=6000, n_mutate=3000, pause=self.lab_paused)
            except Exception as e:
                log(f"Rule search: {e}")
            try:                                          # 2.73: which live rule fits which market situation
                proc.run("situation", self.data_dir, log=log, pause=self.lab_paused)
            except Exception as e:
                log(f"Situation picker failed: {e}")
            try:
                proc.run("mlstrat", self.data_dir, log=log, pause=self.lab_paused)
            except Exception as e:
                log(f"ML strategies failed: {e}")
            try:                                          # 2.87: Trend Rider on every Lab day (reports only)
                proc.run("rider", self.data_dir, log=log, pause=self.lab_paused)
            except Exception as e:
                log(f"Trend Rider test failed: {e}")
            try:                                          # 2.93: which candle patterns pay, in which situation (shadow)
                proc.run("patlearn", self.data_dir, log=log, pause=self.lab_paused)
            except Exception as e:
                log(f"Pattern learning failed: {e}")
            self._fact_rules = (0.0, [])
        except Exception as e:
            log(f"nightly run failed: {e}")

    def _news_loop(self):
        time.sleep(5)
        while True:
            try:
                if self.running and self.source == "replay":     # 2.76: the replayed day's headlines come from its recording
                    time.sleep(30)
                    continue
                if self.cfg()["live"].get("news"):
                    new = self.news.fetch(self.words or {})
                    new += self._dhan_news()
                    if new and self.running and self.recorder is not None:      # 2.31 data vault: every headline
                        try:
                            tape.emit(self, "news", list(new))
                            self.recorder.news(new, time.time())
                        except Exception:
                            pass
                    for n in new:
                        if n["syms"] and self.running and n["ts"] > time.time() - 1800:
                            self._news_alert(n)
                    try:                                  # 2.64: the news radar (fast AI), graded 30 min later; shadow
                        if self.running and (self.cfg().get("ai") or {}).get("news_radar", True):
                            self.radar_news.add(new)
                            self.radar_news.run(self.metrics or {}, sorted(self.uni.underlyings) if self.uni else [])
                            self.radar_news.grade(self.metrics or {})
                    except Exception as e:
                        if self._every("news_radar_err", 600, clock_time=False):
                            self.log(f"News radar skipped: {e}")
            except Exception as e:
                self.log(f"News fetch failed: {e}")
            now = dt.datetime.now(IST)
            busy = now.weekday() < 5 and dt.time(8, 30) <= now.time() <= dt.time(15, 30)
            time.sleep(60 if busy else 300)            # every minute in market hours: news reaches alerts fast

    def _replay_news(self, items: list):
        """2.76: the replayed day's headlines as they were seen; a fresh one with a stock in it is a news alert, as live."""
        now = self.clock.ts()
        for n in items:
            if n["title"] in self.news.seen and any(x["title"] == n["title"] for x in self.news.items):
                continue
            self.news.items = ([n] + self.news.items)[:300]
            if n.get("syms") and n.get("ts", 0) > now - 1800 and self.running:
                try:
                    self._news_alert(n)
                except Exception as e:
                    if self._every("replay_news_err", 600, clock_time=False):
                        self.log(f"Replay headline skipped: {e}")

    def _dhan_news(self) -> list:
        """Dhan's headlines into the same news list (symbols from Dhan's tags + the app's name matching)."""
        if not self.dhan_intel:
            return []
        from .notify import match_symbols, tone
        added = []
        for n in self.dhan_intel.news():
            if n["title"] in self.news.seen:
                continue
            self.news.seen.add(n["title"])
            syms = sorted(set(n.pop("dhan_syms")) | set(match_symbols(n["title"], self.words or {})))[:5]
            added.append({**n, "syms": syms, "tone": tone(n["title"])})
        if added:
            self.news.items = sorted(added + self.news.items, key=lambda x: -x["ts"])[:300]
        return added

    def _news_alert(self, n):
        sym = n["syms"][0]
        if self.uni and sym in self.uni.underlyings and not self.uni.underlyings[sym].is_index:
            d = "up" if n["tone"] > 0 else "down" if n["tone"] < 0 else "neutral"
            m = self.metrics.get(sym) or {"sym": sym}
            a = {"sym": sym, "kind": "news", "direction": d, "severity": 1, "title": f"News: {n['title'][:110]}",
                 "detail": f"{n['source']}. {sym} {m.get('chg_pct') or 0:+.2f}% now.", "price": m.get("spot"),
                 "data": {"link": n["link"]}}
            self._emit_safe(a, self.clock.now(), self.cfg()["live"])

    # ------------------------------------------------------------ views for the API
    @staticmethod
    def slim(m) -> dict:
        f = m.get("fut") or {}
        o = m.get("opt") or {}
        fl = m.get("flow") or {}
        v = m.get("vol") or {}
        return {"sym": m["sym"], "name": m["name"], "is_index": m["is_index"], "spot": m["spot"], "chg_pct": m.get("chg_pct"),
                "rel_vol": m.get("rel_vol"), "ret_5m": m.get("ret_5m"), "ret_15m": m.get("ret_15m"),
                "vs_vwap_pct": m.get("vs_vwap_pct"), "day_h": m.get("day_h"), "day_l": m.get("day_l"),
                "buildup": f.get("buildup_label"), "buildup_sign": f.get("buildup_sign"), "fut_oi_chg": f.get("oi_chg_pct"),
                "atm_iv": o.get("atm_iv"), "iv_chg_15m": o.get("iv_chg_15m"), "pcr": o.get("pcr"),
                "iv_hv": v.get("iv_hv"), "flow": fl.get("delta_pct_5m"),
                "unusual": len(o.get("unusual") or []), "score": m.get("score"), "heat": m.get("heat"), "lot": m.get("lot"),
                "px_ts": (m["ltt"] / 1000) if m.get("ltt") else m.get("t")}   # 2.49: when this price was traded

    def record_view(self, m) -> dict:
        x = self.slim(m)
        o = m.get("opt") or {}
        x.update({k: o.get(k) for k in ("max_pain", "support", "resistance", "straddle")}, vwap=m.get("vwap"),
                 regime=(m.get("regime") or {}).get("code"), gex=(m.get("gex") or {}).get("net_cr"))
        return x

    @staticmethod
    def index_view(m) -> dict:
        o = dict(m.get("opt") or {})
        o.pop("rows", None)
        g = dict(m.get("gex") or {})
        g.pop("profile", None)
        return {**{k: v for k, v in m.items() if k not in ("opt", "gex")}, "opt": o, "gex": g or None}

    def display_paper(self):
        """Use the entry account for both the sidebar and Live. Never substitute main if A is unavailable."""
        if not self.paper or (is_practice(self.source) and not isinstance(self.paper, PaperSettings)):
            return self.paper
        group = getattr(self, "books", None)
        return group.books.get(group.entry_only) if group else None

    def snapshot(self, since_id=0) -> dict:
        now = self.clock.now()
        feed = None
        if self.feed:
            feed = {"connected": self.feed.connected, "msgs": self.feed.msgs,
                    "last_msg_age": round(time.time() - self.feed.last_msg, 1) if self.feed.last_msg else None,
                    "subs": self.feed.counts(), "lag_ms": round(getattr(self.feed, "lag_ms", None) or 0) if getattr(self.feed, "lag_ms", None) is not None else None}
            if hasattr(self.feed, "view"):                # 2.52: the backup feed (Kite) and the cross-check
                try:
                    feed["router"] = self.feed.view()
                except Exception:
                    pass
            prim = getattr(self.feed, "primary", None)     # 2.71: the Upstox feed process (mode, alive, pipe delay)
            if prim is not None and hasattr(prim, "view"):
                try:
                    feed["reader"] = prim.view()
                except Exception:
                    pass
        new = [a for a in self.alerts_mem if a["id"] > since_id][:100]
        ps = None
        shown = self.display_paper()
        if shown:                                       # 2.72: at most once a second (every open page asks every second)
            from .paper import VER as _PV
            memo = getattr(self, "_snap_ps", None)
            if memo and memo[0] == (_PV[0], shown.source) and time.time() - memo[1] < 1.0:
                ps = memo[2]
            else:
                ps = shown.summary(self.state)
                self._snap_ps = ((_PV[0], shown.source), time.time(), ps)
        cv = self.context.view()
        rp = None
        if self.source == "replay" and self.replay:      # 2.76: which day, how fast, how far
            rp = {**self.replay, "progress": self.feed.progress() if self.feed and hasattr(self.feed, "progress") else None,
                  "waits": getattr(self.feed, "waits", 0) if self.feed else 0}
        return {"status": {**self.status, "running": self.running, "logged_in": bool(self.tokens.load()),
                           "feed": feed, "ticks": self.state.tick_count if self.state else 0, "replay": rp},
                "clock": now.isoformat(), "mins": minutes_since_open(now), "fetched": time.time(),
                "session": {**SESSION.view(), "paused_today": self.manual_stop_day == dt.datetime.now(IST).date(),
                            "auto_start": bool(self.cfg()["live"].get("auto_start", True))},
                "nse": self._nse_state(),
                "indication": self.indication.view() if getattr(self, "indication", None) is not None else None,
                "indices": self.index_cards(), "vix": self._vix(),
                "alerts": new, "pulse": self.pulse if self.running or not self._last_session() else
                {**self.pulse, "lines": self.pulse.get("lines") or self._last_session().get("pulse") or []},
                "movers": self._movers() if self.metrics else self._last_session().get("movers"),
                "market": self.market or ({} if self.running else self._last_session().get("market") or {}),
                "last_session": None if self._indices() else {"asof": self._last_session().get("asof"), "day": self._last_session().get("day")},
                "context": {"fii_dii": cv["fii_dii"], "global": cv["global"], "ban": cv["ban"],
                            "fii": next((r for r in ((cv["participants"] or {}).get("rows") or []) if r["who"] == "FII"), None),
                            "fii_date": (cv["participants"] or {}).get("date")},          # 3.74: which day's report
                "paper": {"open": len(ps["open"]), "net": ps["net"], "unreal": ps["unreal"], "n": ps["n"],
                          "win_rate": ps["win_rate"], "guard": ps.get("guard")} if ps else None,
                "news": self.news.items[:12], "ai": {"enabled": self.ai.enabled(), "used": self.ai.used,
                                                     "error": self.ai.last_error},
                "watch": self._watch(), "extra": self.extra_indices(),
                "depth": {k: self.depth.view(k) for k in self.depth.ids} if self.depth else None,
                "dhan": {"depth": dict(self.depth.status) if self.depth else None,
                         "options_feed": self.dhanfeed.view() if self.dhanfeed is not None else None,      # 3.83 shadow
                         "book": self.book.state() if self.book is not None else None,                      # 3.86
                         "chains": self.dhanchain.view() if self.dhanchain is not None else None,           # 3.87
                         "records": self.dhanrec.view() if self.dhanrec is not None else None,             # 3.89
                         "cas": self.dhancas.view() if self.dhancas is not None else None,                 # 3.89
                         "next_expiry": self.nextexp.view() if self.nextexp is not None else None,         # 4.04
                         "movers": {k: len(v) for k, v in self.dhan_intel.movers.items()} if self.dhan_intel else None,
                         "in_play": sorted({x for v in self.dhan_intel.movers.values() for x in v[:5]})[:12] if self.dhan_intel else [],
                         "errors": dict(self.dhan_intel.errors) if self.dhan_intel else {}} if (self.depth or self.dhan_intel) else None,
                "px": {k: [round(m["spot"], 2), round(m.get("chg_pct") or 0, 2)] for k, m in (self.metrics or {}).items() if m.get("spot")}}

    WATCH = (("Nasdaq 100 fut", "NQ=F"), ("Dow fut", "YM=F"), ("S&P 500 fut", "ES=F"))

    def extra_indices(self) -> list:
        """Sensex (Upstox live, else Yahoo) and GIFT Nifty (NSE IX) next to Nifty and Bank Nifty."""
        out = []
        i = self.state.get(SENSEX_KEY) if self.state else None
        r = (getattr(self.world, "rows", {}) or {}).get("^BSESN") or {}
        if i and i.ltp:
            sx = {"name": "Sensex", "sym": "SENSEX", "spot": i.ltp, "chg_pct": (i.ltp / i.cp - 1) * 100 if i.cp else None,
                  "chg": i.ltp - i.cp if i.cp else None, "prev": i.cp, "day_h": i.day_h, "day_l": i.day_l, "src": "BSE, live (Upstox)"}
            out.append(sx)
        elif r.get("last") is not None:
            out.append({"name": "Sensex", "sym": "SENSEX", "spot": r["last"], "chg_pct": r.get("chg_pct"), "prev": r.get("prev"),
                        "chg": r["last"] - r["prev"] if r.get("prev") else None, "day_h": r.get("day_h"), "day_l": r.get("day_l"),
                        "src": "Yahoo, about 1 min behind"})
        if out:
            try:
                out[0].update(self.card_extras("SENSEX", out[0]["spot"], None, out[0].get("day_h"), out[0].get("day_l")))
            except Exception:
                pass
        g = dict(self.gift.get() or {})
        if g:
            nifty = (self.metrics.get("NIFTY") or {}).get("spot")
            saved = next((c for c in (self._last_session().get("indices") or []) if c.get("sym") == "NIFTY"), {})
            ref = nifty or saved.get("spot") or ((getattr(self.world, "rows", {}) or {}).get("^NSEI") or {}).get("last")
            if ref and g.get("spot"):
                # GIFT minus Nifty: while Nifty trades it is the futures premium; after the close it hints at the next open
                g["vs_nifty"] = round(g["spot"] - ref, 1)
                g["nifty_ref"] = round(ref, 2)
                g["vs_nifty_when"] = "now" if self.running and nifty else "close"
        out.append(g if g else {"name": "GIFT Nifty", "spot": None, "src": "NSE IX: loading…" if not self.gift.err else "NSE IX not reachable now"})
        try:                                          # 2.38: is it trading right now?
            from .marketclock import state as _mstate
            for c_ in out:
                c_["mkt"] = _mstate("GIFT" if c_.get("name") == "GIFT Nifty" else "NSE", last_ts=c_.get("ts"))
        except Exception:
            pass
        return out

    # ------------------------------------------------------------ Live page when the scanner is off (2.29)
    LAST_SESSION = "last_session.json"

    def card_extras(self, sym, spot, opt=None, day_h=None, day_l=None, prev_override=None) -> dict:
        """All-time / 52-week high and low (Yahoo) and merged support / resistance for an index card."""
        from .levels import key_levels
        from .world import YAHOO_INDEX
        from . import ta
        ext = (getattr(self.world, "extremes", {}) or {}).get(YAHOO_INDEX.get(sym, ""), {}) if self.world else {}
        try:                                             # 2.56.2: Yahoo's history too short (Midcap Select): the saved daily bars
            from .world import short_history
            if short_history(ext):
                ext = self._daily_extremes(sym, day_h, day_l) or {}
        except Exception:
            pass
        d = self.daily.get(sym) or (self._last_session().get("daily") or {}).get(sym) or {}
        h = d.get("htf") or {}
        prev = d.get("prev") or {}
        ph, pl, pc = prev.get("h") or h.get("prev_h"), prev.get("l") or h.get("prev_l"), prev.get("c") or h.get("prev_c")
        if prev_override and all(prev_override):         # market closed: the last session is "yesterday" for the next one
            ph, pl, pc = prev_override
            day_h = day_l = None
        cp = ta.cpr(ph, pl, pc)
        o = opt or {}
        named = [("Put OI wall", o.get("support")), ("Call OI wall", o.get("resistance")), ("Max pain", o.get("max_pain")),
                 ("Yesterday's high", ph), ("Yesterday's low", pl), ("Yesterday's close", pc),
                 ("Pivot", cp.get("P")), ("R1", cp.get("R1")), ("R2", cp.get("R2")), ("S1", cp.get("S1")), ("S2", cp.get("S2")),
                 ("Last week's high", h.get("pwh")), ("Last week's low", h.get("pwl")), ("20-day high", h.get("hi20")),
                 ("20-day low", h.get("lo20")), ("52-week high", ext.get("hi52")), ("52-week low", ext.get("lo52")),
                 ("All-time high", ext.get("ath")), ("Day high", day_h), ("Day low", day_l)]
        out = {"levels": key_levels(spot, named)}
        if ext:
            out["ext"] = {k: ext.get(k) for k in ("ath", "ath_date", "atl", "atl_date", "since", "hi52", "lo52")}
            if spot and ext.get("ath"):
                out["ext"]["from_ath_pct"] = round((spot / ext["ath"] - 1) * 100, 2)
        if h:
            out["trend"] = {"daily": h.get("trend"), "weekly": h.get("w_trend")}
        return out

    def _daily_extremes(self, sym, day_h=None, day_l=None) -> dict | None:
        """52-week (and, with 3+ years, all-time) high / low from the chart's saved daily bars (data/charts/SYM_D.json, kept by
        the chart from Dhan). Read from disk at most every 30 min; no network call here."""
        from .world import extremes_from_daily
        c = getattr(self, "_dext", None)
        if c is None:
            c = self._dext = {}
        hit = c.get(sym)
        if not hit or time.time() - hit[0] > 1800:
            rows = []
            try:
                rows = json.loads((Path(self.data_dir) / "charts" / f"{sym}_D.json").read_text()).get("rows") or []
            except Exception:
                rows = []
            hit = c[sym] = (time.time(), rows)
        return extremes_from_daily(hit[1], day_h, day_l)

    def index_cards(self) -> list:
        """Index cards: live while the scanner runs; otherwise the last session's (saved every minute), else Yahoo."""
        live = self._indices()
        if live:
            out = []
            for m in live:
                x = self.index_view(m)
                try:
                    x.update(self.card_extras(m["sym"], m.get("spot"), m.get("opt"), m.get("day_h"), m.get("day_l")))
                except Exception:
                    pass
                out.append(x)
            return out
        return self.closed_cards()

    def closed_cards(self) -> list:
        saved = self._last_session()
        cards = saved.get("indices") or []
        if not cards and self.world is not None:          # first run: Yahoo prices for the main indices
            from .world import YAHOO_INDEX
            names = {"NIFTY": "Nifty 50", "BANKNIFTY": "Bank Nifty", "FINNIFTY": "Fin Nifty", "MIDCPNIFTY": "Midcap Select"}
            for sym, t in YAHOO_INDEX.items():
                r = (self.world.rows or {}).get(t) or {}
                if sym in names and r.get("last"):
                    cards.append({"sym": sym, "name": names[sym], "is_index": True, "spot": r["last"], "chg_pct": r.get("chg_pct"),
                                  "day_h": r.get("day_h"), "day_l": r.get("day_l"), "opt": {}, "src": "Yahoo"})
        out = []
        for c in cards:
            c = dict(c)
            try:
                c.update(self.card_extras(c["sym"], c.get("spot"), c.get("opt"), c.get("day_h"), c.get("day_l"),
                                          prev_override=(c.get("day_h"), c.get("day_l"), c.get("spot"))))
            except Exception:
                pass
            c["closed"] = True
            c["asof"] = saved.get("asof")
            out.append(c)
        return out

    def _last_session(self) -> dict:
        f = self.data_dir / self.LAST_SESSION
        hit = getattr(self, "_ls_cache", None)
        try:
            mt = f.stat().st_mtime
        except OSError:
            return {}
        if hit and hit[0] == mt:
            return hit[1]
        try:
            d = __import__("json").loads(f.read_text())
        except Exception:
            d = {}
        self._ls_cache = (mt, d)
        return d

    def save_last_session(self):
        """The Live page's index cards, breadth, sectors and movers, kept for when the scanner is off."""
        import json
        if not self._indices() or is_practice(self.source):
            return
        if minutes_since_open(self.clock.now()) < 0:     # 2.38: before 9:15 the prices are yesterday's: keep the real session
            return
        d = {"asof": time.time(), "day": self.clock.now().date().isoformat(),
             "indices": [self.index_view(m) for m in self._indices()], "market": self.market,
             "daily": {m["sym"]: {"prev": (self.daily.get(m["sym"]) or {}).get("prev"), "htf": (self.daily.get(m["sym"]) or {}).get("htf")}
                       for m in self._indices()},
             "movers": self._movers() if self.metrics else None, "pulse": self.pulse.get("lines") or []}
        f = self.data_dir / self.LAST_SESSION
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, default=str))
        tmp.replace(f)

    def _nse_state(self) -> dict | None:
        """2.38: NSE open / closed / holiday now (rules/market_hours.json); the simulator is always 'open'."""
        if is_practice(self.source) and self.running:
            return {"session": "NSE", "open": True, "label": "Simulator" if self.source == "sim" else "Replay"}
        try:
            from .marketclock import state as _mstate
            last = getattr(self.state, "last_tick", None) if (self.running and self.state) else None
            return _mstate("NSE", last_ts=last or None)
        except Exception:
            return None

    def markets_board(self) -> dict:
        """World markets for the Live page: US, Asia, Europe, money and commodities (Yahoo, about a minute behind)."""
        from .world import LIVE_BOARD
        rows = (getattr(self.world, "rows", {}) or {}) if self.world else {}
        ext = (getattr(self.world, "extremes", {}) or {}) if self.world else {}
        groups = []
        for gname, items in LIVE_BOARD:
            out = []
            for name, t in items:
                if t == "_GIFT":
                    g = self.gift.get() or {}
                    if g.get("spot"):
                        out.append({"name": name, "ticker": "GIFT", "last": g["spot"], "chg_pct": g.get("chg_pct"), "day_h": g.get("day_h"),
                                    "day_l": g.get("day_l"), "ts": g.get("ts")})
                    continue
                r = rows.get(t) or {}
                if r.get("last") is None:
                    continue
                e_ = ext.get(t) or {}
                out.append({"name": name, "ticker": t, "last": r["last"], "chg_pct": r.get("chg_pct"), "prev": r.get("prev"),
                            "day_h": r.get("day_h"), "day_l": r.get("day_l"), "hi52": r.get("hi52") or e_.get("hi52"),
                            "lo52": r.get("lo52") or e_.get("lo52"), "ath": e_.get("ath"), "ts": r.get("live_ts"),
                            "asof": r.get("live_date") or r.get("asof"), "spark": (r.get("spark_day") or r.get("spark") or [])[-60:]})
            if out:
                groups.append({"group": gname, "items": out})
        try:                                          # 2.38: Open / Closed / Break for every card (rules/market_hours.json)
            from .marketclock import state as _mstate
            for g_ in groups:
                for x in g_["items"]:
                    x["mkt"] = _mstate(x["ticker"], last_ts=x.get("ts"))
        except Exception:
            pass
        try:
            pr = self.world.pressure() if self.world else None
        except Exception:
            pr = None
        return {"groups": groups, "pressure": pr, "updated": (getattr(self.world, "updated", {}) or {}).get("live"),
                "fetched": time.time()}

    def _watch(self) -> list:
        """Sensex, Nasdaq, Dow and S&P on the Live page (Yahoo 1-minute prices, about a minute behind)."""
        out = []
        rows = getattr(self.world, "rows", {}) or {}
        for name, t in self.WATCH:
            r = rows.get(t) or {}
            if r.get("last") is None:
                continue
            out.append({"name": name, "ticker": t, "last": r.get("last"), "chg_pct": r.get("chg_pct"),
                        "ts": r.get("live_ts"), "spark": r.get("spark_day")})
        return out

    def scanner(self) -> list:
        return [self.slim(m) for m in self.metrics.values()]

    def symbol(self, sym, expiry=None) -> dict | None:
        m = self.metrics.get(sym)
        if not m:
            return None
        chain = None
        try:
            exp = dt.date.fromisoformat(expiry) if expiry else None
            chain = self.chain(sym, max_age=20, expiry=exp)
        except PermissionError:
            raise
        except Exception as e:
            self.log(f"Chain for {sym} failed: {e}")
        g = self.gex.get(sym)
        if not g and chain and not expiry:
            g = gex(chain, m["spot"], self.clock.now())
        try:                                             # 2.71: streamed strikes show their live price, not the snapshot's
            from .stream import live_chain
            chain = live_chain(chain, self.state)
        except Exception:
            pass
        bars = self.state.bars.get(sym)
        u = self.uni.underlyings[sym]
        keys = {u.key, u.fut_key}
        prints = [{"ts": ts, "qty": q, "price": p, "side": s, "what": "futures" if k == u.fut_key else "shares"}
                  for ts, k, q, p, s in list(self.state.prints) if k in keys][-15:]
        ctx = self._ctx_for(sym, m)
        return {"metrics": m, "chain": chain, "gex": g, "regime": self.regimes.get(sym),
                "structure": {"up": structure("up", m, ctx), "down": structure("down", m, ctx)},
                "levels": {"up": levels(m, "up", self.state), "down": levels(m, "down", self.state)},
                "daily": {k: v for k, v in (self.daily.get(sym) or {}).items() if k != "iv_hist"},
                "prints": prints, "sector": self.context.sector_of(sym),
                "bars": [b[:6] for b in tuple(bars.bars)] if bars else [],
                "alerts": [a for a in self.alerts_mem if a["sym"] == sym][:30],
                "filings": [f for f in self.context.filings if f["sym"] == sym][:10],
                "news": [n for n in self.news.items if sym in n["syms"]][:10]}

    def _shadow_board(self, src):
        try:
            from .shadow import SQL, board
            with self.store.lock:
                self.store.db.executescript(SQL)
            return board(self.store, src)
        except Exception as e:
            return {"styles": [], "error": str(e)}

    def scorecard_view(self, source=None) -> dict:
        def _ys_note():
            try:
                from . import yardstick as _y
                return _y.note()
            except Exception:
                return ""
        src = source or self.source or self.cfg()["live"]["source"]
        sc = scorecard(self.store, src)
        rows = []
        for k, v in sc.items():
            if len(k) == 2:
                rows.append({"kind": k[0], "is_index": bool(k[1]), **v})
        rows.sort(key=lambda r: (-((r.get("decided") or 0) >= 10), -(r["hit_rate"] or 0)))
        recent = outcomes(self.store, src, limit=200)
        titles = {}
        if recent:
            ids = [r["alert_id"] for r in recent]
            with reading(self.store) as db_:
                q = f"SELECT id, title FROM alerts WHERE id IN ({','.join('?' * len(ids))})"
                titles = dict(db_.execute(q, ids).fetchall())
        for r in recent:
            r["title"] = titles.get(r["alert_id"])
            r.pop("features", None)
        graded = [r for r in recent if r["result"]]
        ranker = self.ranker or Ranker(self.data_dir, src, self.log)
        honest, md = {}, {"min_n": 20, "below": 0}
        try:                                         # 3.64: the one yardstick (live/yardstick.py): the bench's plain buy,
            from . import yardstick as _ys            # 1 lot, one copy of each option a day, with the Strict verdict
            md = _ys.cfg().get("money_demote") or md
            ys = _ys.by_kind(self.data_dir, src)
            honest = {k: {"n": v["n"], "net": v["net_sum"], "avg": v["net_avg"], "win_pct": round(v["win_pct"]),
                          "verdict": v["verdict"]} for k, v in ys.items() if "|" in k}
        except Exception:
            honest = {}
        for r_ in rows:
            r_["honest"] = honest.get(f"{r_['kind']}|{int(r_['is_index'])}")
            # 3.64 shadow: the money rule's word next to the hit rule (the hit rule still decides demotion)
            mn = int(md.get("min_n", 20))
            r_["money_rule"] = None if (r_.get("money_n") or 0) < mn else \
                ("would demote" if (r_.get("money") or 0) < float(md.get("below", 0)) else "keep")
        try:                                         # 3.74: the days the table and the recent list cover
            from .record import scorecard_span as _sspan
            span = _sspan(self.store, src)
        except Exception:
            span = {}
        rdays = sorted({str(r.get("day")) for r in graded if r.get("day")})
        return {"source": src, "rows": rows, "recent": recent[:120], "graded": len(graded), "honest": bool(honest),
                "span": span, "recent_span": {"first": rdays[0], "last": rdays[-1], "days": len(rdays)} if rdays else {},
                "overall": round(sum(r["result"] == "hit" for r in graded) / len(graded) * 100) if graded else None,
                "model": ranker.info, "recordings_mb": size_mb(self.data_dir), "exits": self._shadow_board(src),
                "rule": "With an option idea: hit = option +20% before −20% within 60 minutes. Without: price moves "
                        "about one 30-minute sigma in the alert's direction before the same against it. Neither = flat.",
                "money_rule": "3.64: worked / failed / neither are out of all graded alerts; money = +20 when +20% came "
                              "first, −20 when −20% came first, else the option's change at 60 minutes (average, % of the "
                              "premium). Worked % alone flatters fast-moving (near-expiry) options: they hit both sides.",
                "yardstick": _ys_note()}
