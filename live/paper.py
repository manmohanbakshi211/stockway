"""Paper trading: buys the suggested option on strong alerts and manages exits, with real costs."""
from __future__ import annotations

from . import tape

import datetime as dt
import threading
from functools import lru_cache

from . import fillcheck                              # 4.05: the second result, at the quantity that was there
from . import session as SESSION                     # 2.48: the NSE calendar
from .clock import IST

DEFAULTS = {
    "auto": True,
    "min_severity": 2,
    "kinds": None,                   # filled from the bullet catalogue (live/registry.py) below
    "lots": 1,
    "target_pct": 30.0,
    "stop_pct": 20.0,
    "max_hold_min": 60,
    "exit_time": "15:15",
    "no_entry_after": "14:45",
    "max_open": 6,
    "capital": 500000,          # risk guard
    "risk_pct": 1.0,            # rupees at risk per trade = capital x risk_pct, sizes the lots
    "max_lots": 5,
    "max_daily_loss_pct": 3.0,  # stop new auto trades after this loss in a day
    "max_trades_day": 12,
    "cooloff_min": 30,          # after two stop-losses in a row, no new trade for this long
    # aggressive mode: auto paper-trade every directional idea, even when the risk check says BLOCK (paper only)
    "aggressive": False,
    "aggressive_min_severity": 2,
    "aggressive_max_open": 15,
    "short_margin_pct": 15.0,   # rough margin for a short option: % of the underlying value of the position
    "profit_lock": 0,           # stop new trades for the day once this much is booked (0 = off)
}

from .registry import paper_kinds as _pk  # noqa: E402
from .practice import PRACTICE  # noqa: E402

DEFAULTS["kinds"] = _pk()

# 2.48 (Mandeep, 10 Nov 2026): no fixed ₹40K preset any more. You type your capital on the Paper page and the account
# rules of its size come from rules/capital.json (live/capital.py).

UND_MAX_AGE_S = 120        # 2.48: the underlying must have traded in the last 2 minutes (a frozen feed opens nothing)

MODES = {0: "auto", 1: "you", 2: "override", 3: "aggressive", 4: "you (chain/chart)"}


def costs(entry: float, exit: float, qty: int) -> float:
    """Indian option-buying charges for one round trip (discount broker)."""
    from lab.engine import charge_amount            # rates from rules/costs.json
    return round(charge_amount(entry * qty, exit * qty, 2), 2)


VER = [0]                               # 2.72: bumps on every paper open / close (the pages refresh at once)


def _exit_words(c: dict) -> str | None:
    """3.09: the base exit of this account in words (None: the premium % exit)."""
    st = (c or {}).get("exit_style")
    if not st or st == "premium":
        return None
    try:
        from lab.exits import spec_of
        return spec_of(st)["words"]
    except Exception:
        return None


def exit_view(t: dict) -> dict | None:
    """3.09: what a chart-exit trade is really waiting for, in the underlying's price (the stored premium target of a
    chart exit is only a placeholder, entry x 100, and its premium stop only the emergency one)."""
    import json as _json
    try:
        pj = _json.loads(t.get("plan") or "null")
    except Exception:
        return None
    if not isinstance(pj, dict):
        return None
    st = pj.get("style")
    if st in ("parts", "part"):                           # 3.99: V · Opening Volume sells in parts, on the option's price
        from .openvol import exit_words
        return exit_words(t)
    d = int(pj.get("d") or (1 if t.get("side") == "CE" else -1))
    try:
        if st == "rider":
            from lab.rider_exit import RiderPlan
            lv = RiderPlan.from_dict(pj).levels()
            return {"style": "rider", "stop": lv["stop"], "target": None, "d": d,
                    "words": "Trend Rider exit: stop on a 5-minute close, then an ATR trail"}
        if st == "lvl":                                   # 3.30.1: Best buy's chart-level stop
            return {"style": "lvl", "stop": pj.get("ustop"), "target": None, "d": d,
                    "words": f"stop on a {int(pj.get('tf') or 5)}-minute close past the chart level (a quick dip through it "
                             "does not count), the premium stop only as the cap"}
        if st == "chart":
            from lab.chart_exit import ChartPlan
            lv = ChartPlan.from_dict(pj).levels()
            return {"style": "chart", "stop": lv["stop"], "target": lv["target"], "t1": lv["t1"], "t2": lv["t2"],
                    "hit1": lv["hit1"], "d": d, "words": "chart exit: stop on a 5-minute close, targets at support / resistance"}
        if st:
            from lab.exits import LivePlan, spec_of
            lp = LivePlan.from_dict(pj)
            lv = lp.levels()
            w = spec_of(st)["words"]
            pr = lp.protect or {}
            if pr:                                        # 3.10: an account's profit protection
                w += (f"; keeps +{pr.get('lock_keep_r', 0.5)}R once +{pr.get('lock_at_r')}R" if pr.get("lock_at_r") else "") \
                    + (f"; stop at most {pr['max_stop_pct']}% of the price" if pr.get("max_stop_pct") else "") \
                    + ("; no lock while today's day-type read calls a trend day its way" if pr.get("unless_trend") else "") \
                    + (f"; once the option is +{(pr.get('fast_lock') or {}).get('arm_pct')}%, out if it gives back "
                       f"{100 - round(100 * float((pr.get('fast_lock') or {}).get('keep', 0.5)))}% of its best gain"
                       + (" (not on a trend day its way)" if (pr.get("fast_lock") or {}).get("unless_trend") else "")
                       if pr.get("fast_lock") else "") \
                    + (f"; expiry-day option: once +{(pr.get('prem_trail') or {}).get('arm_pct')}%, keeps "
                       f"{round(100 * float((pr.get('prem_trail') or {}).get('keep', 0.6)))}% of its best gain"
                       if pr.get("prem_trail") and pr.get("exp_today") else "")
            return {"style": st, "stop": lv["stop"], "target": lv.get("target"), "d": d, "words": w}
    except Exception:
        return None
    return None


def _settled(plan_json: str | None) -> str | None:
    """2.85: a Trend Rider plan without the 5-minute bar still being built from ticks (what must be saved at once)."""
    import json as _json
    try:
        x = _json.loads(plan_json) if plan_json else None
    except Exception:
        return plan_json
    if not isinstance(x, dict):
        return plan_json
    for k in ("cur", "cur1", "best", "bo"):          # 3.08: the chart exit's bars in progress and its best prices
        x.pop(k, None)
    return _json.dumps(x, sort_keys=True)


@lru_cache(maxsize=1)
def paper_clock():
    import json
    from pathlib import Path
    c = json.loads((Path(__file__).resolve().parents[1] / "rules/quotes.json").read_text())["paper_clock"]
    dt.date.fromisoformat(c["valid_from"])
    if not c["accounts"] or not 0 < c["side_seconds"] <= c["spot_seconds"] < 60:
        raise ValueError("invalid paper clock limits")
    return c


def _guarded(source, day):
    origin, _, book = (source or "").partition("#")
    if not book or origin == "sim":
        return False
    c = paper_clock()
    return book in c["accounts"] and day >= c["valid_from"]


LOOK_S = 15.0           # 3.96: one look at the market is never longer


