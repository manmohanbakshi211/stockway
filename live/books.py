"""Extra paper accounts next to the main one (gun, 2.49).

Mandeep, 10 Nov 2026:
  14. "add one more section in the paper trade that will take only and only most precise and accurate trade as per the
      most high rated trades ... after a month system can check the difference between regular trades and the high
      quality selected ones."
  15. "one more thing in paper trade ... to earn 3% daily profit on the total capital. system should take the trade on
      the top alerts only. the purpose is to compound 3% capital everyday. capital can be set manual."

Gun: any number of named paper accounts, each a normal PaperBook (same fills, costs, exits, free-money check, NSE
calendar) with its own source "<feed>#<id>", so its trades never mix with the main account, the scorecard or the test
bench. Optional day target / day stop (close everything when the day's money reaches it) and compounding (each day
starts from yesterday's closing money). Bullets: rules/paper_books.json (which alerts each account takes, its rules,
its capital); your own capital for an account is saved in your settings (live.books.<id>.capital).

A bad or failing account is skipped, logged and marked failed; the main account and everything else keep running.
Paper only: nothing here can place a real order.
"""
from __future__ import annotations

import datetime as dt
import json
from collections import Counter
from pathlib import Path

from .clock import IST
from .paper import DEFAULTS, PaperBook

FILE = Path(__file__).resolve().parents[1] / "rules" / "paper_books.json"
_C: dict = {}


def _against_trend(a: dict, now) -> bool:
    """3.10: today's day-type read calls a trend day and this alert trades the other way."""
    try:
        from lab.daytype import ctx_index, trend_now
        r = trend_now(ctx_index(a.get("sym")), now.timestamp())
        d = 1 if a.get("direction") == "up" else -1
        return bool(r and r.get("dir") and r["dir"] != d)
    except Exception:
        return False


def _paper_exit() -> dict:
    """3.09: rules/paper_exit.json (the base exit of every paper trade)."""
    try:
        from .engine import paper_exit
        return paper_exit()
    except Exception:
        return {}


def cfg() -> dict:
    try:
        mt = FILE.stat().st_mtime
        if _C.get("mt") != mt:
            _C.update(mt=mt, cfg=json.loads(FILE.read_text()), error=None)
    except Exception as e:
        _C.update(error=str(e), cfg=_C.get("cfg") or {"books": {}})
    return _C["cfg"]


def active_names(source):
    """Only funded paper ledgers. Practice and older registries keep their own account sets."""
    from .practice import is_practice
    if is_practice(source):
        return None
    c = cfg()
    primary = c.get("entry_only")
    plan = c.get("portfolio") or {}
    if not primary or not plan:
        return None
    names = {primary: c["books"][primary]["name"], plan["id"]: plan["name"]}
    r = c.get("ranked_buyer")
    if r and r.get("id") not in {*names, "main"}:
        names[r["id"]] = r["name"]
    v = opening_rules()
    if v and v["id"] not in {*names, "main"}:                # 3.99: V · Opening Volume
        names[v["id"]] = v["name"]
    return names


def opening_rules() -> dict | None:
    """3.99: the rules of the opening volume account, None when it is off or its file is broken (the others go on)."""
    try:
        from . import openvol
        v = openvol.cfg()
        return v if v.get("on") else None
    except Exception:
        return None


def replay_accounts(day):
    """Only Replay Lab opts in. Preserve the original five books on older recordings."""
    c = cfg()
    plan = c.get("portfolio") or {}
    if not c.get("entry_only") or not plan or day < plan["valid_from"]:
        return ()
    from .portfolio import validate
    primary = validate(c)["primary"]
    buyer = c["ranked_buyer"]
    names = (primary, plan["id"], buyer["id"])
    if len(set(names)) != len(names) or "main" in names or day < buyer["valid_from"]:
        raise ValueError("Incomplete account registry for this replay date")
    v = opening_rules()
    return (*names, v["id"]) if v and day >= v["valid_from"] else names


def primary_source(source):
    names = active_names(source)
    return source + "#" + next(iter(names)) if names else source


def _unreal(t: dict, state) -> float:
    i = state.get(t["opt_key"]) if state is not None else None
    px = i.ltp if i is not None and getattr(i, "ltp", None) else (t.get("last") or t["entry"])
    return (t.get("dir") or 1) * (px - t["entry"]) * t["lot"] * t["lots"]


_GENERIC_NO = "account rules (open trades, trades a day, time)"   # 3.81: try_open said no without a counted reason

