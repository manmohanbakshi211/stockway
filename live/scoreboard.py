"""3.21 Trials scoreboard: everything on trial in one place, what it is measured against, and where it stands.

Mandeep, 2 Dec 2026 ("kya tangled hain ... kaise system zada effective strong or clear"): 20+ pieces run on trial, each on
its own tab, with no one place that says which is winning, which is losing and when each is decided. This page only
reads what the app already keeps (paper accounts' scorecard against the main account (3.05), the shadow trials (2.x),
the day-type / Disha / Day Router / strict / situation models, the alert quality shadow (3.19)) plus the base the
results stand on: market minutes without prices (internet / feed), the app not running, the AI allowance, paper trades
skipped for lack of money. It decides nothing by itself: the 3.05 rule still retires an account that is behind the main
account AND losing money after 20 market days.

Status words: win (ahead of its yardstick and making money), lose (behind it and losing), mixed (one of the two),
learning (not enough data yet), waiting (nothing to measure yet), idle (no trade for 7+ market days), off (switched off;
record kept).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .clock import IST


def _j(p: Path) -> dict:
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}


def _market_days_after(day: dt.date, n: int) -> dt.date:
    d = day
    while n > 0:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def _rs(x) -> str:
    try:
        return f"₹{float(x):+,.0f}"
    except (TypeError, ValueError):
        return "–"


def accounts(e, src: str, today: str) -> list:
    from . import books as B
    rows = B.scorecard(e.store, src, today)
    ret = B.retired(e.data_dir)["retired"]
    last_day = {}
    try:
        from .store import reading
        with reading(e.store) as db:
            for s, d in db.execute("SELECT source, MAX(day) FROM paper WHERE source LIKE ? GROUP BY source", (src + "#%",)):
                last_day[s.split("#", 1)[1]] = d
    except Exception:
        pass
    bk = getattr(getattr(e, "books", None), "books", {}) or {}
    t = dt.date.fromisoformat(today)
    idle_cut = t
    for _ in range(7):
        idle_cut -= dt.timedelta(days=1)
        while idle_cut.weekday() >= 5:
            idle_cut -= dt.timedelta(days=1)
    out = []
    for r in rows:
        bid = r["id"]
        need, days = int(r.get("need") or 20), int(r.get("days") or 0)
        if bid in ret:
            st, res = "off", f"switched off {ret[bid].get('since')}: {ret[bid].get('why')}"
        elif not days:
            st, res = "waiting", "no trade yet (its rule hasn't matched)"
        else:
            res = f"{_rs(r['net'])} vs main {_rs(r['main_net'])} on the same {days} days ({r['ahead_days']} ahead, {r['behind_days']} behind)"
            net, diff = float(r.get("net") or 0), float(r.get("diff") or 0)
            if r["verdict"] == "learning":
                st = "learning"
            elif diff > 0 and net > 0:
                st = "win"
            elif diff < 0 and net < 0:
                st = "lose"
            else:
                st = "mixed"                             # ahead of main but losing, or behind main but making money
            if (last_day.get(bid) or "") < idle_cut.isoformat():
                st = "idle"
        sk = getattr(bk.get(bid), "skipped", None) or {}
        money = sum(v for k, v in sk.items() if "money" in str(k).lower())
        due = (_market_days_after(t, need - days).isoformat() if days and days < need else None)
        out.append({"group": "Paper accounts", "id": bid, "name": r.get("name") or bid, "status": st, "result": res,
                    "since": r.get("since"), "days": days, "need": need, "trades": r.get("trades", 0),
                    "net": r.get("net"), "diff": r.get("diff"), "decided": f"{days} of {need} market days vs the main account",
                    "due": due, "last_trade": last_day.get(bid),
                    "skipped_money_today": money or None})
    return out


def shadow(e, src: str) -> list:
    from . import trials
    try:
        b = trials.board(e.store, src)
    except Exception:
        return []
    out = []
    for k in b.get("kinds") or []:
        g, ar = int(k.get("graded") or 0), k.get("avg_r")
        st = "learning" if g < 30 or ar is None else ("win" if ar > 0.1 else "lose" if ar < 0 else "learning")
        out.append({"group": "Shadow signals", "id": k["kind"] + (f":{k['variant']}" if k.get("variant") else ""),
                    "name": k.get("label") or k["kind"], "status": st,
                    "result": f"{g} graded, hit first {k.get('hit_rate') if k.get('hit_rate') is not None else '–'}%, "
                              f"average {ar if ar is not None else '–'} R over {k.get('days')} days",
                    "decided": "recorded and graded only; promoted only when it beats the current alerts on enough days"})
    return out


def judges(e, src: str, today: str) -> list:
    d = Path(e.data_dir)
    out = []
    dtp = _j(d / "daytype.json")
    if dtp:
        w = dtp.get("walk") or {}
        acc_ok = (w.get("accuracy") or 0) >= (w.get("base_accuracy") or 0)
        out.append({"group": "Judges and models", "id": "daytype", "name": "Day type (trend / range / quiet at 9:45)",
                    "status": ("win" if acc_ok else "mixed") if dtp.get("trusted") else "learning",
                    "result": f"probabilities better than the usual mix (log-loss skill {w.get('logloss_skill', '–')}%); "
                              f"right {w.get('accuracy', '–')}% vs {w.get('base_accuracy', '–')}% always-the-usual; "
                              f"{w.get('tested_days', '–')} days never seen",
                    "decided": "trusted when it beats the usual on log-loss on months it never saw (rules/daytype.json)"})
    dsh = _j(d / "disha.json")
    for at, cp in sorted((dsh.get("checkpoints") or {}).items(), key=lambda kv: int(kv[0])):
        ch = cp.get("champion") or {}
        hv = ch.get("halves") or [{}, {}]
        out.append({"group": "Judges and models", "id": f"disha_{at}", "name": f"Disha at {cp.get('hhmm') or at} (rest-of-day direction)",
                    "status": "win" if cp.get("trusted") else ("lose" if (ch.get("acc") or 0) <= (ch.get("acc_base") or 0) else "learning"),
                    "result": f"right {ch.get('acc', '–')}% vs {ch.get('acc_base', '–')}% base; halves {hv[0].get('acc', '–')}% / "
                              f"{hv[-1].get('acc', '–')}%; confident {ch.get('acc_conf', '–')}%",
                    "decided": "trusted at 54%+ (56% when confident) on both halves of 200+ days (rules/disha.json)"})
    rl = _j(d / "router_lab.json")
    if rl.get("variants"):
        v = rl["variants"]
        best = max(v.items(), key=lambda kv: kv[1].get("avg_day") or -1e9)
        r0 = v.get("router") or {}
        out.append({"group": "Judges and models", "id": "router_lab", "name": "Day Router (Lab, every variant on the same days)",
                    "status": "win" if (r0.get("avg_day") or 0) > 0 and best[0] == "router" else "lose" if (r0.get("avg_day") or 0) <= 0 else "learning",
                    "result": f"router {_rs(r0.get('avg_day'))}/day; best: {best[0]} {_rs(best[1].get('avg_day'))}/day "
                              f"over {rl.get('days')} days",
                    "decided": "the paper accounts Day Router / Day Router · sells only are the live test"})
    stc = _j(d / "strict.json")
    if stc:
        n_ = lambda x: len(x) if isinstance(x, (list, dict)) else int(x or 0)
        out.append({"group": "Judges and models", "id": "strict", "name": "Strict test (every bench setup, multiple-testing bar)",
                    "status": "win" if n_(stc.get("passing")) else "waiting",
                    "result": f"{n_(stc.get('passing'))} of {n_(stc.get('setups'))} setups pass ({stc.get('days')} days)",
                    "decided": "the Strict account trades only setups that pass"})
    sit = _j(d / "situation.json")
    if sit:
        out.append({"group": "Judges and models", "id": "situation", "name": "Situation picker (which rule in which market)",
                    "status": "win" if sit.get("beats_holdout") else "lose",
                    "result": "beats taking every signal on the holdout" if sit.get("beats_holdout") else
                              "does not beat taking every signal on the holdout",
                    "decided": "the Auto pick account trades it only when it beats"})
    dc = _j(d / "decision_check.json")
    if dc.get("total"):
        tq, ts_ = dc["total"].get("q") or {}, dc["total"].get("s") or {}
        out.append({"group": "Judges and models", "id": "decision", "name": "Decision score (quality + risk + regime + day type + Disha)",
                    "status": "win" if dc.get("verdict") == "wins" else "lose",
                    "result": f"its top alerts {ts_.get('avg', '–')}% vs the quality score's {tq.get('avg', '–')}% on the same "
                              f"{ts_.get('n', 0)} alerts; better on {dc.get('won_days', 0)} of {len(dc.get('by_day') or [])} days",
                    "decided": "re-checked every day after the close (walk-forward); replaces the quality score only if it wins, your call"})
    try:
        from . import quality as QL
        since = str(_j(QL.RULES).get("valid_from") or today)[:10]
        t = QL.compare(d / "live.db", since, src).get("total") or {}
        o, n = t.get("old") or {}, t.get("new") or {}
        g = min(int(o.get("graded") or 0), int(n.get("graded") or 0))
        st = "learning" if g < 200 else ("win" if (n.get("avg") or -99) > (o.get("avg") or -99) else "lose")
        v = t.get("vwap") or {}
        gv = min(int(v.get("graded") or 0), int(n.get("graded") or 0))
        out.append({"group": "Judges and models", "id": "quality_vwap", "name": "Quality + right side of VWAP vs the quality list",
                    "status": ("waiting" if not v.get("n") else "learning" if gv < 200 else
                               "win" if (v.get("avg") or -99) > (n.get("avg") or -99) else "lose"),
                    "result": (f"{v['avg']:+.2f}% ({v.get('graded', 0)} graded) vs the quality list {n['avg']:+.2f}%"
                               if v.get("avg") is not None and n.get("avg") is not None else f"shadow since {since}: nothing graded yet"),
                    "decided": "the Quality pick account takes this filter only if it wins over 1-2 weeks (your call)"})
        gt = t.get("gate") or {}
        gg = min(int(gt.get("graded") or 0), int(v.get("graded") or 0))
        out.append({"group": "Judges and models", "id": "quality_gate", "name": "Quality + VWAP side + with the Nifty vs Quality + VWAP side",
                    "status": ("waiting" if not gt.get("n") else "learning" if gg < 200 else
                               "win" if (gt.get("avg") or -99) > (v.get("avg") or -99) else "lose"),
                    "result": (f"{gt['avg']:+.2f}% ({gt.get('graded', 0)} graded) vs {v['avg']:+.2f}%"
                               if gt.get("avg") is not None and v.get("avg") is not None else f"shadow since {since}: nothing graded yet"),
                    "decided": "shadow only; a filter for the Quality pick account only if it wins (your call)"})
        out.append({"group": "Judges and models", "id": "alert_quality", "name": "Alert quality score vs Telegram's strength 3+",
                    "status": st if (o.get("n") or n.get("n")) else "waiting",
                    "result": (f"quality list {n['avg']:+.2f}% ({n.get('graded', 0)} graded) vs Telegram {o['avg']:+.2f}% "
                               f"({o.get('graded', 0)} graded), option 60 min later" if n.get("avg") is not None and o.get("avg") is not None
                               else f"shadow since {since}: no graded alerts with a score yet"),
                    "decided": "Telegram switches only if the quality list wins over the shadow weeks (your call)"})
    except Exception:
        pass
    return out


def base(e, today: str) -> dict:
    t = dt.date.fromisoformat(today)
    days, d = [], t
    while len(days) < 5:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d -= dt.timedelta(days=1)
    rows = []
    for day in days:
        sil = e.store.get(f"health:silent:{day}", []) or []
        gaps = e.store.get(f"health:gaps:{day}", []) or []
        rows.append({"day": day, "no_price_mins": round(min(375.0, sum(float(g.get("mins") or 0) for g in sil)), 1),
                     "no_price_times": len(sil),
                     "app_down_mins": round(min(375.0, sum(float(g.get("market_mins") or 0) for g in gaps)), 1)})
    ai = getattr(e, "ai", None)
    aiv = {}
    if ai is not None:
        try:
            c = ai.cfg()
            pro = c.get("provider") == "claude_pro"
            pu = getattr(ai, "paused_until", 0) or 0
            aiv = {"on": bool(ai.enabled()), "used": ai.used if ai.day == dt.date.today() else 0,
                   "limit": int(c.get("daily_limit") or (80 if pro else 200)),
                   "auto_used": ai.used_auto if ai.day == dt.date.today() else 0,
                   "auto_limit": int(c.get("pro_auto_per_day") or 12) if pro else None,
                   "paused_until": dt.datetime.fromtimestamp(pu, IST).strftime("%H:%M") if pu > dt.datetime.now().timestamp() else None,
                   "last_error": (ai.last_error or "")[:160] or None}
        except Exception:
            aiv = {}
    hs = {}
    try:
        hs = dict((getattr(e, "health", None).state) or {})
    except Exception:
        pass
    return {"days": rows, "ai": aiv, "feed_now": hs.get("feed"), "power": hs.get("power")}


def capture(e) -> dict | None:
    """3.26: the excursion book (live/excursion.py): how much of each trade's best price each account kept, and the
    system with one trade per option per day. Read from data/excursion.json (made once a day after the close)."""
    try:
        from . import excursion as X
        x = X.summary(e.data_dir)
    except Exception:
        return None
    if not x:
        return None
    specs = getattr(getattr(e, "books", None), "specs", {}) or {}
    if not specs:
        try:
            from .books import cfg as _bcfg
            specs = _bcfg().get("books") or {}
        except Exception:
            specs = {}
    for a in x.get("accounts") or []:
        a["name"] = "Main account" if a["acct"] == "main" else (specs.get(a["acct"]) or {}).get("name") or a["acct"]
    return {k: x.get(k) for k in ("made", "give_min", "trades", "accounts", "system")}


def build(e) -> dict:
    src = e._real_source()
    today = e.clock.now().date().isoformat()
    acc = accounts(e, src, today)
    items = acc + judges(e, src, today) + shadow(e, src)
    cnt = {}
    for it in items:
        cnt[it["status"]] = cnt.get(it["status"], 0) + 1
    return {"day": today, "counts": cnt, "items": items, "base": base(e, today), "capture": capture(e),
            "note": "Reads what the app already keeps; decides nothing by itself. Paper accounts are measured against the "
                    "main account on the same days (3.05: after 20 market days, behind AND losing money = switched off, "
                    "record kept); shadow signals by their own graded record; the models on days they never saw."}
