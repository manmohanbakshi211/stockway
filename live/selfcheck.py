"""No-clash checks: the things that must never collide, checked the same way in the tests and on the System page.

Static checks look at the code and settings (no network, no engine). Runtime checks look at the running app.
Each check: {"id", "name", "ok": True / False / None (not applicable now), "detail"}.
"""
from __future__ import annotations

import inspect
import time
import shutil
from pathlib import Path
from .practice import PRACTICE


def _c(id_, name, ok, detail=""):
    return {"id": id_, "name": name, "ok": ok, "detail": detail}


def static_checks(cfg: dict | None = None) -> list:
    from lab import dhan, dhan_budget, dhan_token
    out = []
    try:
        from . import tape
        recording = tape.cfg()
        # A new input needs explicit review. Raw responses and live answers stay on the audit side.
        replay_inputs = {"applied", "depth", "baseline", "scan", "fast", "news", "context", "chain",
                         "initial_news", "daily", "greeks", "begin", "filled", "step", "outside"}
        valid = (isinstance(recording.get("market_detail"), bool) and recording["queue_events"] > 0 and recording["queue_units"] > 0 and recording["keep_sessions"] == 3
                 and recording["reserve_gib"] >= 10 and recording["flush_s"] > 0
                 and tape.INPUT == replay_inputs)
        out.append(_c("session_tape", "Compressed session recording and offline four-session review", valid,
                      f"From {recording['valid_from']}, active recordings stay local for three sessions. "
                      f"Market response and full scan audit {'on' if recording['market_detail'] else 'off'}. Reserve {recording['reserve_gib']} GiB. No extra broker connections or upload."))
    except Exception:
        out.append(_c("session_tape", "Session recording rules", False, "Check rules/session_tape.json"))
    try:
        from .paper import paper_clock
        from lab.afshadow import config as af_config
        clock, shadow = paper_clock(), af_config()
        ok = set(clock["accounts"]) == set(shadow["accounts"]) and clock["valid_from"] == shadow["valid_from"]
        message = (f"From {clock['valid_from']}, paper A/F require the fill side within {clock['side_seconds']} s. "
                   "Sizing, exits and selection are compared offline only.")
    except Exception:
        ok, message = False, "Check quotes.json and af_shadow.json"
    out.append(_c("af_paper", "A/F paper quotes and shadow review", ok, message))
    from lab import market_limits as ml
    src = inspect.getsource(dhan.Dhan._wait)
    out.append(_c("dhan_shared_pace", "All Dhan calls share one speed limit and one daily counter",
                  "dhan_budget.wait" in src and "dhan_budget.spend" in src and dhan_budget.RATE <= 4.0,
                  f"{dhan_budget.RATE} calls/s for everything together (Dhan refuses the fifth call inside one second, 3.95)"))
    reserve = dhan_budget.DAY_LIMIT - dhan_budget.DOWNLOAD_CAP
    out.append(_c("dhan_day_split", "Background downloads (the daily index-member refresh) leave room for live news and movers",
                  0 < dhan_budget.DOWNLOAD_CAP < dhan_budget.DAY_LIMIT < 100000 and reserve >= 5000,
                  f"background up to {dhan_budget.DOWNLOAD_CAP:,} a day, {reserve:,} kept for live (Stockway cap {dhan_budget.DAY_LIMIT:,})"))
    out.append(_c("dhan_one_keeper", "One token keeper: token changes happen one at a time",
                  hasattr(dhan_token, "LOCK") and "with LOCK" in inspect.getsource(dhan_token.maybe_renew),
                  "renew, TOTP, paste and Log in with Dhan all go through the same lock"))
    c = (cfg or {}).get("live") or {}
    budget = int(c.get("option_budget") or 1900)
    out.append(_c("upstox_budget", "Upstox mixed subscriptions stay inside each mode limit",
                  0 < budget <= ml.MODES["option_greeks"] <= 2000 and 0 < ml.MODES["full"] <= 1500
                  and 0 < ml.MODES["ltpc"] <= 2000, f"option budget {budget:,}"))
    from lab import upstox_hist
    from live import upstox
    out.append(_c("market_limits", "Market data request budgets",
                  upstox.RateLimiter is ml.RateLimiter and issubclass(upstox_hist.Limiter, ml.RateLimiter)
                  and ml.VALID and ml.valid(), "Upstox live and history share three time windows. Dhan quotes and chains are paced separately. Stream reconnects share a cooldown."))
    from live import dhandepth
    try:                                                  # 3.86: 2 fixed + the rotating slots <= Dhan's 5 sockets
        from live import book as _bk86
        b86 = _bk86.cfg()
        n200 = 2 + int(b86.get("slots") or 0) if b86.get("on") else 2
        ok_d = "full-depth-api" in dhandepth.URL and n200 <= 5 and int(b86.get("d20_connections") or 0) <= 5 \
            and int(b86.get("d20_max") or 0) <= 50 * max(1, int(b86.get("d20_connections") or 1))
        out.append(_c("dhan_depth_sockets", "Dhan order book: 200-level sockets <= 5 (one instrument each), 20-level <= 5 "
                                            "x 50 instruments (3.86)", ok_d,
                      f"200 levels: Nifty, Bank Nifty futures + {b86.get('slots') if b86.get('on') else 0} sockets "
                      f"following the alerts' stocks; 20 levels: {b86.get('d20_connections') if b86.get('on') else 0} "
                      f"socket(s), up to {b86.get('d20_max')} books; record only"))
    except Exception as e:
        out.append(_c("dhan_depth_sockets", "Dhan order book sockets", False, f"could not load: {e}"))
    try:                                                  # 3.85: Dhan the main live feed, Upstox the backup
        from live import dhanmain as _dm85, feeds as _fd85
        d85 = _fd85.dhan_cfg()
        src85 = inspect.getsource(_fd85.FeedRouter)
        ok85 = "api-feed.dhan.co" in _dm85.URL and 1 <= int(d85.get("connections") or 1) <= 5 \
            and int(d85.get("max_per_connection") or 0) <= 5000 and "_arbitrate_upstox" in src85 \
            and "def dhan_healthy" in src85 and "ctx.Process(" in inspect.getsource(_dm85.DhanMainFeed._spawn)
        out.append(_c("dhan_main_feed", "Dhan is the main live feed (its own process, inside Dhan's 5 connections x 5,000), "
                                        "Upstox the backup: per instrument the newest trade wins, Upstox carries every "
                                        "price when Dhan is quiet (3.85)", ok85,
                      f"{'on' if d85.get('main') else 'off (Upstox only)'} from {d85.get('valid_from')}: "
                      f"{d85.get('connections')} connections, stocks +-{d85.get('stock_strikes')} and indices "
                      f"+-{d85.get('index_strikes')} strikes beyond Upstox's budget, quiet after {d85.get('healthy_s')} s"))
    except Exception as e:
        out.append(_c("dhan_main_feed", "Dhan main feed", False, f"could not load: {e}"))
    try:                                                  # 3.89: the rest of Dhan's Data APIs
        from live import dhanrecord as _dr89, dhancas as _dc89, feeds as _fd89
        c89 = _dr89.cfg()
        conns = int(_fd89.dhan_cfg().get("connections") or 2) + (1 if (c89.get("cas") or {}).get("on") else 0)
        src89 = inspect.getsource(_dr89)
        ok89 = conns <= 5 and "//api-feed.dhan.co" in _dc89.URL and "import requests" not in src89 and ".post(" in src89 \
            and float((c89.get("quote_seed") or {}).get("gap_s") or 0) >= 1.0
        on89 = [k for k in ("cas", "technical", "company", "quote_seed") if (c89.get(k) or {}).get("on")]
        out.append(_c("dhan_extras_389", "Dhan's other Data APIs: the closing auction recorded on its own socket (Live Market "
                                          "Feed connections <= 5 in all), technical / company recorded and first quotes "
                                          "through lab/dhan.py (3.89)", ok89,
                      f"on: {', '.join(on89) or 'none'}; Live Market Feed connections in use: {conns} of 5"))
    except Exception as e:
        out.append(_c("dhan_extras_389", "Dhan extras", False, f"could not load: {e}"))
    try:                                                  # 4.04: the next expiry, recorded only
        from lab import market_limits as _ml404
        from live import nextexp as _ne404
        c404, src404 = _ne404.cfg(), inspect.getsource(_ne404)
        per_day = 375 * 60 / max(60.0, float(c404["every_s"]))
        ok404 = "import requests" not in src404 and "_on_ticks" not in src404 and per_day <= 0.01 * _ml404.DHAN["background"] \
            and 1 <= int(c404["days_before"]) <= 31
        out.append(_c("next_expiry", "Next expiry recorded next to the nearest before a monthly expiry: one Dhan quote call a minute "
                                     "through lab/dhan.py, into no price, alert or account (4.04)", ok404,
                      f"{'on' if c404['on'] else 'off'}, from {c404['days_before']} days before the expiry, at most "
                      f"{per_day:.0f} calls a day; one test call at {c404['probe']} on the other days"))
    except Exception as e:
        out.append(_c("next_expiry", "Next expiry recorder", False, f"could not load: {e}"))
    try:                                                  # 3.95: one set of Dhan workers, whatever was restarted
        import collections as _co95
        import threading as _th95
        names95 = ("dhan-movers", "dhan-quote-seed", "dhan-record", "dhan-cas", "book-20", "book-200-1", "next-expiry")
        n95 = _co95.Counter(x.name for x in _th95.enumerate() if x.name in names95)
        two = [f"{k} x{v}" for k, v in sorted(n95.items()) if v > 1]
        out.append(_c("dhan_one_worker_set", "Each Dhan worker (movers, technical, first quotes, auction, books) runs once, "
                                             "also after a restart or a night with the app open (3.95)", not two,
                      f"running twice: {', '.join(two)} (an old one can need a minute to end after a restart)" if two
                      else f"{len(n95)} running, one of each" if n95 else "none running now"))
    except Exception as e:
        out.append(_c("dhan_one_worker_set", "Dhan workers", False, f"could not load: {e}"))
    try:                                                  # 3.87: Dhan option chains inside Dhan's one-call-in-3-s limit
        from live import dhanchain as _dc87, engine as _en87
        c87 = _dc87.cfg()
        e87 = (Path(__file__).resolve().parents[1] / "live" / "engine.py").read_text()
        ok87 = float(c87.get("gap_s") or 0) >= 3.0 and e87.count("_dc.DhanChains(") == 1 \
            and "from lab.dhan import Dhan" in inspect.getsource(_en87.LiveEngine._start_dhanchain)
        out.append(_c("dhan_option_chains", "Dhan option chains: one call every >= 3 s through lab/dhan.py, greeks only on "
                                            "the options only Dhan streams (3.87)", ok87,
                      f"{'on' if c87.get('on') else 'off'}: a chain every {c87.get('gap_s')} s; indices every "
                      f"{c87.get('index_every_s')} s, hot stocks {c87.get('hot_every_s')} s, others {c87.get('all_every_s')} s"))
    except Exception as e:
        out.append(_c("dhan_option_chains", "Dhan option chains", False, f"could not load: {e}"))
    try:                                                  # 3.83: Dhan options feed (shadow): inside Dhan's limits, records only
        from live import dhanfeed as _dfe
        dfc = _dfe.cfg()
        src_df = inspect.getsource(_dfe)
        conns, cap = int(dfc.get("connections") or 1), int(dfc.get("max_instruments") or 0)
        ok_df = "api-feed.dhan.co" in _dfe.URL and 1 <= conns <= 5 and 0 < cap <= 5000 * conns \
            and str(dfc.get("mode")) in _dfe.SUB and "state.apply" not in src_df and ".ltp =" not in src_df
        out.append(_c("dhan_options_feed", "Dhan options feed (shadow): Live Market Feed inside Dhan's 5 connections x "
                                           "5,000 instruments, recorded only - the app's prices stay Upstox's (3.83)", ok_df,
                      f"{'on' if dfc.get('on') else 'off'}: {conns} connection, at most {cap:,} options, {dfc.get('mode')} "
                      f"mode; stocks +-{dfc.get('stock_strikes')}, indices +-{dfc.get('index_strikes')} strikes"))
    except Exception as e:
        out.append(_c("dhan_options_feed", "Dhan options feed (shadow)", False, f"could not load: {e}"))
    try:
        from . import trendexit
        trend = trendexit.cfg()
        out.append(_c("trend_exit", "Paper exit comparison after the close", trendexit.valid(trend),
                      f"Shadow only. Opening ranges {trend['windows']} min. Forward from {trend['valid_from']}."))
    except Exception:
        out.append(_c("trend_exit", "Paper exit comparison", False, "Check rules/trend_exit.json"))
    from lab import rules
    out += rules.check()
    from live import engine as _eng, registry
    first = [ln.strip() for ln in inspect.getsource(_eng.LiveEngine._emit).splitlines()[1:] if ln.strip()][:2]
    out.append(_c("trials_isolated", "Ideas on trial never reach your alerts, Telegram or paper trades",
                  bool(first) and "is_shadow" in first[0] and "_trial" in first[1],
                  f"{len(registry.shadow_kinds())} idea(s) on trial: recorded and graded only (Scorecard, On trial)"))
    try:                                             # 2.52: Kite next to Upstox, market data only
        from live import feeds as _feeds, kite as _kite
        fc = _feeds.cfg()
        ksrc = inspect.getsource(_kite)
        kmax = int((fc.get("kite") or {}).get("max_tokens") or 0)
        ok = (not fc.get("error") and fc.get("failover") in _feeds.MODES and 0 < kmax <= 3000
              and not any(b in ksrc for b in ("/ord" + "ers", "place_" + "order", "/g" + "tt", "/port" + "folio")))   # split: the safety test scans this file too
        out.append(_c("kite_feed", "Kite backup feed: market data only, within Kite's 3,000 instruments",
                      ok, fc.get("error") or f"up to {kmax:,} instruments on one Kite connection; failover '{fc.get('failover')}' "
                                             f"(your setting in Live setup wins); no order calls in the code"))
    except Exception as e:
        out.append(_c("kite_feed", "Kite backup feed: market data only", False, f"could not load: {e}"))
    try:                                             # 2.57: strike choice for buy rules
        from lab.factory import strikes_cfg
        sc = strikes_cfg()
        out.append(_c("strike_choice", "Lab strike choice (ATM / OTM / low premium) for buy rules",
                      bool(sc["choices"]) and bool(sc["exits"]),
                      f"{len(sc['choices'])} choices besides ATM on {', '.join(sc['syms'][:4])}, priced for {len(sc['exits'])} exits"
                      if sc["choices"] else "rules/strikes.json missing or broken: every rule buys ATM (as before 2.57)"))
    except Exception as e:
        out.append(_c("strike_choice", "Lab strike choice", False, f"could not load: {e}"))
    try:                                             # 2.62: AI router (model per job)
        from live.notify import ai_models
        am = ai_models()
        bad = [t for t, tier in (am.get("tasks") or {}).items() if not ((am.get("tiers") or {}).get(tier) or {}).get("model")]
        out.append(_c("ai_router", "AI: the right model per job (fast / balanced / deep), with fallback",
                      not bad and bool(am.get("tasks")),
                      " · ".join(f"{tier}: {(am['tiers'][tier] or {}).get('model')}" for tier in am.get("tiers", {})) +
                      (f"; jobs without a model: {', '.join(bad)}" if bad else "")))
    except Exception as e:
        out.append(_c("ai_router", "AI router", False, f"could not load: {e}"))
    try:                                             # 2.67: Daily Radar for every index
        from radar import indices as _rix
        on = [e["name"] for e in _rix.active()]
        off = [e["name"] for e in _rix.registry() if not e.get("on")]
        out.append(_c("radar_indices", "Daily Radar, all indices: next-session big-move chance per index + grand view",
                      bool(on) and sum(1 for e in _rix.registry() if e.get("main")) == 1,
                      f"On: {', '.join(on)}" + (f"; off (no daily history): {', '.join(off)}" if off else "")
                      + "; free Yahoo daily prices; each index trained walk-forward in a background process; information only"))
    except Exception as e:
        out.append(_c("radar_indices", "Daily Radar, all indices", False, f"could not load: {e}"))
    try:                                             # 2.66: day-type forecaster
        from lab import daytype as _dt
        dc = _dt.cfg()
        out.append(_c("daytype", "Day-type forecaster: trend / range / quiet day from the 09:45 facts (on trial)",
                      bool(dc.get("facts")) and bool(dc.get("models")),
                      f"{len(dc['facts'])} facts, models tried each night: {', '.join(dc['models'])}; walk-forward by month; "
                      f"forecast at 09:45 for {', '.join(dc.get('syms') or [])}, graded at the close; nothing trades on it"))
        cks = dc.get("checkpoints") or []                 # 3.10: the reads at 10:15-12:15 and the two accounts that use them
        from live import books as _bk10
        bb = _bk10.cfg().get("books") or {}
        ok10 = (bool(cks) and callable(getattr(_dt, "predict_at", None)) and (bb.get("trail_protect") or {}).get("protect")
                and ((bb.get("trail_daytype") or {}).get("protect") or {}).get("unless_trend"))
        out.append(_c("daytype_reads", "Day-type reads at " + ", ".join(_dt._hhmm(int(x)) for x in cks) + " (3.10, on trial)", bool(ok10),
                      f"the 09:45 model again later in the morning; a trend-day call only where it was right "
                      f"{(dc.get('trend_call') or {}).get('min_right', 55)}%+ of the time on unseen days; used only by the paper "
                      f"accounts '{(bb.get('trail_daytype') or {}).get('name')}' (and shown on the board); "
                      f"'{(bb.get('trail_protect') or {}).get('name')}' keeps +0.5R once +1.5R"))
    except Exception as e:
        out.append(_c("daytype", "Day-type forecaster", False, f"could not load: {e}"))
    try:                                             # 2.65: evening AI analyst
        from live import analyst as _an
        out.append(_c("analyst", "Evening AI analyst: worked / failed / bugs / ideas on trial, after the close",
                      callable(_an.run) and _an.MAX_IDEAS > 0,
                      f"deep AI tier; its ideas join the multiverse's filters (at most {_an.MAX_IDEAS} kept) and are tested on days "
                      f"they never saw; nothing trades them by being proposed"))
    except Exception as e:
        out.append(_c("analyst", "Evening AI analyst", False, f"could not load: {e}"))
    try:                                             # 2.64: news radar (fast AI on every headline, shadow)
        from live import newsradar as _nr
        out.append(_c("news_radar", "News radar: the fast AI reads every headline (impact, direction, stocks), graded 30 min later",
                      _nr.BATCH > 0 and _nr.GRADE_AFTER_S > 0,
                      f"batches of {_nr.BATCH} every {_nr.EVERY_S} s in market hours; news alerts stay keyword-based until it proves better"))
    except Exception as e:
        out.append(_c("news_radar", "News radar", False, f"could not load: {e}"))
    try:                                             # 2.73: the market situation picker (Auto pick account)
        from lab import situation as _sit
        sc = _sit.cfg()
        _root = Path(__file__).resolve().parents[1]
        info = _sit.load(_root / "data") if (_root / "data").exists() else {}
        n_r = len([r for r in (info.get("rules") or {}).values() if not r.get("error")])
        det = (f"learned {time.strftime('%d %b %H:%M', time.localtime(info['made']))}: {n_r} live Lab rules; holdout "
               + ("picking beat taking every signal" if info.get("beats_holdout") else "picking did not beat taking every signal (on trial)")
               if info.get("made") and n_r else "learns from the Lab's bar table every night (Strategy Lab page: Learn now)")
        out.append(_c("situation", "Situation picker: which Lab rule fits today's market (Auto pick paper account)",
                      bool(sc.get("dims")), det + f"; situations: {', '.join(sc['dims'])}"))
    except Exception as e:
        out.append(_c("situation", "Situation picker", False, f"could not load: {e}"))
    try:                                             # 2.70: MindGame (buyer / seller behaviour, on trial)
        from live import mindgame as _mg
        ok_b, later_b, bad_b = _mg.bullets()
        mc = _mg.cfg()
        on_alerts = [b["id"] for b in ok_b if b.get("alerts")]
        out.append(_c("mindgame", "MindGame: buyer / seller behaviour read on every timeframe, recorded and graded (on trial)",
                      bool(ok_b) and not bad_b and not on_alerts and not _mg._C.get("error"),
                      _mg._C.get("error") or f"{len(ok_b)} bullets on trial, {len(later_b)} waiting for data"
                      + (f"; skipped: {', '.join(bad_b)}" if bad_b else "") + (f"; alerts on (not allowed yet): {', '.join(on_alerts)}" if on_alerts else "")
                      + f"; engine thread every 60 s for {', '.join(mc['record_syms'])} ({', '.join(mc['record_tfs'])}); "
                        f"AI message: fast tier, own allowance {int((mc.get('ai') or {}).get('per_day') or 0)} a day, only when the scene changes"))
    except Exception as e:
        out.append(_c("mindgame", "MindGame", False, f"could not load: {e}"))
    try:                                             # 2.60: mass search (every single / paired condition at once)
        from lab import mass as _ms
        mc = _ms.cfg()
        out.append(_c("mass_search", "Lab mass search: every fact alone and paired x window x direction x exit, walk-forward",
                      bool(mc.get("windows")) and bool(mc.get("quantiles")),
                      f"{len(mc['quantiles'])} thresholds a fact, {len(mc['windows'])} windows, pairs for the best {mc.get('pair_top')}; "
                      f"runs before each nightly Lab round (when the Lab history is on this Mac); the best {mc.get('to_lab')} face the usual three exams"))
    except Exception as e:
        out.append(_c("mass_search", "Lab mass search", False, f"could not load: {e}"))
    try:                                             # 2.59: "Signals agree" alert
        from live.engine import confluence_cfg
        cc = confluence_cfg()
        out.append(_c("confluence", "\"Signals agree\": several alert types the same way on one symbol (pop-up, sound, Telegram)",
                      bool(cc.get("on")) and int(cc.get("min_kinds") or 0) >= 2 and int(cc.get("severity") or 2) < 3,
                      f"{cc.get('min_kinds')}+ different alert types within {int(cc.get('window_s') or 0)} s; no Focus, no paper "
                      f"trade by itself; graded on the test bench" if cc.get("on") else "off (rules/confluence.json)"))
    except Exception as e:
        out.append(_c("confluence", "Signals agree", False, f"could not load: {e}"))
    try:                                             # 2.58: the multiverse (every bench signal down every timeline)
        from lab import multiverse as _mv
        mc = _mv.cfg()
        errs: dict = {}
        _mv.single_masks([{}], __import__("numpy").array(["na"]), mc["singles"], errs)
        ne = len(_mv.exit_specs(mc))
        out.append(_c("multiverse", "Multiverse: filters x strikes x entry times x exits, judged walk-forward (shadow)",
                      ne > 0 and not errs and bool(mc.get("strikes")),
                      f"{len(mc['singles'])} filters, {len(mc['strikes'])} strikes, {len(mc['delays'])} entry times, {ne} exits; "
                      f"runs after the close in the Lab's low-priority process; the 'Multiverse pick' paper account takes only "
                      f"its proven picks" + (f"; broken filters skipped: {', '.join(errs)}" if errs else "")))
    except Exception as e:
        out.append(_c("multiverse", "Multiverse", False, f"could not load: {e}"))
    try:                                             # 2.55: straddle-selling rules: one signal a day, no naked paper
        from live.chartdata import range_sell_cfg
        rc = range_sell_cfg()
        out.append(_c("range_sell", "Lab straddle-selling rules: one range-day signal per index a day, below Focus",
                      rc.get("paper") in ("off", "naked") and int(rc.get("severity") or 2) < 3,
                      "naked paper selling is off (hedged versions are tested first)" if rc.get("paper") == "off"
                      else "naked paper selling switched on in rules/range_sell.json (range days only)"))
    except Exception as e:
        out.append(_c("range_sell", "Lab straddle-selling rules", False, f"could not load: {e}"))
    try:                                             # 2.54: smart chart lines (display + shadow grading only)
        from lab import levelbook as _lb
        lc_ = _lb.cfg()
        bk = _lb.load(Path(__file__).resolve().parents[1] / "data")
        err = _lb._C.get("error")
        ok = not err and bool(bk) and (bk.get("touches") or 0) > 1000 and "random" in (bk.get("cells") or {})
        out.append(_c("smart_lines", "Smart chart lines: rules and line book load (display only)", ok,
                      err or (f"{(bk or {}).get('touches', 0):,} line touches in the {'your' if (bk or {}).get('_file') == 'yours' else 'shipped'} "
                                      f"book, {len(lc_.get('types') or {})} kinds of line; nothing trades from them")))
    except Exception as e:
        out.append(_c("smart_lines", "Smart chart lines", False, f"could not load: {e}"))
    try:
        from . import buyer_trial, books, portfolio
        plan = portfolio.validate(books.cfg())
        from . import gpt_book
        ranked = books.cfg()["ranked_buyer"]
        gpt_book.spec(ranked)
        if ranked["id"] not in books.active_names("upstox") or ranked["quote_max_seconds"] <= 0:
            raise ValueError("missing ranked paper book")
        selected = books.cfg().get("entry_only")
        spec = books.cfg()["books"].get(selected) or {}
        ok = selected == "five_conviction" and spec.get("on") and spec["exit_switch"]["exit"] == "size15" and buyer_trial.config()["shadow"]
        out.append(_c("buyer_trial", "Paper A, F and GPT with separate replay checks", bool(ok), f"{selected} + {plan['id']} + GPT"))
    except Exception as exc:
        out.append(_c("buyer_trial", "Paper A, F and GPT with separate replay checks", False, str(exc)))
    try:                                                   # 3.99: V · Opening Volume (live/openvol.py)
        from . import books, openvol
        v = openvol.cfg()
        named = v["id"] in (books.active_names("upstox") or {})
        out.append(_c("opening_volume", "Paper account V · Opening Volume: rules load, own account and balance",
                      named or not v["on"], f"{v['lots']} lots, test {v['valid_from']} to {v['test_until']}" if v["on"] else "switched off"))
    except Exception as exc:
        out.append(_c("opening_volume", "Paper account V · Opening Volume", False, f"could not load: {exc}"))
    try:                                                   # 4.05: the second result, at the real quantity
        from . import fillcheck
        q405 = fillcheck.cfg()
        src405 = Path(fillcheck.__file__).read_text()
        ok405 = 0 < float(q405["max_age_s"]) <= 600 and float(q405["beyond_pct"]) >= 0 and "import requests" not in src405 \
            and "update_trade" not in src405 and "add_trade" not in src405
        out.append(_c("real_quantity", "Paper trades also counted at the real quantity (4.05): record only, no price, size or "
                      "exit reads it", ok405, f"{'on' if q405['on'] else 'off'} from {q405['valid_from']}, five prices at most "
                      f"{q405['max_age_s']} s old"))
    except Exception as exc:
        out.append(_c("real_quantity", "Paper trades also counted at the real quantity", False, f"could not load: {exc}"))
    try:                                                   # 4.07: swing: its own candles, its own book, paper only
        from lab import histwin as _hw407, swingdata as _sd407
        from . import swing as _sw407
        c407 = _sd407.cfg()
        a407, src407 = c407["account"], Path(_sw407.__file__).read_text()
        ids407 = {x["id"] for x in c407["setups"]}
        ok407 = set(a407["setups"]) <= ids407 and a407["entry_at"] < a407["buy_until"] <= "15:30" and 0 < a407["exit"]["stop_pct"] < 100 \
            and a407["sessions_left"][0] > a407["exit"]["sessions_before_expiry"] and "add_trade" not in src407 \
            and all(w[1] in _sd407.OPS for x in c407["setups"] for w in x["when"])
        out.append(_c("swing", "Swing: every share's analysis from NSE's daily files, swing calls on paper in their own book (4.07)", ok407,
                      f"candles from {_hw407.swing_since()}, {len(ids407)} setups; {a407['name']}: {'on' if a407['on'] else 'off'} from {c407['valid_from']}, "
                      f"one look a day at {a407['entry_at']}, at most {a407['max_open']} calls; no other account, alert or model reads it"))
    except Exception as exc:
        out.append(_c("swing", "Swing pages and paper account", False, f"could not load: {exc}"))
    try:                                                   # 4.00: Proof (lab/proof.py)
        import inspect as _in40
        from lab import proc as _pr40, proof as _pf40
        from . import engine as _en40
        c40 = _pf40.cfg()
        bad40 = [x.get("id") for x in c40["cards"] if _pf40.valid_setup(x.get("setup")) or _pf40.valid_when(x.get("when") or [])]
        src40, e40 = _in40.getsource(_pf40), _in40.getsource(_en40.LiveEngine._recorded_research)
        out.append(_c("proof", "Proof: written setups judged only on the days after them, on fixed days; reads recordings, trades nothing",
                      not bad40 and "proof" in _pr40.JOBS and '_p40.run("proof"' in e40 and not any(
                          w in src40 for w in ("requests.", "place_" + "order", "sqlite", ".considertrade(")),
                      ("broken cards: " + ", ".join(map(str, bad40))) if bad40 else
                      f"{len(c40['cards'])} written cards, looked at after {', '.join(map(str, c40['bar']['looks']))} market days; the AI adds at "
                      f"most {c40['ai']['cards']} every {c40['ai']['every_days']} days (web search only)"))
    except Exception as exc:
        out.append(_c("proof", "Proof", False, f"could not load: {exc}"))
    from lab import factory
    out.append(_c("lab_one_run", "Strategy Lab: one research round per Lab folder at a time",
                  hasattr(factory, "_RUN_LOCKS"), "a second run waits for the first instead of overwriting it"))
    # 2.31: test bench styles, mover sweep and data vault
    from live import bench, movers, vault
    styles, errs = bench.load_styles()
    fam = {f: sum(1 for v in styles.values() if v["family"] == f) for f in bench.FAMILIES}
    out.append(_c("bench_styles", "Test bench styles load (rules/bench_styles.json); a broken one is skipped",
                  not errs, (f"{len(styles)} styles: {fam['buy']} only buying, {fam['mixed']} buying + selling, "
                             f"{fam['sell']} only selling") + (f"; skipped: {'; '.join(errs)}" if errs else "")))
    movers.cfg()
    out.append(_c("mover_sweep", "Mover sweep settings load (rules/bench_movers.json)", not movers._C.get("error"),
                  movers._C.get("error") or f"every {movers.cfg()['every_min']} min, top {movers.cfg()['top_n']} stocks, both ways"))
    from live import mtfcandles
    cc = mtfcandles.cfg()
    out.append(_c("candle_scanner", "Candle scanner settings load (rules/candle_tfs.json)", not mtfcandles._C.get("error"),
                  mtfcandles._C.get("error") or ("timeframes " + ", ".join(mtfcandles.TF_NAME.get(int(x), f"{x}m") for x in cc["intraday_min"])
                                                 + (", 1D" if cc.get("daily") else "") + (", 1W" if cc.get("weekly") else "")
                                                 + f"; on the test bench: {', '.join(cc.get('bench') or []) or 'none'}")))
    from live import events as _ev
    ec = _ev.cfg()
    out.append(_c("event_sources", "Event engine settings load (rules/event_sources.json); event risk never blocks anything",
                  not _ev._C.get("error") and bool(ec.get("sources")),
                  _ev._C.get("error") or f"{len(ec.get('sources') or [])} official feeds: " + ", ".join(x['name'] for x in ec.get('sources') or [])))
    from live import dataguard
    dc = dataguard.cfg()
    esrc = inspect.getsource(_eng.LiveEngine._emit)
    out.append(_c("data_guard", "Data quality guard: suspect / stale prices hold their alerts and never fill a test trade",
                  not dataguard._C.get("error") and "_data_hold" in esrc,
                  dataguard._C.get("error") or f"mode {dc['mode']}; jumps over {dc['jump_pct'].get('index')}% (index) / "
                                               f"{dc['jump_pct'].get('stock')}% (stock) in {dc['every_s']} s are checked"))
    from live import focuslab, notify, paper, riskgate
    fl = focuslab.load()
    reads = [m.__name__ for m in (paper, notify, riskgate) if "focus_ch" in inspect.getsource(m)]
    out.append(_c("focus_shadow", "Shadow Focus: challengers load (rules/focus_shadow.json) and nothing you see or trade reads them",
                  not fl["error"] and not fl["errors"] and bool(fl["versions"]) and not reads,
                  fl["error"] or (f"read by {', '.join(reads)}" if reads else
                                  f"{len(fl['versions'])} version(s) on trial: {', '.join(fl['versions'])} (main: {fl['main']})"
                                  + (f"; skipped: {'; '.join(fl['errors'])}" if fl["errors"] else ""))))
    from lab import dhan as _dh, proc as _proc
    nsrc = inspect.getsource(_eng.LiveEngine._nightly_lab)
    out.append(_c("lab_own_process", "Strategy Lab rounds run in their own low-priority process (screens stay quick)",
                  "proc.run(" in nsrc and "factory.run(" not in nsrc and hasattr(_proc, "_child"),
                  f"nightly and manual rounds: a child process at nice {_proc.NICE}; the same code, the same results"))
    out.append(_c("dhan_priority", "Screens, news and movers go before background Dhan downloads on the shared pace",
                  "priority=not self.background" in inspect.getsource(_dh.Dhan._wait),
                  "the index-member refresh waits while a screen's Dhan call is waiting or ran in the last 2 s"))
    from live import indication as _ind
    ic = _ind.cfg()
    wsrc = inspect.getsource(_eng.LiveEngine._watch_loop)
    isrc = inspect.getsource(_eng.LiveEngine.__init__)
    out.append(_c("watcher_loop", "The app's watcher loop runs (9:00 auto-start, health monitor, keep-awake, briefs, nightly Lab)",
                  "target=self._watch_loop" in isrc and "while True" in wsrc and "self.health.tick()" in wsrc,
                  "one thread, every 20 s (2.40: a duplicate method name had silently replaced it since 2.11)"))
    out.append(_c("market_indication", "India market indication: slots load (rules/indication.json) and each reading runs in its own thread",
                  not _ind._C.get("error") and len(_ind.slots(__import__("datetime").date(2026, 11, 4), ic)) >= 2
                  and "self.indication.tick()" in wsrc and "threading.Thread" in inspect.getsource(_ind.Indication.tick),
                  _ind._C.get("error") or f"{ic['start']}-{ic['end']} every {ic['every_min']} min; AI up to {ic['max_ai_per_day']} a day "
                                          f"({'on' if ic.get('ai') else 'off'}), else rules"))
    from live import nextcandle as _nc
    prs = _nc.pairs()
    lsrc = inspect.getsource(_eng.LiveEngine._nextcandle_loop)
    out.append(_c("next_candle", "Next-candle cascade loads (rules/fortune.json) and runs in its own thread (never in the scanner loop)",
                  bool(prs) and not _nc._C.get("error") and "next_candle().tick()" in lsrc
                  and "nextc" not in inspect.getsource(_eng.LiveEngine._loop),
                  _nc._C.get("error") or ", ".join(f"{v['after']} × {v['from']} → {k}" for k, v in prs.items())
                  + "; information only, graded at every close"))
    from live import applog as _al, backup as _bk
    bc = _bk.cfg()
    wsrc2 = inspect.getsource(_eng.LiveEngine._watch_loop)
    out.append(_c("db_backup", "Daily safe copy of live.db and bench.db after the close (SQLite backup, checked, kept a week)",
                  "backup.tick(self)" in wsrc2 and not _bk._C.get("error") and not any(x in " ".join(bc["files"]).lower() for x in _bk.NEVER),
                  _bk._C.get("error") or f"after {bc['after']}, {bc['keep']} days kept in {bc['dir'] or 'data/backups'}"
                                         f"{'' if bc.get('on', True) else ' (switched off)'}"))
    out.append(_c("app_log", "Engine log kept on disk (data/logs/app.log, rotated), tokens and keys masked",
                  "applog import write" in inspect.getsource(_eng.LiveEngine.log) and _al.mask("access_token=abcdef123456") == "access_token=<hidden>"
                  and "mask(" in inspect.getsource(_eng.LiveEngine.log)
                  and _al.mask("/bot1234567:ABCDEFGHIJKLMNOPQRSTUVWXYZ012/send") == "/bot<hidden>/send",
                  "5 MB × 10 files; 2.79: the Telegram bot token too, on screen, on the System page and in the AI's notes"))
    from lab import proc as _lproc                         # 2.80: automatic Lab work pauses in market hours
    nsrc80 = inspect.getsource(_eng.LiveEngine._nightly_lab) + inspect.getsource(_eng.LiveEngine._trade_paths)
    lab80 = (cfg or {}).get("lab") or {}
    out.append(_c("lab_market_pause", "Nightly Lab, journeys and multiverse pause in market hours (2.80)",
                  nsrc80.count("pause=self.lab_paused") >= 10 and "SIGSTOP" in inspect.getsource(_lproc._child)
                  and hasattr(_lproc, "_wake_all"),
                  "off (config.yaml lab: pause_in_market)" if lab80.get("pause_in_market") is False else
                  f"frozen from {int(lab80.get('pause_before_min', 15))} min before the open to "
                  f"{int(lab80.get('resume_after_min', 5))} min after the close; runs started by hand never pause"))
    from lab import factory as _fac                        # 2.80: the bar table prices only new / changed days
    out.append(_c("bars_cache", "Strategy Lab bar tables: only new or changed days are priced (2.80)",
                  inspect.signature(_fac.build).parameters["cache"].default is True and hasattr(_fac, "_build_sym_cached")
                  and "lab/factory.py" in _fac._SIG_MODULES,
                  "each symbol's rows kept in lab/bars_cache; a change to the build's code, strike / exit settings or cost "
                  "rates prices that symbol again in full; the table equals a full build (tests/test_bars_cache.py)"))
    try:                                                  # 2.84: Trend Rider (lab/rider.py), on trial
        from lab import rider as _rid
        from live import chartdata as _cdm, registry as _reg
        rc = _rid.cfg()
        rid_ok = (_reg.is_shadow("trend_rider") and "rd.on_bar(now, slot, emit)" in inspect.getsource(_cdm.ChartData.scan)
                  and bool(rc.get("windows")))
        rid_det = (f"on trial for every index and F&O stock: windows {rc.get('windows')}, trend-day score {rc['trend_day']['min']}+, "
                   f"breakout quality {rc['breakout']['min_quality']}+, {rc['agreement']['min_families']}+ families, move vs decay "
                   f"{rc['move_vs_decay']['min']}+ (rules/buy_setup.json)" if rc.get("on", True) else "off (rules/buy_setup.json on: false)")
    except Exception as e:
        rid_ok, rid_det = False, str(e)[:160]
    out.append(_c("trend_rider", "Trend Rider option-buying setup, on trial (2.84)", rid_ok, rid_det))
    try:                                                  # 2.85: Trend Rider exit + its own paper account
        from lab import rider_exit as _rx
        from live import books as _bks, engine as _eng, paper as _pap
        sp_ = (_bks.cfg().get("books") or {}).get("rider") or {}
        ex_ = _rx.exit_cfg()
        rx_ok = (sp_.get("exit_style") == _rx.STYLE and bool((sp_.get("pick") or {}).get("rider"))
                 and "_rider_offer" in inspect.getsource(_eng.LiveEngine._trial)
                 and "RiderPlan" in inspect.getsource(_pap.PaperBook._update))
        rx_det = (f"account '{sp_.get('name')}' {'on' if sp_.get('on', True) else 'off'}: 1 lot, the app's capital; lock at "
                  f"+{ex_['lock_r']}R, trail {ex_['trail_loose_atr']} ATR (tight {ex_['trail_tight_atr']} on "
                  f"{ex_['reversal_signs_for_tight']} reversal signs), no move after {ex_['nomove_bars']} bars, emergency "
                  f"-{ex_['emergency_premium_pct']:g}% premium, out {ex_['exit_hhmm']} (rules/buy_setup.json exit)")
    except Exception as e:
        rx_ok, rx_det = False, str(e)[:160]
    out.append(_c("rider_exit", "Trend Rider exit and paper account (2.85)", rx_ok, rx_det))
    try:                                                  # 2.87: Trend Rider on every Lab day, nightly, reports only
        import json as _json
        from lab import proc as _proc
        from live import engine as _eng2
        rl_ok = "rider" in _proc.JOBS and 'proc.run("rider", self.data_dir' in inspect.getsource(_eng2.LiveEngine._nightly_lab)
        f_ = Path(__file__).resolve().parents[1] / "data" / "lab" / "rider_lab.json"
        if f_.exists():
            r_ = _json.loads(f_.read_text())
            v1_ = (r_.get("variants") or {}).get("w15_nm3_em35") or {}
            rl_det = (f"last run {r_.get('ran_at', '?')[:16]}: {v1_.get('trades', 0)} trades on {v1_.get('days', 0)} days, "
                      f"₹{v1_.get('per_day')} a day as live (lower bound {v1_.get('lcb')}); {r_.get('verdict', '')}")[:300]
        else:
            rl_det = "runs every night after the Lab (paused in market hours); no report yet"
    except Exception as e:
        rl_ok, rl_det = False, str(e)[:160]
    out.append(_c("rider_lab", "Trend Rider tested on the Lab's history (2.87)", rl_ok, rl_det))
    try:                                                  # 2.93: pattern learning (which candle patterns pay, and where)
        import json as _json
        from lab import pattern_learn as _pl
        from lab import proc as _pp
        c_ = _pl.cfg()
        pl_ok = "patlearn" in _pp.JOBS and bool(c_["bench"]["dims"]) and bool(c_["lab"]["dims"])
        f_ = Path(__file__).resolve().parents[1] / "data" / "lab" / _pl.OUT
        if f_.exists():
            r_ = _json.loads(f_.read_text())
            b_, l_ = r_.get("bench") or {}, r_.get("lab") or {}
            pl_det = (f"learned {str(r_.get('built', '?'))[:16]}: test bench {((b_.get('verdict') or {}).get('code')) or b_.get('error', '–')}, "
                      f"history {((l_.get('verdict') or {}).get('code')) or l_.get('error', '–')}; live quality on candle patterns "
                      f"(shadow) {'on' if (b_.get('live') or {}).get('models') else 'waiting for the first bench model'}")[:300]
        else:
            pl_det = "runs every night after the Lab (paused in market hours); no model yet, so candle patterns get no quality score"
    except Exception as e:
        pl_ok, pl_det = False, str(e)[:160]
    out.append(_c("pattern_learn", "Pattern learning: which candle patterns pay, and where (2.93, shadow)", pl_ok, pl_det))
    try:                                                  # 2.98: the day calendar and the AI day review
        from . import daybook as _dbk
        from .engine import LiveEngine as _LE
        c_ = _dbk.cfg()
        dr_ok = bool(c_.get("times")) and hasattr(_LE, "_day_review_slot") and hasattr(_LE, "day_book")
        d_ = Path(__file__).resolve().parents[1] / "data" / "dayreview"
        last_ = sorted(d_.glob("*.json"))[-1].stem if d_.exists() and any(d_.glob("*.json")) else None
        dr_det = (f"AI review at {' and '.join(c_['times'])} on market days ({'AI on' if c_.get('ai', True) else 'AI off: rule checks only'}"
                  f"{', Telegram on' if c_.get('telegram') else ''}); last written: {last_ or 'none yet'}; paper and market data only")
    except Exception as e:
        dr_ok, dr_det = False, str(e)[:160]
    out.append(_c("day_review", "Day calendar and AI day review (2.98)", dr_ok, dr_det))
    try:                                                  # 3.01: Stockway Pro v1 (on trial)
        from . import pro as _pro
        from .books import cfg as _bcfg
        pc_ = _pro.cfg()
        bk_ = (_bcfg().get("books") or {})
        pro_ok = bool(pc_.get("weights")) and all(b in bk_ and (bk_[b].get("pick") or {}).get("pro") for b in ("pro_index", "pro_stocks"))
        st_ = _pro._state(Path(__file__).resolve().parents[1] / "data")
        pro_det = (f"strong {pc_.get('strong')}+ with {pc_.get('min_groups')}+ groups -> Pro · Index / Pro · Stocks (paper, 1 lot); "
                   f"watch {pc_.get('medium')}+; weights learn after {(pc_.get('learn') or {}).get('at')} from new days only"
                   + (f"; testing new weights since {st_.get('since')}" if st_.get("challenger") else ""))
    except Exception as e:
        pro_ok, pro_det = False, str(e)[:160]
    out.append(_c("pro", "Stockway Pro v1: option buying, every check voting together (3.01, on trial)", pro_ok, pro_det))
    try:                                                  # 3.05: the accounts' scorecard against the main account
        from . import books as _bk
        from .engine import LiveEngine as _LE
        rc_ = _bk.review_cfg()
        rv_ok = hasattr(_LE, "_review_due") and hasattr(_LE, "accounts_review") and int(rc_.get("min_days") or 0) > 0
        rt_ = _bk.retired(Path(__file__).resolve().parents[1] / "data")
        rv_det = (f"after {rc_.get('at')} on market days; verdict after {rc_.get('min_days')} market days; behind the main account "
                  f"and losing = switched off{' (off now)' if not rc_.get('retire', True) else ''}; switched off now: "
                  f"{', '.join(rt_['retired']) or 'none'}; paper only")
    except Exception as e:
        rv_ok, rv_det = False, str(e)[:160]
    out.append(_c("accounts_review", "Paper accounts scorecard against the main account (3.05)", rv_ok, rv_det))
    try:                                                  # 3.05: honest grade + repeats hidden on the Alerts page
        from . import grade as _gr, repeats as _rp
        g_, r_ = _gr.cfg(), _rp.cfg()
        gr_ok = bool(g_.get("styles")) and not _gr._C.get("error") and not _rp._C.get("error")
        gr_det = (f"honest grade (on trial): last {g_.get('days')} market days, median / win % / capped, styles "
                  f"{', '.join(g_.get('styles') or {})}; Alerts page: one alert per stock every {r_.get('window_min')} min "
                  f"{'on' if r_.get('on', True) else 'off'} (all still saved and traded)")
    except Exception as e:
        gr_ok, gr_det = False, str(e)[:160]
    out.append(_c("grade", "Honest grade of alert types and fewer repeats shown (3.05)", gr_ok, gr_det))
    try:                                                  # 3.06: corporate actions (NSE website, NSE MCP backup)
        from . import corpact as _ca
        cc_ = _ca.cfg()
        j_ = _ca.load(Path(__file__).resolve().parents[1] / "data")
        ca_ok = not _ca._C.get("error") and bool(cc_.get("on", True))
        age_ = f"{(time.time() - j_['updated']) / 3600:.0f} h ago" if j_.get("updated") else "not yet (a minute after the scanner starts)"
        ca_det = (f"{len(j_.get('rows') or [])} ex-dates of F&O stocks, from {j_.get('source') or '–'}, updated {age_}"
                  f"{'; last try: ' + str(j_['error'])[:80] if j_.get('error') else ''}; NSE website every {cc_.get('refresh_hours')} h, "
                  f"NSE MCP backup {'on' if (cc_.get('mcp') or {}).get('on', True) else 'off'}; warnings on alerts only")
    except Exception as e:
        ca_ok, ca_det = False, str(e)[:160]
    out.append(_c("corp_actions", "Corporate actions of F&O stocks: splits, bonus, dividends (3.06)", ca_ok, ca_det))
    try:                                                  # 2.83: the multiverse's strict pick rule, in shadow
        from lab import multiverse as _mvx
        src_ = _mvx.strict_rule(_mvx.cfg())
        mv_ok = hasattr(_mvx, "day_lcb_table") and "table=stab" in inspect.getsource(_mvx.run)
        mv_det = (f"shadow: {src_['min_days']}+ days, green on {round(src_['min_green_share'] * 100)}%+ of them, ranked by the lower "
                  "of the usual and the day-level bound; its walk-forward is shown next to the usual picks; the Multiverse "
                  "pick paper account keeps the usual picks" if src_["on"] else "off (rules/multiverse.json strict.on false)")
    except Exception as e:
        mv_ok, mv_det = False, str(e)[:160]
    out.append(_c("mv_strict", "Multiverse strict pick rule: every day counted once (2.83)", mv_ok, mv_det))
    try:                                                  # 2.82: the ML trees model failed every night on an empty input
        from lab import mlstrat as _mls
        hgb_ok = type(_mls._model("hgb")[0]).__name__ == "KeepSeen"
    except Exception:
        hgb_ok = False
    out.append(_c("ml_trees", "Strategy Lab ML: gradient-boosted trees accept an input empty in TRAIN (2.82)", hgb_ok,
                  "inputs with no value in the training rows (VIX before 5 Aug 2026) are left out of the trees, which "
                  "scikit-learn 1.9 otherwise refuses; the trees are the same as without that input (tests/test_2_82.py)"))
    from live import record as _rec                        # 2.81: two slow parts of the analysis loop moved off it
    lsrc81 = inspect.getsource(_eng.LiveEngine._loop)
    live81 = (cfg or {}).get("live") or {}
    out.append(_c("loop_offload", "Scorecard and 5-minute setup / Lab rules scan off the analysis loop (2.81)",
                  "self._refresh_stats_bg()" in lsrc81 and "self._scan_bg(now, lc)" in lsrc81 and "self._scan_drain()" in lsrc81
                  and "result" in _rec.SCORECARD_COLS and hasattr(_eng.LiveEngine, "_scan_wait"),
                  ("scan inside the loop (config.yaml live: scan_in_background false); " if live81.get("scan_in_background") is False
                   else "scan in its own thread, its alerts raised by the loop in order; ")
                  + "scorecard refresh in its own thread, reading only the columns it uses; a replay keeps both step by step"))
    from live import candlecast as _cc
    from lab import proc as _proc
    ccc = _cc.cfg()
    out.append(_c("candle_forecast", "Candle forecast (2.41): trained in a low-priority child process, predicted in the next-candle thread, every stage graded",
                  "candlecast" in _proc.JOBS and 'proc.run("candlecast"' in inspect.getsource(_cc.Cast.ensure)
                  and "_cast_step" in inspect.getsource(_nc.NextCandle.tick) and "_TRAIN.acquire(blocking=False)" in inspect.getsource(_cc.Cast.ensure)
                  and not _cc._C.get("error"),
                  _cc._C.get("error") or f"{', '.join(ccc['symbols'])}; PAKKA = the strength that was {int(float(ccc['target']) * 100)}% right "
                                         f"on validation days; one training at a time, again every {ccc['retrain_days']} days after {ccc['train_after']}"))
    vsrc = inspect.getsource(_eng.LiveEngine._vault_loop)
    vc = vault.cfg()
    out.append(_c("vault_spare_calls", "Data vault: stock option chains only with spare Upstox calls, never changing the scanner",
                  "lim.used(1800)" in vsrc and "keep=False" in vsrc and 0 < float(vc["max_upstox_share"]) < 1,
                  f"waits while more than {int(float(vc['max_upstox_share']) * 100)}% of the 30-minute Upstox budget is busy; "
                  f"every {vc['stock_chains_every_min']} min"))
    from live import gapfill as _gf, upstox as _up
    gsrc = inspect.getsource(_gf.fill)
    out.append(_c("gap_fill", "Late start / restart: the day's earlier candles filled from today's recording, then Upstox (2.74)",
                  "recording_bars(" in gsrc and "intraday_1m" in gsrc and "self.limiter.wait()" in inspect.getsource(_up.UpstoxREST.get)
                  and _gf.PACE_S >= 0.5 and "gapfill.start(self)" in inspect.getsource(_eng.LiveEngine._run),
                  f"its own thread; Upstox intraday candles at most {1 / _gf.PACE_S:.0f} a second through the shared Upstox limiter; "
                  "live candles always win"))
    from live import replay as _rp
    rsrc = inspect.getsource(_eng.LiveEngine._run)
    out.append(_c("replay", "Replay a past day: a recorded day through the same scanner, kept apart, no broker calls (2.76)",
                  "else RP.RecordingFeed" in rsrc and "RP.ScanFeed if" in rsrc and "replay_feed(rec," in rsrc
                  and issubclass(_rp.ScanFeed, _rp.RecordingFeed) and 'Path(self.data_dir) / "replay"' in rsrc
                  and not any(x in inspect.getsource(_rp) for x in ("UpstoxREST(", "import requests", "urlopen"))
                  and "replay" in __import__("live.practice", fromlist=["PRACTICE"]).PRACTICE,
                  "source 'replay' (alerts, paper, bench, trials cleared at the next replay); its own recording folder; "
                  "no Telegram, no AI notes; the live scanner stops it at the next session"))
    from live import strict as _strict, books as _bk
    sc = _strict.cfg()
    bsrc = inspect.getsource(_eng.LiveEngine._coin_tick)
    out.append(_c("strict", "Strict track: the strict test on the live bench, coin-flip yardstick apart, Strict account (2.77)",
                  _strict._CFG.get("error") is None and 'f"{self.source}#coin"' in inspect.getsource(_eng.LiveEngine._run)
                  and "self.coin.add(" in bsrc and "self._bench_add(" not in bsrc and "_emit" not in bsrc
                  and "strict" in (_bk.cfg().get("books") or {}),
                  f"pass bar: {sc['min_trades']}+ learn trades, t at the multiple-testing bar, {sc['min_hold']}+ holdout trades, "
                  f"beats coin flips (one every {sc['coin_every_min']} min, bench only); runs after {sc['run_after']}"))
    try:                                                  # 3.25: the Nifty gate (4th shadow list) and the opening drive read
        from live import quality as _q25, marketread as _mr25
        es25 = inspect.getsource(_eng.LiveEngine)
        ok25 = (hasattr(_q25, "against_index") and 'nifty=self.metrics.get("NIFTY")' in es25 and hasattr(_mr25, "opening_drive")
                and (Path(__file__).resolve().parents[1] / "rules" / "opening_drive.json").exists()
                and (Path(__file__).resolve().parents[1] / "rules" / "strategy_files" / "opening_drive.json").exists())
        out.append(_c("nifty_gate_odrive", "With-the-Nifty gate (shadow list) and the opening drive read + strategy file (3.25)", ok25,
                      "shadow / information only; Lab tests the gap-and-go file once it is uploaded"))
    except Exception as e:
        out.append(_c("nifty_gate_odrive", "Nifty gate and opening drive", False, f"could not load: {e}"))
    try:                                                  # 3.29: zones on the chart + two follower gates
        from live import zones as _zn29, chartdata as _cd29
        bk29 = _bk.cfg().get("books") or {}
        ok29 = (hasattr(_zn29, "compute") and "_zn.compute(last_rows, sym)" in inspect.getsource(_cd29)
                and "self.books.zones = self._zones_of" in inspect.getsource(_eng.LiveEngine)
                and (bk29.get("sys_out_ib") or {}).get("pick", {}).get("skip_inside_ib") is True
                and bool((_zn29.cfg().get("record") or {}).get("ib")))
        out.append(_c("zones", "Zones: first-hour range (no-trade zone), last hour's box and targets with their odds on the chart; two follower gates (3.29)",
                      ok29, "chart: Zones toggle + side card (rules/zones.json); accounts System · not inside the 1st-hour range, "
                            "System · calm last hour; display and paper only"))
    except Exception as e:
        out.append(_c("zones", "Zones", False, f"could not load: {e}"))
    try:                                                  # 3.30.8: what 3-4 Dec showed
        from live import engine as _en308, health as _h308, books as _b308
        ok308 = hasattr(_en308.LiveEngine, "_eod") and hasattr(_h308.Health, "_login") and hasattr(_h308.Health, "_database") \
            and hasattr(_b308, "once_a_day") and 'self._eod("saving the recording"' in inspect.getsource(_en308.LiveEngine._end_of_day_finish)   # 3.48: 2nd half
        out.append(_c("robust_close", "End of day keeps going past a failed step; login and database notices (3.30.8)", ok308,
                      "a notice before the open with no Upstox login, and at once when the database refuses to save"))
    except Exception as e:
        out.append(_c("robust_close", "End of day keeps going past a failed step", False, f"could not load: {e}"))
    try:                                                  # 3.30.7: the chart never stops at the last Dhan bar
        from live import mtf as _mtf307
        from live import engine as _en307
        ok307 = hasattr(_mtf307.MTF, "_fill_gap") and hasattr(_mtf307.MTF, "_fill_recent") \
            and hasattr(_en307.LiveEngine, "_finalize_leftover_recordings") and "_fill_gap" in inspect.getsource(_mtf307.MTF.base_rows)
        out.append(_c("chart_gaps", "Charts fill days after Dhan's last bar from the app's own history, else Yahoo (3.30.7)", ok307,
                      "and an earlier day's recording left unsaved by a failed close is saved the next day"))
    except Exception as e:
        out.append(_c("chart_gaps", "Charts fill days after Dhan's last bar", False, f"could not load: {e}"))
    try:                                                  # 3.30.5: no paper trade carried into a new day
        from live import paper as _pp305
        from live import engine as _en305
        ok305 = hasattr(_pp305.PaperBook, "settle_stale") and hasattr(_en305.LiveEngine, "_recorded_price") \
            and hasattr(_en305.LiveEngine, "_settle_stale_all") \
            and "settle_stale" in inspect.getsource(_pp305.PaperBook.update)
        out.append(_c("stale_trades", "Paper trades left open on an earlier day are closed as of that day (3.30.5)", ok305,
                      "at the day's recorded 15:15 price (else the last price seen), when the session starts and once a day"))
    except Exception as e:
        out.append(_c("stale_trades", "Paper trades left open on an earlier day", False, f"could not load: {e}"))
    try:                                                  # 3.30: Best buy account (model 50+, 55% floor, 5-min reversal)
        from live import paper as _pp30
        bb30 = (_bk.cfg().get("books") or {}).get("best_buy") or {}
        ok30 = ((bool(bb30.get("on")) or "3.52" in str(bb30.get("retired_by") or ""))   # 3.52: off, its parts live on in the five
                and (bb30.get("pick") or {}).get("min_model_p") == 50
                and (bb30.get("pick") or {}).get("own_risk") is True and bb30.get("exit_list") == [None, 30, 400, 10, 0.55]
                and (bb30.get("chart_rr") or {}).get("level_stop") is True and (bb30.get("chart_rr") or {}).get("min_rr") == 2
                and ((bb30.get("paper") or {}).get("reversal") or {}).get("tf_min") == 5
                and all(k in (_bk.cfg().get("books") or {}) for k in ("best_buy_pct", "best_buy_re", "best_buy40"))
                and (bb30.get("paper") or {}).get("min_lots") == 3 and "min_lots" in inspect.getsource(_pp30.PaperBook.size)
                and bool((bb30.get("conf_size") or {}).get("tiers")) and hasattr(_bk.Books, "_conf_lots")
                and hasattr(_pp30.PaperBook, "_reversal") and hasattr(_bk.Books, "_chart_rr")
                and '"skip_kinds"' in inspect.getsource(_bk.Books.pick))
        out.append(_c("best_buy", "Best buy account: model 50+ alerts, stop on a 5-minute close past the chart level (cap -30%), "
                                  "a far stop needs 2x reward, lots by confidence (the chart's reward / risk), keeps 55% of the best gain, exits on a 5-minute reversal (3.30.4)",
                      ok30, "Best buy + three to compare (fixed -20% stop, re-entry, 40+ with re-entry); own sizing from the capital set in the app; paper only"))
    except Exception as e:
        out.append(_c("best_buy", "Best buy account", False, f"could not load: {e}"))
    try:                                                  # 3.52: the five candidate accounts (Mandeep, 11 Dec 2026)
        import json
        j52 = _bk.cfg()
        ids52 = (j52.get("five") or {}).get("ids") or []
        bk52 = j52.get("books") or {}
        on52 = sorted(k for k, b in bk52.items() if b.get("on", True))
        ok52 = (len(ids52) == 5 and on52 == sorted(ids52)
                and all((bk52[k].get("paper") or {}).get("handoff") and (bk52[k].get("paper") or {}).get("reversal")
                        and (bk52[k].get("chart_rr") or {}).get("level_stop") and bk52[k].get("exit_list") == [None, 25, 400, 10, 0.55]
                        and bk52[k].get("review") == "show"
                        and (bk52[k].get("pick") or {}).get("min_ta") in ("A", "B")          # 3.56: technical grade
                        and (bk52[k].get("pick") or {}).get("max_spread_pct") is not None     # 3.56: spread limit
                        and (bk52[k].get("risk_size") or {}).get("risk_pct")                  # 3.56: lots by risk
                        and ((bk52[k].get("paper") or {}).get("time_budget") or {}).get("windows")   # 3.56: time budget
                        for k in ids52)
                and len({json.dumps(bk52[k].get("pick"), sort_keys=True) for k in ids52}) == 5
                and hasattr(_bk.Books, "_zone_why"))
        from . import funnel as _fn52
        fc52 = _fn52.cfg()
        ok52 = ok52 and len(fc52.get("checks") or []) >= 5 and any(c.get("must") for c in fc52.get("checks") or [])
        out.append(_c("five_accounts", "Five signal templates: A top technical, B + no-trade zones, C index price action, D in-play "
                                       "movers, E stock breakouts; technical grade, spread limit, lots by risk, time budget; "
                                       "original exits plus the A size switch",
                      ok52, f"{len(on52)} source definitions, {len(bk52) - len(on52)} switched off with their records kept; paper only"))
    except Exception as e:
        out.append(_c("five_accounts", "Five paper accounts", False, f"could not load: {e}"))
    try:                                                  # 3.59: the five accounts' exit shadow (recorded only)
        import inspect as _in59
        from . import exitshadow as _xs59, engine as _en59
        import json as _js59
        c59 = _xs59.cfg()
        r59 = Path(__file__).resolve().parents[1] / "rules"
        bk59 = (_js59.loads((r59 / "paper_books.json").read_text()).get("books") or {})
        ex59 = _js59.loads((r59 / "paper_exit.json").read_text()).get("style")
        acc59 = list(c59.get("accounts") or [])
        ok59 = bool(c59.get("on")) and bool(acc59) and all((bk59.get(a) or {}).get("on") for a in acc59) \
            and set(c59.get("challengers") or {}) >= {"half_trail"} and c59.get("style") == ex59 \
            and '("exit_shadow", today)' in _in59.getsource(_en59) and "_xs.build_all" in _in59.getsource(_en59)
        from . import doors as _dr60, effort as _ef60      # 3.60: opening doors and effort vs result (shadow)
        d60, e60 = _dr60.cfg(), _ef60.cfg()
        ok60 = bool(d60.get("on")) and str(d60.get("check", "")).count(":") == 1 and 0 < float(d60.get("value_area", 0)) < 1 \
            and bool(e60.get("on")) and float(e60.get("z_min", 0)) > 0 and int(e60.get("tf", 0)) in (1, 3, 5, 15)
        from . import regime as _rg61                       # 3.61: clustering regime, walk-forward
        r61 = _rg61.cfg()
        ok60 = ok60 and bool(r61.get("on")) and int(r61.get("k", 0)) >= 2 and int(r61.get("min_train_days", 0)) >= 1 \
            and "regime" in {str((v or {}).get("kind")) for v in (c59.get("challengers") or {}).values()}
        out.append(_c("exit_shadow", "Shadow tests after the close: the five accounts' trades with other exits (half book · "
                                     "half trail, all trail, doors, regime) and the gap-day / delta gates; opening doors; "
                                     "clustering regime; effort vs result (3.59, 3.60, 3.61)", ok59 and ok60,
                      f"{len(acc59)} accounts, challengers {', '.join(c59.get('challengers') or {})}, trail style "
                      f"{c59.get('style')} (main account's exit: {ex59}); doors read at {d60.get('check')}; regime k={r61.get('k')} "
                      f"on {r61.get('window_min')}-minute windows; effort z "
                      f"{e60.get('z_min')} on {e60.get('tf')}-minute footprint candles; recorded only, nothing traded"))
    except Exception as e:
        out.append(_c("exit_shadow", "Exit shadow", False, f"could not load: {e}"))
    try:                                                  # 3.80: the mover-timing shadow (recorded only)
        import inspect as _in80
        from . import mover_shadow as _mv80, exitshadow as _xs80
        mv80 = _mv80.cfg()
        xs80 = inspect.getsource(_xs80.build_all)
        lv80 = (Path(__file__).resolve().parents[1] / "webapp" / "live_api.py").read_text()
        ok80 = bool(mv80.get("on")) and int(mv80.get("top_movers", 0)) > 0 and int(mv80.get("inplay_top", 0)) > 0 \
            and int(mv80.get("price_top", 0)) > 0 and int(mv80.get("window_min", 0)) > 0 and int(mv80.get("lead_min", 0)) > 0 \
            and mv80.get("valid_from") \
            and '("Mover shadow", _mv.build)' in xs80 and '"movers": MV.summary(dd)' in lv80 \
            and "def day_replay" in inspect.getsource(_mv80) and "def inplay_top" in inspect.getsource(_mv80)
        out.append(_c("mover_shadow", "Mover-timing shadow: the day's top movers replayed minute by minute against five lists - "
                                     "the frozen 09:20 in-play list (yardstick), the in-play formula on a rolling refresh, a "
                                     "price-led list at any volume, and the nazar base with and without that source - recording "
                                     "when each first listed each mover and which breaks it would have noticed in time (3.80)",
                      ok80,
                      f"{mv80.get('top_movers')} movers, in-play {mv80.get('inplay_top')} / heat {mv80.get('heat_top')} / "
                      f"price {mv80.get('price_top')}; rolling refresh {mv80.get('rolling_min')} min, price window "
                      f"{mv80.get('window_min')} min, noticed {mv80.get('lead_min')} min before a break; recorded only, "
                      f"nothing traded; the switch is a later, approved change"))
    except Exception as e:
        out.append(_c("mover_shadow", "Mover-timing shadow", False, f"could not load: {e}"))
    try:                                                  # 3.81: the decision log and the replay's live in-play list
        import inspect as _in81
        from lab import replaylab as _rl81
        from . import engine as _en81, store as _st81
        dl81 = _en81.decision_log_cfg()
        rl81 = _rl81.cfg()
        emit81 = _in81.getsource(_en81.LiveEngine._emit) if hasattr(_en81.LiveEngine, "_emit") else _in81.getsource(_en81)
        ip81 = _in81.getsource(_en81.LiveEngine._inplay_tick)
        prep81 = _in81.getsource(_rl81.prepare)
        ok81 = "CREATE TABLE IF NOT EXISTS decisions" in _st81.SCHEMA and "self._log_decisions(a, now, main_why, book_why)" in emit81 \
            and "decisions" in (rl81.get("trim_tables") or []) and 'self.source == "replay"' in ip81 \
            and "copy_live_inplay(data_dir, day" in prep81 and str(rl81.get("redo_before_version")) >= "3.81" \
            and "def _quiet" in _in81.getsource(__import__("live.paper", fromlist=["PaperBook"]).PaperBook)
        out.append(_c("decisions_381", "Decision log: every paper account's answer to each directional alert ('taken' or "
                                       "its reason) kept in live.db, record only; a replay loads the live day's own 09:20 "
                                       "in-play list and trims the replayed day's decisions from its copy (3.81)", ok81,
                      f"decision log {'on' if dl81.get('on') else 'off'}, kept {dl81.get('keep_days')} days; replay in-play "
                      f"{'from the live day' if rl81.get('live_inplay') else 're-ranked'}; days replayed before "
                      f"{rl81.get('redo_before_version')} are replayed again"))
    except Exception as e:
        out.append(_c("decisions_381", "Decision log", False, f"could not load: {e}"))
    try:                                                  # 3.82: screens' JSON off the event loop; a look at slow calls
        import inspect as _in82
        from webapp import live_api as _la82, perf as _pf82
        srv82 = (Path(__file__).resolve().parents[1] / "webapp" / "server.py").read_text()
        lc82 = _pf82.look_cfg()
        async82 = [n for n in ("live_fortune", "live_mtf", "live_candles", "live_mind", "live_market_read", "live_footprint")
                   if "_run_json(" not in _in82.getsource(getattr(_la82, n))]
        ok82 = not async82 and "perf.begin(request.method, p)" in srv82 and bool(lc82.get("on"))
        out.append(_c("speed_382", "Screens: the timeframe, Fortune, candle and MindGame answers made in the worker thread "
                                   "(not the event loop that carries every page's prices); a screen call past "
                                   f"{lc82.get('after_ms')} ms gets a look at every thread, saved with the day (3.82)", ok82,
                      ("on the event loop still: " + ", ".join(async82)) if async82 else
                      f"look at slow calls {'on' if lc82.get('on') else 'off'}: after {lc82.get('after_ms')} ms, up to "
                      f"{lc82.get('max_looks')} looks; function names only"))
    except Exception as e:
        out.append(_c("speed_382", "Screens off the event loop", False, f"could not load: {e}"))
    try:                                                  # 3.84: Dhan's market movers as a sixth mover-shadow list
        import inspect as _in84
        from . import dhanintel as _di84, mover_shadow as _ms84
        ok84 = "self._record_movers(out)" in _in84.getsource(_di84.DhanIntel.refresh_movers) \
            and "dhan_movers" in _ms84.VARIANTS and "dhan_listed(drecs" in _in84.getsource(_ms84.day_replay)
        c84 = _ms84.cfg()
        out.append(_c("dhan_movers_384", "Mover-timing shadow: Dhan's market movers recorded each minute and replayed as "
                                         "a sixth list, only on days with a recording; recorded only (3.84)", ok84,
                      f"top {c84.get('dhan_top')} names from {', '.join(c84.get('dhan_lists') or [])}"))
    except Exception as e:
        out.append(_c("dhan_movers_384", "Dhan movers in the mover shadow", False, f"could not load: {e}"))
    try:                                                  # 3.69: Replay Lab and the morning model snapshots
        import inspect as _in69
        from lab import replaylab as _rl69, proc as _pr69
        from . import snapshots as _sn69, engine as _en69
        r69 = _rl69.cfg()
        e69 = _in69.getsource(_en69)
        ok69 = bool(r69.get("on")) and str(r69.get("stop_before", "")) < "09:00" and "replay_lab" in _pr69.JOBS \
            and not any(any(x in str(p_) for x in _sn69.SECRET) for p_ in r69.get("snapshot") or []) \
            and '_p69.run("replay_lab", self.data_dir, log=log, pause=self.lab_paused)' in e69 \
            and "_sn.take(self.data_dir, today)" in e69 and (Path(__file__).resolve().parents[1] / "tools" / "replay_check.py").exists()
        out.append(_c("replay_lab", "Replay Lab: each recorded day replayed through the whole system in its own folder, "
                                    "unseen (that morning's models, the day and later cut from the copy), its exit / gate "
                                    "branches, its 09:45 pattern and a walk-forward picker; nightly, never past "
                                    f"{r69.get('stop_before')} (3.69)", ok69,
                      f"{r69.get('per_night')} days a night ({r69.get('per_weekend_night')} at the weekend); morning snapshots "
                      f"kept {r69.get('keep_snapshots')} days; paper only, no Telegram, no AI, no broker"))
    except Exception as e:
        out.append(_c("replay_lab", "Replay Lab", False, f"could not load: {e}"))
    try:                                                  # 3.96: tick replay part by part, packing and the private cloud copy
        import inspect as _in96
        from lab import cloudcopy as _cc96, proc as _pr96, replaylab as _rl96, tapepack as _tp96, tickreplay as _tr96
        from . import engine as _en96
        t96, p96, c96 = _tr96.cfg(), _tp96.cfg(), _cc96.cfg()
        ok96 = bool(t96["on"]) and t96["min_match_pct"] >= 90 and "tickreplay.run(" in _in96.getsource(_rl96._run_locked)
        out.append(_c("tick_replay", "Tick replay: the day's own ticks through the whole app again, part by part when the app was "
                                     "restarted, compared with the live alerts, answers and trades (3.96)", ok96,
                      f"pass at {t96['min_match_pct']}% both ways and {t96['min_coverage_pct']}% of the session; shadow only"))
        src96 = _in96.getsource(_cc96)
        e96 = _in96.getsource(_en96.LiveEngine._recorded_research)
        ok96 = ("tape_cloud" in _pr96.JOBS and e96.index('"replay_lab"') < e96.index('"tape_cloud"') and c96["max_gb"] > 0
                and c96["keep_local_days"] >= 3 and not any(x in src96 for x in ("b2_delete", "b2_hide", "b2_update"))
                and all(k in __import__("radar.vault", fromlist=["NAMES"]).NAMES for k in _cc96.KEYS))
        out.append(_c("tape_cloud", "Packed ticks and their locked copy in Mandeep's private Backblaze bucket: encrypted on this Mac, "
                                    "one bucket, never a delete, off until the keys are in the Keychain (3.96)", ok96,
                      f"packs of {p96['block_mb']} MB blocks, every line checked; at most {c96['max_gb']} GB; the Mac keeps {c96['keep_local_days']} days"))
    except Exception as e:
        out.append(_c("tick_replay", "Tick replay and the cloud copy", False, f"could not load: {e}"))
    try:                                                  # 3.70: stacks and the AI's ideas on the replayed days
        import json as _js70
        from . import stacks as _st70, exitshadow as _xs70, engine as _en70b
        from lab import replaylab as _rl70
        acc70 = _xs70.cfg().get("accounts")
        st70 = _st70.cfg().get("stacks") or []
        bad70 = [str(s_.get("id")) for s_ in st70 if not _st70.validate(s_, acc70)[0]]
        tier70 = (_js70.loads((Path(__file__).resolve().parents[1] / "rules" / "ai_models.json").read_text())
                  .get("tasks") or {}).get("replay_ideas")
        ok70 = not bad70 and tier70 == "deep" and "with_facts" in inspect.signature(_xs70.day_rows).parameters \
            and hasattr(_rl70, "ask_ideas") and "_rl70.ask_ideas(self.data_dir, self.ai, log=log)" in inspect.getsource(_en70b)
        out.append(_c("replay_ideas", "Replay Lab stacks: every replayed trade kept with its facts at entry; the written "
                                      "stacks and the AI's (deep tier, one call a night after a new replayed day) scored on "
                                      "every day, fair only on unseen days they were not written after, with a luck test (3.70)",
                      ok70, f"{len(st70)} written stacks" + (f"; not in the grammar: {', '.join(bad70)}" if bad70 else "")
                      + f"; AI tier {tier70}; up to {_rl70.cfg().get('ai_ideas')} AI stacks a night; paper only"))
    except Exception as e:
        out.append(_c("replay_ideas", "Replay Lab stacks", False, f"could not load: {e}"))
    try:                                                  # 3.71: Fibonacci golden pocket (Mandeep's PDF)
        from lab import factory as _F71, packs as _pk71
        need71 = [f"{k}_{t}" for t in ("5m", "30m") for k in ("fib_up_len", "fib_up_size", "fib_dn_len", "fib_dn_size")]
        miss71 = [k for k in need71 if k not in _F71.FEATURES]
        f71 = Path(__file__).resolve().parents[1] / "rules" / "strategy_files" / "fibonacci_golden_pocket.json"
        r71 = _pk71.check(f71.read_bytes())
        bad71 = [s_["name"] for s_ in r71.get("strategies") or [] if s_.get("status") != "ok"]
        out.append(_c("fib_371", "Fibonacci golden pocket: swing length and size next to the retracement (5m, 30m) and the "
                                 "strategy file for the Lab and the test bench (3.71)",
                      not miss71 and not bad71 and not r71.get("fatal"),
                      f"{len(r71.get('strategies') or [])} strategies, {len(r71.get('rules') or [])} Lab rules in "
                      "rules/strategy_files/fibonacci_golden_pocket.json (upload it on Strategy Lab > Strategy files)"
                      + (f"; missing facts {', '.join(miss71)}" if miss71 else "") + (f"; not ok: {', '.join(bad71)}" if bad71 else "")))
    except Exception as e:
        out.append(_c("fib_371", "Fibonacci golden pocket", False, f"could not load: {e}"))
    try:                                                  # 3.72: a trend-day call must agree with the price; feed silence said
        from lab import daytype as _dt72
        from . import engine as _en72, health as _h72
        c72 = _dt72.cfg().get("confirm") or {}
        src72 = inspect.getsource(_en72)
        ok72 = bool(c72.get("valid_from")) and "_dt72.BARS = " in src72 and hasattr(_dt72, "trend_raw") \
            and "silent_notify_min" in _h72.DEFAULTS
        out.append(_c("trend_confirm_372", "Trend-day call paused when the price no longer agrees (a down call needs the "
                                           "index in the lower half of today's range, an up call the upper half); a feed "
                                           "silence of 2+ min is said, with the paper trades left open (3.72)", ok72,
                      f"from {c72.get('valid_from')}, half {c72.get('half')}; silence notice after "
                      f"{_h72.cfg().get('silent_notify_min')} min"))
    except Exception as e:
        out.append(_c("trend_confirm_372", "Trend-day call confirmation", False, f"could not load: {e}"))
    try:                                                  # 3.76: QA fixes (frozen quotes, void fills, job markers)
        import inspect as _i76
        from live import badfill as _bf76, engine as _en76, state as _st76
        from live.jobsdone import DoneSet as _ds76
        src76 = _i76.getsource(_st76.MarketState.apply)
        ok76 = ("_quote_age" in src76 and callable(_bf76.check_day) and _ds76 is not None
                and "DoneSet(self.store)" in _i76.getsource(_en76.LiveEngine.__init__)
                and _st76.quote_max_age_for("2026-12-17") is not None)
        out.append(_c("qa_376", "A bid / ask left behind by the price is dropped (rules/quotes.json); trades filled at a "
                                "frozen quote are void; once-a-day jobs and the daily summary survive a restart (3.76)",
                      ok76, f"quote age limit {_st76.quote_max_age_for('2026-12-17')} s"))
    except Exception as e:
        out.append(_c("qa_376", "QA fixes 3.76", False, f"could not load: {e}"))
    try:                                                  # 3.75: secrets only in the Keychain (the wiring)
        import inspect as _i75
        from radar import config as _cf75, vault as _v75
        from live import upstox as _up75
        from lab import dhan_auto as _da75
        ok75 = (_cf75.SECRET_KEYS == set(_v75.CONFIG_KEYS) and set(_v75.CONFIG_KEYS.values()) <= set(_v75.NAMES)
                and "vault.set_secret" in _i75.getsource(_cf75.save_user_settings)
                and "vault.find_secret" in _i75.getsource(_cf75.load_config)
                and "vault.set_secret" in _i75.getsource(_up75.TokenStore.save)
                and "vault.set_secret" in _i75.getsource(_da75.store))
        out.append(_c("vault_375", "Secrets go to the Keychain only (radar/vault.py): settings, Upstox / Kite / Dhan "
                                   "tokens, Dhan PIN and TOTP key; never a file (3.75)", ok75,
                      f"{len(_v75.NAMES)} secret names, service {_v75.SERVICE}"))
    except Exception as e:
        out.append(_c("vault_375", "Secrets go to the Keychain only", False, f"could not load: {e}"))
    try:                                                  # 3.74: dates on everything shown
        from . import session as _s74
        from .record import scorecard_span as _ss74
        st74 = Path(__file__).resolve().parents[1] / "webapp" / "static"
        app74 = (st74 / "app.js").read_text()
        live74 = (st74 / "live.js").read_text()
        need74 = ["function daySpan(", "function dayLabel(", "function madeAt(", "function oldStudy(", "function dayRange("]
        miss74 = [n for n in need74 if n not in app74]
        p74 = _s74.phase()
        ok74 = not miss74 and p74.get("phase") in ("before_open", "open", "after_close", "no_session") \
            and callable(_ss74) and "daySpan(T.dates)" in live74
        out.append(_c("dates_374", "Dates on what the pages show: every count of days says which days, every \"today\" "
                                   "which day and session, older-history results marked, one date style (3.74)", ok74,
                      f"now: {p74.get('words')} ({p74.get('day')}, last session {p74.get('last_session')})"
                      + (f"; missing {', '.join(miss74)}" if miss74 else "")))
    except Exception as e:
        out.append(_c("dates_374", "Dates on what the pages show", False, f"could not load: {e}"))
    try:                                                  # 3.73: the entry shadow
        from . import exitshadow as _xs73
        e73 = _xs73.cfg().get("entries") or {}
        bad73 = [k for k, v in e73.items() if (v or {}).get("kind") not in ("late", "confirm", "retest", "dip")]
        out.append(_c("entry_shadow_373", "Entry shadow: the five accounts' trades bought another way (later, on a 1-minute "
                                          "close past the level, on a retest, with a lower limit), recorded after the close "
                                          "next to the exit shadow (3.73)", bool(e73) and not bad73
                      and hasattr(_xs73, "aggregate_entries"),
                      f"{len(e73)} ways: {', '.join((v or {}).get('name', k) for k, v in e73.items())}"
                      + (f"; unknown kind: {', '.join(bad73)}" if bad73 else "")))
    except Exception as e:
        out.append(_c("entry_shadow_373", "Entry shadow", False, f"could not load: {e}"))
    try:                                                  # 3.68: the Fusion Lab's new fact families
        from lab import fusionlab as _fl68
        c68 = _fl68.cfg()
        ok68 = tuple(_fl68.LATE_FAMILIES) == ("d_", "g_", "f_") and all(f in _fl68.RESEARCH_ONLY for f in _fl68.LATE_FAMILIES) \
            and int(c68.get("late_atoms") or 0) > 0 and hasattr(_fl68, "day_read_facts") and hasattr(_fl68, "greek_facts") \
            and {"greek_pass", "gates_stack", "regime_with"} <= {s_.get("id") for s_ in c68.get("seeds") or []}
        out.append(_c("fusion_368", "Fusion Lab: day reads (d_), the Greek check (g_) and footprint delta (f_) as facts, each "
                                    "known at the signal's own minute; seven seeds written before any result (3.68)", ok68,
                      f"late atoms {c68.get('late_atoms')} after the older families' cut; research-only (not offered live yet)"))
    except Exception as e:
        out.append(_c("fusion_368", "Fusion Lab new families", False, f"could not load: {e}"))
    try:                                                  # 3.67: Day read page and the menu regroup
        st67 = Path(__file__).resolve().parents[1] / "webapp" / "static"
        js67, app67 = (st67 / "live.js").read_text(), (st67 / "app.js").read_text()
        from . import openfacts as _of67, activity as _ac67
        ok67 = "async function pageDayRead" in js67 and 'dayread: { label: "Day read"' in app67 \
            and 'research: { label: "Research"' in app67 and hasattr(_of67, "size_today") and _ac67.ROUTE_PAGE.get("dayread") == "market"
        out.append(_c("dayread", "Day read: every day forecaster on one page with its record (expected move, VIX/16, opening "
                                 "size, doors, regime, effort, the frozen radar); the menu in Day read / Evidence / Research "
                                 "groups (3.67)", ok67, "information only; the Paper page keeps the exit challengers"))
    except Exception as e:
        out.append(_c("dayread", "Day read and the menu", False, f"could not load: {e}"))
    try:                                                  # 3.66: gun pieces in one home each
        import inspect as _in66
        from . import ta as _ta66, session as _ss66, closes as _cl66, candles as _cd66, effort as _ef66, linesmith as _ls66, \
            fortune as _ft66, doors as _dr66
        ok66 = all(hasattr(_ta66, f) for f in ("true_range", "atr", "atr_rolling", "atr_trailing", "atr_before", "atr_last")) \
            and "atr_rolling" in _in66.getsource(_cd66.atr) and "atr_trailing" in _in66.getsource(_ef66._atr) \
            and "atr_last" in _in66.getsource(_ls66._atr) and "atr_before" in _in66.getsource(_ft66.atr_before) \
            and hasattr(_ss66, "bounds") and hasattr(_ss66, "prev_session") and _dr66.prev_session is _ss66.prev_session \
            and hasattr(_cl66, "prev_closes")
        out.append(_c("gun_homes", "Gun pieces in one home each: the true range and ATR variants (live/ta.py), the session "
                                   "window and the previous session (the calendar, live/session.py), the previous close "
                                   "for every gap (live/closes.py) (3.66)", ok66,
                      "same numbers as before on regular days; a special session (Muhurat) now uses its own hours in the "
                      "recorded-day readers; the Lab keeps its own Wilder ATR (lab/exits.py)"))
    except Exception as e:
        out.append(_c("gun_homes", "Gun pieces in one home each", False, f"could not load: {e}"))
    try:                                                  # 3.65: pieces on their pages, Activity, wording
        from . import activity as _ac65
        js65 = (Path(__file__).resolve().parents[1] / "webapp" / "static" / "live.js").read_text()
        need65 = ("excursion", "strict", "exit_shadow", "doors", "regime", "effort", "open_facts", "greek_check", "closes")
        ok65 = all(k in _ac65.AFTER for k in need65) and "${gChip}" in js65 and "${greekSection(d.greek)}" in js65 \
            and "${vix16Line(d.vix16)}" in js65 and "gapFillTable(v.gapfill" in js65
        out.append(_c("placement", "Each piece on its page: the Greek check on alert cards and Alert quality, VIX/16 by the "
                                   "expected move, every stock's gap fill by the opening estimate; the after-close builds "
                                   "on the Activity page (3.65)", ok65, f"{len(_ac65.JOBS)} Lab jobs and {len(_ac65.AFTER)} after-close builds on the Activity page"))
    except Exception as e:
        out.append(_c("placement", "Pieces on their pages", False, f"could not load: {e}"))
    try:                                                  # 3.64: one yardstick, money grade, money challenger (shadow)
        import inspect as _in64
        from . import yardstick as _ys64, learn as _lr64, record as _rc64, engine as _en64
        y64 = _ys64.cfg()
        src64 = _in64.getsource(_en64)
        ok64 = bool(y64.get("on")) and y64.get("style") == "buy" and int((y64.get("money_demote") or {}).get("min_n", 0)) >= 1 \
            and hasattr(_lr64.Ranker, "_money_board") and hasattr(_lr64.Ranker, "predict_money") \
            and _rc64.money_of({"result": "miss", "o60": 5.0}) == -_rc64.OPT_STOP \
            and "self.ranker.predict_money(feats)" in src64 and "_ys.by_kind(self.data_dir, src)" in src64
        out.append(_c("judging", "One yardstick on the judging pages (bench money, 1 lot, one copy of each option a day, "
                                 "with the Strict verdict); the money grade and failed % next to \"+20% first\"; the "
                                 "conviction model's money challenger, recorded only (3.64)", ok64,
                      f"style {y64.get('style')}; money rule shown at {(y64.get('money_demote') or {}).get('min_n')}+ alerts, "
                      "the hit rule still decides demotion; the champion model still sets the live chance"))
    except Exception as e:
        out.append(_c("judging", "One yardstick and the money grade", False, f"could not load: {e}"))
    try:                                                  # 3.63: Greek check, opening size, gap fill, VIX/16 (shadow)
        import inspect as _in63
        from . import greekcheck as _gk63, openfacts as _of63, exitshadow as _xs63, engine as _en63
        g63, o63, x63 = _gk63.cfg(), _of63.cfg(), _xs63.cfg()
        kinds63 = {str((v or {}).get("kind")) for v in (x63.get("challengers") or {}).values()}
        ok63 = bool(g63.get("on")) and float(g63.get("iv_hv_max", 0)) > 0 and float(g63.get("iv_chg_min", 0)) < 0 \
            and bool(o63.get("on")) and 0 < float(o63.get("small_ratio", 0)) < 1 < float(o63.get("big_ratio", 0)) \
            and list(o63.get("gap_bins") or []) == sorted(o63.get("gap_bins") or []) and int(o63.get("min_days", 0)) >= 1 \
            and {"size15", "greek"} <= kinds63 and "_gk.live(m, res, i, self.clock.now())" in _in63.getsource(_en63) \
            and '("Greek check", _gk.build)' in _in63.getsource(_xs63.build_all)
        out.append(_c("greek_open", "Greek check on every alert's option (expiry day, IV / HV, IV falling, theta share), the "
                                    "alert grade by days to expiry, opening size (first 15 minutes), gap fill by size and "
                                    "VIX/16 - all recorded only, graded after the close (3.63)", ok63,
                      f"fails on expiry day, IV/HV above {g63.get('iv_hv_max')}, IV change {g63.get('iv_chg_min')} or less; "
                      f"opening big at {o63.get('big_ratio')}x usual, small at {o63.get('small_ratio')}x; exit shadow: size switch "
                      "and Greek-check gate; nothing alerts, trades or blocks"))
    except Exception as e:
        out.append(_c("greek_open", "Greek check and opening facts", False, f"could not load: {e}"))
    try:                                                  # 3.62: closing prices that match the exchange
        import inspect as _in62
        from . import closes as _cl62, engine as _en62, chartdata as _cd62, doors as _dr62
        c62 = _cl62.cfg()
        e62, d62 = _in62.getsource(_en62), _in62.getsource(_cd62)
        ok62 = bool(c62.get("on")) and str(c62.get("provisional_from", "")) >= "15:40" \
            and "09:15" < str(c62.get("official_from", "")) < "15:30" \
            and "_cl.snapshot(self, day, now)" in e62 and '("closes_official", today)' in e62 \
            and d62.count("_cl.apply_last_close(") >= 3 and "_cl.prev_closes(data_dir, source, day)" in _in62.getsource(_dr62)
        out.append(_c("closes", "Closing prices match the exchange: the close after the closing auction (15:30-15:40) "
                                "the same evening, the broker's official previous close the next morning; used by the "
                                "chart, the Live page's last session and the opening doors (3.62)", ok62,
                      f"auction close saved from {c62.get('provisional_from')}, official close from "
                      f"{c62.get('official_from')} next session; before 3.62 the app kept the last trade before 15:30"))
    except Exception as e:
        out.append(_c("closes", "Closing prices", False, f"could not load: {e}"))
    try:                                                  # 3.31: big move ahead (shadow reading on every alert)
        from lab import bigmove as _bm31, proc as _pr31
        from live import bigmove as _lbm31
        es31 = inspect.getsource(_eng.LiveEngine)
        c31 = _bm31.cfg()
        ok31 = ('a["data"]["bigmove"] = bm' in es31 and 'proc.run("bigmove"' in es31 and "bigmove" in _pr31.JOBS
                and int(c31.get("horizon_min") or 0) > 0 and float(c31.get("move_pct") or 0) > 0
                and hasattr(_lbm31.BigMove, "score") and '"min_bigmove"' in inspect.getsource(_bk.Books.pick))
        out.append(_c("bigmove", "Big move ahead: chance of a 20% option move in the next hour, kept on every alert (3.31, shadow)", ok31,
                      f"learnt nightly from the 1-minute option history (data/bigmove.json); {c31.get('move_pct')}% in "
                      f"{c31.get('horizon_min')} min; size only, not direction; no account trades on it"))
    except Exception as e:
        out.append(_c("bigmove", "Big move ahead", False, f"could not load: {e}"))
    try:                                                  # 3.31: expected move, news reactions, correlation map
        from lab import expmove as _em31, newsreact as _nr31, peers as _pe31, proc as _pr31b
        from live import events as _ev31
        es31b = inspect.getsource(_eng.LiveEngine)
        ok31b = (all(j in _pr31b.JOBS for j in ("expmove", "newsreact", "peers")) and "self._expmove_tick(now)" in es31b
                 and 'a["data"]["peers"] = pa' in es31b and "_nr.classify(None" in inspect.getsource(_ev31)
                 and bool(_nr31.cfg().get("kinds")) and len(_em31.FEATS) >= 10 and hasattr(_pe31, "agree"))
        out.append(_c("moves_news", "Moves & news: expected size of today's index day, how company news moved stocks, "
                                    "stocks that move together (3.31)", ok31b,
                      "learnt nightly (1-minute history, NSE announcements, the option history); Market & news > Moves & news; "
                      "the expected move on the opening card; peer agreement kept on stock alerts; information only"))
    except Exception as e:
        out.append(_c("moves_news", "Moves & news", False, f"could not load: {e}"))
    try:                                                  # 3.32: temperature, buyer's map, reach odds, opening map
        from lab import reach as _rc32, nextopen as _no32, proc as _pr32
        from live import temperature as _tp32, optmap as _om32
        es32 = inspect.getsource(_eng.LiveEngine)
        ok32 = ("self._temperature_tick(now)" in es32 and 'a["data"]["reach"] = rr' in es32 and "def nextopen_now" in es32
                and all(j in _pr32.JOBS for j in ("reach", "nextopen")) and len(_tp32.cfg().get("act_cuts") or []) == 4
                and hasattr(_om32, "build") and hasattr(_rc32, "odds") and hasattr(_no32, "map_now"))
        out.append(_c("temperature_map", "Market temperature, option buyer's map, target odds, next opening map (3.32)", ok32,
                      "temperature every minute in market hours (Live page, Moves & news); odds from data/reach.json and the "
                      "opening map from data/nextopen.json, both rebuilt nightly; 🎯 chip on alerts; information only"))
    except Exception as e:
        out.append(_c("temperature_map", "Market temperature and buyer's map", False, f"could not load: {e}"))
    try:                                                  # 3.34: every process on its page (live/activity.py)
        from live import activity as _ac34
        from lab import proc as _pr34
        ok34 = (len(_ac34.LIVE) >= 20 and set(_ac34.JOBS) <= set(_pr34.JOBS) and hasattr(_pr34, "HISTORY")
                and "_track(job, log)" in inspect.getsource(_pr34.run))
        out.append(_c("activity", "Activity: every process on its page, with state, progress and numbers (3.34)", ok34,
                      f"{len(_ac34.LIVE)} live / shadow / background parts and {len(_ac34.JOBS)} Lab jobs; System > Activity, "
                      "a 'behind this page' box on every page, a running count in the menu; read-only"))
    except Exception as e:
        out.append(_c("activity", "Activity", False, f"could not load: {e}"))
    try:                                                  # 3.35: Fusion Lab + moment record
        from lab import fusionlab as _fl35, proc as _pr35
        from live import moments as _mo35
        es35 = inspect.getsource(_eng.LiveEngine)
        c35 = _fl35.cfg()
        from lab import levelplay as _lp37
        ok35 = (len(_lp37.ways(c35)) == len(c35.get("entries") or c35["delays"]) * (len(c35["exits"]) + len(c35.get("level_exits") or [])
                                                                                   + len(c35.get("ladder_exits") or []))
                and "fusion" in _pr35.JOBS and "self._moments_tick(now)" in es35 and "_fl.metric_facts(" in es35
                and 'proc.run("fusion"' in es35 and "fusion_pick" in (_bk.cfg().get("books") or {})
                and hasattr(_mo35, "facts_at") and 0 < float(c35["train_share"]) < 1 and int(c35["top_k"]) > 0)
        out.append(_c("fusion_lab", "Fusion Lab: every combination on every recorded day, the AI's ideas, the moment record (3.35)", ok35,
                      f"nightly; picked on the first {int(100 * float(c35['train_share']))}% of the days, judged on the rest "
                      f"(top {c35['top_k']}, Bonferroni); {len(c35.get('entries') or [])} entries x {len(c35['exits']) + len(c35.get('level_exits') or []) + len(c35.get('ladder_exits') or [])} exits "
                      f"(chart levels and {len(c35.get('ladder_exits') or [])} exit ladders too); {len(c35.get('seeds') or [])} combos written before the test; transcript votes "
                      "from the recorded bars; broken-quote days left out; moment record every 5 minutes in data/moments; passes go to the "
                      "paper account Fusion pick; paper only"))
    except Exception as e:
        out.append(_c("fusion_lab", "Fusion Lab", False, f"could not load: {e}"))
    try:                                                  # 3.43: the Nazar list
        from live import nazar as _nz43
        c43 = _nz43.cfg()
        es43 = inspect.getsource(_eng.LiveEngine)
        ok43 = ("self._nazar_tick(now)" in es43 and "PRACTICE" in inspect.getsource(_eng.LiveEngine._nazar_tick)
                and int(c43.get("max_stocks", 0)) > 0 and int((c43.get("telegram") or {}).get("max_per_hour", 0)) > 0)
        out.append(_c("nazar", "Nazar list: indices, sectors and stocks under watch, a notice when one moves (3.43)", ok43,
                      f"up to {c43.get('max_stocks')} stocks + {len(c43.get('indices') or [])} indices + {c43.get('max_sectors')} sectors; "
                      f"Telegram at most {(c43.get('telegram') or {}).get('max_per_hour')} an hour; never for a practice source; "
                      "information only"))
    except Exception as e:
        out.append(_c("nazar", "Nazar list", False, f"could not load: {e}"))
    try:                                                  # 4.01: the next session's part of the list (live/nextday.py)
        from live import context as _cx01, nazar as _nz01, nextday as _nd01, notify as _nt01
        x01, sd01 = _nz01.cfg()["next"], inspect.getsource(_nd01)
        nm01 = _nt01._name_rules()
        ok01 = (bool(x01.get("on")) and 0 < int(x01["chart_always"]) <= int(x01["max"]) <= 40 and len(nm01) > 50
                and "histwin.since()" in sd01 and "announcements(frm)" in inspect.getsource(_cx01.Context.poll_filings)
                and not any(w in sd01 for w in ("place_" + "order", "try_" + "open", "sqlite")))
        out.append(_c("nazar_next", "Nazar list for the next session: last chart, news, filings; kept before the open, graded after the close (4.01)", ok01,
                      f"up to {x01['max']} F&O stocks; {len(x01.get('feeds') or {})} headline feeds and NSE's end-of-day server (no login), "
                      f"filings asked by date after a pause, corrected words for {len(nm01)} company names; information only"))
    except Exception as e:
        out.append(_c("nazar_next", "Nazar list for the next session", False, f"could not load: {e}"))
    try:                                                  # 3.47: the 5-year code is cut; research runs on the recorded days
        import importlib.util as _iu47
        from lab import proc as _pr47
        gone47 = [m for m in ("lab.dhan_hist", "lab.fiveroot", "lab.fusion5y", "lab.idxflow_study") if _iu47.find_spec(m)]
        es47 = inspect.getsource(_eng.LiveEngine._nightly_lab)
        ok47 = (not gone47 and not {"fusion5y", "idxflow"} & set(_pr47.JOBS) and "self._recorded_research(log)" in es47
                and es47.index("self._recorded_research(log)") < es47.index('hist = self.data_dir / "history"')
                and 'proc.run("fusion"' in inspect.getsource(_eng.LiveEngine._recorded_research))
        from lab import histwin as _hw57                  # 3.57: every research reader of data/history goes through it
        import importlib as _il57
        rd57 = ("live.analog", "live.candlecast", "lab.levelbook", "lab.extremes", "live.opengap", "live.timemachine",
                "lab.disha_facts", "lab.expmove", "lab.nextopen", "lab.bigmove",
                # 3.58: the Strategy Lab's bar table and its learners, the option-history loops, every download
                "lab.factory", "lab.situation", "lab.router_lab", "lab.daytype", "lab.disha", "lab.pattern_learn",
                "lab.walk", "lab.edge", "lab.rider_lab", "lab.upstox_hist", "lab.data", "lab.stock_hist", "lab.bhav",
                "lab.scenario", "lab.eod_study", "radar.market", "radar.news", "radar.pipeline")
        miss57 = [m for m in rd57 if "histwin" not in inspect.getsource(_il57.import_module(m))]
        an57 = inspect.getsource(_il57.import_module("live.analog"))
        fa58 = inspect.getsource(_il57.import_module("lab.factory").load_or_build)
        ok58 = fa58.count("_hw.lab_cut(") == 3 and "return df\n" not in fa58 and _hw57.lab_min_days() > 0 \
            and "snapshot_learnings" in inspect.getsource(_il57.import_module("webapp.server")._startup)
        ok47 = ok47 and ok58 and not miss57 and "dt.date(2022, 1, 1)" not in an57 and _hw57.since().isoformat() >= "2026-11-04"
        out.append(_c("recorded_days_only", "Research on the live recorded days only: the 5-year code and the Lab's 3-year "
                      "history are cut (3.47, 3.57, 3.58)", ok47,
                      "the Fusion Lab judges every recorded day each night, with or without the Lab's history; no 5-year "
                      f"download, Lab, Fusion 5Y or rules; history read for research from {_hw57.since()} (scenario engine, "
                      "candle forecast, Time Machine, line book, extremes, gap odds, expected move, next open, Big move, Disha; "
                      "3.58: the Strategy Lab's bar table and every job that learns from it, the option-history loops, every "
                      f"download, the Daily Radar); a Lab job waits for {_hw57.lab_min_days()} recorded days and keeps its "
                      "earlier result until then; the learnings were copied once to data/archive/before_3.58"
                      + (f"; still there: {', '.join(gone47)}" if gone47 else "") + (f"; not cut: {', '.join(miss57)}" if miss57 else "")
                      + ("" if ok58 else "; the Lab's bar table is not read through the window")))
    except Exception as e:
        out.append(_c("recorded_days_only", "Research on the live recorded days only (3.47)", False, f"could not load: {e}"))
    try:                                                  # 3.28: opening gap estimate (GIFT Nifty since Nifty's close)
        from live import opengap as _og28, indication as _in28
        es28 = inspect.getsource(_eng.LiveEngine)
        ok28 = ("self._opengap_tick(now)" in es28 and "def opengap_now" in es28 and hasattr(_og28, "estimate")
                and 'b.get("gap_est")' in inspect.getsource(_in28.rules_word) and float(_og28.cfg()["miss_pct"]) > 0)
        out.append(_c("opening_gap", "Opening gap estimate: Nifty's open in points from GIFT Nifty's move since Nifty's close, graded at 9:15 (3.28)",
                      ok28, f"Live page 08:30-10:30; usual miss ±{_og28.cfg()['miss_pct']}% (pre-open ±{_og28.cfg()['preopen_miss_pct']}%); "
                            "after-the-open odds from Nifty's 1-minute history (data/lab/gapstats.json); information only"))
    except Exception as e:
        out.append(_c("opening_gap", "Opening gap estimate", False, f"could not load: {e}"))
    try:                                                  # 3.27: profit keeper, in-play list, In play account
        from live import inplay as _ip27
        from live.paper import PaperBook as _pb27
        bk27 = _bk.cfg().get("books") or {}
        es27 = inspect.getsource(_eng.LiveEngine)
        keep = [k for k, v in bk27.items() if (v.get("paper") or {}).get("keeper") and (v.get("on", True) or "3.52" in str(v.get("retired_by") or ""))]   # 3.52: off, kept
        ok27 = (bool(keep) and hasattr(_pb27, "_keeper") and "self._keeper(t, px, now)" in inspect.getsource(_pb27._update)
                and "self._inplay_tick(now, open_)" in es27 and 'a["data"]["inplay"] = ipr' in es27
                and "self.books.facts = lambda sym: self.metrics.get(sym)" in es27 and bool(_ip27.cfg().get("top_n")))
        out.append(_c("profit_keeper", "Profit keeper (keeps part of a trade's best profit), in-play list at 09:20, In play account (3.27)",
                      ok27, f"keeper accounts: {', '.join(bk27[k]['name'] for k in keep)}; in-play list at {_ip27.cfg()['at']} "
                            f"(top {_ip27.cfg()['top_n']}, data/inplay/<day>.json, Live page); paper only"))
    except Exception as e:
        out.append(_c("profit_keeper", "Profit keeper and in-play list", False, f"could not load: {e}"))
    try:                                                  # 3.26: trade budget followers, Model pick, premium locks, excursion book
        from live import excursion as _ex26, quality as _q26
        from lab.exits import LivePlan as _lp26
        bk26 = _bk.cfg().get("books") or {}
        fol = [k for k, v in bk26.items() if (v.get("pick") or {}).get("follow") and (v.get("on", True) or "3.52" in str(v.get("retired_by") or ""))]   # 3.52: off, kept
        es26 = inspect.getsource(_eng.LiveEngine)
        ok26 = (len(fol) >= 1 and hasattr(_bk.Books, "followed") and "self.paper.after_open = self.books.followed" in es26
                and "excursion" in es26 and hasattr(_ex26, "build") and "model" in _q26.LISTS
                and 'p.get("min_model_p")' in inspect.getsource(_bk.Books.pick) and hasattr(_lp26, "premium_lock"))
        out.append(_c("trade_budget", "Trade budget followers (one per option, first 10 a day, tight spread, no 11:00-12:30), Model pick, premium locks, excursion book (3.26)",
                      ok26, f"follower accounts: {', '.join(bk26[k]['name'] for k in fol)}; Model pick at model_p >= "
                            f"{_q26.cfg().get('model_min_p')}%; excursion book once a day after {_ex26.cfg()['after']} "
                            "(data/excursion.json, read-only); paper only"))
    except Exception as e:
        out.append(_c("trade_budget", "Trade budget followers and excursion book", False, f"could not load: {e}"))
    try:                                                  # 3.23: Market read, every direction read side by side
        from live import marketread as _mr23
        ok23 = all(hasattr(_mr23, f) for f in ("read", "disha", "daytype", "mind", "rider", "regime", "options"))
        out.append(_c("market_read", "Market read: Disha, day type, MindGame, Trend Rider, regime, OI build-up side by side, counted (3.23)",
                      ok23, "chart side panel and Live page; information only (no alert or trade uses it); no AI call"))
    except Exception as e:
        out.append(_c("market_read", "Market read", False, f"could not load: {e}"))
    try:                                                  # 3.22: the decision score, a challenger checked daily
        from live import decision as _dc22
        es22 = inspect.getsource(_eng.LiveEngine)
        ok22 = ("from .decision import run as _drun" in es22 and hasattr(_dc22, "check")
                and not hasattr(_dc22, "verdict") and list(_dc22.cfg()["factors"]))
        out.append(_c("decision_score", "Decision score: quality + risk + regime + day type + Disha, re-checked daily against the quality score alone (3.22)",
                      bool(ok22), "challenger only (no alert, Telegram or paper trade uses it); after 15:50, walk-forward, data/decision_check.json"))
    except Exception as e:
        out.append(_c("decision_score", "Decision score", False, f"could not load: {e}"))
    try:                                                  # 3.21: Trials scoreboard + the base (feed silence, AI back-off)
        from live import scoreboard as _sb21, health as _h21, notify as _n21
        ok21 = (hasattr(_sb21, "build") and "self._feed_silence" in inspect.getsource(_h21.Health.tick)
                and "paused_until" in inspect.getsource(_n21.AI.ask))
        out.append(_c("trials_scoreboard", "Trials scoreboard: every trial, its yardstick and status; market minutes without prices; AI rest after the plan limit (3.21)",
                      ok21, "Results -> Trials scoreboard; reads only (decides nothing); feed silence saved per day as health:silent:<day>"))
    except Exception as e:
        out.append(_c("trials_scoreboard", "Trials scoreboard", False, f"could not load: {e}"))
    try:                                                  # 3.19: the alert quality score, Telegram in shadow
        from live import quality as _q19
        qc19 = _q19.cfg()
        esrc19 = inspect.getsource(_eng.LiveEngine)
        ok19 = ("quality_verdict(a, self.data_dir" in esrc19 and "not is_practice(self.source)" in esrc19
                and "vs_vwap_pct=(self.metrics.get(a.get(\"sym\")) or {}).get(\"vs_vwap_pct\")" in esrc19
                and (_bk.cfg().get("books") or {}).get("quality", {}).get("pick", {}).get("quality") is True
                and 'p.get("quality")' in inspect.getsource(_bk.Books.pick) and float(qc19["min_q"]) > 0)
        out.append(_c("alert_quality", "Alert quality score: each alert's type, index / stock and time of day, from its own record (3.19)",
                      ok19, f"bar: score >= {qc19['min_q']}% with {qc19['min_type_n']}+ graded alerts of the type; learned once a day "
                            "from days before today (read-only); Telegram unchanged (shadow); Quality pick account, paper only"))
    except Exception as e:
        out.append(_c("alert_quality", "Alert quality score", False, f"could not load: {e}"))
    try:                                                  # 3.08: Stockway Pro v2 (entries, chart exit, early window, Vote Lab)
        from lab import chart_exit as _cx
        from live import early as _ea, pro2 as _p2, provotes as _pv, rider as _rd
        p2c = _p2.cfg()
        bk2 = _bk.cfg().get("books") or {}
        acc = [k for k in ("pro2_index", "pro2_stocks", "pro2_early") if k in bk2]
        p2_ok = (len(acc) == 3 and all((bk2[k].get("pick") or {}).get("v2") or (bk2[k].get("pick") or {}).get("early") for k in acc)
                 and "self.early.on_minute(" in inspect.getsource(_eng.LiveEngine._loop)
                 and "_rider_flush(" in inspect.getsource(_eng.LiveEngine._scan_drain)
                 and "ChartPlan" in inspect.getsource(__import__("live.paper", fromlist=["PaperBook"]).PaperBook._update)
                 and "provotes" in inspect.getsource(_rd.Rider._one) and _reg.is_shadow(_ea.KIND)
                 and (p2c.get("exit") or {}).get("runner", "bar5") in _cx.RUNNERS and len(_pv.names()) >= 10)
        p2_det = (f"accounts {', '.join(bk2[k]['name'] for k in acc)}: stocks need a main-account PASS in "
                  f"{(p2c.get('confirm_main') or {}).get('minutes')} min and no VWAP ± 2σ chase; chart exit (runner "
                  f"{(p2c.get('exit') or {}).get('runner')}); early window {(p2c.get('early') or {}).get('from')}-"
                  f"{(p2c.get('early') or {}).get('to')}; Vote Lab {len(_pv.names())} votes recorded (rules/pro_v2.json, "
                  "rules/pro_votes.json); paper only")
    except Exception as e:
        p2_ok, p2_det = False, str(e)[:160]
    out.append(_c("pro_v2", "Stockway Pro v2: confirmed entries, chart-level exit, 09:20-09:30 early breakouts, Vote Lab (3.08)",
                  p2_ok, p2_det))
    try:                                                  # 3.09: the base exit of every paper trade, on the chart
        from lab import exits as _bx
        from live import books as _bk3, engine as _eng3, paper as _pap3
        pe_ = _eng3.paper_exit()
        sp3 = (_bk3.cfg().get("books") or {}).get("main_pct") or {}
        bx_ok = (pe_.get("style") in _bx.STYLES and "exit_style" in inspect.getsource(_pap3.PaperBook.try_open)
                 and sp3.get("exit_style") == "premium" and bool((sp3.get("pick") or {}).get("mirror_main")))
        bx_det = (f"every automatic paper trade exits on the chart: {_bx.spec_of(pe_['style'])['words']} (rules/paper_exit.json, "
                  f"from {pe_.get('valid_from')}); the old premium exit runs on '{sp3.get('name')}' to compare")
    except Exception as e:
        bx_ok, bx_det = False, str(e)[:160]
    out.append(_c("base_exit", "Base exit of paper trades on the chart (3.09)", bx_ok, bx_det))
    try:                                             # 3.11: index volume from its member stocks
        from lab import idxflow as _ixf
        ixs = _ixf.indexes()
        ws = {i: _ixf.members(i) for i in ixs}
        ok11 = (bool(ixs) and all(abs(sum(w.values()) - 1) < 1e-6 and len(w) >= 10 for w in ws.values())
                and 0 < _ixf.MEMBER_DAYS <= 400 and callable(_ixf.download))
        out.append(_c("index_volume", "Index volume, breadth and flow from its member stocks (3.11, on trial)", ok11,
                      ", ".join(f"{i}: {len(w)} stocks from {_ixf.entry(i).get('since')}" for i, w in ws.items())
                      + f"; members' 5-minute bars of the last {_ixf.MEMBER_DAYS} days, refreshed once a day outside market "
                        "hours (Dhan Data API through lab/dhan.py); shown on Live and the chart, kept with index alerts; "
                        "nothing trades on it"))
    except Exception as e:
        out.append(_c("index_volume", "Index volume from its member stocks", False, f"could not load: {e}"))
    try:                                             # 3.15: seller engine (expiry-day straddle sell, paper only)
        from live import seller as _sl, books as _bk15, chartdata as _cd15
        sc15 = _sl.cfg()
        acc15 = [k for k, v in (_bk15.cfg().get("books") or {}).items() if (v.get("pick") or {}).get("seller") and (v.get("on", True) or "3.52" in str(v.get("retired_by") or ""))]   # 3.52: off, kept
        ok15 = (bool(sc15.get("syms")) and 0 < float(sc15["stop_pct"]) <= 100 and bool(acc15)
                and "self._seller(sym, m, now, slot, emit)" in inspect.getsource(_cd15.ChartData._factory))
        out.append(_c("seller_engine", "Seller engine: Nifty expiry-day straddle sell (3.15, paper only)", ok15,
                      f"{', '.join(sc15['syms'])} on expiry day at the {sc15['entry_tod']}-minute bar (10:15), {sc15['stop_pct']}% stop a "
                      f"leg, {sc15['lots']} lot, out 15:15; accounts {', '.join(acc15)}; signal recorded for "
                      f"{', '.join(sc15.get('record_syms') or []) or 'no other index'}; below Focus, no Telegram, no real order"))
    except Exception as e:
        out.append(_c("seller_engine", "Seller engine", False, f"could not load: {e}"))
    try:                                             # 3.16: Day Router + direction read (paper only)
        from live import router as _rt16, books as _bk16, chartdata as _cd16, engine as _en16
        from lab import disha as _ds16, proc as _pr16
        rc16, dc16 = _rt16.cfg(), _ds16.cfg()
        acc16 = [k for k, v in (_bk16.cfg().get("books") or {}).items() if (v.get("pick") or {}).get("router") and (v.get("on", True) or "3.52" in str(v.get("retired_by") or ""))]   # 3.52: off, kept
        fsrc = inspect.getsource(_cd16.ChartData._factory)
        bad16 = [v for v in ((_bk16.cfg().get("books") or {})[k]["pick"].get("variant") for k in acc16)
                 if v and v not in (rc16.get("variants") or {})]
        ok16 = (bool(rc16.get("checkpoints")) and bool(acc16) and not bad16
                and "self._router(sym, m, now, slot, emit)" in fsrc and "self._disha(sym, now, slot, f)" in fsrc
                and all(j in _pr16.JOBS for j in ("disha_data", "disha", "router_lab"))
                and 'proc.run(job16, self.data_dir' in inspect.getsource(_en16.LiveEngine._nightly_lab))
        out.append(_c("day_router", "Day Router: one play per index a day from the day type and the direction read (3.16, paper only)", ok16,
                      f"checkpoints {', '.join(_ds16.hhmm(int(x)) for x in rc16['checkpoints'])}; accounts {', '.join(acc16)}"
                      + (f"; unknown variants {', '.join(bad16)}" if bad16 else "")
                      + f"; buys 1 lot while the direction read is on trial, else {rc16.get('buy_budget_pct')}% of the capital set in the app; "
                        f"target line {rc16.get('target_pct')}% a day (not a cap); below Focus, no Telegram, no real order"))
    except Exception as e:
        out.append(_c("day_router", "Day Router", False, f"could not load: {e}"))
    try:                                             # 3.14: the 11:00 check (has today's low / high been made?)
        from lab import extremes as _xt
        xc = _xt.cfg()
        ok14 = (bool(xc.get("syms")) and bool(xc.get("checkpoints")) and bool(xc.get("thresholds"))
                and "extremes" in __import__("lab.proc", fromlist=["JOBS"]).JOBS
                and all(int(v) > 555 for v in xc["checkpoints"].values()))
        out.append(_c("day_extremes", "11:00 check: has today's low / high been made (3.14, information only)", ok14,
                      f"{', '.join(xc['syms'])} at {', '.join(xc['checkpoints'])}; odds from our own 1-minute history, "
                      f"rebuilt nightly; shown on the index cards and pages, kept with alerts (data.morning, weight 0); "
                      f"no alert, score or trade uses it"))
    except Exception as e:
        out.append(_c("day_extremes", "11:00 check", False, f"could not load: {e}"))
    try:                                             # 3.12: footprint chart
        from live import footprint as _fp, state as _st
        fc = _fp.cfg()
        ok12 = (bool(fc.get("tfs")) and float(fc.get("imbalance_ratio") or 0) > 1 and 0 < float(fc.get("value_area") or 0) < 1
                and "self.fp.add(" in inspect.getsource(_st.MarketState._classify))
        out.append(_c("footprint", "Footprint chart: buyers and sellers at each price inside every candle (3.12, testing)", ok12,
                      f"timeframes {', '.join(str(x) + 'm' for x in fc['tfs'])}; ~{fc['rows_per_candle']} rows a candle; imbalance "
                      f"{fc['imbalance_ratio']}x; value area {round(100 * float(fc['value_area']))}%; a stock's own trades, an index's "
                      f"near-month futures; saved every {int(fc['save_every_s']) // 60} min to data/footprint (real market only), "
                      f"{fc['keep_days']} days kept; display only"))
    except Exception as e:
        out.append(_c("footprint", "Footprint chart", False, f"could not load: {e}"))
    try:                                             # 3.13: speed guard
        from live import speedguard as _sg, engine as _en13
        sc = _sg.cfg()
        bs = sc.get("budgets") or []
        ok13 = (len(bs) >= 10 and all(float(b.get("budget_ms") or 0) > 0 for b in bs)
                and "_speed_check" in inspect.getsource(_en13.LiveEngine._loop) and "_apply_win" in inspect.getsource(_en13.LiveEngine._on_ticks))
        out.append(_c("speed_guard", "Speed guard: every live part against its time budget (3.13)", ok13,
                      f"{len(bs)} budgets (" + ", ".join(f"{b['name']} {_sg.fmt(b['budget_ms'])}" for b in bs[:4]) + ", ...); "
                      f"checked every {sc.get('check_every_s')} s in market hours; {sc.get('sustain_checks')} slow checks in a row = "
                      f"a warning (System page, Telegram at most every {sc.get('notify_every_min')} min a part); measures only"))
    except Exception as e:
        out.append(_c("speed_guard", "Speed guard", False, f"could not load: {e}"))
    try:                                             # 3.77: the replay's fidelity - the day's own order flow, trade counts, rebuilt early chains
        from live import state as _st, record as _rec, replay as _rp, engine as _en76
        from lab import replaylab as _rl
        import json as _json
        vcfg = _json.loads((Path(__file__).resolve().parents[1] / "rules" / "vault.json").read_text())
        rcfg = _json.loads((Path(__file__).resolve().parents[1] / "rules" / "replay_lab.json").read_text())
        ok76 = ("feed_recorded_flow" in dir(_st.MarketState)
                and "ntrd" in _st.Inst.__slots__ and "i.ntrd += 1" in inspect.getsource(_st.MarketState._classify)
                and "ALTER TABLE minutes ADD COLUMN ntrd REAL" in inspect.getsource(_rec.Recorder.__init__)
                and "ntrd REAL" in inspect.getsource(_rec.Recorder.__init__)
                and "flow_at" in dir(_rp.Recording) and "_rebuild_chain" in dir(_rp.Recording)
                and "self.source == \"replay\"" in inspect.getsource(_en76.LiveEngine._loop)      # the flow feed is replay-only
                and "fidelity" in dir(_rl) and "fidelity_min_match_pct" in rcfg and "fidelity_max_pnl_gap_pct" in rcfg
                and "trade_counts_from" in vcfg
                # 3.77 additions: the void-aware fidelity and the stale-day redo
                and "void_live" in inspect.getsource(_rl.fidelity)
                and "_done_enough" in dir(_rl) and "_stash_old_result" in dir(_rl) and "redo_before_version" in rcfg)
        out.append(_c("replay_fidelity_377", "Replay fidelity (3.77): the day's own buy / sell split fed into a replay's order flow, per-minute trade counts recorded, early IV chains rebuilt, a bar on the day against its live self",
                      ok76,
                      f"flow from the recording's volume + cvd per completed minute (trade counts recorded from "
                      f"{vcfg.get('trade_counts_from')}, older days 'approximate' - the minutes that traded); the chain a scanner asks for "
                      f"before its first recorded snapshot is rebuilt from the minute quotes, flagged 'rebuilt'; each replayed day is "
                      f"checked against its live day on the five paper accounts: trades matched both ways >= {rcfg.get('fidelity_min_match_pct')}%, "
                      f"P&L gap <= {rcfg.get('fidelity_max_pnl_gap_pct')}% of that day's total |trade P&L| (Replay Lab page, shadow - it shows, nothing trades on it)"))
    except Exception as e:
        out.append(_c("replay_fidelity_377", "Replay fidelity (3.77)", False, f"could not check: {e}"))
    try:                                             # 3.78: voids shown as void, a lagging quote never fills, the fidelity scores one retry
        import json as _json78
        from live import daybook as _db78, exitshadow as _xs78, paper as _pp78, bench as _bn78, state as _st78
        from lab import replaylab as _rl78
        q78 = _json78.loads((Path(__file__).resolve().parents[1] / "rules" / "quotes.json").read_text())
        fg78 = q78.get("fill_gap") or {}
        src_db = inspect.getsource(_db78.calendar) + inspect.getsource(_db78.build)
        src_xs = inspect.getsource(_xs78.build)
        src_pp_u = inspect.getsource(_pp78.PaperBook._update)
        src_bn_u = inspect.getsource(_bn78.Bench.update)
        ok78 = ('"void"' in src_db and "void" in src_db            # daybook: voids counted as void, not open
                and "_cache_fp" in src_xs and "day_cache_rows" in dir(_xs78)   # the day cache is tied to the counted set
                and fg78.get("valid_from") == "2026-12-18" and float(fg78.get("pct") or 0) > 0
                and _st78.fill_gap_for("2026-12-18") == 10.0        # the dated bullet is live from 18 Dec
                and _st78.fill_gap_for("2026-12-17") is None        # and quiet before that
                and "quote_lagged" in inspect.getsource(_pp78.PaperBook.try_open)      # paper: a lagging quote never fills a new open
                and "quote_lagged" in src_bn_u
                and "reason = self._reversal(t, und, peak, now)" in src_pp_u          # the lvl chart stop runs even on a lagged minute
                and 'not lagged and (c.get("reversal")' not in src_pp_u
                and "end of day" in src_bn_u and "time limit" in src_bn_u            # bench: force / end-of-day / time limit survive a lag
                and "fidelity_tries" in inspect.getsource(_rl78._done_enough)
                and "unscored_days" in inspect.getsource(_rl78.build_summary)
                and "_fg_cache" in inspect.getsource(_st78.fill_gap_for))            # the rules file is read once per day, not per tick
        out.append(_c("qa_378", "A void fill is shown as void (kept, never counted as open or in the money, the Pro month "
                                "cells included) and a quote far from its last price never fills a new open and skips the "
                                "trail / target / profit checks that minute - the stop loss, the lvl chart stop, the bench "
                                "force / end-of-day / time limit all keep working (rules/quotes.json fill_gap); a day whose "
                                "fidelity keeps failing scores one more time, then counts as done with its error shown (3.78)",
                      ok78, f"fill gap {fg78.get('pct')} % from {fg78.get('valid_from')} (the 17 Dec APLAPOLLO case: the trail "
                             f"armed on the lagging quote and exited 15 % below the last price, -Rs 924 x 3 accounts)"))
    except Exception as e:
        out.append(_c("qa_378", "QA fixes 3.78", False, f"could not check: {e}"))
    try:                                             # 3.79: an alert's option keeps streaming for keep_min minutes, inside the Upstox option budget
        import json as _json79
        from live import engine as _en79
        as79 = _json79.loads((Path(__file__).resolve().parents[1] / "rules" / "alert_stream.json").read_text())
        src79 = inspect.getsource(_en79.LiveEngine._alert_stream)
        kept79 = inspect.getsource(_en79.LiveEngine._kept_option_keys)
        ok79 = ("_alert_stream_holds" in inspect.getsource(_en79.LiveEngine._reset)
                and "_alert_stream_want" in kept79 and "self._alert_stream(a, now, lc)" in inspect.getsource(_en79.LiveEngine._emit)
                and "option_budget" in src79 and "max_extra" in src79                       # the cap is inside the Upstox budget
                and "_seed_later" in src79 and "ensure_live" not in src79 and "pinned.add" not in src79
                and as79.get("valid_from") and int(as79.get("max_extra") or 0) > 0 and int(as79.get("keep_min") or 0) > 0)
        out.append(_c("alert_stream_379", "A directional alert's option keeps streaming for keep_min minutes at the alert, "
                                          "at most max_extra alert options at once and inside the Upstox option budget; a paper "
                                          "trade that takes it holds it live on its own; an old alert is not re-offered when its "
                                          "quote arrives (3.79, rules/alert_stream.json)",
                      ok79, f"{as79.get('keep_min')} min, at most {as79.get('max_extra')} alert options at once, from "
                            f"{as79.get('valid_from')}"))
    except Exception as e:
        out.append(_c("alert_stream_379", "Alert option stream 3.79", False, f"could not check: {e}"))
    return out