class Books:
    def __init__(self, source: str, store, main_cfg: dict, user_books: dict | None = None, log=print, on_open=None,
                 risk_for=None, data_dir=None, entry_only=None, replay_day=None):
        self.replay_day = replay_day
        self.record_ranked = None
        if replay_day is not None:
            ids = replay_accounts(replay_day)
            if source != "replay" or not ids or entry_only != ids[0]:
                raise ValueError("Replay Lab needs the dated primary book and replay source")
        self.entry_only = entry_only  # engine policy survives account reloads, including followers
        self.source, self.store, self.log = source, store, log
        self.data_dir = Path(data_dir) if data_dir else None      # 2.58: where data/multiverse.json lives
        self._mv: dict = {}
        self.on_open, self.risk_for = on_open, risk_for
        self.books: dict[str, PaperBook] = {}
        self.specs: dict[str, dict] = {}
        self.errors: dict[str, str] = {}
        self.today: dict[str, dict] = {}
        self._pack_seen: dict = {}                                # 2.69: strategy-file signals taken today
        self.rank_ok = False          # 3.08: the engine flushes ranked signals after each scan (Pro v2); else at once
        self.pending: dict = {}       # 3.08: account -> [(rank, order, signal)] waiting for this bar's flush
        self.ranked = None
        self.openvol = None           # 3.99: V · Opening Volume (live/openvol.py)
        self.bars = self.option = self.stock = None      # 3.99: sym -> today's candles / the ATM option / the stock (engine)
        self.opening = None
        self.facts = None             # 3.27: sym -> the engine's live facts (the profit keeper's stall check)
        self.zones = None             # 3.29: sym -> today's zones (live/zones.py: first-hour range, last hour's box)
        self.load(main_cfg, user_books)

    # ------------------------------------------------------------------ loading (each account on its own)
    def load(self, main_cfg: dict, user_books: dict | None = None):
        books, specs = {}, {}
        ret = retired(self.data_dir).get("retired") or {} if self.data_dir else {}
        self.retired = {}
        definitions = dict(cfg().get("books") or {})
        self.portfolio = {}
        self.templates = {}
        from .practice import is_practice
        use_policy = not is_practice(self.source) or self.replay_day is not None
        if self.entry_only and use_policy and cfg().get("portfolio"):
            try:
                from .portfolio import validate
                plan = validate(cfg())
                if self.entry_only == plan["primary"] and definitions[self.entry_only].get("on"):
                    base = definitions[self.entry_only]
                    definitions[plan["id"]] = {**base, "name": plan["name"], "short": plan["name"],
                        "explain": plan["explain"], "combined": True, "pick": {"own_risk": True},
                        "exit_switch": None, "five": False}
                    self.portfolio = plan
                    self.templates = {r["source"]: definitions[r["source"]] for r in plan["routes"]}
            except Exception as exc:
                self.log(f"Combined paper account unavailable: {exc}")
        if self.entry_only is not None and use_policy:
            # Templates feed the single F ledger. They never allocate paper books, capital or watchers.
            ids = {self.entry_only, self.portfolio.get("id")}
            buyer = cfg().get("ranked_buyer")
            if buyer and self.entry_only == cfg().get("entry_only"):
                try:
                    from .gpt_book import RankedBuys, spec
                    key = buyer["id"]
                    if key in definitions or key == "main":
                        raise ValueError("ranked account ID conflict")
                    rules = spec(buyer)
                    if self.ranked is None or self.ranked.policy != buyer:
                        self.ranked = RankedBuys(self, buyer)
                    definitions[key] = rules
                    ids.add(key)
                except Exception as exc:
                    self.ranked = None
                    self.log(f"GPT unavailable: {exc}")
            else:
                self.ranked = None
            try:                                             # 3.99: V · Opening Volume, alone in its account
                self._load_openvol(definitions, ids)
            except Exception as exc:
                self.openvol = None
                self.log(f"Opening Volume account unavailable: {exc}")
            definitions = {k: sp for k, sp in definitions.items() if k in ids}
            self.errors = {k: v for k, v in self.errors.items() if k in ids}
        for bid, sp in definitions.items():
            try:
                if not sp.get("on", True):
                    continue
                if bid in ret:                            # 3.05: switched off by the scorecard (its record is kept)
                    self.retired[bid] = ret[bid]
                    continue
                mine = (user_books or {}).get(bid) or {}
                cap = float(mine.get("capital") or sp.get("capital") or main_cfg.get("capital") or 500000)
                pc = {**main_cfg, **(sp.get("paper") or {}), "capital": cap, "aggressive": False, "kinds": "all",
                      "min_severity": int((sp.get("pick") or {}).get("min_severity") or 1)}
                if (sp.get("pick") or {}).get("same_as_main"):    # 2.56: the main account's alerts, only the exit differs
                    pc.update(kinds=main_cfg.get("kinds") or "all", min_severity=int(main_cfg.get("min_severity") or 2))
                if (sp.get("pick") or {}).get("multiverse") or (sp.get("pick") or {}).get("pack_prefix") \
                        or (sp.get("pick") or {}).get("rider") or (sp.get("pick") or {}).get("early") \
                        or (sp.get("pick") or {}).get("seller") or (sp.get("pick") or {}).get("router"):
                    pc.update(kinds="all", min_severity=1)        # 2.58 / 2.69 / 2.85 / 3.08: the picks / file / setup decide
                if (sp.get("pick") or {}).get("mirror_main"):     # 2.56.2: the main account's own trades decide; its
                    pc.update(kinds="all", min_severity=1, max_open=99, max_trades_day=99,    # limits already applied
                              max_daily_loss_pct=100, cooloff_min=0)
                if (sp.get("pick") or {}).get("follow"):          # 3.26: a follower copies other accounts' new trades;
                    pc.update(kinds="all", min_severity=1, max_open=99, max_trades_day=99,    # its own gates decide
                              max_daily_loss_pct=100, cooloff_min=0, profit_lock=0)
                if sp.get("exit_style") == "premium":            # 3.09: the old premium % exit, kept on one account to compare
                    pc["exit_style"] = "premium"
                elif sp.get("exit_style"):
                    from lab.exits import STYLES
                    from lab.rider_exit import STYLE as RIDER
                    from lab.chart_exit import STYLE as CHART, RUNNERS
                    if sp["exit_style"] not in STYLES and sp["exit_style"] not in (RIDER, CHART):
                        raise ValueError(f"unknown exit_style {sp['exit_style']!r}")
                    if sp["exit_style"] == RIDER and not (sp.get("pick") or {}).get("rider"):
                        raise ValueError("exit_style 'rider' needs pick.rider (Trend Rider signals carry its stop)")
                    if sp["exit_style"] == CHART:             # 3.08: Pro v2's chart exit needs a setup's stop and level
                        if not ((sp.get("pick") or {}).get("rider") or (sp.get("pick") or {}).get("early")):
                            raise ValueError("exit_style 'chart' needs pick.rider or pick.early")
                        if (sp.get("exit") or {}).get("runner", "bar5") not in RUNNERS:
                            raise ValueError(f"unknown runner {(sp.get('exit') or {}).get('runner')!r}")
                old = self.books.get(bid)
                if old is not None:                       # keep today's skip counts across a settings reload
                    old.cfg = {**DEFAULTS, **pc}
                    books[bid] = old
                elif self.openvol is not None and bid == self.openvol.id:
                    books[bid] = self.openvol.make_book(pc, self.log, self.on_open)
                else:
                    books[bid] = PaperBook(self.store, f"{self.source}#{bid}", pc, self.log, on_open=self.on_open)
                books[bid].allow_entries = self.entry_only is None or bid in (
                    self.entry_only, self.portfolio.get("id"), getattr(self.ranked, "id", None), getattr(self.openvol, "id", None))
                specs[bid] = sp
                books[bid].after_open = None if (sp.get("pick") or {}).get("follow") else self.followed   # 3.26
                books[bid].facts = lambda sym: self.facts(sym) if self.facts else None   # 3.27
                self.errors.pop(bid, None)
            except Exception as e:
                self.errors[bid] = str(e)
                self.log(f"Paper account {bid} not loaded: {e}")
        self.books, self.specs = books, specs

    def _load_openvol(self, definitions: dict, ids: set):
        """3.99. A replay of a day before the account's first day keeps the accounts of that day."""
        from . import openvol
        c = openvol.cfg()
        if not c.get("on") or self.entry_only != cfg().get("entry_only") or (self.replay_day and self.replay_day < c["valid_from"]):
            self.openvol = None
            return
        if c["id"] in definitions or c["id"] in ids or c["id"] == "main":
            raise ValueError("its account ID is taken")
        if self.openvol is None:
            self.openvol = openvol.OpeningVolume(self, c)
        self.openvol.c = c
        definitions[c["id"]] = openvol.spec(c)
        ids.add(c["id"])

    def open_keys(self) -> set:
        out = set()
        for bk in self.books.values():
            out |= {t["opt_key"] for t in bk.open_trades()}
        return out

    # ------------------------------------------------------------------ the day's money
    def day_state(self, bid: str, state, now: dt.datetime) -> dict:
        bk, sp = self.books[bid], self.specs[bid]
        day = now.astimezone(IST).date().isoformat() if now.tzinfo else now.date().isoformat()
        trades = self.store.trades(source=bk.source, limit=5000)
        before = sum(t["net"] or 0 for t in trades if t["status"] == "closed" and t["day"] < day)
        booked = sum(t["net"] or 0 for t in trades if t["status"] == "closed" and t["day"] == day)
        opn = sum(_unreal(t, state) for t in trades if t["status"] == "open")
        cap = float(bk.cfg.get("capital") or 0)
        start = cap + before if sp.get("compound") else cap
        tp, sp_ = float(sp.get("day_target_pct") or 0), float(sp.get("day_stop_pct") or 0)
        return {"day": day, "start": round(start, 2), "booked": round(booked, 2), "open": round(opn, 2),
                "now": round(booked + opn, 2), "target": round(start * tp / 100, 2) if tp else None,
                "stop": round(start * sp_ / 100, 2) if sp_ else None, "target_pct": tp or None, "stop_pct": sp_ or None,
                "pct": round((booked + opn) / start * 100, 2) if start else None}

    # ------------------------------------------------------------------ which alerts an account takes
    def pick(self, bid: str, a: dict, ds: dict | None = None, *, ledger=None) -> str | None:
        """None = take it (subject to the risk check and the account's own rules), else why not."""
        p = (self.templates if ledger is not None else self.specs)[bid].get("pick") or {}
        d = a.get("data") or {}
        if a.get("direction") not in ("up", "down") or not a.get("option"):
            return "no option idea"
        if d.get("muted"):
            return "demoted by its live record"
        if p.get("situation"):                          # 2.73: Lab-rule signals the situation picker says fit today
            if a.get("kind") != "factory":
                return "not a Strategy Lab rule signal"
            v = d.get("situation") or {}
            if v.get("take") is None:
                return "the situation picker has not learned this rule yet"
            if not v.get("take"):
                return "the situation picker skips it today"
        if p.get("strict"):                             # 2.77: only alert types that passed the strict test (live/strict.py)
            st = d.get("strict") or {}
            if not st:
                return "its alert type has not passed the strict test"
            if not st.get("buy"):
                return "passed the strict test only in a style this account cannot trade (" + ", ".join(st.get("styles") or []) + ")"
        if p.get("quality"):                            # 3.19: only alerts the quality score puts above its bar
            qv = d.get("quality") or {}
            if not qv:
                return "no quality score yet"
            if not qv.get("take"):
                return f"quality {qv.get('q')}% below the bar"
        if p.get("min_ta"):                             # 3.56: the technical funnel's grade (live/funnel.py; chart facts only)
            from .funnel import at_least
            g = (d.get("ta") or {}).get("grade")
            if not at_least(g, str(p["min_ta"])):
                return f"technical grade {g or 'none'} (needs {p['min_ta']} or better)"
        if p.get("min_model_p") is not None:            # 3.26: the conviction model's chance (live/learn.py Ranker), meta-label
            mp = d.get("model_p")
            if mp is None:
                return "no conviction model reading"
            if float(mp) < float(p["min_model_p"]):
                return f"conviction model {mp:.0f}% below {float(p['min_model_p']):.0f}%"
        if p.get("min_bigmove") is not None:            # 3.31: big move ahead (live/bigmove.py): skip alerts unlikely to move
            bm = d.get("bigmove") or {}
            if bm.get("p") is None:
                return "no big-move reading"
            if float(bm["p"]) < float(p["min_bigmove"]):
                return f"big-move chance {float(bm['p']):.0f}% below {float(p['min_bigmove']):.0f}%"
        if p.get("in_play"):                            # 3.27: only stocks on today's 09:20 in-play list (live/inplay.py)
            if not d.get("inplay"):
                return "not on today's in-play list"
        if p.get("kinds") and a.get("kind") not in p["kinds"]:
            return "alert type not taken by this account"
        if p.get("skip_kinds") and a.get("kind") in p["skip_kinds"]:   # 3.30: alert types this account never takes
            return "alert type skipped by this account"
        if p.get("first_per_sym") and (ledger is not None or bid in self.books):   # 3.27: one trade per stock a day
            day = str(a.get("day") or "")
            if any(x["sym"] == a.get("sym") and (not day or x["day"] == day)
                   for x in self.store.trades(source=(ledger or self.books[bid]).source, limit=500)):
                return "already traded this stock today"
        if p.get("focus") and not d.get("focus"):
            return "not a Focus alert"
        if a.get("severity", 0) < int(p.get("min_severity") or 1):
            return f"strength below {p.get('min_severity')}"
        if (d.get("score") or 0) < float(p.get("min_score") or 0):
            return f"score below {p.get('min_score')}"
        rec = p.get("record")
        if rec and a.get("kind") not in (p.get("proven_kinds") or []):
            st = d.get("track") or {}
            if (st.get("decided") or 0) < int(rec.get("min_decided") or 0):
                return "alert type not graded enough yet"
            if (st.get("hit_rate") or 0) < float(rec.get("min_hit_rate") or 0):
                return "alert type's live record too weak"
            if st.get("avg_o60") is None or st["avg_o60"] < float(rec.get("min_avg_o60") or 0):
                return "alert type loses on average"
        if ds and ds.get("target") is not None and ds["now"] >= ds["target"]:
            return "day target reached"
        if ds and ds.get("stop") is not None and ds["now"] <= -ds["stop"]:
            return "day stop reached"
        return None

    def consider(self, a: dict, state, now: dt.datetime, main: dict | None = None) -> dict:
        """Every account looks at a new alert. Returns {account: "taken" | reason}.
        main: the trade the main account just opened for this alert ({"lots": n}), None if it took none (2.56.2)."""
        out = {}
        if self.replay_day and (a.get("source") != self.source or a.get("day") != self.replay_day
                                or now.date().isoformat() != self.replay_day):
            return out
        if a.get("direction") not in ("up", "down") or not a.get("option"):
            return out
        for bid, bk in list(self.books.items()):
            if not bk.allow_entries or self.specs[bid].get("ranked"):
                continue
            try:
                sp = self.specs[bid]
                if (sp.get("pick") or {}).get("multiverse") or (sp.get("pick") or {}).get("pack_prefix") \
                        or (sp.get("pick") or {}).get("rider") or (sp.get("pick") or {}).get("early") \
                        or (sp.get("pick") or {}).get("seller") or (sp.get("pick") or {}).get("router") \
                        or (sp.get("pick") or {}).get("follow"):
                    continue                                  # 2.58 / 2.69 / 2.85 / 3.08 / 3.15 / 3.16 / 3.26: their own signals, not alerts
                mirror = bool((sp.get("pick") or {}).get("mirror_main"))
                ds = self.day_state(bid, state, now) if (sp.get("day_target_pct") or sp.get("day_stop_pct")
                                                          or sp.get("compound")) else None
                why = ("the main account did not take it" if not main else None) if mirror else self.pick(bid, a, ds)
                route = None
                if sp.get("combined"):
                    from . import portfolio
                    route, why = portfolio.choose(self, bk, a, state, now)
                    if route:
                        sp = self.templates[route["source"]]
                elif bid == self.entry_only and sp.get("exit_switch") and now.date().isoformat() >= sp["exit_switch"]["valid_from"]:
                    route = sp["exit_switch"]
                if why is None and not mirror:            # 3.52: segment and no-trade zones (the followers' bullets)
                    why = self._zone_why(sp.get("pick") or {}, a, now, bk)
                if why is None and not mirror:            # 3.56: the option's bid / ask spread at entry
                    why = self._spread_why(sp.get("pick") or {}, a, state, bk)
                if why is None:
                    own = bool((sp.get("pick") or {}).get("own_risk"))
                    rl = self._risk_lots(bk, a, state, sp["risk_size"]) if own and sp.get("risk_size") else None
                    if rl is not None and rl[0] is None:  # 3.56: even one lot risks more than the per-trade limit
                        why = rl[1]
                        self._count(bid, now, why)
                        out[bid] = why
                        continue
                    risk = {"verdict": "PASS", "own": True, "lots": rl[0] if rl is not None else
                            self._conf_lots(bk, a, state, now, sp["conf_size"]) if sp.get("conf_size") else None} if own else \
                        self.risk_for(a, now, book=bk, capital=ds["start"] if ds else None) if self.risk_for and not mirror \
                        else ((a.get("data") or {}).get("risk") or {})   # 3.30 own_risk: the account's own limits and
                    #                                                     sizing (capital x risk_pct over the stop) decide
                    if mirror:                                # 2.56.2: exactly the main account's trade, same lots
                        risk = {**risk, "verdict": "PASS", "lots": int(main.get("lots") or 1)}
                    lvl = None
                    if (sp.get("pick") or {}).get("risk_pass") and risk.get("verdict") != "PASS":
                        why = "risk check: " + "; ".join((risk.get("reasons") or ["not PASS"])[:1])
                    elif sp.get("chart_rr") and (cr := self._chart_rr(a, state, sp["chart_rr"]))[0]:
                        why = cr[0]                       # 3.30.1: the chart's stop and the reward it allows decide
                    elif sp.get("exit_style") and sp["exit_style"] != "premium" \
                            and not ((a.get("data") or {}).get("plan_R") or {}).get(sp["exit_style"]):
                        why = "no chart risk for this alert (trailing exit needs 5-minute bars)"
                    elif (sp.get("pick") or {}).get("skip_against_trend_day") and _against_trend(a, now):
                        why = "against today's trend day (day-type read)"
                    elif sp.get("split") and sp.get("exit_style"):   # 3.05: part booked with the main exit, the rest trailed
                        why = self._split_open(bk, sp, a, risk, state, now)
                    else:
                        a2 = {**a, "data": {**(a.get("data") or {}), "risk": risk}}
                        if sp.get("exit_list"):           # 3.30: [target %, stop %, max minutes, trail start %, keep]
                            a2["data"]["factory"] = {"exit": list(sp["exit_list"]), "premium": True}
                            if sp.get("chart_rr") and sp["chart_rr"].get("level_stop") and cr[1] is not None:
                                lvl = cr[1]               # 3.30.1: out on a candle close past the chart level
                                a2["data"]["factory"]["plan"] = {"style": "lvl", "ustop": lvl,
                                                                 "tf": int(sp["chart_rr"].get("tf_min") or 5)}
                        if sp.get("exit_style") and sp["exit_style"] != "premium":   # 2.56: its own exit, every alert
                            st = sp["exit_style"]
                            a2["data"]["factory"] = {"plan": {"style": st, "R": float(a["data"]["plan_R"][st])}}
                            if sp.get("protect"):         # 3.10: this account's profit protection (bullet)
                                from lab.daytype import ctx_index
                                a2["data"]["factory"]["plan"]["protect"] = {**sp["protect"], "ctx": ctx_index(a.get("sym")),
                                                                            "exp_today": str((a.get("option") or {}).get("expiry") or "")[:10]
                                                                            == now.date().isoformat()}    # 3.26
                        before = dict(bk.skipped)
                        if route:
                            from . import portfolio
                            why = portfolio.prepare(self, route, a, a2["data"], state, now, bk)
                            if why:
                                self._count(bid, now, why)
                                out[bid] = why
                                continue
                            tid = bk.try_open(a2, state, now, route=a2["data"].pop("paper_route"))
                        else:
                            tid = bk.try_open(a2, state, now)
                        new = [k for k, v in bk.skipped.items() if v > before.get(k, 0)]
                        why = None if tid else (new[0] if new else "account rules (open trades, trades a day, time)")
                        if tid and (sp.get("pick") or {}).get("skip_against_trend_day"):
                            self._note_paused(bid, a, now, tid)
                self._count(bid, now, why)                # the page's counts keep the same words as before
                out[bid] = "taken" if why is None else (   # 3.81: the exact rule for the decision log
                    (getattr(bk, "last_why", None) or why) if why == _GENERIC_NO else why)
            except Exception as e:
                self.errors[bid] = str(e)
                self.log(f"Paper account {bid} skipped an alert: {e}")
        return out

    def _note_paused(self, bid: str, a: dict, now: dt.datetime, tid):
        """3.72: a trade taken only because today's trend call is paused (the price no longer agrees with it); before 3.72
        the call would have blocked it. Kept per day (kv trendgate:<day>) so its result can be judged apart."""
        try:
            from lab.daytype import confirm, ctx_index, trend_raw
            ix = ctx_index(a.get("sym"))
            raw = trend_raw(ix, now.timestamp())
            d = 1 if a.get("direction") == "up" else -1
            if not raw or not raw.get("dir") or raw["dir"] == d:
                return
            cf = confirm(ix, raw, now.timestamp())
            if cf.get("ok") is not False:
                return
            k = f"trendgate:{now.date().isoformat()}"
            rows = list(self.store.get(k, []) or [])
            rows.append({"ts": now.timestamp(), "book": bid, "trade": tid, "sym": a.get("sym"), "dir": d, "index": ix,
                         "read_at": raw.get("at"), "read_dir": raw.get("dir"), "pos": cf.get("pos")})
            self.store.put(k, rows[-200:])
            self.log(f"Paper account {bid}: {a.get('sym')} taken against the {raw.get('at')} trend call, which is paused "
                     f"({cf.get('why')})")
        except Exception:
            pass

    def _zone_why(self, p: dict, a: dict, now: dt.datetime, bk) -> str | None:
        """3.52 (Mandeep, 11 Dec 2026: "kab entry leni hai kaha no trade zone hai"): for accounts that take alerts, the
        same bullets the follower accounts use (3.26 / 3.29), from rules/paper_books.json pick:
        segment "index" | "stock" (which options), skip_window ["HH:MM", "HH:MM") (no new entries), skip_inside_ib
        (after 10:15, not while the underlying is inside its 09:15-10:15 range), max_hour_range_pct (not after a wild
        last hour). None = no zone says no."""
        seg = p.get("segment")
        if seg in ("index", "stock"):
            is_idx = a.get("sym") in bk._index_syms(a)
            if seg == "index" and not is_idx:
                return "index options only"
            if seg == "stock" and is_idx:
                return "stock options only"
        hm = (now.astimezone(IST) if now.tzinfo else now).strftime("%H:%M")
        w = p.get("skip_window")
        if w and str(w[0]) <= hm < str(w[1]):
            return f"no new entries {w[0]}-{w[1]} (no-trade zone)"
        if p.get("skip_inside_ib") or p.get("max_hour_range_pct") is not None:
            z = self.zones(a.get("sym")) if self.zones else None
            if p.get("skip_inside_ib") and z and z.get("inside_ib"):
                return "inside the first-hour range (no-trade zone)"
            bp = ((z or {}).get("box") or {}).get("pct")
            if p.get("max_hour_range_pct") is not None and bp is not None and bp > float(p["max_hour_range_pct"]):
                return f"wild last hour ({bp:.2f}% range, above {float(p['max_hour_range_pct']):g}%)"
        return None

    @staticmethod
    def _spread_why(p: dict, a: dict, state, bk) -> str | None:
        """3.56 (11 Dec 2026: SYRMA's call was bought at a 33% spread, ask 68.35 / bid ~49, and lost 28.6% while the stock
        fell 0.9%; the 7 trades above a 3% spread lost Rs40K of the five accounts' Rs42K). The option's live bid / ask
        spread, as a share of the mid price, at most max_spread_pct for a stock option and max_spread_index_pct for an
        index option (bullets in the account's pick). No live bid / ask: not taken."""
        lim_s, lim_i = p.get("max_spread_pct"), p.get("max_spread_index_pct")
        if lim_s is None and lim_i is None:
            return None
        o = a.get("option") or {}
        inst = state.get(o.get("key")) if (state is not None and o.get("key")) else None
        bid_, ask_ = (float(getattr(inst, "bid", 0) or 0), float(getattr(inst, "ask", 0) or 0)) if inst is not None else (0.0, 0.0)
        if bid_ <= 0 or ask_ <= 0 or ask_ < bid_:
            return "no live bid / ask for the option"
        sp_ = (ask_ - bid_) / ((ask_ + bid_) / 2) * 100
        lim = lim_i if a.get("sym") in bk._index_syms(a) else lim_s
        if lim is not None and sp_ > float(lim):
            return f"option spread {sp_:.1f}% wider than {float(lim):g}%"
        return None

    def _risk_lots(self, bk, a: dict, state, rs: dict) -> tuple:
        """3.56 lots by risk (Mandeep, 11 Dec 2026: "loss practically per trade par aur kam kaise ho"). The trade's loss at
        its chart stop is about lots x lot x price x stop %, where stop % is the option's distance to the chart stop
        (delta x the stock's / index's distance / the option's price; delta 0.5 when the alert carries none), at least
        stop_floor_pct (a stop is never free: spread, gap, theta) and at most stop_cap_pct (the premium stop). Lots =
        risk_pct of the account's capital over that loss, within max_premium_pct of capital in premium and max_lots.
        One lot risking more than max_risk_pct of capital: not taken. On 11 Dec the share-of-capital sizing put 7 lots
        into one NIFTY call (Rs72K, -Rs21.6K at the chart stop); at 1% risk it is 2 lots (-Rs6.2K).
        Returns (lots, None) or (None, why not); (None, None) when there is no live price (the account's sizing decides)."""
        o = a.get("option") or {}
        inst = state.get(o.get("key")) if (state is not None and o.get("key")) else None
        P = float((inst.ask or inst.ltp) if inst is not None and inst.ltp else 0)
        lot = int(o.get("lot") or 0)
        if P <= 0 or lot <= 0:
            return None, "no live price for the option"
        stop = ((a.get("data") or {}).get("levels") or {}).get("stop")
        und = state.get(a.get("und_key")) if (state is not None and a.get("und_key")) else None
        S = float(und.ltp) if und is not None and getattr(und, "ltp", None) else float(a.get("price") or 0)
        far = float(rs.get("stop_cap_pct", 25))
        if stop is not None and S:
            far = abs(float(o.get("delta") or 0.5)) * abs(S - float(stop)) / P * 100
        far = min(max(far, float(rs.get("stop_floor_pct", 10))), float(rs.get("stop_cap_pct", 25)))
        cap = float(bk.cfg["capital"])
        per = P * lot * far / 100
        lim = cap * float(rs.get("max_risk_pct", 1.5)) / 100
        if per > lim:
            return None, f"one lot risks Rs{per:,.0f} at the stop, over the Rs{lim:,.0f} per-trade limit"
        n = int(cap * float(rs.get("risk_pct", 1)) / 100 // per)
        n = min(n, int(cap * float(rs.get("max_premium_pct", 15)) / 100 // (P * lot)), int(bk.cfg.get("max_lots") or 50))
        return max(1, n), None

    @staticmethod
    def _conf_lots(bk, a: dict, state, now: dt.datetime, cs: dict) -> int | None:
        """3.30.4 lots by confidence (an account's conf_size; Mandeep, 3 Dec 2026: "5L ka capital hai toh confidence ke
        hisab se lots lo ... loss kam karna hai"). Confidence = the chart's reward / risk (data.levels.rr): on 16 days of
        Best buy trades rr < 2 made +1-2% a trade, 2-2.5 +14.8%, 2.5+ +20-25%, while the model score above 50 did not
        sort them (50-55 +17.8%, 60-70 +1.5%). tiers [[min rr, % of capital], ...] (first match); from `after` (12:00)
        the share is cut by after_mult, and again by expiry_after_mult for an option that expires today (entries after
        12:00 lost on those days; 1 Dec 13:25 an expiring NIFTY put lost 35% on a 25-point move). min_lots (paper) only
        when the share is still min_lots_from_pct or more, within max_trade_pct. None: no live price."""
        o = a.get("option") or {}
        inst = state.get(o.get("key")) if (state is not None and o.get("key")) else None
        P = float((inst.ask or inst.ltp) if inst is not None and inst.ltp else 0)
        lot = int(o.get("lot") or 0)
        if P <= 0 or lot <= 0:
            return None
        rr = float(((a.get("data") or {}).get("levels") or {}).get("rr") or 0)
        tiers = cs.get("tiers") or [[0, 10]]
        pct = next((float(p) for r, p in tiers if rr >= float(r)), float(tiers[-1][1]))
        if now.strftime("%H:%M") >= str(cs.get("after") or "99:99"):
            pct *= float(cs.get("after_mult", 0.5))
            if str(o.get("expiry") or "")[:10] == now.date().isoformat():
                pct *= float(cs.get("expiry_after_mult", 0.5))
        c = bk.cfg
        per = P * lot
        n = int(float(c["capital"]) * pct / 100 // per)
        if c.get("min_lots") and pct >= float(cs.get("min_lots_from_pct", 10)):
            n_cap = int(float(c["capital"]) * float(c.get("max_trade_pct") or pct) / 100 // per)
            n = max(n, min(int(c["min_lots"]), n_cap))
        return max(1, min(int(c.get("max_lots") or 5), n))

    @staticmethod
    def _chart_rr(a: dict, state, cr: dict) -> tuple:
        """3.30.1 (Mandeep, 3 Dec 2026: "stop loss chart ke level se ho naa ki fix percentage se taaki liquidity sweep trap
        mein sl hit trap mein hum na fase. bas 30% se zada na ho or agar sl 20% ya us se zada door toh minimum risk ke
        double ki umeed honi chahiye"). The alert's chart stop (data.levels.stop: the named level past which the idea is
        wrong) must sit on the right side of the price. Its distance on the option (delta x the underlying's distance /
        the option's price; delta 0.5 when the alert carries none) of far_pct or more needs the chart's reward / risk
        (data.levels.rr) of at least min_rr. Returns (why not | None, the stop level)."""
        d = a.get("data") or {}
        lv = d.get("levels") or {}
        stop = lv.get("stop")
        up = a.get("direction") == "up"
        und = state.get(a.get("und_key")) if (state is not None and a.get("und_key")) else None
        S = float(und.ltp) if und is not None and getattr(und, "ltp", None) else float(a.get("price") or 0)
        if stop is None or not S or (up and float(stop) >= S) or (not up and float(stop) <= S):
            return "no chart stop on the right side of the price", None
        o = a.get("option") or {}
        inst = state.get(o.get("key")) if (state is not None and o.get("key")) else None
        P = float((inst.ask or inst.ltp) if inst is not None and inst.ltp else (o.get("ltp") or 0))
        if P <= 0:
            return "no live price for the option", None
        far = abs(float(o.get("delta") or cr.get("delta") or 0.5)) * abs(S - float(stop)) / P * 100
        rr = float(lv.get("rr") or 0)
        if far >= float(cr.get("far_pct", 20)) and rr < float(cr.get("min_rr", 2)):
            return (f"chart stop {far:.0f}% away on the option needs {float(cr.get('min_rr', 2)):g}x reward, "
                    f"the chart gives {rr:.1f}x"), None
        return None, float(stop)

    # ------------------------------------------------------------------ 2.58: the "Multiverse pick" account
    def has_multiverse(self) -> bool:
        return any((sp.get("pick") or {}).get("multiverse") for sp in self.specs.values())

    def mv_picks(self, which: str = "usual") -> list:
        """The multiverse's live picks (data/multiverse.json), re-read when the file changes. which="strict" (3.31):
        the strict rule's picks (shadow until now: a day counts once and most days must be green)."""
        if not self.data_dir:
            return []
        if which == "fusion":                          # 3.35: the Fusion Lab's passes (data/fusion.json)
            try:
                from lab import fusionlab as _fl
                return (_fl.view(self.data_dir) or {}).get("live_picks") or []
            except Exception:
                return []
        f = self.data_dir / "multiverse.json"
        try:
            mt = f.stat().st_mtime
        except OSError:
            return []
        if self._mv.get("mt") != mt:
            try:
                j = json.loads(f.read_text())
                self._mv = {"mt": mt, "picks": j.get("live_picks") or [],
                            "strict": ((j.get("strict") or {}).get("live_picks")) or []}
            except Exception as e:
                self._mv = {"mt": mt, "picks": [], "strict": [], "error": str(e)}
        return (self._mv.get("strict") if which == "strict" else self._mv.get("picks")) or []

    def offer_multiverse(self, a: dict, state, now: dt.datetime, facts: dict, suggest) -> dict:
        """A test-bench signal: each multiverse account takes it when it matches one of the live picks, with that pick's
        strike and exit (1 lot, its own account rules). suggest(strike) -> the option to buy. Paper only."""
        from lab.multiverse import matches
        out = {}
        for bid, bk in list(self.books.items()):
            sp = self.specs[bid]
            if not (sp.get("pick") or {}).get("multiverse"):
                continue
            try:
                which = (sp.get("pick") or {}).get("multiverse")
                picks = self.mv_picks(which if which in ("strict", "fusion") else "usual")
                kinds = facts.get("_kinds") or [a.get("kind")]
                if which == "fusion":
                    from lab.fusionlab import matches as _fmatch
                    p = next((x for x in picks if _fmatch(x.get("filter") or {}, kinds, facts)), None)
                else:
                    p = next((x for x in picks if matches(x.get("filter") or {}, kinds, facts)), None)
                if p is None:
                    why = "no live pick matches" if picks else "no live pick yet (multiverse not proven)"
                else:
                    opt = suggest(p.get("strike") or "atm")
                    if not opt:
                        why = "no live price for the pick's strike"
                    else:
                        kind, t, b, st, h = p["exit"]
                        ex = [t if kind == "tsh" else None, st if st is not None else 95, h if h is not None else 400,
                              t if kind == "trail" else None, b if kind == "trail" else None]
                        d = dict(a.get("data") or {})
                        d.update(risk={"verdict": "PASS", "lots": 1}, factory={"exit": ex}, multiverse=p.get("words"))
                        a2 = {**a, "option": opt, "severity": max(1, int(a.get("severity") or 1)), "data": d,
                              "title": f"Multiverse pick: {p.get('words', '')}"[:200]}
                        before = dict(bk.skipped)
                        tid = bk.try_open(a2, state, now)
                        new = [k for k, v in bk.skipped.items() if v > before.get(k, 0)]
                        why = None if tid else (new[0] if new else "account rules (open trades, trades a day, time)")
                        if tid and (sp.get("pick") or {}).get("skip_against_trend_day"):
                            self._note_paused(bid, a, now, tid)
                self._count(bid, now, why)
                out[bid] = "taken" if why is None else why
            except Exception as e:
                self.errors[bid] = str(e)
                self.log(f"Paper account {bid} skipped a signal: {e}")
        return out

    # ------------------------------------------------------------------ 2.69: strategy-file accounts (e.g. Ghanshyam)
    def has_pack(self) -> bool:
        return any((sp.get("pick") or {}).get("pack_prefix") for sp in self.specs.values())

    def offer_pack(self, a: dict, state, now: dt.datetime, r: dict) -> dict:
        """A strategy-file signal (r: the live rule with _pack, _strategy, _variant): each account whose pack_prefix
        matches the file takes it on its symbols, 1 lot, once per strategy, symbol and day. Paper only."""
        out = {}
        pid, strat = str(r.get("_pack") or ""), str(r.get("_strategy") or "")
        day = now.date().isoformat()
        if self._pack_seen.get("day") != day:
            self._pack_seen = {"day": day, "keys": set()}
        for bid, bk in list(self.books.items()):
            p = self.specs[bid].get("pick") or {}
            pre = p.get("pack_prefix")
            if not pre or not pid.startswith(str(pre)):
                continue
            if p.get("syms") and a["sym"] not in p["syms"]:
                continue                                   # the account never looks at other symbols
            try:
                key = (bid, strat, a["sym"])
                if key in self._pack_seen["keys"]:
                    why = "this strategy already traded this symbol today"
                elif not a.get("option"):
                    why = "no option price for this signal"
                else:
                    d = dict(a.get("data") or {})
                    d.update(risk={"verdict": "PASS", "lots": 1},
                             pack={"pack": pid, "strategy": strat, "variant": r.get("_variant")})
                    a2 = {**a, "data": d, "title": strat[:200]}
                    before = dict(bk.skipped)
                    tid = bk.try_open(a2, state, now)
                    new = [k for k, v in bk.skipped.items() if v > before.get(k, 0)]
                    why = None if tid else (new[0] if new else "account rules (open trades, trades a day, time)")
                    if tid:
                        self._pack_seen["keys"].add(key)
                self._count(bid, now, why)
                out[bid] = "taken" if why is None else why
            except Exception as e:
                self.errors[bid] = str(e)
                self.log(f"Paper account {bid} skipped a strategy-file signal: {e}")
        return out

    # ------------------------------------------------------------------ 2.85: the "Trend Rider" account
    def has_rider(self) -> bool:
        return any((sp.get("pick") or {}).get("rider") for sp in self.specs.values())

    def offer_rider(self, a: dict, state, now: dt.datetime) -> dict:
        """A Trend Rider signal (live/rider.py, on trial): each account with pick.rider buys its option, 1 lot, with the
        setup's own stop and the rider exit (lab/rider_exit.py). a["data"]["rider"] carries stop and ATR on the
        underlying. Paper only; the main account never sees it."""
        out = {}
        r = (a.get("data") or {}).get("rider") or {}
        for bid, bk in list(self.books.items()):
            p = self.specs[bid].get("pick") or {}
            if not p.get("rider"):
                continue
            if p.get("syms") and a["sym"] not in p["syms"]:
                continue
            try:
                if p.get("v2"):                              # 3.08: Pro v2: its own checks, ranking, lots and chart exit
                    from . import pro2 as _p2
                    why = _p2.check(p, a, now, self.store, bk.source, self.source)
                    if why is None and not a.get("option"):
                        why = "no option price for this signal"
                    elif why is None and (r.get("stop") is None or not r.get("atr")):
                        why = "no setup stop / ATR on the signal"
                    elif why is None and not a.get("und_key"):
                        why = "no live price for the underlying"
                    if why is None and self.rank_ok and p.get("rank", _p2.cfg().get("rank", True)):
                        q = self.pending.setdefault(bid, [])
                        q.append((_p2.rank(a), len(q), a))
                        out[bid] = "queued"
                        continue
                    if why is None:
                        why = self._open_chart(bid, bk, a, state, now, r)
                    self._count(bid, now, why)
                    out[bid] = "taken" if why is None else why
                    continue
                pro_why = None
                if p.get("pro"):                             # 3.01: Pro accounts: strong only, segment, expiry, cool-off
                    from . import pro as _pro
                    pro_why = _pro.block(p, a, now, self.store, bk.source)
                if pro_why:
                    why = pro_why
                elif not a.get("option"):
                    why = "no option price for this signal"
                elif r.get("stop") is None or not r.get("atr"):
                    why = "no setup stop / ATR on the signal"
                elif not a.get("und_key"):
                    why = "no live price for the underlying"
                else:
                    d = dict(a.get("data") or {})
                    ex_ = p.get("exit")
                    if ex_ is None and p.get("pro"):                 # 3.01: the profit lock of rules/pro.json
                        from . import pro as _pro
                        ex_ = _pro.cfg().get("exit") or None
                    d.update(risk={"verdict": "PASS", "lots": 1},
                             factory={"plan": {"style": "rider", "R": abs(float(a.get("price") or 0) - float(r["stop"])),
                                               "stop": float(r["stop"]), "atr": float(r["atr"]),
                                               **({"ema": float(r["ema10"])} if r.get("ema10") is not None else {}),
                                               **({"exit": dict(ex_)} if ex_ else {})}})
                    a2 = {**a, "data": d, "severity": max(1, int(a.get("severity") or 1)),
                          "title": (a.get("title") or "Trend Rider")[:200]}
                    before = dict(bk.skipped)
                    tid = bk.try_open(a2, state, now)
                    new = [k for k, v in bk.skipped.items() if v > before.get(k, 0)]
                    why = None if tid else (new[0] if new else "account rules (open trades, trades a day, time)")
                self._count(bid, now, why)
                out[bid] = "taken" if why is None else why
            except Exception as e:
                self.errors[bid] = str(e)
                self.log(f"Paper account {bid} skipped a Trend Rider signal: {e}")
        return out

    # ------------------------------------------------------------------ 3.08: Stockway Pro v2 (chart exit, ranking, lots)
    def has_chart(self) -> bool:
        return any(sp.get("exit_style") == "chart" for sp in self.specs.values())

    def flush_rider(self, state, now: dt.datetime) -> dict:
        """The signals of one bar that waited for the ranking: best first, each opened while the money lasts."""
        out = {}
        pend, self.pending = self.pending, {}
        for bid, q in pend.items():
            bk = self.books.get(bid)
            if bk is None:
                continue
            for _, _, a in sorted(q, key=lambda x: (-x[0], x[1])):
                try:
                    why = self._open_chart(bid, bk, a, state, now, (a.get("data") or {}).get("rider") or {})
                except Exception as e:
                    why = f"error: {e}"
                    self.log(f"Paper account {bid} skipped a ranked signal: {e}")
                self._count(bid, now, why)
                out.setdefault(bid, []).append((a.get("sym"), "taken" if why is None else why))
        return out

    def _open_chart(self, bid: str, bk, a: dict, state, now: dt.datetime, r: dict, want: int | None = None) -> str | None:
        """Open a Pro v2 trade with the lots the free money covers (want, else 1). Chart exit: one trade whose lots all
        ride (split_at_t1 true: two parts, one sold at T1); exit_style "rider" (Trend Rider's exit, v1's): the lots on
        one trade. None when opened, else why not."""
        sp = self.specs[bid]
        from . import pro2 as _p2
        want = int(want or (sp.get("lots") or {}).get("want") or (_p2.cfg().get("lots") or {}).get("want") or 1)
        opt = a.get("option") or {}
        inst = state.get(opt.get("key")) if state is not None and opt.get("key") else None
        px = (inst.ask or inst.ltp) if inst is not None and getattr(inst, "ltp", None) else None
        if px and want >= 2:
            per = bk.need(float(px), int(opt.get("lot") or 1), 1, None)
            if per <= 0 or bk.free_cash(state) < 2 * per:
                want = 1
        if sp.get("exit_style") == "rider":               # Trend Rider's own exit (v1's), the lots on one trade
            plan = {"style": "rider", "R": abs(float(a.get("price") or 0) - float(r["stop"])), "stop": float(r["stop"]),
                    "atr": float(r["atr"]), **({"ema": float(r["ema10"])} if r.get("ema10") is not None else {}),
                    **({"exit": dict(sp["exit"])} if sp.get("exit") else {})}
            d = dict(a.get("data") or {})
            d.update(risk={"verdict": "PASS", "lots": max(1, want)}, factory={"plan": plan})
            before = dict(bk.skipped)
            tid = bk.try_open({**a, "data": d, "severity": max(1, int(a.get("severity") or 1)),
                               "title": (a.get("title") or "Pro v2")[:200]}, state, now)
            new = [k for k, v in bk.skipped.items() if v > before.get(k, 0)]
            return None if tid else (new[0] if new else "account rules (open trades, time, money)")
        plan = {"style": "chart", "stop": float(r["stop"]), "atr": float(r.get("atr") or 0), "level": r.get("level"),
                "named": a.get("chart_named") or [], "exit": dict(sp.get("exit") or {}),
                **({"ema": float(r["ema10"])} if r.get("ema10") is not None else {})}
        before = dict(bk.skipped)
        from lab.chart_exit import cfg as _ccfg
        split = bool(_ccfg(plan["exit"]).get("split_at_t1", False))
        if want >= 2 and split:                           # two parts: one sold at T1, one rides
            legs = [("t1", "t1", 1), ("run", "run", 1)]
        else:                                             # 3.08 replay: selling a part at T1 added ~nothing; all ride
            legs = [(None, "solo", max(1, want))]
        opened = 0
        for leg, role, n in legs:
            d = dict(a.get("data") or {})
            d.update(risk={"verdict": "PASS", "lots": n}, factory={"plan": {**plan, "role": role}})
            a2 = {**a, "data": d, "severity": max(1, int(a.get("severity") or 1)), "title": (a.get("title") or "Pro v2")[:200]}
            if bk.try_open(a2, state, now, leg=leg):
                opened += 1
            elif leg == "t1":
                break                                     # the first part did not open: no second part
        new = [k for k, v in bk.skipped.items() if v > before.get(k, 0)]
        return None if opened else (new[0] if new else "account rules (open trades, time, money)")

    # ------------------------------------------------------------------ 3.08: the 09:20-09:30 early-breakout account
    def has_early(self) -> bool:
        return any((sp.get("pick") or {}).get("early") for sp in self.specs.values())

    def offer_early(self, a: dict, state, now: dt.datetime) -> dict:
        """An early-breakout signal (live/early.py, on trial): accounts with pick.early buy it, 1 lot, chart exit (the
        account's exit settings: stop on 1- or 5-minute closes). pick.trigger_tf: which trigger the account takes."""
        out = {}
        e_ = (a.get("data") or {}).get("early") or {}
        for bid, bk in list(self.books.items()):
            p = self.specs[bid].get("pick") or {}
            if not p.get("early"):
                continue
            try:
                seg = "index" if a.get("is_index") else "stock"
                if p.get("segment") and p["segment"] != seg:
                    why = f"a{'n index' if seg == 'index' else ' stock'} (this account buys {p['segment']})"
                elif str(p.get("trigger_tf") or "1m") != str(e_.get("tf") or "1m"):
                    why = f"a {e_.get('tf')} trigger (this account takes {p.get('trigger_tf') or '1m'})"
                elif e_.get("label") != "strong":
                    why = f"early score {e_.get('score')}: not strong"
                elif not a.get("option"):
                    why = "no option price for this signal"
                elif not a.get("und_key"):
                    why = "no live price for the underlying"
                else:
                    r = {"stop": e_.get("stop"), "atr": e_.get("atr"), "level": e_.get("level")}
                    why = self._open_chart(bid, bk, a, state, now, r, want=int((self.specs[bid].get("lots") or {}).get("want") or 1))
                self._count(bid, now, why)
                out[bid] = "taken" if why is None else why
            except Exception as e:
                self.errors[bid] = str(e)
                self.log(f"Paper account {bid} skipped an early-breakout signal: {e}")
        return out

    def has_seller(self) -> bool:
        return any((sp.get("pick") or {}).get("seller") for sp in self.specs.values())

    def offer_seller(self, a: dict, state, now: dt.datetime) -> dict:
        """3.15: the expiry-day straddle sell (live/seller.py): accounts with pick.seller sell the ATM call and put, the
        rules' lots, each leg with its own stop (stop_pct above the sale), out at the day's exit time. pick.skip_trend:
        skip the days the day-type read calls likely trend. Paper only."""
        from . import seller as SL
        out = {}
        sd = (a.get("data") or {}).get("seller") or {}
        if not sd.get("paper") or len(sd.get("legs") or {}) != 2:
            return out
        for bid, bk in list(self.books.items()):
            p = self.specs[bid].get("pick") or {}
            if not p.get("seller"):
                continue
            try:
                ok, why = SL.takes(sd.get("read"), bool(p.get("skip_trend")))
                g = bk.guard(now) if ok else {}
                if ok and g.get("blocked"):
                    ok, why = False, g.get("why") or "account rules"
                if ok and any(t["sym"] == a["sym"] and t["kind"] == "expiry_sell" for t in bk.open_trades()):
                    ok, why = False, "already holding today's straddle"
                opened = []
                if ok:
                    lots = int(sd.get("lots") or 1)
                    for side in ("CE", "PE"):
                        lg = sd["legs"][side]
                        i = state.get(lg["key"]) if state is not None else None
                        px = (i.bid or i.ltp) if i is not None and i.ltp else lg["bid"]
                        opt = {"key": lg["key"], "label": lg["label"], "side": side, "lot": int(lg["lot"])}
                        tid = bk._open(state, now, sym=a["sym"], kind="expiry_sell", opt=opt, entry=float(px),
                                       ltp=float(i.ltp if i is not None and i.ltp else px), lots=lots, direction=-1, manual=0,
                                       und_key=a.get("und_key"), why=f"Seller engine: {why}",
                                       exit=[None, float(sd.get("stop_pct") or 50), 400])
                        if tid:
                            opened.append(opt["label"])
                    if not opened:
                        ok, why = False, "not enough free money for the legs"
                self._count(bid, now, None if ok else why)
                out[bid] = f"sold {' + '.join(opened)}" if ok else why
            except Exception as e:
                self.errors[bid] = str(e)
                self.log(f"Paper account {bid} skipped the expiry-day sell: {e}")
        return out

    # ------------------------------------------------------------------ 3.16: the Day Router accounts
    def has_router(self) -> bool:
        return any((sp.get("pick") or {}).get("router") for sp in self.specs.values())

    def _played_today(self, bk, sym: str, now: dt.datetime) -> bool:
        day = now.date().isoformat()
        return any(t.get("day") == day and t.get("sym") == sym and t.get("kind") == "router"
                   for t in self.store.trades(source=bk.source, limit=400))

    def offer_router(self, a: dict, state, now: dt.datetime) -> dict:
        """3.16: a Day Router checkpoint (live/router.py signal): each account with pick.router applies its own variant of
        rules/router.json (pick.variant) to the same reads, at most one play per index per day. Sells: the ATM call and
        put of the nearest expiry with a stop on each leg; buys: the ATM call (up) or put (down) with the play's Lab exit.
        Sizes from the account's capital (the capital set in the app). Paper only."""
        from . import router as RT
        out = {}
        rd = (a.get("data") or {}).get("router") or {}
        for bid, bk in list(self.books.items()):
            p = self.specs[bid].get("pick") or {}
            if not p.get("router"):
                continue
            try:
                if self._played_today(bk, a["sym"], now):
                    continue
                vc = RT.variant(p.get("variant"))
                d = RT.decide(vc, a["sym"], int(rd.get("at") or 0), rd.get("read") or {}, bool(rd.get("expiry")), bool(rd.get("last")))
                if not d:
                    out[bid] = "waiting for a clearer read"
                    continue
                g = bk.guard(now)
                if g.get("blocked"):
                    out[bid] = g.get("why") or "account rules"
                    self._count(bid, now, out[bid])
                    continue
                cap = float(bk.cfg.get("capital") or 0)
                und = state.get(a.get("und_key")) if a.get("und_key") and state is not None else None
                und_px = und.ltp if und is not None and und.ltp else a.get("price")
                why_tag = f"Day Router ({p.get('variant') or 'router'}): {RT.WORDS[d['play']]}, {d['why']}"
                if d["play"] in ("expiry_sell", "quiet_sell"):
                    lg = (rd.get("legs") or {}).get("legs") or {}
                    if len(lg) != 2:
                        out[bid] = "no live prices for the straddle"
                        self._count(bid, now, out[bid])
                        continue
                    per = sum(bk.need(float(x["bid"]), int(x["lot"]), -1, und_px) for x in lg.values())
                    lots = max(1, int(min(bk.free_cash(state), cap * float(vc.get("sell_margin_pct", 100)) / 100) // per)) if per > 0 else 1
                    opened = []
                    for side in ("CE", "PE"):
                        x = lg[side]
                        i = state.get(x["key"]) if state is not None else None
                        px = (i.bid or i.ltp) if i is not None and i.ltp else x["bid"]
                        opt = {"key": x["key"], "label": x["label"], "side": side, "lot": int(x["lot"])}
                        tid = bk._open(state, now, sym=a["sym"], kind="router", opt=opt, entry=float(px),
                                       ltp=float(i.ltp if i is not None and i.ltp else px), lots=lots, direction=-1, manual=0,
                                       und_key=a.get("und_key"), why=why_tag, exit=[None, float(d.get("stop_pct") or 50), 400])
                        if tid:
                            opened.append(opt["label"])
                    why = None if opened else "not enough free money for the legs"
                    out[bid] = f"sold {' + '.join(opened)} × {lots}" if opened else why
                else:
                    o = rd.get("opt_CE" if d["side"] == "up" else "opt_PE")
                    if not o:
                        out[bid] = "no live price for the option"
                        self._count(bid, now, out[bid])
                        continue
                    i = state.get(o["key"]) if state is not None else None
                    px = (i.ask or i.ltp) if i is not None and i.ltp else o["ask"]
                    per = float(px) * int(o["lot"])
                    lots = int(d.get("lots") or 0)
                    if not lots:                               # a trusted read: the buy budget of the account's capital
                        lots = max(1, int(cap * float(vc.get("buy_budget_pct", 30)) / 100 // per)) if per > 0 else 1
                    opt = {"key": o["key"], "label": o["label"], "side": o["side"], "lot": int(o["lot"])}
                    tid = bk._open(state, now, sym=a["sym"], kind="router", opt=opt, entry=float(px),
                                   ltp=float(i.ltp if i is not None and i.ltp else px), lots=lots, direction=1, manual=0,
                                   und_key=a.get("und_key"), why=why_tag, exit=RT.exit_list(d.get("exit") or "trail"))
                    why = None if tid else "account rules (open trades, trades a day, free money)"
                    out[bid] = f"bought {o['label']} × {lots}" if tid else why
                self._count(bid, now, why)
            except Exception as e:
                self.errors[bid] = str(e)
                self.log(f"Paper account {bid} skipped a Day Router read: {e}")
        return out

    @staticmethod
    def split_lots(lots: int, sp: dict) -> list:
        """3.05: [(leg, lots)] of a split account: book_frac of the lots (rounded down, at least 1 when there are 2+) with
        the main exit, the rest with the account's trailing exit; one lot goes to one_lot ("trail" or "book")."""
        lots = max(1, int(lots or 1))
        s = sp.get("split") or {}
        if lots == 1:
            return [(str(s.get("one_lot") or "trail"), 1)]
        book = max(1, int(lots * float(s.get("book_frac", 0.5))))
        book = min(book, lots - 1)
        return [("book", book), ("trail", lots - book)]

    def _split_open(self, bk, sp: dict, a: dict, risk: dict, state, now) -> str | None:
        """Open the legs of a split trade; None when at least one leg opened, else why not."""
        st = sp["exit_style"]
        before = dict(bk.skipped)
        opened = 0
        for leg, n in self.split_lots(int(risk.get("lots") or 1), sp):
            d = {**(a.get("data") or {}), "risk": {**risk, "verdict": "PASS", "lots": n}}
            if leg == "trail":
                d["factory"] = {"plan": {"style": st, "R": float(a["data"]["plan_R"][st])}}
            else:                                     # 3.09: the booked part is sold at the next support / resistance
                ch = (a.get("data") or {}).get("chart") or {}            # (T1) with a swing stop, not at +30% of premium
                bl = _paper_exit().get("book_leg") or {}
                if ch.get("stop") is not None and ch.get("atr") and bl.get("style", "chart") == "chart":
                    d["factory"] = {"plan": {"style": "chart", "stop": float(ch["stop"]), "atr": float(ch["atr"]), "level": None,
                                             "named": ch.get("named") or [], "role": "t1", "exit": dict(bl.get("exit") or {})}}
            # without chart levels the booked part takes the account's base exit (rules/paper_exit.json)
            if bk.try_open({**a, "data": d}, state, now, leg=leg):
                opened += 1
        new = [k for k, v in bk.skipped.items() if v > before.get(k, 0)]
        return None if opened else (new[0] if new else "account rules (open trades, trades a day, time)")

    # ------------------------------------------------------------------ 3.26: follower accounts (trade budget)
    def has_follow(self) -> bool:
        return any((sp.get("pick") or {}).get("follow") for sp in self.specs.values())

    def follow_why(self, bid: str, t: dict, state, now: dt.datetime) -> str | None:
        """None = this follower copies the new trade t, else why not. Gates (rules/paper_books.json pick, bullets):
        day_cap (its first N trades a day), skip_window ["HH:MM", "HH:MM"), max_spread_pct / max_spread_pct_index
        (the option's spread now, % of its mid; unknown spread passes). One trade per option per day; buys only;
        automatic trades only (not your own, not split legs)."""
        p = self.specs[bid].get("pick") or {}
        bk = self.books[bid]
        if int(t.get("dir") or 1) != 1 or int(t.get("manual") or 0) not in (0, 3) or str(t.get("mode") or "").startswith("leg:"):
            return "not an automatic buy"
        hm = now.strftime("%H:%M")
        if hm < "09:16" or hm >= str(bk.cfg.get("no_entry_after") or "14:45"):
            return "outside entry time"
        day = now.date().isoformat()
        mine = [x for x in self.store.trades(source=bk.source, limit=500) if x["day"] == day]
        if p.get("reentry"):                            # 3.27: after its own exit it may take the same option again
            if any(x["opt_key"] == t["opt_key"] and x["status"] == "open" for x in mine):
                return "already holding this option"
        elif any(x["opt_key"] == t["opt_key"] for x in mine):
            return "already took this option today"
        w = p.get("skip_window")
        if w and str(w[0]) <= hm < str(w[1]):
            return f"no new entries {w[0]}-{w[1]}"
        if p.get("day_cap") and len(mine) >= int(p["day_cap"]):
            return f"first {int(p['day_cap'])} trades of the day already taken"
        lim = p.get("max_spread_pct_index") if t.get("sym") in bk._index_syms() else p.get("max_spread_pct")
        if lim is not None:
            i = state.get(t["opt_key"]) if state is not None else None
            bid_, ask_ = (getattr(i, "bid", None), getattr(i, "ask", None)) if i is not None else (None, None)
            if bid_ and ask_ and ask_ > bid_ > 0:
                spr = (ask_ - bid_) / ((ask_ + bid_) / 2) * 100
                if spr > float(lim):
                    return f"spread {spr:.2f}% above {float(lim):g}%"
        if p.get("skip_inside_ib") or p.get("max_hour_range_pct") is not None:   # 3.29: zones (live/zones.py)
            z = self.zones(t["sym"]) if self.zones else None
            if p.get("skip_inside_ib") and z and z.get("inside_ib"):
                return "inside the first-hour range (no-trade zone)"
            bp = ((z or {}).get("box") or {}).get("pct")
            if p.get("max_hour_range_pct") is not None and bp is not None and bp > float(p["max_hour_range_pct"]):
                return f"wild last hour ({bp:.2f}% range, above {float(p['max_hour_range_pct']):g}%)"
        if bk.guard(now)["blocked"]:
            return "account rules"
        return None

    def followed(self, t: dict, state, now: dt.datetime):
        """3.26: every account's (and the main account's) new trade is offered to the follower accounts."""
        for bid, sp in list(self.specs.items()):
            if not (sp.get("pick") or {}).get("follow"):
                continue
            try:
                why = self.follow_why(bid, t, state, now)
                if why is None:
                    src = str(t.get("source") or "")
                    who = self.specs.get(src.split("#", 1)[1], {}).get("name") if "#" in src else "the main account"
                    if not self.books[bid].clone_open(t, state, now, lots=int((sp.get("pick") or {}).get("lots") or 1),
                                                      why=who or src):
                        why = "not enough free money or no live price"
                self._count(bid, now, why)
            except Exception as e:
                self.errors[bid] = str(e)
                self.log(f"Paper account {bid} skipped a trade to follow: {e}")

    def _count(self, bid, now, why):
        day = now.date().isoformat()
        t = self.today.get(bid)
        if not t or t["day"] != day:
            t = self.today[bid] = {"day": day, "seen": 0, "taken": 0, "why": Counter(), "from": now.strftime("%H:%M")}
        t["seen"] += 1
        if why is None:
            t["taken"] += 1
        else:
            t["why"][why] += 1

    # ------------------------------------------------------------------ every second: exits, day target / stop
    def update_fast(self, state, now: dt.datetime):
        """2.71: every account's open trades checked against their exits on every fresh price (the day target / stop of
        an account stays with the main loop's update)."""
        for bid, bk in list(self.books.items()):
            try:
                bk.update(state, now, fast=True)
            except Exception as e:
                self.log(f"{self.specs.get(bid, {}).get('name', bid)}: fast exit check skipped: {e}")

    def update(self, state, now: dt.datetime, force_close: bool = False):
        for bid, bk in list(self.books.items()):
            try:
                bk.update(state, now, force_close=force_close)
                sp = self.specs[bid]
                if force_close or not (sp.get("day_target_pct") or sp.get("day_stop_pct")) or not bk.open_trades():
                    continue
                ds = self.day_state(bid, state, now)
                why = "day target reached" if ds["target"] is not None and ds["now"] >= ds["target"] else \
                    "day stop reached" if ds["stop"] is not None and ds["now"] <= -ds["stop"] else None
                if why:
                    for t in bk.open_trades():
                        bk.close_manual(t["id"], state, now, reason=why)
                    self.log(f"Paper account {sp.get('name') or bid}: {why} ({ds['now']:+,.0f} on ₹{ds['start']:,.0f}); "
                             f"everything closed, no new trades today")
            except Exception as e:
                self.errors[bid] = str(e)
                self.log(f"Paper account {bid} update failed: {e}")

    # ------------------------------------------------------------------ views
    def summary(self, bid: str, state=None, now: dt.datetime | None = None) -> dict:
        bk, sp = self.books[bid], self.specs[bid]
        now = now or dt.datetime.now(IST)
        out = bk.summary(state)
        t = self.today.get(bid) or {}
        day = now.date().isoformat()                          # 4.03: a restart forgets the counter, the trades are still there
        mine = {(x.get("opt_key"), x.get("entry_ts")) for x in [*(out.get("open") or []), *(out.get("closed") or [])] if x.get("day") == day}
        explain = sp.get("explain")
        if bid == self.entry_only and sp.get("exit_switch"):
            from . import openfacts
            c = openfacts.cfg()
            explain = (f"From {sp['exit_switch']['valid_from']}, grade A entries use Size switch. "
                       f"After {c['first_min']} complete minutes a range at least {c['big_ratio']}× the usual "
                       f"opening range triggers a full Chandelier trail. Otherwise the original level, reversal "
                       "and premium exits apply. Open positions keep their entry-time exit.")
        out.update(book=bid, name=sp.get("name") or bid, short=sp.get("short"), explain=explain,
                   pick=sp.get("pick"), rules={k: bk.cfg.get(k) for k in ("max_open", "max_trades_day", "risk_pct",
                                                                         "max_daily_loss_pct", "target_pct", "stop_pct")},
                   compound=bool(sp.get("compound")), day=self.day_state(bid, state, now),
                   today_seen=t.get("seen", 0) if t.get("day") == now.date().isoformat() else 0,
                   today_taken=max(len(mine), t.get("taken", 0) if t.get("day") == day else 0),
                   today_from=t.get("from") if t.get("day") == day else None,
                   today_why=dict((t.get("why") or Counter()).most_common(6)) if t.get("day") == now.date().isoformat() else {},
                   error=self.errors.get(bid))
        return out

    def list(self) -> list:
        return [{"id": b, "name": s.get("name") or b, "short": s.get("short"), "capital": self.books[b].cfg.get("capital"),
                 "compound": bool(s.get("compound")), "error": self.errors.get(b)} for b, s in self.specs.items()] + \
               [{"id": b, "name": b, "error": e} for b, e in self.errors.items() if b not in self.specs]


def stats(trades: list, capital: float, target_pct: float | None = None, compound: bool = False) -> dict:
    """One account's record: trades, win rate, money, worst drop, green days, days the day target was reached."""
    closed = sorted((t for t in trades if t["status"] == "closed"), key=lambda t: (t.get("exit_ts") or 0, t["id"]))
    n = len(closed)
    net = sum(t["net"] or 0 for t in closed)
    won = sum(1 for t in closed if (t["net"] or 0) > 0)
    eq, peak, dd = 0.0, 0.0, 0.0
    for t in closed:
        eq += t["net"] or 0
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
    days: dict = {}
    for t in closed:
        days[t["day"]] = days.get(t["day"], 0) + (t["net"] or 0)
    run, hit = float(capital), 0
    for d in sorted(days):
        if target_pct and days[d] >= run * target_pct / 100:
            hit += 1
        if compound:
            run += days[d]
    return {"trades": n, "won_pct": round(won / n * 100, 1) if n else None, "net": round(net, 2),
            "avg": round(net / n, 2) if n else None, "max_drop": round(dd, 2), "days": len(days),
            "green_days": sum(1 for v in days.values() if v > 0), "best_day": round(max(days.values()), 2) if days else None,
            "worst_day": round(min(days.values()), 2) if days else None, "target_days": hit if target_pct else None,
            "since": min(days) if days else None, "return_pct": round(net / capital * 100, 2) if capital else None,
            "open": sum(1 for t in trades if t["status"] == "open")}


# ------------------------------------------------------------------ 3.05: the scorecard against the main account
REVIEW = {"min_days": 20, "retire": True, "at": "16:10", "file": "accounts_review.json"}


def review_cfg() -> dict:
    return {**REVIEW, **(cfg().get("review") or {})}


def retired(data_dir) -> dict:
    """{"retired": {account: {"since", "why"}}, "kept": [accounts you turned back on]} (data/accounts_review.json)."""
    try:
        j = json.loads((Path(data_dir) / review_cfg()["file"]).read_text())
        return {"retired": dict(j.get("retired") or {}), "kept": list(j.get("kept") or []), "day": j.get("day")}
    except Exception:
        return {"retired": {}, "kept": [], "day": None}


def _save_review(data_dir, j: dict):
    f = Path(data_dir) / review_cfg()["file"]
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(j, indent=1))
    tmp.replace(f)


def scorecard(store, source: str, today: str | None = None, c: dict | None = None) -> list:
    """Every extra account against the main account on the same days (Mandeep, 24 Nov 2026: "okay sab karo"): from the
    account's first trade day, every day the app traded anything; the account's net, the main account's net on those
    days, days ahead / behind. After min_days such days: ahead or behind; behind AND losing money = retire (unless the
    account's review is "show": then only the verdict, the decision is yours)."""
    from .store import reading
    c = c or review_cfg()
    today = today or dt.datetime.now(IST).date().isoformat()
    with reading(store) as db:
        rows = db.execute("SELECT source, day, SUM(net), COUNT(*) FROM paper WHERE status='closed' AND day <= ? AND "
                          "(source=? OR source LIKE ?) GROUP BY source, day", (today, source, source + "#%")).fetchall()
    per: dict = {}
    days_all = set()
    for src, day, net, n in rows:
        per.setdefault(src, {})[day] = (float(net or 0), int(n))
        days_all.add(day)
    days_all = sorted(days_all)
    main = per.get(source, {})
    out = []
    for bid, sp in (cfg().get("books") or {}).items():
        if not sp.get("on", True):
            continue
        mine = per.get(f"{source}#{bid}", {})
        if not mine:
            out.append({"id": bid, "name": sp.get("name") or bid, "days": 0, "verdict": "no trades yet", "retire": False})
            continue
        start = min(mine)
        ds = [d for d in days_all if d >= start]
        net = sum(mine.get(d, (0.0, 0))[0] for d in ds)
        mnet = sum(main.get(d, (0.0, 0))[0] for d in ds)
        ahead = sum(1 for d in ds if mine.get(d, (0.0, 0))[0] > main.get(d, (0.0, 0))[0])
        behind = sum(1 for d in ds if mine.get(d, (0.0, 0))[0] < main.get(d, (0.0, 0))[0])
        full = len(ds) >= int(c["min_days"])
        verdict = ("ahead" if net > mnet else "behind" if net < mnet else "level") if full else "learning"
        mode = sp.get("review", "auto")
        out.append({"id": bid, "name": sp.get("name") or bid, "since": start, "days": len(ds), "need": int(c["min_days"]),
                    "trades": sum(mine.get(d, (0.0, 0))[1] for d in ds), "net": round(net), "main_net": round(mnet),
                    "diff": round(net - mnet), "ahead_days": ahead, "behind_days": behind, "verdict": verdict,
                    "mode": mode, "retire": bool(c.get("retire", True)) and mode == "auto" and verdict == "behind" and net < 0})
    return out


def apply_review(data_dir, rows: list, today: str, log=print) -> list:
    """Switch off the accounts the scorecard says to retire (not the ones you turned back on). Their trades stay."""
    j = retired(data_dir)
    new = []
    for r in rows:
        if r.get("retire") and r["id"] not in j["retired"] and r["id"] not in j["kept"]:
            j["retired"][r["id"]] = {"since": today, "why": f"{r['days']} market days: {r['net']:+,} against the main account's "
                                                           f"{r['main_net']:+,} on the same days ({r['ahead_days']} days ahead, "
                                                           f"{r['behind_days']} behind)"}
            new.append(r["id"])
    j["day"] = today
    _save_review(data_dir, j)
    for bid in new:
        log(f"Paper account {bid} switched off by the scorecard: {j['retired'][bid]['why']}. Its record is kept; turn it "
            f"back on from the Paper page.")
    return new


def keep_on(data_dir, bid: str) -> dict:
    """You turned a retired account back on: it is never switched off by the scorecard again."""
    j = retired(data_dir)
    j["retired"].pop(bid, None)
    if bid not in j["kept"]:
        j["kept"].append(bid)
    _save_review(data_dir, j)
    return j


def once_a_day(store, source: str, day: str) -> dict:
    """3.30.8 (3 Dec 2026, "bhai aaj toh bhayakar loss chal rha hai": the Paper page's "Today, all accounts" was
    -Rs1.13L while the same ideas taken once came to -Rs34K, as 29 accounts copy the same options): the day's paper
    trades of every account of this market, each option counted once (the first account that took it), 1 lot: booked
    net when closed, the live mark when still open."""
    names = active_names(source)
    sources = {source+"#"+bid for bid in names} if names else None
    trs = [t for t in store.trades(limit=50000) if t.get("day") == day
           and (sources is None or t.get("source") in sources)
           and (t.get("source") == source or str(t.get("source") or "").startswith(source + "#"))]
    seen, net = set(), 0.0
    for t in sorted(trs, key=lambda t: t.get("entry_ts") or 0):
        k = t.get("opt_key")
        if not k or k in seen:
            continue
        seen.add(k)
        lots = max(1, int(t.get("lots") or 1))
        if t.get("status") == "closed" and t.get("net") is not None:
            net += float(t["net"]) / lots
        elif t.get("last") and t.get("entry"):
            q = float(t.get("qty") or (t.get("lot") or 0) * lots)
            net += (float(t["last"]) - float(t["entry"])) * q / lots * (int(t.get("dir") or 1) or 1)
    return {"net": round(net, 2), "n": len(seen), "all_n": len(trs)}


def compare(store, source: str, main_cfg: dict, books: "Books | None", days: int | None = None) -> list:
    """Main account vs every extra account, on the same days (Mandeep: "after a month check the difference")."""
    rows = []

    def _since(tr):
        if not days:
            return tr
        cut = (dt.datetime.now(IST).date() - dt.timedelta(days=days)).isoformat()
        return [t for t in tr if t["day"] >= cut]
    if not getattr(books, "entry_only", None):
        main = _since(store.trades(source=source, limit=20000))
        rows.append({"id": "main", "name": "Main account", **stats(main, float(main_cfg.get("capital") or 500000))})
    for bid, sp in ((books.specs.items()) if books else []):
        bk = books.books[bid]
        tr = _since(store.trades(source=bk.source, limit=20000))
        rows.append({"id": bid, "name": sp.get("name") or bid,
                     **stats(tr, float(bk.cfg.get("capital") or 0), sp.get("day_target_pct"), bool(sp.get("compound")))})
    return rows