def _fresh(ts: float, received, seconds: float) -> bool:
    """`ts` is when this look at the market began. A quote that came in while it was running is newer than that, and the
    freshest there is. Until 3.95 it was refused: on 23 Dec six buys in SRF, BANKNIFTY, INDIGO and VMM were, because their
    quotes move all the time."""
    return bool(received) and -LOOK_S <= ts - received <= seconds


def _waiting(source, now, inst, und, und_key, side):
    """Use the market clock, including replay. Never use a cached last trade as a bid or ask."""
    if not _guarded(source, now.date().isoformat()):
        return None
    c = paper_clock()
    ts = now.timestamp()
    rx = getattr(inst, "_" + side + "_ts", None)
    if not (_fresh(ts, rx, c["side_seconds"]) and (getattr(inst, side, None) or 0) > 0):
        return "waiting for fresh option " + side
    at = getattr(und, "_price_ts", None)
    if und_key and not (_fresh(ts, at, c["spot_seconds"]) and (und.ltp or 0) > 0):
        return "waiting for fresh underlying"
    return None


class PaperSettings:
    """Shared scanner settings, with no account, orders, capital ledger or price watcher."""
    allow_entries = False

    def __init__(self, config=None):
        self.cfg = {**DEFAULTS, **(config or {})}


