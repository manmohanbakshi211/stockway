"""The feed router (gun, 2.52): Upstox stays the main live feed; Kite runs next to it as a backup and a cross-check.

Mandeep, 10 Nov 2026: "let's do it" (Kite, Dhan and Upstox, each at its best). The engine talks to this router exactly
as it talked to the Upstox feed (start / stop / subscribe / unsubscribe / counts / connected / msgs / last_msg ...).
Every subscription is mirrored to Kite (the same instruments, mapped by exchange token). Then:

- Cross-check (always on, shadow): every few seconds the latest Kite price of each instrument is compared with the
  app's price (from Upstox) at the same moment: matches, mismatches beyond the tolerance, and which feed is behind.
- Failover (rules/feeds.json): 'shadow' only records when it would have switched and for how long; 'on' feeds the
  app from Kite while Upstox is quiet in market hours, and goes back as soon as Upstox speaks again; 'off' never.

Kite is optional: no keys, no login or any Kite failure leaves Upstox exactly as before (a bad backup can never break
the main feed). Market data only: nothing here places, changes or cancels an order.

3.85 (Mandeep, 18 Dec 2026: "jo dhan se aa rha hai vo sab main karo or upstox wala backup mein rakho. aur seedha live
karo"): with rules/feeds.json "dhan" main on, Dhan's Live Market Feed (live/dhanmain.py) is the main price feed and
Upstox the backup. Every subscription also goes to Dhan, plus the option strikes only Dhan streams (set_dhan_extra).
Per instrument: Dhan's tick reaches the app; an Upstox tick reaches it only when Dhan doesn't carry that instrument,
has been quiet on it for key_stale_s, or Upstox shows a newer trade than any applied (prices never go back in time);
otherwise only Upstox's greeks / IV / previous close / day range are kept and added to Dhan's next tick. When the whole
Dhan feed is quiet for healthy_s (no message), every Upstox tick passes again - the backup, with one log line each way.
"""
from __future__ import annotations

from . import tape

import collections
import json
import threading
import time
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "rules" / "feeds.json"
MODES = ("on", "off", "shadow")    # failover: use Kite / do nothing / only record
DEFAULTS = {"kite": {"enabled": True, "max_tokens": 2900, "mode": "full"}, "failover": "shadow", "failover_after_s": 8,
            "dhan": {"main": False, "valid_from": "9999-12-31", "connections": 2, "max_per_connection": 4800,
                     "stock_strikes": 3, "index_strikes": 12, "max_extra": 3000, "healthy_s": 5, "key_stale_s": 30,
                     "index_map": {}, "guard": {"min_compared": 50, "min_match_pct": 90.0, "recover_pct": 97.0}},
            "back_after_s": 3, "cross_check_every_s": 5, "same_moment_s": 2, "stale_s": 30,
            "tol_pct": {"index": 0.05, "future": 0.15, "stock": 0.15, "option": 2.0}, "index_map": {}}
_C: dict = {}


def cfg() -> dict:
    try:
        mt = FILE.stat().st_mtime
        if _C.get("mt") != mt:
            _C.update(mt=mt, cfg={**DEFAULTS, **json.loads(FILE.read_text())}, error=None)
    except Exception as e:
        _C.update(error=str(e), cfg=_C.get("cfg") or dict(DEFAULTS))
    return _C["cfg"]


class BackupNotReady(Exception):
    """The backup can't start yet (no keys, no login today): status 'off' or 'login_needed' and a plain message."""

    def __init__(self, status: str, msg: str):
        super().__init__(msg)
        self.status = status


def kind_of(key: str, by_key: dict | None) -> str:
    """index / future / stock / option, for the cross-check tolerance."""
    if key.startswith(("NSE_INDEX|", "BSE_INDEX|")):
        return "index"
    k = (by_key or {}).get(key)
    if k:
        return {"FUT": "future", "OPT": "option", "UND": "stock", "VIX": "index"}.get(k[0], "stock")
    return "stock" if key.startswith("NSE_EQ|") else "option"


SUP = ("delta", "gamma", "theta", "vega", "iv", "cp", "day_o", "day_h", "day_l")   # 3.85: what Upstox adds to Dhan's ticks


def dhan_cfg() -> dict:
    return {**DEFAULTS["dhan"], **(cfg().get("dhan") or {})}


