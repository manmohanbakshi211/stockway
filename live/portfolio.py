"""Paper account routing. Select a source before entry and persist its exit on the trade."""
from __future__ import annotations

import datetime as dt
import math


def validate(cfg):
    p = cfg["portfolio"]
    ids = cfg["five"]["ids"]
    rows = p["routes"]
    if (p["id"] in [*cfg["books"], "main"] or p["primary"] != cfg["entry_only"]
            or dt.date.fromisoformat(p["selected_through"]) >= dt.date.fromisoformat(p["valid_from"])
            or len(rows) != len(ids) or {r["source"] for r in rows} != set(ids)):
        raise ValueError("Invalid paper portfolio sources or dates")
    for row in rows:
        sp = cfg["books"][row["source"]]
        if (not sp.get("five") or not row["alerts"] or not set(row["alerts"].values()) <= {"size15","own","all_trail"}
                or row["label"] != sp["name"].split()[0]):
            raise ValueError("Invalid paper portfolio route")
    return p


def choose(group, book, a, state, now):
    """One cash ledger. Use each source's gates, including its own share of the time budget."""
    from .books import _against_trend
    p = group.portfolio
    day = now.date().isoformat()
    if day < p["valid_from"]:
        return None, "before portfolio start"
    trades = [t for t in group.store.trades(source=book.source, limit=500) if t["day"] == day]
    if any(t["opt_key"] == a["option"]["key"] or (a.get("id") and t.get("alert_id") == a["id"]) for t in trades):
        return None, "already traded this alert or option today"
    reason = "alert outside the selected list"
    for row in p["routes"]:
        src = row["source"]
        if a["kind"] not in row["alerts"] or src not in group.templates:
            continue
        rules = group.templates[src]["pick"]
        why = (group.pick(src, a, ledger=book) or group._zone_why(rules, a, now, book)
               or group._spread_why(rules, a, state, book))
        if not why and rules.get("skip_against_trend_day") and _against_trend(a, now):
            why = "against today's trend day"
        if not why:
            limits = group.templates[src]["paper"]
            own = [t for t in trades if (t.get("mode") or "").startswith("route:"+row["label"]+":")]
            if len(own) >= limits["max_trades_day"] or sum(t["status"] == "open" for t in own) >= limits["max_open"]:
                why = "source trade limit"
            else:
                why = book._budget_why(own, now, limits)
        if not why:
            return row, None
        reason = row["label"]+" · "+why
    return None, reason


def opening(engine, sym, now):
    """Require the complete opening window, even when the feed starts late."""
    from . import nazar, openfacts, session
    c = openfacts.cfg()
    start, _ = session.bounds(now.date().isoformat())
    n = int(c["first_min"])
    if now.timestamp() < start + 60*n:
        return "early"
    bars = engine.charts.today_bars(sym)
    if not nazar.opening_range(bars, start, n):
        return "missing"
    rows = openfacts.size_today(engine, [sym], at_time=now, bars={sym: bars}).get("rows", [])
    return rows[0]["size"] if rows else "missing"


def prepare(group, row, a, data, state, now, bk):
    """Freeze the decision once. A full trail replaces all of the quick-exit rules."""
    from lab.exits import PREM_STOP, risk_pts
    from . import exitshadow
    policy = row["alerts"][a["kind"]] if "alerts" in row else row["exit"]
    choice = policy
    if policy == "size15":
        try:
            size = group.opening(a["sym"], now) if group.opening else "missing"
        except Exception as exc:
            group.log(f"Opening size unavailable for {a['sym']}: {exc}")
            size = "missing"
        choice = "big" if size == "big" else "base_"+size
    if choice in ("big", "all_trail"):
        style = exitshadow.cfg()["style"]
        risk = float((data.get("plan_R") or {}).get(style) or 0)
        und = state.get(a.get("und_key"))
        atr = float((data.get("chart") or {}).get("atr") or 0)
        if atr > 0 and und and und.ltp:
            risk = risk_pts(style, und.ltp, 1 if a["direction"] == "up" else -1, atr, und.ltp-atr, und.ltp+atr)
        if not math.isfinite(risk) or risk <= 0 or not (und and und.ltp and und.ltp > 0):
            return "trail needs chart risk and underlying price"
        # Never increase the original number of lots when switching to a wider chart stop.
        sp = group.templates[row["source"]]
        sizing = {**sp["risk_size"], "stop_cap_pct": PREM_STOP}
        stop = und.ltp + (-risk if a["direction"] == "up" else risk)
        sized = {**a, "data": {**data, "levels": {"stop": stop}}}
        lots, why = group._risk_lots(bk, sized, state, sizing)
        if not lots:
            return why
        data["risk"] = {**data["risk"], "lots": min(lots, data["risk"]["lots"])}
        data["factory"] = {"plan": {"style": style, "R": risk}}
    opt = a["option"]
    quote = state.get(opt["key"])
    if (quote.ask or quote.ltp) * opt["lot"] > bk.cfg["capital"] * group.templates[row["source"]]["risk_size"]["max_premium_pct"] / 100:
        return "one lot exceeds the premium limit"
    data["paper_route"] = f'route:{row["label"]}:{choice}'
    return None