class PaperBook:
    def __init__(self, store, source: str, cfg: dict | None = None, log=print, on_open=None):
        self.allow_entries = True  # no impact on exits, settlement or historical reads
        self.store = store
        self.source = source
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self.log = log
        self.on_open = on_open          # 2.48: the engine streams a new trade's option at once (live price from the first second)
        self.skipped: dict = {}         # 2.48: why trades were not taken today (no money, closed market, old quote)
        self._ulock = threading.RLock()  # 2.71: the fast exit check (every 0.25 s) and the main loop never close a trade twice
        self._mem: dict = {}            # 2.85: trade id -> (saved plan, live Trend Rider plan with its bar in progress)
        self.after_open = None          # 3.26: called with (trade, state, now) after a new trade is saved (follower accounts)
        self.price_at = None            # 3.30.5: (opt_key, day, "HH:MM", dir) -> the day's recorded price, or None
        self._waiting_for = {}
        self._stale_day = None          # 3.30.5: the day settle_stale last ran
        self.facts = None               # 3.27: sym -> the engine's live facts (order flow, last 5 minutes), for the profit keeper
        self._kp: dict = {}             # 3.27: trade id -> profit keeper state (best profit after costs, when, armed)
        self._rv: dict = {}             # 3.30: trade id -> the stock's / index's candle in progress (reversal confirmation)
        self._ho: dict = {}             # 3.45: trade id -> dual-chart hand-off state (lab/handoff_exit.py)
        self.last_why = None            # 3.81: why the last try_open said no (decision log)

    def _skip(self, why: str):
        self.skipped[why] = self.skipped.get(why, 0) + 1
        self.last_why = why                               # 3.81: for the decision log
        return None

    def _quiet(self, why: str):
        """3.81: a "no" that is not counted in skipped (as before) but keeps its reason in last_why for the decision log
        (live.db decisions). Returns None exactly where try_open returned None before: nothing else changes."""
        self.last_why = why
        return None

    def market_ok(self, state, now, opt_key=None, und_key=None) -> str | None:
        """2.48: None when a paper trade may open now, else the reason. An open NSE session (rules/market_calendar.json
        + holidays), the option's last trade inside today's session and the underlying traded in the last 2 minutes
        (exchange time, not the time the app received it: a reconnect's old snapshot never opens a trade)."""
        if self.source in PRACTICE:        # 2.76: practice sources (live/practice.py)
            return None
        if not SESSION.paper_ok(now):
            return "market closed (NSE calendar)"
        i = state.get(opt_key) if (state is not None and opt_key) else None
        if i is not None and not SESSION.quote_fresh(getattr(i, "ltt", None), now):
            return "option quote is from before today's open"
        u = state.get(und_key) if (state is not None and und_key) else None
        if u is not None and not SESSION.quote_fresh(getattr(u, "ltt", None), now, UND_MAX_AGE_S):
            return "underlying price is old (feed not live)"
        return None

    def open_trades(self):
        return self.store.trades(status="open", source=self.source)

    def _index_syms(self, alert: dict | None = None) -> set:
        """Index names: the Lab's index list plus any symbol an alert called an index this session."""
        s = self.__dict__.setdefault("_idx", set())
        if not s:
            try:
                from lab.data import UNDERLYINGS
                s.update(UNDERLYINGS)
            except Exception:
                s.update({"NIFTY", "BANKNIFTY"})
        if alert and alert.get("is_index"):
            s.add(alert["sym"])
        return s

    def try_open(self, alert: dict, state, now: dt.datetime, manual=False, override=False, leg: str | None = None, *, route=None, max_entry=None) -> int | None:
        """manual: you clicked Paper trade (needs PASS); override: you confirmed taking a soft BLOCK (1 lot, tagged).
        Automatic trades need PASS, unless aggressive mode is on: then every directional idea is taken (tagged).
        leg (3.05): one part of a trade split in two by its exit ("book" / "trail"); the second leg may open on a symbol
        the first leg already holds, nothing else differs."""
        c = self.cfg
        self.last_why = None                              # 3.81: why this call said no (decision log)
        if not self.allow_entries:
            return self._quiet("entries disabled by paper account policy")
        opt = alert.get("option")
        if not opt:
            return self._quiet("no option for this alert")
        aggressive = False
        if not manual:
            if not c["auto"]:
                return self._quiet("automatic paper trades are off")
            if c.get("aggressive") and alert.get("direction") in ("up", "down") \
                    and alert["severity"] >= int(c.get("aggressive_min_severity") or 2):
                aggressive = True
            elif alert["severity"] < c["min_severity"] or (c["kinds"] != "all" and alert["kind"] not in c["kinds"]):
                return self._quiet(f"severity {alert['severity']} under {c['min_severity']}" if alert["severity"] < c["min_severity"]
                                   else "alert kind not traded by this account")
            hm = now.strftime("%H:%M")
            if hm < "09:16" or hm >= (c["exit_time"] if aggressive else c["no_entry_after"]):
                return self._quiet("outside the entry time")  # never on pre-open or after-close prices
        opens = self.open_trades()
        cap = int(c.get("aggressive_max_open") or 15) if aggressive else int(c["max_open"])
        held = any(t["sym"] == alert["sym"] and not (leg and str(t.get("mode") or "").startswith("leg:") and (
            (alert.get("id") is not None and t.get("alert_id") == alert.get("id"))
            or (alert.get("id") is None and abs(float(t.get("entry_ts") or 0) - now.timestamp()) < 1)))   # 3.08: legs of a signal
                   for t in opens)
        if held or (not manual and len(opens) >= cap):
            return self._quiet("already holds this stock" if held else f"all {cap} trade slots full")
        keep = int(c.get("index_slots") or 0)             # 2.59: slots kept for the indices (0 = as before)
        if keep and not manual and not alert.get("is_index"):
            idx = self._index_syms(alert)
            if sum(1 for t in opens if t["sym"] not in idx) >= cap - keep:
                return self._skip(f"{keep} slot{'s' if keep > 1 else ''} kept for Nifty / Bank Nifty")
        risk = (alert.get("data") or {}).get("risk")
        if not aggressive:
            g_ = self.guard(now)
            if g_["blocked"]:
                return self._quiet("day guard: " + str(g_.get("why") or "blocked"))
            if risk and risk.get("verdict") != "PASS":
                if not (manual and override and risk.get("can_override")):   # the risk gate said no: no paper trade
                    return self._quiet("risk check " + str(risk.get("verdict") or "") + ": "
                                       + "; ".join(str(x) for x in (risk.get("reasons") or ["not PASS"])[:1]))
        inst = state.get(opt["key"])
        if not inst or not inst.ltp:
            return self._quiet("no option quote yet")
        why = self.market_ok(state, now, opt["key"], alert.get("und_key"))
        if why:
            return self._skip(why)
        from .state import fill_gap_for, quote_lagged                    # 3.78: rules/quotes.json "fill_gap"
        fg = fill_gap_for(now.date().isoformat())
        if fg is not None and quote_lagged(inst, fg):
            return self._skip("quote far from the last price, waiting for a fresh one")
        entry = inst.ask or inst.ltp
        if c.get("paper_slip"):
            if not inst.ask:
                return self._quiet("ask unavailable")
            entry *= 1 + c["paper_slip"]
        if max_entry is not None and entry > max_entry:
            return self._quiet("ask moved after sizing")
        if override:
            lots = 1
        else:
            lots = int(risk["lots"]) if risk and risk.get("lots") else self.size(entry, opt["lot"])
        manual_code = 3 if aggressive else 2 if override else int(manual)
        if int(c.get("max_lots") or 5) == 1:
            lots = 1
        fac = (alert.get("data") or {}).get("factory") or {}
        ex = fac.get("exit")                              # a Strategy Lab rule brings its own exit
        plan = fac.get("plan")
        base = c.get("exit_style")
        if not plan and not manual and base and base != "premium" and not fac.get("premium"):
            # 3.09: the base exit of every paper trade is on the chart (rules/paper_exit.json): a premium % exit (the
            # account's +30% / -20% / 60 min, or a rule's own % list) becomes the chart exit; no chart stop yet = no trade
            R = ((alert.get("data") or {}).get("plan_R") or {}).get(base)
            if not R:
                return self._skip("no chart stop yet (the 5-minute ATR is not ready)")
            plan, ex = {"style": base, "R": float(R)}, None
        return self._open(state, now, sym=alert["sym"], kind=alert["kind"], opt=opt, entry=entry, ltp=inst.ltp, lots=lots,
                          direction=1, manual=manual_code, alert_id=alert.get("id"), und_key=alert.get("und_key"),
                          why=alert.get("title", ""), exit=ex, plan=plan,
                          tag=(((alert.get("data") or {}).get("pack") or {}).get("variant")), leg=leg,
                          route=route)

    def open_manual(self, state, now: dt.datetime, *, sym: str, opt: dict, direction: int, lots: int = 1,
                    und_key: str | None = None, kind="manual") -> dict:
        """Buy (direction 1) or sell (direction -1) an option by hand from the option chain or the chart. Selling an
        option you hold closes it; otherwise it opens a short. Market hours only, live price only. Paper only."""
        if self.source not in PRACTICE and not SESSION.paper_ok(now):   # 2.48: the NSE calendar (holidays, special sessions)
            v = SESSION.view(now)
            nxt = (v.get("next") or {}).get("open")
            raise ValueError("Market closed: paper fills only on live prices in an open NSE session"
                             + (f" (next: {nxt})." if nxt else "."))
        inst = state.get(opt["key"])
        if not inst or not inst.ltp:
            raise ValueError("No live price for this option right now.")
        why = self.market_ok(state, now, opt["key"], und_key)
        if why:
            raise ValueError(f"Not filled: {why}.")
        for t in self.open_trades():
            if t["opt_key"] == opt["key"] and (t.get("dir") or 1) == -direction:
                return {"closed": self.close_manual(t["id"], state, now)}
        if not self.allow_entries:
            raise ValueError("Entries disabled by paper account policy")
        if self.guard(now)["blocked"] and not self.cfg.get("aggressive"):
            raise ValueError(self.guard(now)["why"])
        entry = (inst.ask or inst.ltp) if direction > 0 else (inst.bid or inst.ltp)
        tid = self._open(state, now, sym=sym, kind=kind, opt=opt, entry=entry, ltp=inst.ltp, lots=max(1, int(lots)),
                         direction=direction, manual=4, und_key=und_key, why="by hand", strict=True)
        return {"opened": tid}

    def _open(self, state, now, *, sym, kind, opt, entry, ltp, lots, direction, manual, alert_id=None, und_key=None, why="",
              exit=None, plan=None, strict=False, tag=None, leg=None, route=None):
        if not self.allow_entries:
            if strict:
                raise ValueError("Entries disabled by paper account policy")
            return self._quiet("entries disabled by paper account policy")
        c = self.cfg
        und = state.get(und_key) if und_key else None
        why_wait = _waiting(self.source, now, state.get(opt["key"]), und, und_key,
                            "ask" if direction > 0 else "bid")
        if why_wait:
            if strict:
                raise ValueError(why_wait)
            return self._skip(why_wait)
        # 2.48: never more money than the account has free (Mandeep, 10 Nov: "sometimes it is taking trades more than
        # the amount"). Lots are cut to fit; if one lot does not fit, no trade (strict: say so to the person clicking).
        und_px0 = und.ltp if und and und.ltp else None
        per_lot = self.need(entry, int(opt["lot"]), direction, und_px0)
        free = self.free_cash(state)
        if per_lot > 0 and per_lot * int(lots) > free:
            fit = int(free // per_lot)
            if fit < 1:
                msg = f"needs ₹{per_lot:,.0f} for 1 lot, only ₹{max(0.0, free):,.0f} free"
                self.log(f"Paper skipped {opt['label']}: {msg}")
                if strict:
                    raise ValueError(f"Not enough free money: {msg} in the paper account.")
                return self._skip("not enough free money")
            self.log(f"Paper {opt['label']}: {lots} lots cut to {fit} (₹{free:,.0f} free)")
            lots = fit
        tp, sp = float(c["target_pct"]) / 100, float(c["stop_pct"]) / 100
        hold, trail = None, None
        if exit:                                          # [target %, stop %, max minutes, trail start %, keep fraction]
            tp = (exit[0] or 1000) / 100
            sp = exit[1] / 100
            hold = int(exit[2])
            trail = f"{exit[3]},{exit[4]}" if len(exit) > 4 and exit[3] else None
        t = {"alert_id": alert_id, "source": self.source, "day": now.date().isoformat(), "sym": sym,
             "kind": kind, "opt_key": opt["key"], "label": opt["label"], "side": opt["side"],
             "lot": opt["lot"], "lots": lots, "entry_ts": now.timestamp(), "entry": entry,
             "target": round(entry * (1 + tp) if direction > 0 else entry * (1 - tp), 2),
             "stop": round(entry * (1 - sp) if direction > 0 else entry * (1 + sp), 2),
             "peak": entry, "last": ltp, "status": "open", "manual": manual, "dir": direction,
             "und_key": und_key, "und_entry": und.ltp if und and und.ltp else None, "und_last": und.ltp if und and und.ltp else None,
             "mode": MODES.get(manual, "auto"), "hold_max": hold, "trail": trail}
        # 2.38: quantity (lot size x lots), the money the trade takes (premium paid; for a short, the margin estimate:
        # short_margin_pct of the underlying's value, at least the premium) and the account size at the time
        qty = int(opt["lot"]) * int(lots)
        need = self.need(entry, int(opt["lot"]), direction, t["und_entry"]) * int(lots)
        t.update(qty=qty, capital=round(need, 2), acct_capital=float(c.get("capital") or 0))
        if plan and t["und_entry"] and plan.get("style") == "rider" and plan.get("stop") is not None and plan.get("atr"):
            import json as _json                          # 2.85: Trend Rider's own exit (lab/rider_exit.py)
            from lab.rider_exit import RiderPlan, exit_cfg
            ec = {**exit_cfg(), **(plan.get("exit") or {})}    # 3.01: an account's own exit settings (Pro: profit lock)
            d_ = 1 if opt["side"] == "CE" else -1
            if d_ * (t["und_entry"] - float(plan["stop"])) <= 0:
                return self._skip("price already through the setup's stop")
            rp = RiderPlan(t["und_entry"], d_, float(plan["stop"]), float(plan["atr"]), entry, now.timestamp(), ec,
                           ema=plan.get("ema"))      # 2.89: the setup's 10 EMA, for the 10 EMA trail when it is on
            t["plan"] = _json.dumps(rp.to_dict())
            t["target"] = round(entry * 100, 2)            # no premium target: the trail decides
            t["stop"] = round(entry * (1 - float(ec["emergency_premium_pct"]) / 100), 2)
            t["hold_max"] = 400                           # the rider's own no-move / time rules decide
        elif plan and t["und_entry"] and plan.get("style") == "chart" and plan.get("stop") is not None:
            import json as _json                          # 3.08: Pro v2's chart-level exit (lab/chart_exit.py)
            from lab.chart_exit import ChartPlan, cfg as _ccfg, targets as _targets
            ec = _ccfg(plan.get("exit"))
            d_ = 1 if opt["side"] == "CE" else -1
            s0 = float(t["und_entry"])
            if d_ * (s0 - float(plan["stop"])) <= 0:
                return self._skip("price already through the setup's stop")
            atr = float(plan.get("atr") or 0) or abs(s0 - float(plan["stop"]))
            t1, t2 = _targets(s0, d_, atr, float(plan["stop"]), plan.get("named") or [], ec)
            cp = ChartPlan(s0, d_, float(plan["stop"]), atr, entry, now.timestamp(), t1, t2, plan.get("level"),
                           plan.get("role") or "solo", ec, ema=plan.get("ema"))
            t["plan"] = _json.dumps(cp.to_dict())
            t["target"] = round(entry * 100, 2)            # no premium target: the chart decides
            t["stop"] = round(entry * (1 - float(ec["emergency_premium_pct"]) / 100), 2)
            t["hold_max"] = 400
        elif plan and t["und_entry"] and plan.get("style") == "lvl" and plan.get("ustop") is not None:
            import json as _json                          # 3.30.1: out on a candle close past the chart level (_reversal)
            if (1 if opt["side"] == "CE" else -1) * (t["und_entry"] - float(plan["ustop"])) <= 0:
                return self._skip("price already through the chart stop")
            t["plan"] = _json.dumps({"style": "lvl", "ustop": float(plan["ustop"]), "tf": int(plan.get("tf") or 5)})
        elif plan and t["und_entry"] and plan.get("R"):   # chart-level exit: stop / target on the underlying (lab/exits.py)
            import json as _json
            from lab.exits import PREM_STOP, STYLES, LivePlan
            lp = LivePlan(plan["style"], t["und_entry"], 1 if opt["side"] == "CE" else -1, float(plan["R"]), entry, now.timestamp(),
                          protect=plan.get("protect"))
            t["plan"] = _json.dumps(lp.to_dict())
            t["target"] = round(entry * 100, 2)            # the chart target decides, not a premium %
            t["stop"] = round(entry * (1 - PREM_STOP / 100), 2)
            t["hold_max"] = STYLES[plan["style"]]["max"]
        if tag:                                           # 2.69: which strategy-file strategy took it (Ghanshyam page)
            t["mode"] = f"pack:{tag}"
        if leg:                                           # 3.05: which part of a split trade
            t["mode"] = f"leg:{leg}"
        if kind == "factory":                             # remember which Strategy Lab rule took it (for its live record)
            import re as _re
            mm = _re.search(r"\b(S[0-9a-f]{8})\b", why or "")
            if mm:
                t["mode"] = f"factory:{mm.group(1)}"
        if route:
            t["mode"] = route
        tid = self.store.add_trade(t)
        fillcheck.note(self.source, opt["key"], "buy" if direction > 0 else "sell", qty, int(opt["lot"]), entry, t["entry_ts"], t["day"])   # 4.05
        self.log(f"Paper {'BUY' if direction > 0 else 'SELL'} {opt['label']} @ {entry:.2f} ({why})")
        if self.on_open:
            try:
                self.on_open(opt["key"], und_key)
            except Exception as e:
                self.log(f"Live price for {opt['label']} not started: {e}")
        VER[0] += 1
        if self.after_open:                               # 3.26: follower accounts look at every new trade
            try:
                self.after_open({**t, "id": tid}, state, now)
            except Exception as e:
                self.log(f"Follower accounts skipped {opt['label']}: {e}")
        return tid

    def clone_open(self, src: dict, state, now: dt.datetime, lots: int = 1, why: str = "") -> int | None:
        """3.26: open the same option, at this moment's price, with the same exit as another account's new trade
        (a follower account: one trade per option, its own gates decide). Paper only."""
        if not self.allow_entries:
            return self._quiet("entries disabled by paper account policy")
        inst = state.get(src["opt_key"]) if state is not None else None
        if not inst or not inst.ltp:
            return self._skip("no live price for the option")
        d = int(src.get("dir") or 1)
        entry = float((inst.ask or inst.ltp) if d > 0 else (inst.bid or inst.ltp))
        lot, lots = int(src["lot"]), max(1, int(lots))
        und = state.get(src["und_key"]) if src.get("und_key") else None
        waiting = _waiting(self.source, now, inst, und, src.get("und_key"), "ask" if d > 0 else "bid")
        if waiting:
            return self._skip(waiting)
        und_px = und.ltp if und and und.ltp else None
        per_lot = self.need(entry, lot, d, und_px)
        if per_lot > 0 and per_lot * lots > self.free_cash(state):
            lots = int(self.free_cash(state) // per_lot)
            if lots < 1:
                return self._skip("not enough free money")
        e0 = float(src.get("entry") or entry) or entry
        t = {k: src.get(k) for k in ("alert_id", "sym", "kind", "opt_key", "label", "side", "lot", "dir", "und_key",
                                     "hold_max", "trail", "plan")}
        t.update(source=self.source, day=now.date().isoformat(), lots=lots, entry_ts=now.timestamp(), entry=entry,
                 target=round(float(src["target"]) / e0 * entry, 2), stop=round(float(src["stop"]) / e0 * entry, 2),
                 peak=entry, last=inst.ltp, status="open", manual=0, mode="follow", und_entry=und_px, und_last=und_px,
                 qty=lot * lots, capital=round(per_lot * lots, 2), acct_capital=float(self.cfg.get("capital") or 0))
        tid = self.store.add_trade(t)
        fillcheck.note(self.source, src["opt_key"], "buy" if d > 0 else "sell", lot * lots, lot, entry, t["entry_ts"], t["day"])   # 4.05
        self.log(f"Paper BUY {src['label']} @ {entry:.2f} (follows {why or 'another account'})")
        VER[0] += 1
        return tid

    def need(self, entry: float, lot: int, direction: int, und_px: float | None) -> float:
        """Money one lot takes: the premium for a buy; for a short the margin estimate (short_margin_pct of the
        underlying's value, at least the premium)."""
        if direction > 0:
            return float(entry) * lot
        return max(float(entry) * lot, (und_px or 0) * lot * float(self.cfg.get("short_margin_pct") or 15) / 100)

    def free_cash(self, state=None) -> float:
        """2.48: free money now = capital + booked P&L + open P&L (live prices) - money blocked in open positions:
        the same 'Free' the Paper page shows."""
        trades = self.store.trades(source=self.source, limit=5000)
        realised = sum(t["net"] or 0 for t in trades if t["status"] == "closed")
        unreal = used = 0.0
        for t in trades:
            if t["status"] != "open":
                continue
            i = state.get(t["opt_key"]) if state is not None else None
            px = i.ltp if i is not None and i.ltp else (t.get("last") or t["entry"])
            unreal += (t.get("dir") or 1) * (px - t["entry"]) * t["lot"] * t["lots"]
            used += self.margin(t)
        return float(self.cfg.get("capital") or 0) + realised + unreal - used

    def size(self, entry, lot) -> int:
        """Lots so that hitting the stop loses about risk_pct of capital (at least 1 lot).
        3.30.3 (an account's bullets; Mandeep, 3 Dec 2026: "minimum 3 lot's par trade karo taaki 5L par minimum 15K ban
        paaye ... high confidence trades ... vo miss na ho"): min_lots raises it to at least that many lots, and
        max_trade_pct caps one trade's premium at that % of capital, cutting lots to fit (never below 1: a trade is
        smaller, not missed). Off unless set."""
        c = self.cfg
        per_lot_risk = entry * lot * float(c["stop_pct"]) / 100
        budget = float(c["capital"]) * float(c["risk_pct"]) / 100
        if per_lot_risk <= 0:
            return int(c["lots"])
        n = max(1, min(int(c["max_lots"]), int(budget // per_lot_risk) or 1))
        if c.get("min_lots"):
            n = max(n, int(c["min_lots"]))
        if c.get("max_trade_pct") and entry * lot > 0:
            n = max(1, min(n, int(float(c["capital"]) * float(c["max_trade_pct"]) / 100 // (entry * lot))))
        return n

    def guard(self, now) -> dict:
        c = self.cfg
        day = now.date().isoformat()
        today = [t for t in self.store.trades(source=self.source, limit=500) if t["day"] == day]
        booked = sum(t["net"] or 0 for t in today if t["status"] == "closed")
        limit = -float(c["capital"]) * float(c["max_daily_loss_pct"]) / 100
        blocked, why = False, None
        lock = float(c.get("profit_lock") or 0)
        if booked <= limit:
            blocked, why = True, f"Daily loss limit hit (₹{booked:,.0f}). No new trades today."
        elif lock > 0 and booked >= lock:
            blocked, why = True, f"Good day locked in (₹{booked:,.0f} booked, lock at ₹{lock:,.0f}). No new trades today."
        elif len(today) >= int(c["max_trades_day"]):
            blocked, why = True, f"{len(today)} trades today: over-trading guard reached."
        elif c.get("time_budget") and (tb := self._budget_why(today, now)):
            blocked, why = True, tb                       # 3.56: the day's trades spread over the session
        else:
            # tilt guard: two stop-losses in a row -> a cool-off before the next entry
            done = sorted((t for t in today if t["status"] == "closed" and t.get("exit_ts")), key=lambda t: t["exit_ts"])
            cool = float(c.get("cooloff_min", 30))
            if len(done) >= 2 and all(t["reason"] == "stop loss" for t in done[-2:]) and cool > 0:
                left = cool - (now.timestamp() - done[-1]["exit_ts"]) / 60
                if left > 0:
                    blocked, why = True, f"Two stop-losses in a row: {left:.0f}-minute cool-off before the next trade."
        return {"blocked": blocked, "why": why, "booked_today": round(booked, 2), "trades_today": len(today),
                "loss_limit": round(limit, 0), "risk_per_trade": round(float(c["capital"]) * float(c["risk_pct"]) / 100, 0)}

    def _budget_why(self, today: list, now: dt.datetime, limits=None) -> str | None:
        """3.56 time budget (Mandeep, 11 Dec 2026: "trade limit ka bhi budget banao taaki baad me hours ki achhi trades
        na chhute"; that day the accounts used every trade by 09:20-09:35 and had none left for the 11:00-15:30 trend).
        paper cfg time_budget {"windows": [["HH:MM", "HH:MM", n], ...]}: new entries only inside a window, at most n
        trades entered in each. None = an entry may open now."""
        ws = ((limits or self.cfg).get("time_budget") or {}).get("windows") or []
        if not ws:
            return None
        hm = now.strftime("%H:%M")
        w = next((x for x in ws if str(x[0]) <= hm < str(x[1])), None)
        if w is None:
            nxt = next((str(x[0]) for x in sorted(ws) if str(x[0]) > hm), None)
            return f"no new entries now (next entry window from {nxt})" if nxt else "no new entries after the last entry window"
        used = sum(1 for t in today if t.get("entry_ts")
                   and str(w[0]) <= dt.datetime.fromtimestamp(float(t["entry_ts"]), now.tzinfo or IST).strftime("%H:%M") < str(w[1]))
        if used >= int(w[2]):
            nxt = next((str(x[0]) for x in sorted(ws) if str(x[0]) >= str(w[1])), None)
            return (f"{used} trades already in {w[0]}-{w[1]} (its budget is {int(w[2])})"
                    + (f"; next window from {nxt}" if nxt else ""))
        return None

    def update(self, state, now: dt.datetime, force_close=False, fast=False):
        """Exits and live marks of the open trades. fast=True (2.71, the engine's paper watcher, every 0.25 s): the same
        exit rules on every fresh price; it writes only what changed (peak, plan), not the price itself."""
        with self._ulock:
            if self._stale_day != now.date().isoformat():
                try:
                    self.settle_stale(now)
                except Exception as e:
                    self.log(f"Paper trades left open on an earlier day not closed: {e}")
            return self._update(state, now, force_close, fast)

    def settle_stale(self, now: dt.datetime) -> int:
        """3.30.5 (Mandeep, 4 Dec 2026: "there is some bug some open trades did not closed"). A paper trade still open
        from an earlier day is closed as of that day's exit time (exit_time, 15:15), never carried into a new day: on
        3 Dec the database broke at 13:08 and the 15:31 end-of-day close could not write, so 138 trades were still open
        next morning, holding their accounts' money. Price: price_at (the day's recording at exit_time; the bid for a
        buy), else the last price the trade saw. Once a day per book (update) and when the session starts (engine)."""
        today = now.date().isoformat()
        self._stale_day = today
        ex = str(self.cfg.get("exit_time") or "15:15")
        n = 0
        for t in self.open_trades():
            day = str(t.get("day") or "")
            if not day or day >= today:
                continue
            at = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(int(ex[:2]), int(ex[3:5])), IST)
            if _guarded(self.source, day):
                self._unpriced(t, at)
                continue
            px, src = None, "the last price it saw"
            if self.price_at is not None:
                try:
                    px = self.price_at(t["opt_key"], day, ex, t.get("dir") or 1)
                except Exception:
                    px = None
                if px:
                    src = f"the recorded {ex} price"
            px = float(px or t.get("last") or t["entry"])
            self._close(t, px, at, f"closed after its day ({src})")
            n += 1
        return n

    def _unpriced(self, t, now):
        reason = "unpriced at close (missing fresh quote), excluded from paper results"
        self.store.update_trade(t["id"], status="void", reason=reason, exit_ts=now.timestamp())
        self._waiting_for.pop(t["id"], None)
        VER[0] += 1
        self.log(f"Paper {self.source} {t['label']} {reason}")

    def _update(self, state, now, force_close, fast):
        c = self.cfg
        from .state import fill_gap_for, quote_lagged      # 3.78: rules/quotes.json "fill_gap"
        fg = fill_gap_for(now.date().isoformat())
        closed = []
        for t in self.open_trades():
            d = t.get("dir") or 1
            und = state.get(t["und_key"]) if t.get("und_key") else None
            inst = state.get(t["opt_key"])
            waiting = _waiting(self.source, now, inst, und, t.get("und_key"), "bid" if d > 0 else "ask")
            # A usable bid still allows a hard premium stop or scheduled close when spot is stale.
            if waiting == "waiting for fresh underlying":
                executable = inst.bid if d > 0 else inst.ask
                if force_close or now.strftime("%H:%M") >= c["exit_time"] or d * (executable - t["stop"]) <= 0:
                    reason = "stop loss" if d * (executable - t["stop"]) <= 0 else "end of day"
                    closed.append(self._close(t, executable, now, reason))
                    continue
            if waiting:
                # A quiet contract is not a feed outage. Record transitions only.
                last = getattr(state, "last_tick", None)
                silent = not last or now.timestamp() - last > paper_clock()["side_seconds"]
                if self._waiting_for.get(t["id"]) != (waiting, silent):
                    self._waiting_for[t["id"]] = (waiting, silent)
                    if silent:
                        self.log(f"Paper {self.source} {t['label']} {waiting} during feed gap")
                    tape.emit(self.store, "exit_check", [self.source, t["id"], waiting, force_close, silent], now.timestamp())
                if force_close:
                    self._unpriced(t, now)
                continue
            self._waiting_for.pop(t["id"], None)
            if not inst or not inst.ltp:
                if force_close and _guarded(self.source, t["day"]):
                    self._unpriced(t, now)
                    continue
                if getattr(self.store, "_tape", None):
                    tape.emit(self.store, "exit_check", [self.source, t["id"], "no quote", force_close], now.timestamp())
                if force_close:
                    self._close(t, t["last"] or t["entry"], now, "market closed", und)
                continue
            px = (inst.bid or inst.ltp) if d > 0 else (inst.ask or inst.ltp)       # what you would get closing now
            lagged = quote_lagged(inst, fg)   # 3.78: the quote ran off from the last price: no trail / target / profit this minute
            try:                                          # 3.45: the option's candles for the chart page
                from .optbars import OB
                OB.update(str(self.source).split("#")[0], t["opt_key"], now.timestamp(), inst.ltp, inst.bid)
            except Exception:
                pass
            if lagged:
                peak = t["peak"]                                  # 3.78: a lagging print must not move the best price
            else:
                peak = max(t["peak"] or 0, inst.ltp) if d > 0 else min(t["peak"] or inst.ltp, inst.ltp)
            held = (now.timestamp() - t["entry_ts"]) / 60
            reason = None
            lp = None
            rider = False
            if t.get("plan"):
                import json as _json
                pj = _json.loads(t["plan"])
                if pj.get("style") == "rider":            # 2.85: Trend Rider's exit; the bar being built stays in memory
                    from lab.rider_exit import RiderPlan
                    rider = True
                    mem = self._mem.get(t["id"])
                    lp = mem[1] if mem and mem[0] == t["plan"] else RiderPlan.from_dict(pj)
                    why = lp.check(und.ltp if und and und.ltp else None, inst.ltp, now.timestamp())
                    reason = {"stop": "chart stop", "premium stop": "stop loss", "trail": "trailing stop",
                              "no move": "no move", "time": "time limit", "profit lock": "profit lock"}.get(why) if why else None
                elif pj.get("style") == "chart":          # 3.08: Pro v2's chart-level exit; bars in progress kept in memory
                    from lab.chart_exit import ChartPlan, REASONS
                    rider = True
                    mem = self._mem.get(t["id"])
                    lp = mem[1] if mem and mem[0] == t["plan"] else ChartPlan.from_dict(pj)
                    why = lp.check(und.ltp if und and und.ltp else None, inst.ltp, now.timestamp())
                    reason = REASONS.get(why) if why else None
                elif pj.get("style") == "lvl":            # 3.30.1: checked on candle closes in _reversal
                    pass
                else:
                    from lab.exits import LivePlan
                    lp = LivePlan.from_dict(pj)
                    why = lp.check(und.ltp if und and und.ltp else None, inst.ltp, now.timestamp())
                    reason = {"stop": "chart stop", "premium stop": "stop loss", "target": "chart target",
                              "time": "time limit", "profit lock": "profit lock",
                              "premium trail": "trailing stop (premium)"}.get(why) if why else None
            if reason:
                pass
            elif (d > 0 and px <= t["stop"]) or (d < 0 and px >= t["stop"]):
                reason = "stop loss"                            # the stop loss keeps working on a lagging quote
            elif lagged:                                    # 3.78: the quote is far from the last price — trail / target / profit
                pass                                        # checks wait for a fresh one (the stop loss above and the chart stops keep working)
            elif (d > 0 and px >= t["target"]) or (d < 0 and px <= t["target"]):
                reason = "target"
            elif t.get("trail") and d > 0 and t["entry"]:
                ts_, keep = (float(x) for x in t["trail"].split(","))
                pk = (peak / t["entry"] - 1) * 100
                if pk >= ts_ and (px / t["entry"] - 1) * 100 <= pk * keep:
                    reason = "trailing stop"
            routed_trail = str(t.get("mode") or "").startswith("route:") and lp is not None
            if not reason and not lagged and not routed_trail:
                if c.get("keeper") and d > 0 and t.get("manual") != 4:
                    reason = self._keeper(t, px, now)          # 3.27: book the profit before it melts away
            if not reason and not lagged and not routed_trail and c.get("handoff") and d > 0 and t.get("manual") != 4:
                reason = self._handoff(t, und, inst, px, now)  # 3.45: the option takes over as the gain grows
            if not reason and not routed_trail and (c.get("reversal") or '"lvl"' in str(t.get("plan") or "")) and d > 0 and t.get("manual") != 4:
                reason = self._reversal(t, und, peak, now)  # 3.30: the chart turned against an armed trade / its level broke
                # 3.78 fix-up: _reversal runs even on a lagged minute - for the "lvl" plans it IS the chart stop
                # ("chart stop (5-min close)"), and it builds the underlying's 5-min candles on every call; the
                # peak is frozen above on a lagged minute, so a lagging print still cannot arm the reversal
            if reason:
                pass
            elif force_close or now.strftime("%H:%M") >= c["exit_time"]:
                reason = "end of day"
            elif held >= (t.get("hold_max") or c["max_hold_min"]) and t.get("manual") != 4:
                reason = "time limit"                       # your own chain/chart trades are held until you exit
            if getattr(self.store, "_tape", None):
                tape.emit(self.store, "exit_check", dict(book=self.source, trade=t["id"], fast=fast,
                          quote=px, last=inst.ltp, bid=inst.bid, ask=inst.ask, stale=lagged, held=held,
                          peak=peak, underlying=und.ltp if und else None, routed=routed_trail,
                          stop=t.get("stop"), target=t.get("target"), reason=reason or "hold"), now.timestamp())
            if reason:
                closed.append(self._close(t, px, now, reason, und))
            else:
                upd = {"peak": peak, "last": inst.ltp}
                if lp:
                    upd["plan"] = _json.dumps(lp.to_dict())
                if und and und.ltp:
                    upd["und_last"] = und.ltp
                if fast:                                  # only what the exit rules need later
                    upd = {k: v for k, v in upd.items() if k in ("peak", "plan") and v != t.get(k)}
                    if rider and "plan" in upd and _settled(upd["plan"]) == _settled(t["plan"]):
                        upd.pop("plan")                   # 2.85: only the bar being built changed: kept in memory
                if upd:
                    self.store.update_trade(t["id"], **upd)
                if rider:
                    self._mem[t["id"]] = (upd.get("plan", t["plan"]), lp)
        return closed

    def _reversal(self, t: dict, und, peak: float, now: dt.datetime) -> str | None:
        """3.30 reversal confirmation (an account's bullet, paper cfg "reversal": {"tf_min": 5, "arm_pct": 10}; Mandeep,
        3 Dec 2026: "agar peak se reversal ho toh confirmation milne system se"). Once the option's best price is arm_pct%
        above its entry, a tf_min-minute candle of the stock / index that closes below the previous candle's low (a call)
        or above its high (a put) closes the trade: the move has turned on the chart. Only candles that close after the
        trade armed count; candles from 09:15, built in memory from the live price (the first, partial one is never the
        yardstick; after a restart they start again). Tested before release on 11 days of recordings: 5-minute candles
        kept the most (1-minute: noise cut good trades). Buys only."""
        r = self.cfg.get("reversal") or {}
        if und is None or not getattr(und, "ltp", None) or not t.get("entry"):
            return None
        st = self._rv.get(t["id"])
        if st is None:
            import json as _json
            try:
                pj = _json.loads(t.get("plan") or "null") or {}
            except Exception:
                pj = {}
            lv = pj.get("ustop") if isinstance(pj, dict) and pj.get("style") == "lvl" else None   # 3.30.1
            k0 = max(1, int(r.get("tf_min") or (pj.get("tf") if isinstance(pj, dict) else None) or 5))
            st = self._rv[t["id"]] = {"b": None, "h": None, "l": None, "c": None, "prev": None, "partial": True, "arm": None,
                                      "ustop": float(lv) if lv is not None else None, "k": k0}
        k = st["k"]
        b = int((now.timestamp() - now.replace(hour=9, minute=15, second=0, microsecond=0).timestamp()) // (60 * k))
        px = float(und.ltp)
        if st["b"] is None:
            st.update(b=b, h=px, l=px, c=px)
        if r and st["arm"] is None and (float(peak or 0) / float(t["entry"]) - 1) * 100 >= float(r.get("arm_pct") or 10):
            st["arm"] = b
        if b == st["b"]:
            st["h"], st["l"], st["c"] = max(st["h"], px), min(st["l"], px), px
            return None
        why = None                                        # candle st["b"] has closed
        prev = st["prev"]
        up = str(t.get("side") or "CE").upper() != "PE"
        if st["ustop"] is not None and ((up and st["c"] < st["ustop"]) or (not up and st["c"] > st["ustop"])):
            why = f"chart stop ({k}-min close)"           # 3.30.1: a close past the level, not a quick dip through it
        elif r and prev is not None and st["arm"] is not None and st["b"] >= st["arm"]:
            if (up and st["c"] < prev[1]) or (not up and st["c"] > prev[0]):
                why = f"reversal confirmed ({k}-min close)"
        st.update(prev=None if st["partial"] else (st["h"], st["l"]), partial=False, b=b, h=px, l=px, c=px)
        return why

    def _handoff(self, t: dict, und, inst, px: float, now: dt.datetime) -> str | None:
        """3.45 dual-chart hand-off (an account's bullet, paper cfg "handoff"; lab/handoff_exit.py): the spot rules stay
        (chart stop, reversal close); on the option's own price a ladder that gives back less the bigger the gain, a
        climax floor, the spot-option divergence, a dead-trade cut and a stock cap. Buys only."""
        from lab.handoff_exit import Handoff, REASONS
        ho = self._ho.get(t["id"])
        if ho is None:
            import json as _json
            try:
                pj = _json.loads(t.get("plan") or "null") or {}
            except Exception:
                pj = {}
            ustop = pj.get("ustop") if isinstance(pj, dict) and pj.get("style") == "lvl" else None
            ho = self._ho[t["id"]] = Handoff(self.cfg["handoff"], float(t["entry"]), float(t["entry_ts"]), t.get("side") or "CE",
                                             t["sym"], t.get("und_entry"), ustop)
            ho.peak = max(ho.peak, float(t.get("peak") or t["entry"]))     # after a restart: the saved best
        why = ho.check(float(inst.ltp), float(px), float(und.ltp) if und is not None and getattr(und, "ltp", None) else None,
                       now.timestamp())
        return REASONS.get(why) if why else None

    def handoff_view(self, tid) -> dict | None:
        """3.45: the hand-off state of an open trade (stage, floors), for the chart page; None when not used."""
        ho = self._ho.get(tid)
        return ho.view() if ho is not None else None

    def _keeper(self, t: dict, px: float, now: dt.datetime) -> str | None:
        """3.27 profit keeper (an account's bullet, paper cfg "keeper"; Mandeep, 3 Dec 2026: "peak se kam se kam 60% book
        karle ... pehle profit book karlo"). The trade's profit if closed now (the bid, after every cost) against its best
        so far. Armed once that best reaches arm_costs x the round-trip costs (a real profit, not noise). Then:
          keep        out when the profit falls to keep x its best ("profit kept")
          stall_min   out when no new best for this many minutes while the profit is still >= near x its best and the
                      stock's own facts no longer push its way (order flow or the last 5 minutes against or flat)
                      ("profit booked (stalled)"). Off unless set.
        Buys only; your own trades are never touched."""
        k = self.cfg.get("keeper") or {}
        qty = int(t.get("qty") or 0) or int(t["lot"]) * int(t["lots"])
        e0 = float(t["entry"])
        prof = (px - e0) * qty - costs(e0, px, qty)
        rt = costs(e0, e0, qty)
        st = self._kp.get(t["id"])
        if st is None:                                    # after a restart: from the saved peak (last price, a little high)
            p0 = float(t.get("peak") or e0)
            st = self._kp[t["id"]] = {"pk": max(prof, (p0 - e0) * qty - costs(e0, p0, qty)), "tpk": now.timestamp(),
                                      "armed": False}
        if prof > st["pk"]:
            st["pk"], st["tpk"] = prof, now.timestamp()
        if not st["armed"] and st["pk"] >= float(k.get("arm_costs", 10)) * rt:
            st["armed"] = True
        if not st["armed"] or st["pk"] <= 0:
            return None
        if prof <= float(k.get("keep", 0.5)) * st["pk"]:
            return "profit kept"
        sm = k.get("stall_min")
        if sm and (now.timestamp() - st["tpk"]) / 60 >= float(sm) and prof >= float(k.get("near", 0.7)) * st["pk"]:
            f = self.facts(t["sym"]) if self.facts else None
            if f:
                dd = 1 if t.get("side") == "CE" else -1
                if (f.get("flow") or 0) * dd <= 0 or (f.get("ret_5m") or 0) * dd <= 0:
                    return "profit booked (stalled)"
        return None

    def close_manual(self, tid, state, now, reason: str = "closed by you"):
        with self._ulock:
            return self._close_manual(tid, state, now, reason)

    def _close_manual(self, tid, state, now, reason):
        for t in self.open_trades():
            if t["id"] == tid:
                inst = state.get(t["opt_key"])
                d = t.get("dir") or 1
                px = ((inst.bid if d > 0 else inst.ask) or inst.ltp) if inst and inst.ltp else (t["last"] or t["entry"])
                und = state.get(t["und_key"]) if t.get("und_key") else None
                why = _waiting(self.source, now, inst, und, None, "bid" if d > 0 else "ask")
                if why:
                    return self._skip(why)
                return self._close(t, px, now, reason, und)
        return None

    def close_all(self, state, now) -> list:
        return [x for x in (self.close_manual(t["id"], state, now) for t in self.open_trades()) if x]

    def _close(self, t, px, now, reason, und=None):
        fillcheck.note(self.source, t["opt_key"], "sell" if (t.get("dir") or 1) > 0 else "buy", int(t["lot"]) * int(t["lots"]),
                       int(t["lot"]), px, now.timestamp(), now.date().isoformat())   # 4.05: the second result, record only
        if self.cfg.get("paper_slip") and str(t.get("mode") or "").startswith("gpt:"):
            px *= 1-self.cfg["paper_slip"]
        self._waiting_for.pop(t.get("id"), None)
        self._mem.pop(t.get("id"), None)
        self._rv.pop(t.get("id"), None)
        self._ho.pop(t.get("id"), None)
        d = t.get("dir") or 1
        qty = t["lot"] * t["lots"]
        gross = round(d * (px - t["entry"]) * qty, 2)
        cst = costs(t["entry"], px, qty) if d > 0 else costs(px, t["entry"], qty)
        upd = dict(exit_ts=now.timestamp(), exit=px, reason=reason, status="closed", gross=gross, costs=cst,
                   net=round(gross - cst, 2), last=px)
        if und is not None and getattr(und, "ltp", None):
            upd.update(und_exit=und.ltp, und_last=und.ltp)
        self.store.update_trade(t["id"], **upd)
        VER[0] += 1
        self.log(f"Paper {'SELL' if d > 0 else 'BUY back'} {t['label']} @ {px:.2f} ({reason}) net ₹{gross - cst:,.0f}")
        return {**t, "exit": px, "reason": reason, "net": gross - cst}

    def margin(self, t) -> float:
        """Money a position blocks: premium paid for a buy; a rough exchange margin for a short."""
        qty = t["lot"] * t["lots"]
        if (t.get("dir") or 1) > 0:
            return t["entry"] * qty
        und = t.get("und_last") or t.get("und_entry")
        return (und * qty * float(self.cfg.get("short_margin_pct", 15)) / 100) if und else t["entry"] * qty * 8

    def account(self, trades: list, opened: list, now=None) -> dict:
        """The demo account: starting capital plus everything booked, what is blocked in open positions, what is free."""
        cap = float(self.cfg["capital"])
        realised = sum(t["net"] or 0 for t in trades if t["status"] == "closed")
        unreal = sum(t.get("unreal") or 0 for t in opened)
        used = sum(self.margin(t) for t in opened)
        day = (now or dt.datetime.now(IST)).date().isoformat()
        today_real = sum(t["net"] or 0 for t in trades if t["status"] == "closed" and t["day"] == day)
        bal = cap + realised
        return {"capital": round(cap, 0), "balance": round(bal, 2), "equity": round(bal + unreal, 2), "used": round(used, 0),
                "free": round(bal + unreal - used, 0), "realised": round(realised, 2), "unrealised": round(unreal, 2),
                "today": round(today_real + unreal, 2), "today_booked": round(today_real, 2),
                "return_pct": round((bal + unreal - cap) / cap * 100, 2) if cap else None}

    def summary(self, state=None) -> dict:
        trades = self.store.trades(source=self.source, limit=2000)
        closed = [t for t in trades if t["status"] == "closed"]
        opened = [t for t in trades if t["status"] == "open"]
        for t in opened:
            inst = state.get(t["opt_key"]) if state else None
            ltp = inst.ltp if inst and inst.ltp else t["last"] or t["entry"]
            if inst and inst.ltp:                       # 2.48: when this price is from (exchange trade time, else received)
                t["px_ts"] = (inst.ltt / 1000) if getattr(inst, "ltt", None) else getattr(inst, "t", None)
                t["px_rx"] = getattr(inst, "t", None)
            t["unreal"] = round((t.get("dir") or 1) * (ltp - t["entry"]) * t["lot"] * t["lots"], 2)
            t["last"] = ltp
            und = state.get(t["und_key"]) if state and t.get("und_key") else None
            if und and und.ltp:
                t["und_last"] = und.ltp
            ev = exit_view(t)
            if ev:
                t["exit_view"] = ev
        by = {}
        routes = {}
        for t in closed:
            if str(t.get("mode") or "").startswith("route:"):
                label = t["mode"].split(":")[1]
                row = routes.setdefault(label, {"n": 0, "net": 0.0})
                row["n"] += 1
                row["net"] += t["net"]
            b = by.setdefault(t["kind"], {"kind": t["kind"], "n": 0, "wins": 0, "net": 0.0})
            b["n"] += 1
            b["wins"] += t["net"] > 0
            b["net"] += t["net"]
        for b in by.values():
            b["win_rate"] = round(b["wins"] / b["n"] * 100) if b["n"] else None
            b["avg"] = round(b["net"] / b["n"], 2) if b["n"] else None
            b["net"] = round(b["net"], 2)
        eq, run = [], 0.0
        for t in sorted(closed, key=lambda x: x["exit_ts"] or 0):
            run += t["net"]
            eq.append({"ts": t["exit_ts"], "equity": round(run, 2)})
        n = len(closed)
        wins = sum(t["net"] > 0 for t in closed)
        real = fillcheck.add({}, closed, self.source)      # 4.05: the same trades at the quantity that was really there
        return {**real, "open": opened, "closed": closed[:200], "by_route": routes, "by_kind": sorted(by.values(), key=lambda b: -b["net"]),
                "equity": eq, "n": n, "win_rate": round(wins / n * 100) if n else None,
                "first_day": min((str(t.get("day")) for t in closed if t.get("day")), default=None),   # 3.74: since when
                "net": round(sum(t["net"] for t in closed), 2), "costs": round(sum(t["costs"] or 0 for t in closed), 2),
                "unreal": round(sum(t["unreal"] for t in opened), 2), "settings": self.cfg, "exit_words": _exit_words(self.cfg),
                "account": self.account(trades, opened), "skipped_today": dict(self.skipped),
                "guard": self.guard(dt.datetime.now(IST) if state is None else (state.clock.now() if getattr(state, "clock", None) else dt.datetime.now(IST)))}