class FeedRouter:
    def __init__(self, primary, on_ticks, log=print, backup_factory=None, state_get=None, is_open=None, by_key=None,
                 mode_fn=None, dhan=None, dhan_map=None, dhan_on_fn=None):
        """primary: the Upstox feed (its on_ticks is taken over). backup_factory(on_ticks, on_status) -> (KiteFeed, map)
        or raises / returns None: called in its own thread so the main feed never waits for Kite."""
        self.primary = primary
        primary.on_ticks = self._on_primary
        self.on_ticks, self.log = on_ticks, log
        self.backup_factory, self.state_get = backup_factory, state_get
        self.is_open = is_open or (lambda: True)
        self.by_key = by_key or {}
        self.mode_fn = mode_fn                  # your setting (Live setup) wins over rules/feeds.json
        self.backup = None
        self.k2u: dict = {}                     # Kite token -> Upstox key
        self.u2k: dict = {}                     # Upstox key -> Kite token
        self.backup_status, self.backup_msg = "off", "Kite not set up"
        self.kite_last: dict = {}               # Upstox key -> (ltp, ltt_ms, received)
        self.primary_last = 0.0
        self.active = "upstox"
        self.switches = 0
        self.covered_s = 0.0
        self.would = collections.deque(maxlen=50)   # shadow: when Kite would have taken over, and for how long
        self._out_since = None
        self.cross: dict = {}
        self.stop_flag = threading.Event()
        self.lock = threading.Lock()
        # 3.85: Dhan as the main feed (live/dhanmain.py), Upstox the backup. dhan_map(key) -> (seg, sid, code) or None
        self.dhan, self.dhan_map = dhan, dhan_map
        if dhan is not None:
            dhan.on_ticks = self._on_dhan
        self.dhan_extra: set = set()            # options only Dhan streams (beyond Upstox's budget)
        self.arb = threading.Lock()
        self.last_s: dict = {}                  # key -> the newest trade second already applied (either feed)
        self.d_seen: dict = {}                  # key -> when Dhan last sent it
        self.sup: dict = {}                     # key -> Upstox's extra fields (greeks, IV, previous close, day range)
        self.d_px: dict = {}                    # key -> (Dhan ltp, trade second) for the cross-check
        self.u_px: dict = {}                    # key -> (Upstox ltp, trade second)
        self.n = collections.Counter()
        self.dhan_ok = None                     # the last health verdict (for the log lines)
        self.dhan_cross: dict = {}
        self.dhan_bad = None                    # 3.85 guard: why Dhan's prices are set aside (they disagree with Upstox's)
        self.dhan_on_fn = dhan_on_fn             # 3.88.2: your switch (System & logins), read once a second
        self.dhan_switch = True

    # ------------------------------------------------ the feed interface the engine uses (delegated to Upstox)
    @property
    def connected(self):
        return self.primary.connected or (self.active == "kite" and self.backup is not None and self.backup.connected) \
            or (self.dhan is not None and self.dhan.connected)

    @property
    def msgs(self):
        return self.primary.msgs

    @property
    def last_msg(self):
        b = self.backup.last_msg if (self.active == "kite" and self.backup is not None) else 0.0
        d = (self.dhan.last_msg or 0.0) if self.dhan is not None else 0.0
        return max(self.primary.last_msg or 0.0, b, d)

    @property
    def lag_ms(self):
        return getattr(self.primary, "lag_ms", None)

    @property
    def market_status(self):
        return getattr(self.primary, "market_status", {})

    @property
    def subs(self):
        return self.primary.subs

    def counts(self) -> dict:
        return self.primary.counts()

    def start(self):
        self.primary.start()
        self.stop_flag.clear()
        if self.dhan is not None:                       # 3.85: its own process; a failure leaves Upstox exactly as before
            def _go():
                try:
                    self.dhan.start()
                    self.log(f"Dhan feed: main live prices ({self.dhan.n_conn} connections), Upstox kept as the backup")
                except Exception as e:
                    self.log(f"Dhan feed not started: {e}; prices from Upstox")
            threading.Thread(target=_go, daemon=True, name="dhan-start").start()
        threading.Thread(target=self._start_backup, daemon=True, name="kite-start").start()
        threading.Thread(target=self._watch, daemon=True, name="feed-router").start()

    def stop(self):
        self.stop_flag.set()
        self.primary.stop()
        if self.dhan is not None:
            try:
                self.dhan.stop()
            except Exception:
                pass
        if self.backup is not None:
            try:
                self.backup.stop()
            except Exception:
                pass

    def subscribe(self, keys, mode):
        if getattr(self, "_tape", None):
            keys = list(keys)
            tape.emit(self, "subscribe", [mode, keys])
        self.primary.subscribe(keys, mode)
        self._mirror(keys, True)
        if self.dhan is not None:
            self.dhan.subscribe(self._dhan_items(keys))

    def unsubscribe(self, keys):
        if getattr(self, "_tape", None):
            keys = list(keys)
            tape.emit(self, "unsubscribe", keys)
        self.primary.unsubscribe(keys)
        self._mirror(keys, False)
        if self.dhan is not None:
            self.dhan.unsubscribe([k for k in keys if k not in self.dhan_extra])

    # ------------------------------------------------ 3.85: Dhan, the main feed
    def _dhan_items(self, keys) -> dict:
        out = {}
        if self.dhan is None or self.dhan_map is None:
            return out
        for k in keys:
            try:
                v = self.dhan_map(k)
            except Exception:
                v = None
            if v:
                out[k] = v
        return out

    def set_dhan_extra(self, keys) -> int:
        """The options only Dhan streams (the strikes Upstox's ~1,900 budget leaves out): subscribe the new ones,
        drop the ones no longer wanted (unless the Upstox side still wants them). Returns how many are on."""
        if self.dhan is None:
            return 0
        keys = set(keys)
        prim = self._all_primary_keys()
        add, drop = keys - self.dhan_extra, self.dhan_extra - keys
        self.dhan_extra = keys
        if drop:
            self.dhan.unsubscribe([k for k in drop if k not in prim])
        if add:
            self.dhan.subscribe(self._dhan_items(add))
        return len(keys)

    def dhan_coverage(self):
        """Count mapping and receipt separately. A quiet instrument may have no new trade."""
        if self.dhan is None:
            return None
        wanted = self._all_primary_keys() | self.dhan_extra
        mapped = wanted.intersection(self.dhan.subs.copy())
        prices = self.d_px.copy()
        seen = mapped.intersection(prices)
        seconds = float(dhan_cfg().get("key_stale_s") or 30)
        cutoff = time.time() - seconds
        return dict(requested=len(wanted), mapped=len(mapped), received=len(seen),
                    recent=sum(prices[k][1] >= cutoff for k in seen), seconds=seconds)

    def dhan_healthy(self, now: float | None = None) -> bool:
        d = self.dhan
        if d is None:
            return False
        now = now or time.time()
        if self.dhan_bad or not self.dhan_switch:
            return False
        return bool(d.connected and d.last_msg and now - d.last_msg < float(dhan_cfg().get("healthy_s") or 5))

    def _on_dhan(self, ticks):
        """Dhan's ticks reach the app, unless Upstox already applied a newer trade of that instrument (never back in
        time). Upstox's greeks, IV, previous close and day range are added where Dhan has none."""
        now = time.time()
        tape.emit(self, "dhan", ticks, now)
        out = []
        bad = bool(self.dhan_bad) or not self.dhan_switch
        with self.arb:
            for t in ticks:
                k = t["key"]
                s = int((t.get("ltt") or 0) // 1000)
                if t.get("ltp"):
                    self.d_px[k] = (t["ltp"], now)       # 3.88.2: compared by when it came, not Dhan's time format
                if bad:                                 # set aside by the guard: compared only, never applied
                    self.n["dhan_set_aside"] += 1
                    continue
                self.d_seen[k] = now
                if s and s < self.last_s.get(k, 0):
                    self.n["dhan_older"] += 1
                    continue
                if s:
                    self.last_s[k] = s
                sp = self.sup.get(k)
                if sp:
                    for f, v in sp.items():
                        t.setdefault(f, v)
                out.append(t)
            self.n["dhan"] += len(out)
        if out:
            self.on_ticks(out)

    def _arbitrate_upstox(self, ticks, now: float) -> list:
        """While Dhan is healthy: an Upstox tick passes when Dhan doesn't carry that instrument (or has gone quiet on
        it), or when it shows a newer trade than any applied; otherwise only its greeks / IV / previous close / day
        range are kept for Dhan's next tick."""
        out = []
        stale = float(dhan_cfg().get("key_stale_s") or 30)
        subs = self.dhan.subs
        with self.arb:
            for t in ticks:
                k = t["key"]
                s = int((t.get("ltt") or 0) // 1000)
                if t.get("ltp"):
                    self.u_px[k] = (t["ltp"], now)
                seen = self.d_seen.get(k)
                if k not in subs or seen is None or now - seen > stale:
                    out.append(t)
                    self.n["upstox_only"] += 1
                    if s and s > self.last_s.get(k, 0):
                        self.last_s[k] = s
                    continue
                sp = {f: t[f] for f in SUP if t.get(f) is not None}
                if sp:
                    self.sup.setdefault(k, {}).update(sp)
                if s and s > self.last_s.get(k, 0):
                    self.last_s[k] = s
                    out.append(t)
                    self.n["upstox_newer"] += 1
                else:
                    self.n["upstox_dropped"] += 1
        return out

    # ------------------------------------------------ the backup
    def _start_backup(self):
        c = cfg()
        if not (c.get("kite") or {}).get("enabled", True) or self.backup_factory is None:
            self.backup_status, self.backup_msg = "off", "Kite switched off (rules/feeds.json)"
            return
        try:
            self.backup_status, self.backup_msg = "starting", "Reading Kite's instrument list…"
            got = self.backup_factory(self._on_backup, self._backup_status)
            if not got:
                if self.backup_status == "starting":
                    self.backup_status, self.backup_msg = "off", "Kite not set up"
                return
            feed, mapping = got
            with self.lock:
                self.u2k = dict(mapping)
                self.k2u = {v: k for k, v in mapping.items()}
            self.backup = feed
            feed.start()
            self._mirror(sorted(self._all_primary_keys()), True)
            self.backup_status, self.backup_msg = "running", f"{len(self.u2k):,} instruments matched to Kite"
        except BackupNotReady as e:
            self.backup, self.backup_status, self.backup_msg = None, e.status, str(e)
        except Exception as e:
            self.backup, self.backup_status, self.backup_msg = None, "error", f"Kite backup not started: {e}"[:200]
            self.log(self.backup_msg)

    def _backup_status(self, msg):
        self.log(msg)
        if "rejected" in msg:
            self.backup_status, self.backup_msg = "login_needed", "Kite login expired: log in with Kite again"

    def _all_primary_keys(self) -> set:
        out = set()
        for v in (getattr(self.primary, "subs", {}) or {}).values():
            out |= set(v)
        return out

    def _mirror(self, keys, add: bool):
        if self.backup is None:
            return
        toks = [self.u2k[k] for k in keys if k in self.u2k]
        if add:
            room = int((cfg().get("kite") or {}).get("max_tokens") or 2900) - len(self.backup.tokens)
            toks = [t for t in toks if t not in self.backup.tokens][:max(0, room)]
            self.backup.subscribe(toks)
        else:
            self.backup.unsubscribe(toks)

    # ------------------------------------------------ ticks
    def _on_primary(self, ticks):
        self.primary_last = time.time()
        tape.emit(self, "upstox", ticks, self.primary_last)
        if self.active == "kite":                       # Upstox is back
            if self._out_since:
                self.covered_s += time.time() - self._out_since
                self._out_since = None
            self.active = "upstox"
            self.log("Upstox feed is back: prices from Upstox again")
        if self.dhan is not None and self.dhan_healthy(self.primary_last):   # 3.85: Dhan main, Upstox backup
            ticks = self._arbitrate_upstox(ticks, self.primary_last)
        elif self.dhan is not None:
            self.n["upstox_backup"] += len(ticks)
            with self.arb:                              # still compared with Dhan (the guard can bring it back)
                for t in ticks:
                    s_ = int((t.get("ltt") or 0) // 1000)
                    if t.get("ltp"):
                        self.u_px[t["key"]] = (t["ltp"], self.primary_last)
                    if s_ > self.last_s.get(t["key"], 0):
                        self.last_s[t["key"]] = s_
        if ticks:
            self.on_ticks(ticks)

    def _on_backup(self, raw_ticks):
        from .kite import to_tick
        now = time.time()
        out = []
        for r in raw_ticks:
            k = self.k2u.get(r.get("token"))
            if not k or not r.get("ltp"):
                continue
            t = to_tick(r, k)
            self.kite_last[k] = (t["ltp"], t.get("ltt"), now)
            out.append(t)
        tape.emit(self, "kite", out, now)
        if out and self.active == "kite":
            self.on_ticks(out)

    # ------------------------------------------------ failover and the cross-check, every second
    def _watch(self):
        last_cross = 0.0
        while not self.stop_flag.wait(1.0):
            try:
                self.tick_failover(time.time())
            except Exception as e:
                self.log(f"Feed failover check: {e}")
            c = cfg()
            if self.dhan is not None:
                try:
                    self.tick_dhan(time.time())
                except Exception as e:
                    self.log(f"Dhan feed check: {e}")
            if time.time() - last_cross >= float(c.get("cross_check_every_s") or 5):
                last_cross = time.time()
                try:
                    self.cross_check()
                except Exception as e:
                    self.cross = {**self.cross, "error": str(e)[:160]}
                if self.dhan is not None:
                    try:
                        self.dhan_cross_check()
                    except Exception as e:
                        self.dhan_cross = {**self.dhan_cross, "error": str(e)[:160]}
                        from . import errlog               # 3.92: kept for the day
                        errlog.note("Dhan price check", self.dhan_cross["error"], self.log)

    def mode(self) -> str:
        m = None
        try:
            m = self.mode_fn() if self.mode_fn else None
        except Exception:
            m = None
        m = m or cfg().get("failover", "shadow")
        return m if m in MODES else "shadow"

    def tick_failover(self, now: float):
        c = cfg()
        mode = self.mode()
        if mode == "off":
            return
        kite_ok = self.backup is not None and self.backup.connected and now - (self.backup.last_msg or 0) < 5
        p_last = max(self.primary_last, getattr(self.primary, "last_msg", 0) or 0)
        quiet = (now - p_last) >= float(c.get("failover_after_s") or 8) if p_last else False
        if not self.is_open():
            quiet = False
        if quiet and kite_ok and self._out_since is None:
            self._out_since = now - float(c.get("failover_after_s") or 8)
            if mode == "on":
                self.active = "kite"
                self.switches += 1
                self.log("Upstox feed quiet: prices from Kite until it is back (backup)")
            else:
                self.would.appendleft({"at": self._out_since, "secs": None})
        elif self._out_since is not None and not quiet:
            secs = now - self._out_since
            if self.active == "kite":
                self.covered_s += secs
                self.active = "upstox"
            elif self.would and self.would[0]["secs"] is None:
                self.would[0]["secs"] = round(secs, 1)
            self._out_since = None

    def read_switch(self):
        """3.88.2: your switch (System & logins → Dhan: "Upstox only" / "Dhan main"), no restart needed."""
        try:
            on = bool(self.dhan_on_fn()) if self.dhan_on_fn else True
        except Exception:
            on = True
        if on != self.dhan_switch:
            self.dhan_switch = on
            self.log("Main feed: Dhan again (your switch)" if on else "Main feed: Upstox only (your switch) - Dhan compared only")

    def tick_dhan(self, now: float):
        """3.85: one log line when Dhan goes quiet in market hours (Upstox's prices carry on) and when it is back."""
        self.read_switch()
        if not self.is_open():
            return
        ok = self.dhan_healthy(now)
        if self.dhan_ok is None:
            self.dhan_ok = ok if ok else None
            return
        if ok != self.dhan_ok:
            self.dhan_ok = ok
            self.n["switches"] += 1
            self.log("Dhan feed is back: main prices from Dhan again" if ok
                     else "Dhan feed quiet: prices from Upstox (backup) until it is back")

    def dhan_cross_check(self) -> dict:
        """3.85: Dhan vs Upstox on the instruments both stream. 3.88.2: two prices that came within same_moment_s of
        each other (when they reached the app - it does not depend on how Dhan writes its trade time)."""
        tol = cfg().get("tol_pct") or {}
        same = float(cfg().get("same_moment_s") or 2)
        n = match = 0
        ex = []
        with self.arb:
            pairs = [(k, self.d_px[k], self.u_px[k]) for k in self.d_px.keys() & self.u_px.keys()]
        for k, (dp, ds), (up, us) in pairs:
            if abs(ds - us) > same or not up:
                continue
            n += 1
            d = abs(dp - up) / up * 100
            if d <= float(tol.get(kind_of(k, self.by_key), 0.15)):
                match += 1
            elif len(ex) < 8:
                ex.append({"key": k, "dhan": dp, "upstox": up, "pct": round(d, 2)})
        self.dhan_cross = {"at": time.time(), "compared": n, "match": match,
                           "match_pct": round(match / n * 100, 1) if n else None, "examples": ex}
        g = dhan_cfg().get("guard") or {}
        pct = self.dhan_cross["match_pct"]
        if n >= int(g.get("min_compared") or 50) and pct is not None:
            if not self.dhan_bad and pct < float(g.get("min_match_pct") or 90):
                self.dhan_bad = f"only {pct}% of {n} same-second prices agree with Upstox"
                self.log(f"Dhan feed set aside: {self.dhan_bad}; prices from Upstox until they agree again")
                from . import errlog                       # 3.92: kept for the day, never hidden
                errlog.note("Dhan main feed", f"set aside: {self.dhan_bad}")
            elif self.dhan_bad and pct >= float(g.get("recover_pct") or 97):
                self.log(f"Dhan feed agrees with Upstox again ({pct}% of {n}): main prices from Dhan")
                self.dhan_bad = None
        self.dhan_cross["set_aside"] = self.dhan_bad
        return self.dhan_cross

    def cross_check(self, now: float | None = None) -> dict:
        """Kite vs the app's price (Upstox) at the same moment, for every instrument both have."""
        c = cfg()
        now = now or time.time()
        tol, same, stale = c.get("tol_pct") or {}, float(c.get("same_moment_s") or 2), float(c.get("stale_s") or 30)
        n = match = mism = up_behind = kite_behind = 0
        examples = []
        if self.state_get is None:
            return self.cross
        for k, (kp, kt, krx) in list(self.kite_last.items()):
            i = self.state_get(k)
            if i is None or not getattr(i, "ltp", None) or not kt:
                continue
            ut = getattr(i, "ltt", None)
            if not ut:
                continue
            gap = (ut - kt) / 1000.0
            if gap <= -stale:
                up_behind += 1
                if len(examples) < 8:
                    examples.append({"key": k, "what": "Upstox behind", "secs": round(-gap)})
                continue
            if gap >= stale:
                kite_behind += 1
                continue
            if abs(gap) > same:
                continue
            n += 1
            d = abs(i.ltp - kp) / kp * 100 if kp else 0.0
            if d <= float(tol.get(kind_of(k, self.by_key), 0.15)):
                match += 1
            else:
                mism += 1
                if len(examples) < 8:
                    examples.append({"key": k, "what": "price differs", "upstox": i.ltp, "kite": kp, "pct": round(d, 2)})
        self.cross = {"at": now, "compared": n, "match": match, "mismatch": mism, "upstox_behind": up_behind,
                      "kite_behind": kite_behind, "match_pct": round(match / n * 100, 1) if n else None,
                      "examples": examples, "kite_keys": len(self.kite_last)}
        return self.cross

    # ------------------------------------------------ view
    def view(self) -> dict:
        b = self.backup
        c = cfg()
        dh = self.dhan is not None
        act = "Kite" if self.active == "kite" else ("Dhan" if dh and self.dhan_healthy() else "Upstox")
        return {"main": "Dhan" if dh else "Upstox", "active": act, "failover": self.mode(),
                "backup": {"name": "Kite", "status": self.backup_status, "message": self.backup_msg,
                           "connected": bool(b and b.connected), "msgs": b.msgs if b else 0,
                           "last_msg_age": round(time.time() - b.last_msg, 1) if b and b.last_msg else None,
                           "instruments": len(b.tokens) if b else 0, "matched": len(self.u2k), "error": b.error if b else None},
                "switches": self.switches, "covered_s": round(self.covered_s, 1),
                "dhan": ({"main": True, "switch": self.dhan_switch, "healthy": self.dhan_healthy(), "feed": self.dhan.view(),
                          "extra_options": len(self.dhan_extra), "ticks": dict(self.n), "cross": self.dhan_cross}
                         if self.dhan is not None else None),
                "would_switch": [dict(x) for x in list(self.would)[:10]], "cross": self.cross, "file_error": _C.get("error")}