def runtime_checks(engine=None, data_dir: str | Path = "data", jobs: dict | None = None) -> list:
    from lab import dhan_auto, dhan_budget, dhan_token
    out = []
    jobs = jobs or {}
    free = shutil.disk_usage(Path(data_dir)).free / 1e9
    out.append(_c("disk", "Enough free disk (10 GB+)", free >= 10, f"{free:.1f} GB free"))
    cap = getattr(engine, "_tape", None)
    if cap:
        status = cap.status()
        out.append(_c("session_writer", "Market data recorder", not status["error"] and not status["dropped"],
                      f"{status['ticks']:,} updates, {status['backlog']:,} queued, {status['dropped']} drops. "
                      + str(status["error"] or status.get("last_drop") or "")))
    from lab import market_limits as ml
    for broker, ledger in (("Dhan", ml.dhan), ("Upstox", ml.upstox)):
        paused = ledger.active()
        out.append(_c(broker.lower() + "_rest_pause", broker + " market data cooldown", not paused,
                      ", ".join(f"{k} paused for {v}s" for k,v in paused.items()) or "No active rate warning"))
    feed = getattr(engine, "feed", None)
    coverage = getattr(feed, "dhan_coverage", lambda: None)()
    if coverage and coverage["requested"]:
        out.append(_c("dhan_mapping", "Dhan market data coverage", coverage["mapped"] == coverage["requested"],
                      "{mapped:,} of {requested:,} requested keys mapped. {received:,} with a price seen this session.".format(**coverage)))
        active = getattr(engine, "trading_open", False) and getattr(feed, "dhan_switch", False)
        out.append(_c("dhan_receipts", "Recent Dhan price updates",
                      coverage["recent"] > 0 if active else None,
                      "{recent:,} of {mapped:,} mapped keys sent a price in the last {seconds:g}s. Quiet contracts may have no updates.".format(**coverage)))
    used = dhan_budget.used()
    out.append(_c("dhan_calls", "Dhan calls today under Stockway's daily cap", used < dhan_budget.DAY_LIMIT,
                  f"{used:,} of {dhan_budget.DAY_LIMIT:,}"))
    try:                                             # 3.76: bid / ask dropped as frozen today (names only)
        st76 = getattr(engine, "state", None)
        sq = dict(getattr(st76, "stale_quotes", {}) or {}) if st76 is not None else {}
        on = getattr(st76, "quote_max_age", None) if st76 is not None else None
        out.append(_c("quotes", "Frozen bid / ask dropped (paper fills use the price, accounts that need a live spread skip)",
                      True if on else None,
                      (f"on ({on:g} s); {len(sq)} option(s) had a frozen quote dropped this session" if on else
                       "off (before rules/quotes.json valid_from, or no live session yet)")))
    except Exception as e:
        out.append(_c("quotes", "Frozen bid / ask check", None, f"could not check: {e}"))
    try:                                             # 3.75: no secret left in a file; the needed ones set (names only)
        from radar import vault as _v75
        left75 = _v75.file_leftovers(Path(__file__).resolve().parents[1])
        miss75 = [n for n, (_, need) in _v75.NAMES.items() if need and not _v75.where(n)]
        ok75 = False if left75 else (None if miss75 or not _v75.keychain_ok() else True)
        out.append(_c("secrets", "Secrets in the Keychain, none in the app folder's files", ok75,
                      (f"still in files: {', '.join(f'{f}:{k}' for f, k in left75)} -> run tools/migrate_secrets.py; " if left75 else "")
                      + (f"not set: {', '.join(miss75)} (tools/check_secrets.py)" if miss75 else
                         "all needed ones set" if _v75.keychain_ok() else "no Keychain on this computer")))
    except Exception as e:
        out.append(_c("secrets", "Secrets in the Keychain", None, f"could not check: {e}"))
    tok = dhan_token.status()
    has_tok = bool(dhan_token.latest())
    out.append(_c("dhan_token", "Dhan token valid", (not tok.get("dead")) if has_tok else None,
                  "expired: TOTP will replace it" if tok.get("dead") and dhan_auto.load() else
                  "expired" if tok.get("dead") else f"valid till {tok.get('expires')}" if tok.get("expires") else
                  "no token saved" if not has_tok else "valid"))
    au = dhan_auto.status()
    out.append(_c("dhan_totp", "Dhan automatic login (TOTP) not stopped", (not au.get("blocked")) if au.get("on") else None,
                  "off" if not au.get("on") else f"stopped: {au.get('last_error')}" if au.get("blocked") else "on"))
    try:                                                  # 3.62: the last day's closes against the app's old close
        from . import closes as _cl62r
        r62 = (_cl62r.summary(data_dir) or {}).get("last")
        if r62:
            nf = (r62.get("index") or {}).get("NIFTY") or {}
            out.append(_c("closes_day", "Closing prices of the last session saved", True,
                          f"{r62['day']}: {'official' if r62.get('official') else 'after the auction'}, {r62['n']} symbols; "
                          f"the old close (last trade before 15:30) was {r62['median_pct']}% off on median, "
                          f"{r62['over']} more than {r62['flag_pct']}%"
                          + (f"; Nifty {nf['app']:,.2f} → {nf['close']:,.2f}" if nf else "")))
    except Exception:
        pass
    if engine is not None:
        subs = len(getattr(engine, "opt_subs", None) or [])
        budget = int((engine.cfg().get("live") or {}).get("option_budget") or 1900)
        out.append(_c("upstox_subs", "Upstox options streamed within the budget", subs <= budget if subs else None,
                      f"{subs:,} of {budget:,}" if subs else "scanner not running"))
        dp = getattr(engine, "depth", None)
        n = len(getattr(dp, "ids", {}) or {}) if dp else 0
        out.append(_c("dhan_depth", "Dhan order-book sockets ≤ 5", n <= 5 if dp else None, f"{n} socket(s)" if dp else "off"))
        out.append(_c("one_price_feed", "One live price feed (Upstox, the simulator or a replay)",
                      (engine.source in ("upstox", "sim", "replay")) if engine.running else None,
                      f"{engine.source}" if engine.running else "scanner not running"))
    if engine is not None and getattr(engine, "context", None) is not None and getattr(engine, "source", None) not in PRACTICE:
        cal = getattr(engine.context, "events_cal", None) or []
        out.append(_c("results_calendar", "Results calendar loaded (NSE board meetings)", bool(cal) or None,
                      f"{len(cal):,} upcoming board meetings" if cal else
                      (f"not loaded: {engine.context.errors.get('events')}" if engine.context.errors.get("events") else "loads with the market context")))
        dl = getattr(engine, "daily", None) or {}
        n_htf = sum(1 for k, v in dl.items() if isinstance(v, dict) and v.get("htf"))
        out.append(_c("daily_trend", "Daily / weekly trend known for the scanned symbols", (n_htf > 0) if engine.running else None,
                      f"{n_htf} symbols" if n_htf else "loads with the daily candles at start"))
    try:                                             # 3.11: the member stocks' history on disk, and live coverage
        from lab import idxflow as _ixf
        ms = _ixf.status(Path(data_dir))
        live_ix = (getattr(engine, "ixflow", None) or {}) if engine is not None else {}
        cov = {k: v.get("cover") for k, v in live_ix.items()}
        out.append(_c("index_volume_data", "Index members' recent 5-minute history on disk (for the usual volume)",
                      (ms["on_disk"] >= ms["stocks"] - len(ms.get("not_at_dhan") or [])) if ms["on_disk"] else None,
                      (f"{ms['on_disk']} of {ms['stocks']} stocks, {ms['first']} to {ms['last']}" if ms["on_disk"]
                       else "not fetched yet: the daily member refresh fetches them (Dhan login needed)")
                      + (f"; live weight with a price: " + ", ".join(f"{k} {round(100 * (v or 0))}%" for k, v in cov.items()) if cov else "")))
    except Exception as e:
        out.append(_c("index_volume_data", "Index members' history on disk", None, f"could not read: {e}"))
    try:                                             # 3.14: the 11:00 check's odds on disk
        from lab import extremes as _xt
        xs = _xt.status(Path(data_dir))
        out.append(_c("day_extremes_data", "11:00 check's odds built from the 1-minute history",
                      True if xs["syms"] else None,
                      (f"built {xs['built']}: " + ", ".join(f"{k} {v['days']} days ({v['from']} to {v['to']})" for k, v in xs["syms"].items()))
                      if xs["syms"] else "built at start-up or with tonight's Lab (needs data/history/<index>/minutes.parquet)"))
    except Exception as e:
        out.append(_c("day_extremes_data", "11:00 check's odds", None, f"could not read: {e}"))
    try:                                             # 3.16: the direction read's data sources (new connections)
        from lab import disha_facts as _df16
        st16 = _df16.status(Path(data_dir))
        import datetime as _dt16
        def _fresh(last, days=6):
            try:
                return (_dt16.date.today() - _dt16.date.fromisoformat(str(last)[:10])).days <= days
            except Exception:
                return False
        p16, g16, b16 = st16.get("participants") or {}, st16.get("global") or {}, st16.get("bhav") or {}
        ok_s = (_fresh(p16.get("last")) and _fresh(g16.get("last"))) if p16.get("days") else None
        out.append(_c("disha_sources", "Direction read's sources: NSE participant positions, global markets, bhavcopy (3.16)", ok_s,
                      f"NSE participant-wise OI (nsearchives.nseindia.com, free, no login; one CSV a day, 3 at a time, "
                      f"for the FII / client / pro positions): {p16.get('days', 0)} days to {p16.get('last') or '–'}; "
                      f"Yahoo Finance daily closes (query1.finance.yahoo.com, free, no login; 9 series once a night and once a morning): "
                      f"{g16.get('series', 0)} series to {g16.get('last') or '–'}; NSE F&O bhavcopy top-up (as the Lab's end-of-day "
                      f"download): {b16.get('days', 0)} days to {b16.get('last') or '–'}; market data only, nothing is sent"))
    except Exception as e:
        out.append(_c("disha_sources", "Direction read's sources", None, f"could not read: {e}"))
    if engine is not None and getattr(engine, "speed", None) is not None:   # 3.13: speed budgets right now
        sv = engine.speed.view()
        slow = sv.get("slow_now") or []
        out.append(_c("speed_budgets", "Every live part within its speed budget",
                      (not slow) if sv.get("last_check") else None,
                      ("slow now: " + ", ".join(slow)) if slow else
                      (f"checked {sum(r['checks'] for r in sv['rows'])} times today, all within budget"
                       if sv.get("last_check") else "checks while the market is open")))
    if engine is not None and getattr(engine, "fp", None) is not None:      # 3.12: footprint recording
        fpb = engine.fp
        age = (time.time() - fpb.saved_at) if fpb.saved_at else None
        out.append(_c("footprint_rec", "Footprint recording each trade by price",
                      True if fpb.n > 0 else (False if engine.running and getattr(engine, "trading_open", False) and fpb.keys else None),
                      f"{len(fpb.keys)} instruments, {fpb.n:,} trades today" + (f", saved {int(age // 60)} min ago" if age is not None else "")
                      if fpb.keys else "starts with the live scanner"))
    if engine is not None:
        hm = getattr(engine, "health", None)
        age = (time.time() - hm.last_check) if hm is not None and hm.last_check else None
        out.append(_c("health_monitor", "Health monitor watching (gaps, scanner, recording, disk, power)",
                      (age < 120) if age is not None else None,
                      f"last check {int(age)} s ago" if age is not None else "first check within a minute of starting"))
        rec = getattr(engine, "recorder", None)
        h = None
        if rec is not None and engine.running:
            try:
                h = rec.health()
            except Exception:
                h = None
        out.append(_c("vault_recording", "Today's market data is being recorded (prices, option chains, news)",
                      (bool(h.get("minutes")) if h else None),
                      (f"{h.get('minutes') or 0} minutes, {h.get('instruments') or 0} instruments, {h.get('chain_snaps') or 0} chain "
                       f"snapshots, {h.get('news') or 0} headlines" if h else "scanner not running")))
    sched = jobs.get("scheduler_age_s")
    out.append(_c("scheduler", "Background scheduler alive (auto-renew, auto-resume)",
                  (sched is not None and sched < 180) if sched is not None else None,
                  f"last tick {int(sched)} s ago" if sched is not None else "starting"))
    try:                                                   # 2.45: trade journeys (live/paths.py), built after each close
        from live import paths as _pa
        if _pa.db_path(data_dir).exists():
            _db = _pa.connect(data_dir, ro=True)
            last = _db.execute("SELECT day, n, note FROM path_days WHERE source='upstox' ORDER BY day DESC LIMIT 1").fetchone()
            _db.close()
        else:
            last = None
        out.append(_c("trade_paths", "Trade journeys built from each day's recording (every bench signal held to 15:15)",
                      (last is not None) if last is not None else None,
                      f"last day {last['day']}: {last['n']} signals" + (f" ({last['note']})" if last['note'] else "") if last
                      else "first run after the next close"))
    except Exception as e:
        out.append(_c("trade_paths", "Trade journeys readable", False, str(e)[:160]))
    try:                                                   # 2.43: strategy files (lab/packs.py): data only, checked on upload
        from lab import packs as _pk
        cur = _pk.current(data_dir, only_on=False)
        bad = [pid for pid, _e, res in cur if res.get("fatal")]
        n_on = sum(1 for _pid, e, _r in cur if e.get("on", True))
        out.append(_c("strategy_files", "Strategy files readable (uploaded on the Strategy Lab page; data only, never run as code)",
                      not bad if cur else None,
                      (f"{len(cur)} file(s), {n_on} on, {sum(len(r.get('rules', [])) for _p, _e, r in cur)} Lab rules"
                       + (f"; can't read: {', '.join(bad)}" if bad else "")) if cur else "no strategy files yet"))
    except Exception as e:
        out.append(_c("strategy_files", "Strategy files readable", False, str(e)[:160]))
    try:                                                   # 2.47: bigger-timeframe facts (lab/tfacts.py, rules/tf_facts.json)
        from lab import factory as _F, tfacts as _T
        cfg = _T.config()
        unknown = [ind for inds in (cfg.get("tfs") or {}).values() for ind in inds if ind not in _T.IND]
        cache = getattr(getattr(engine, "charts", None), "_tfh", {}) if engine is not None else {}
        have = sum(1 for v in cache.values() if v[1])
        out.append(_c("tf_facts", "Bigger-timeframe facts (15m / 30m / 1H, many days; history from Dhan 5-min bars, once a day per symbol)",
                      not unknown and len(_F.TF_FACTS) > 0,
                      f"{len(_F.TF_FACTS)} facts, {cfg.get('history_days')} days of history"
                      + (f"; live history ready for {have} symbol(s) today" if cache else "; fetched when a rule needs them")
                      + (f"; unknown indicators in rules/tf_facts.json: {', '.join(unknown)}" if unknown else "")))
    except Exception as e:
        out.append(_c("tf_facts", "Bigger-timeframe facts", False, str(e)[:160]))
    try:                                                   # 2.48: the NSE calendar (live/session.py, rules/market_calendar.json)
        import datetime as _dt
        from . import session as _S
        from .clock import IST as _IST
        now = _dt.datetime.now(_IST)
        v = _S.view(now)
        yr, nxt_yr = _S.holidays(now.year), _S.holidays(now.year + 1)
        late = now.month == 12 and not nxt_yr                 # next year's NSE holidays should be in by December
        # 3.17: NSE publishes next year's list in mid-December (12-23 Dec 2025 for 2026): a reminder until 24 Dec, then a fault
        ok_cal = (not v.get("error") and bool(yr)) and (None if late and now.day < 24 else not late)
        nx = v.get("next") or {}
        out.append(_c("market_calendar", "NSE calendar: the scanner starts and stops by it; no alert or paper trade outside a session",
                      ok_cal if ok_cal is not None else None,
                      (f"today: {v['today']['name']} {v['today']['open']}-{v['today']['close'][-5:]}" if v.get("today")
                       else "no session today" + (" (NSE holiday)" if v.get("holiday") else ""))
                      + (f"; next: {nx.get('open')}" if nx and not v.get("open_now") else "")
                      + f"; {len(yr)} holidays in {now.year}"
                      + (f"; add the {now.year + 1} NSE holidays to rules/health.json"
                         + (" (NSE usually publishes them in mid-December)" if now.day < 24 else "") if late else "")
                      + (f"; calendar file error: {v['error']}" if v.get("error") else "")))
    except Exception as e:
        out.append(_c("market_calendar", "NSE calendar", False, str(e)[:160]))
    try:                                                   # 3.48: the exchange's dated timings (CAS, F&O close, settlement)
        import datetime as _dt48
        from . import session as _S48, settlement as _st48, marketclock as _mc48, engine as _eng48
        from .clock import IST as _IST48
        from .record import Recorder as _R48
        d48 = _dt48.datetime.now(_IST48).date()
        e48 = _S48.era(d48)
        eras48 = _S48.cfg().get("eras") or []
        gift48 = _mc48.dated((_mc48.cfg().get("sessions") or {}).get("GIFT") or {}, _dt48.datetime.now(_dt48.timezone.utc))
        ok48 = (bool(eras48) and all(x.get("from") and x.get("fo_close") and x.get("settlement") for x in eras48)
                and e48.get("settlement") in ("close", "cas_close", "vwap_1500_1530")
                and hasattr(_R48, "snapshot_after_close") and callable(_st48.estimate)
                and "_record_after_close" in inspect.getsource(_eng48.LiveEngine._loop))
        out.append(_c("exchange_timings", "Exchange timings by date: closing auction, F&O close, expiry settlement (3.48)", ok48,
                      f"rules from {e48.get('from')}: stocks trade to {e48.get('cash_close')}, closing auction "
                      f"{'-'.join(e48['cas']) if e48.get('cas') else 'none'}, F&O to {e48.get('fo_close')} (index contracts "
                      f"expiring that day to {e48.get('expiring_index_close')}), settlement {e48.get('settlement')}; alerts and "
                      f"paper trades stop at the 15:30 close, prices recorded to "
                      f"{e48.get('fo_close') if _S48.cfg().get('after_close_recording') else '15:30'}; GIFT Nifty opens "
                      f"{gift48.get('open')}"))
    except Exception as e:
        out.append(_c("exchange_timings", "Exchange timings by date (3.48)", False, f"could not load: {e}"))
    try:                                                   # 3.49: world markets' hours, holidays and the 2026 changes
        import datetime as _dt49
        from . import marketclock as _mc49
        ss49 = _mc49.cfg().get("sessions") or {}
        y49 = _dt49.date.today().year
        us49 = ss49.get("US") or {}
        have49 = {str(x)[:4] for x in us49.get("holidays") or []}
        notes49 = [k for k, v in ss49.items() if v.get("note")]
        ok49 = {str(y49), str(y49 + 1)} <= have49 if _dt49.date.today().month == 12 else str(y49) in have49
        out.append(_c("world_hours", "World markets: hours, US holidays and early closes, the 2026 changes noted (3.49)", ok49,
                      f"US holidays known for {', '.join(sorted(have49)) or 'no year'}; notes on {', '.join(notes49)}; "
                      f"GIFT Nifty dated hours {'on' if (ss49.get('GIFT') or {}).get('since') else 'missing'}"
                      + ("" if ok49 else f"; add the NYSE holidays for {y49 + 1} to rules/market_hours.json")))
    except Exception as e:
        out.append(_c("world_hours", "World markets' hours (3.49)", False, f"could not load: {e}"))
    try:                                                   # 2.49: extra paper accounts (live/books.py, rules/paper_books.json)
        from . import books as _B
        c = _B.cfg()
        bk = {k: v for k, v in (c.get("books") or {}).items() if v.get("on", True)}
        bad = [k for k, v in bk.items() if not isinstance(v.get("pick"), dict)
               or (v.get("capital") is not None and not isinstance(v.get("capital"), (int, float)))]
        names = _B.active_names("upstox")
        out.append(_c("paper_books", "Paper accounts and independent balances",
                      not _B._C.get("error") and not bad,
                      ", ".join(names.values() if names else [v.get("name") or k for k, v in bk.items()]) + (f"; bad entries: {', '.join(bad)}" if bad else "")
                      + (f"; file error: {_B._C['error']}" if _B._C.get("error") else "")))
        v = _B.opening_rules()                              # 3.99: named in the list, but does the running app have it?
        bs = getattr(engine, "books", None) if engine is not None else None
        if v and bs is not None and _B.active_names(bs.source):
            ov = bs.openvol
            ok_ = ov is not None and ov.id in bs.books
            out.append(_c("opening_volume_live", "Opening Volume account is running", ok_,
                          (ov.why or f"today's list: {len(ov.picks(engine.clock.now()) or [])} stocks") if ok_ else "the account did not load, see the log"))
    except Exception as e:
        out.append(_c("paper_books", "Extra paper accounts", False, str(e)[:160]))
    try:                                                   # 2.52: the feed router (Upstox main, Kite backup + cross-check)
        from . import feeds as _F
        fc = _F.cfg()
        lc = ((engine.cfg() if engine is not None and hasattr(engine, "cfg") else {}) or {}).get("live") or {}
        mode = lc.get("feeds_failover") or fc.get("failover")
        rv = engine.feed.view() if engine is not None and getattr(engine, "feed", None) is not None and hasattr(engine.feed, "view") else None
        if _F._C.get("error") or mode not in ("on", "off", "shadow"):
            ok, det = False, f"rules/feeds.json: {_F._C.get('error') or 'failover must be on, off or shadow'}"
        elif not lc.get("kite_api_key"):
            ok, det = None, "Kite not set up (optional): Upstox alone, as before"
        elif rv is None:
            ok, det = None, f"Kite keys saved; failover {mode}; starts with the live scanner"
        else:
            b, cr = rv.get("backup") or {}, rv.get("cross") or {}
            ok = True if b.get("connected") else None
            det = (f"{b.get('message')}; failover {mode}"
                   + (f"; cross-check {cr.get('match_pct')}% of {cr.get('compared')} agree" if cr.get("compared") else ""))
        out.append(_c("feeds", "Live feeds: Upstox main, Kite backup and cross-check (market data only)", ok, det))
    except Exception as e:
        out.append(_c("feeds", "Live feeds", False, str(e)[:160]))
    try:                                                   # 2.71: speed: the feed process, the paper watcher, the quotes stream
        lc = ((engine.cfg() if engine is not None and hasattr(engine, "cfg") else {}) or {}).get("live") or {}
        running = bool(engine is not None and getattr(engine, "running", False))   # 2.79: after the close it is not slow
        prim = getattr(getattr(engine, "feed", None), "primary", None) if running else None
        rv = prim.view() if prim is not None and hasattr(prim, "view") else None
        want = lc.get("feed_reader", "process")
        if rv is None:
            ok, det = None, f"Upstox feed reader: {want} (starts with the live scanner)"
        else:
            ok = rv.get("mode") == want and (rv.get("alive") is not False)
            det = (f"Upstox feed reader: {rv.get('mode')}" + (f" (pid {rv['pid']})" if rv.get("pid") else "")
                   + (f", pipe delay {rv['pipe_ms']} ms" if rv.get("pipe_ms") is not None else "")
                   + (f", restarted {rv['restarts_10min']}x in 10 min" if rv.get("restarts_10min") else ""))
        lag = getattr(getattr(engine, "feed", None), "lag_ms", None) if running else None
        if lag is not None:
            det += f"; data delay {lag / 1000:.1f} s"
            if lag > 3000:
                ok = False
        stt = (getattr(engine, "status", {}) or {}) if engine is not None else {}
        pw = stt.get("paper_watch_ms")
        det += (f"; paper exits checked every {int(lc.get('paper_watch_ms', 250))} ms"
                + (f" (last check {pw} ms)" if pw is not None else "") + "; live quotes (/ws/quotes) and new alerts / paper "
                "changes (/ws/events) pushed to the pages")
        if running and stt.get("loop_p95_ms") is not None:   # 2.72: the analysis pass, the pages' refresh, the network worker
            det += f"; analysis pass {stt.get('loop_ms')} ms (95% within {stt['loop_p95_ms']} ms)"
            if stt["loop_p95_ms"] > 5000:
                ok = False
            sp = stt.get("slow_parts") or {}
            if sp.get("parts") and time.time() - sp.get("at", 0) < 900:
                det += "; last slow pass: " + ", ".join(f"{n} {v} ms" for n, v in sp["parts"])
        if running and stt.get("scan_ms") is not None:         # 2.81: off the loop, shown so a slow one is still seen
            det += f"; 5-minute scan {stt['scan_ms']} ms (own thread)"
        if running and stt.get("stats_ms") is not None:
            det += f"; scorecard {stt['stats_ms']} ms (own thread)"
        if stt.get("snapshot_ms") is not None:
            det += f"; page refresh {stt['snapshot_ms']} ms"
        nw = stt.get("net_worker") or {}
        if nw:
            det += f"; network worker: {nw.get('queued', 0)} waiting"
        out.append(_c("speed", "Live speed: Upstox feed in its own process, fast paper exits, live quotes to the pages", ok, det))
    except Exception as e:
        out.append(_c("speed", "Live speed", False, str(e)[:160]))
    return out
