"""Paper A challenger. No orders or paper writes. Frozen alert facts, closed bars, delayed quotes."""
from __future__ import annotations

import json
import math
import os
from collections import Counter, defaultdict
from pathlib import Path

from . import funnel, inplay, nazar, provotes, session
from .practice import is_practice

RULES = Path(__file__).resolve().parents[1] / "rules" / "buyer_trial.json"


def config():
    c = json.loads(RULES.read_text())
    if c.get("shadow") is not True or not (0 < c["risk"] <= c["max_open_risk"] <= c["loss_budget"] < 1):
        raise ValueError("invalid shadow risk policy")
    return c


def capture(e, a, now):
    """Small point-in-time context only. No recalculation from the next session's watchlist."""
    from lab import daytype
    sym = a["sym"]
    d = a.get("data") or {}
    if is_practice(e.source) and not (e.source == "replay" and
            getattr(getattr(e, "books", None), "replay_day", None) == now.date().isoformat()
            and a.get("source") == "replay" and a.get("day") == now.date().isoformat()):
        return
    if not a.get("option") or (d.get("ta") or {}).get("grade") not in e._trial_grades:
        return
    nz = getattr(e, "nazar", None)
    watched = False
    if nz:
        with nz.lock:
            watched = nz.state.get("for_day") == now.date().isoformat() and any(
                i.get("sym") == sym and (i.get("base") or not i.get("next"))       # 4.01: the names added for the next
                for i in nz.state.get("items", {}).values())                      # session don't change this test
    sector = e.context.sector_of(sym) if e.context else None
    trend = daytype.trend_now(daytype.ctx_index(sym), now.timestamp()) or {}
    d["trial_context"] = {"quoted": e.state.fresh_quote(a["option"]["key"]), "watch": watched, "sector": sector, "trend": trend.get("dir"),
                          "index": bool(a.get("is_index")), "observed": max(now.timestamp(), e.clock.ts())}
    if now.date().isoformat() >= config().get("prev_from", "9999"):       # 4.03: without yesterday's high and low the sweep never fired
        prev = ((getattr(e, "daily", None) or {}).get(sym) or {}).get("prev") or {}
        d["trial_context"]["prev"] = {k: prev[k] for k in ("h", "l", "c") if positive(prev.get(k))}


def positive(x):
    return isinstance(x, (float, int)) and math.isfinite(x) and x > 0


def evaluate(a, tape, start, watch, c):
    """Group correlated votes into a single setup. Missing required evidence fails closed."""
    d, o = a["data"], a["option"]
    ctx = d.get("trial_context") or {}
    side = {"up": 1, "down": -1}.get(a["direction"])
    if not side or not o or o.get("side") != ("CE" if side > 0 else "PE") or not o.get("key") or not positive(o.get("lot")):
        return "contract"
    if d.get("muted") or (d.get("event_risk") or {}).get("level") in c["avoid_events"]:
        return "muted or event"
    if ctx.get("quoted") is False:
        return "no quote at signal"
    if ctx.get("trend") == -side:
        return "against confirmed day trend"
    ta = d.get("ta") or {}
    checks = {r["id"]: r["ok"] for r in ta.get("checks", [])}
    lv = d.get("levels") or {}
    if ta.get("grade") not in c["grades"] or any(checks.get(k) is not True for k in ("vwap", "trend15", "flow")):
        return "technical"
    stop, spot, target = lv.get("stop"), a.get("price"), lv.get("target")
    if not all(map(positive, (spot, stop, target))) or side*(spot-stop) <= 0 or side*(target-spot) < c["min_reward_risk"]*abs(spot-stop):
        return "chart risk"
    ix = d.get("ixflow") or {}
    index = ctx.get("index", bool(ix))
    if index:
        if (not ix or (ix.get("cover") or 0) < c["index_coverage"] or (ix.get("rvol_bar") or 0) < c["index_pace"]
                or (ix.get("breadth") or 0)*side <= 0 or (ix.get("delta_5m") or 0)*side <= 0):
            return "index participation"
    elif checks.get("volume") is not True:
        return "volume"
    n = int((a["ts"] - start) // 300)
    if n < 2 or n > len(tape) or not all(tape[:n]):
        return "incomplete candles"
    bars = dict(zip("ohlcv", zip(*tape[:n])))
    close = bars["c"]
    if side*(close[-1]-stop) <= 0:
        return "invalidated"
    length = c["opening_minutes"]
    if length <= 0 or length % 5 or n*5 < length:
        return "range unavailable"
    edge = max(bars["h"][:length//5]) if side > 0 else min(bars["l"][:length//5])
    outside = side*(close[-1]-edge) > 0
    if (checks.get("orange") or a["kind"] == "orb") and not outside:
        return "range unconfirmed"
    tr = [max(h, p)-min(l, p) for h, l, p in zip(bars["h"], bars["l"], (close[0],)+close[:-1])]
    tr = tr[-c["atr_bars"]:]
    level = d.get("level")
    v = provotes.compute(bars, side, level=level if positive(level) else edge, atr=sum(tr)/len(tr), prev=ctx.get("prev"))
    if not v or any(v.get(k, 0) < 0 for k in c["trap"]):
        return "trap or missing votes"
    setup = next((k for k, group in c["setups"].items() if any(v.get(j) == 1 for j in group)), None)
    if not setup and ta["grade"] == "A" and outside and v.get("ema_stack_5_10") == 1:
        setup = "continuation"
    if not setup:
        return "no confirmed setup"
    watched = ctx.get("watch") or (a["ts"] >= watch.get("made", math.inf) and a["sym"] in watch.get("names", ()))
    return dict(id=a["id"], sym=a["sym"], key=o["key"], lot=int(o["lot"]), side=side, stop=stop,
                setup=setup, index=index, sector=ctx.get("sector"), grade=ta["grade"], watch=bool(watched),
                rank=(ta["grade"] == "A", bool(watched), abs(target-spot)/abs(spot-stop)))


def aggregate(rows, start, end):
    """Only complete exchange-aligned 5m candles. Gaps or duplicates never shift an interval."""
    buckets = defaultdict(list)
    for t, o, h, l, p, v in rows:
        if start <= t < end:
            buckets[int((t-start)//300)].append((t, o, h, l, p, v))
    tape = []
    for i in range(int((end-start)//300)):
        group = buckets[i]
        valid = ([x[0] for x in group] == [start+i*300+j*60 for j in range(5)]
                 and all(0 < l <= min(o, p) <= max(o, p) <= h and math.isfinite(h) for _, o, h, l, p, _ in group))
        tape.append((group[0][1], max(r[2] for r in group), min(r[3] for r in group),
                     group[-1][4], sum(r[5] for r in group)) if valid else None)
    return tape


def priority(item):
    row, _, spread = item
    return row["rank"], -spread, -row["id"]


def lot_loss(price, lot, day, c):
    from lab.engine import charge_amount
    return price*lot*c["hard_stop"] + charge_amount(price*lot, price*lot, 2, day)


def size_lots(capital, net, risk, free, px, lot, day, c):
    budget = min(c["risk"]*capital, c["max_open_risk"]*capital-risk,
                 c["loss_budget"]*capital+min(0, net)-risk)
    cash = min(capital*c["max_premium"], free)
    return int(min(budget//lot_loss(px, lot, day, c), cash//(px*lot)))


def simulate(batch, quotes, bars, start, end, capital, day, c, counts):
    """Walk forward, mark open risk before admitting entries. No future path used for selection."""
    from lab.engine import charge_amount
    opened, used, closed = {}, set(), []
    net, peak, dd = 0., 0., 0.
    halted = False
    cutoff = end - c["exit_before_close"]*60
    for t in range(start, end, 60):
        for sym, p in list(opened.items()):
            quote = quotes.get((t, p["key"]))
            if not quote:
                if t-p["last"] >= 60*c["max_quote_gap"]:
                    p["pending"] = "quote gap"
                    halted = True
                continue
            bid, ask = quote
            p["last"] = t
            px = bid*(1-c["slip"])
            gain = px/p["entry"]-1
            p["best"] = max(p["best"], gain)
            reason = p.get("pending")
            if not reason:
                if gain <= -c["hard_stop"]:
                    reason = "premium stop"
                elif p["best"] >= c["arm"] and gain <= c["keep"]*p["best"]:
                    reason = "trail"
                elif (t-start) % 300 == 0:
                    bar = bars[sym][(t-start)//300-1]
                    if bar and p["side"]*(bar[3]-p["stop"]) <= 0:
                        reason = "chart stop"
                    elif bar and p["best"] >= c["arm"] and p["side"]*(bar[3]-bar[0]) < 0:
                        reason = "reversal"
                if t >= cutoff or t-p["time"] >= c["max_minutes"]*60:
                    reason = reason or "time"
                if reason:
                    p["pending"] = reason  # next quote, no same-snapshot trigger and fill
                continue
            def result(q):
                return (px-p["entry"])*q-charge_amount(p["entry"]*q, px*q, 2, day)
            profit = result(p["qty"])
            net += profit
            peak = max(net, peak)
            dd = max(dd, peak-net)
            closed.append(dict(id=p["id"], sym=sym, setup=p["setup"], grade=p["grade"], watched=p["watch"],
                               entry_ts=p["time"], exit_ts=t, qty=p["qty"], entry=round(p["entry"], 4),
                               exit=round(px, 4), reason=reason, net=round(profit, 2), one_lot=round(result(p["lot"]), 2)))
            del opened[sym]
        if not batch.get(t):
            continue
        pool = []
        for row in batch[t]:
            q = quotes.get((t, row["key"]))
            if not q:
                counts["no quote"] += 1
                continue
            bid, ask = q
            spread = (ask-bid)/ask
            if spread > c["index_spread" if row["index"] else "stock_spread"]:
                counts["spread"] += 1
                continue
            pool.append((row, ask, spread))
        taken = 0
        for row, ask, spread in sorted(pool, key=priority, reverse=True):
            sym, lot = row["sym"], row["lot"]
            if sym in used:
                counts["duplicate"] += 1
                continue
            if halted or any(p["last"] < t for p in opened.values()) or len(used) >= c["max_trades"] or len(opened) >= c["max_open"] or taken >= c["per_bar"]:
                counts["capacity or halt"] += 1
                continue
            if c["one_sector"] and row["sector"] and any(r["sector"] == row["sector"] for r in opened.values()):
                counts["sector"] += 1
                continue
            px = ask*(1+c["slip"])
            spent = sum(p["qty"]*p["entry"] for p in opened.values())
            risk = sum(p["risk"] for p in opened.values())
            loss = lot_loss(px, lot, day, c)
            lots = size_lots(capital, net, risk, capital+net-spent, px, lot, day, c)
            if lots < 1:
                counts["risk or capital"] += 1
                continue
            used.add(sym)
            taken += 1
            opened[sym] = dict(row, entry=px, time=t, last=t, risk=lots*loss, qty=lots*lot, best=0.)
    return dict(trades=closed, unresolved=sorted(opened), quote_halt=halted, booked_drawdown=round(dd, 2),
                net=None if opened else round(net, 2), reasons=dict(counts))

def analyse(data_dir, source, day, alerts, trades, capital, c):
    """One finalized day. Historical runs are diagnostics, never forward evidence."""
    import pandas as pd
    from lab import histwin
    from lab.engine import charge_amount
    if is_practice(source) or day < max(histwin.since().isoformat(), c["fresh_from"]):
        raise ValueError("outside fresh recorded window")
    start, end = map(int, session.bounds(day))
    root = Path(data_dir) / "recordings"
    watch = inplay.load(data_dir, day) or {}
    frozen = {"made": watch.get("made") or math.inf, "names": {r["sym"] for r in watch.get("rows", [])}}
    batch, counts, needed = defaultdict(list), Counter(), set()
    pending, missing, reconstructed = [], 0, 0
    c = dict(c, opening_minutes=int(nazar.cfg()["triggers"]["orb_break"]["orb_min"]))
    for a in alerts:
        if a.get("day") != day or a.get("source") != source or not a.get("option"):
            continue
        d = a.get("data") or {}
        if not d.get("ta") and day < c["valid_from"]:
            d = {**d, "ta": funnel.grade(a)}
            a = {**a, "data": d}
            reconstructed += 1
        if (d.get("ta") or {}).get("grade") not in c["grades"]:
            counts["grade"] += 1
            continue
        ctx = d.get("trial_context") or {}
        if not ctx or not ctx.get("observed"):
            missing += 1
            if day >= c["valid_from"]:
                counts["missing context"] += 1
                continue
        observed = max(a["ts"], ctx.get("observed", 0))
        t = int(observed//60+1)*60
        if observed < start+c["first_minute"]*60 or t >= end-c["last_before_close"]*60:
            counts["time"] += 1
            continue
        pending.append((a, t))
        needed.add(a["sym"])
    frame = pd.read_parquet(root/f"{source}_{day}_bars.parquet").sort_values("t")
    bars = {s: aggregate(g[["t","o","h","l","c","v"]].itertuples(index=False, name=None), start, end)
            for s, g in frame[frame.sym.isin(needed)].groupby("sym")}
    keys = set()
    errors = []
    for a, t in pending:
        try:
            r = evaluate(a, bars.get(a["sym"], []), start, frozen, c)
            if isinstance(r, str):
                counts[r] += 1
                continue
            batch[t].append(r)
            keys.add(r["key"])
        except Exception as exc:
            counts["failed"] += 1
            if len(errors) < 3:
                errors.append([a["id"], str(exc)[:150]])
    file = root/f"{source}_{day}_minutes.parquet"
    quotes = {}
    coverage = pd.read_parquet(file, columns=["ts"])["ts"]
    missing_minutes = len(set(range(start, end, 60)) - set(coverage.unique()))
    if keys:
        f = pd.read_parquet(file, columns=["ts","key","bid","ask"], filters=[("key","in",sorted(keys))])
        f = f.drop_duplicates(["ts","key"], keep=False)
        for t, key, b, a in f.itertuples(index=False, name=None):
            if positive(b) and positive(a) and b <= a:
                quotes[(t, key)] = (b, a)
        quality = root/f"{source}_{day}_quality.parquet"
        if quality.is_file():
            issues = pd.read_parquet(quality, columns=["ts", "key"])
            for t, key in issues.itertuples(index=False, name=None):
                quotes.pop((int(t//60)*60, key), None)
    result = simulate(batch, quotes, bars, start, end, capital, day, c, counts)
    actual = [t for t in trades if t["day"] == day and t["source"] == source+"#five_conviction"]
    done = [t for t in actual if t["status"] == "closed"]
    def one(t):
        q = t["lot"]
        return (t["exit"]-t["entry"])*q - charge_amount(t["entry"]*q, t["exit"]*q, 2, day)
    invalid = (errors or missing_minutes or result["unresolved"] or result["quote_halt"] or not alerts or not file.exists()
               or any(t["status"] == "open" for t in actual) or any(t["acct_capital"] != capital for t in done))
    mode = "diagnostic" if day < c["valid_from"] else "incomplete" if invalid or missing else "forward"
    result.update(missing_minutes=missing_minutes, objective=c["minimum_net"], regraded=reconstructed, day=day, source=source, capital=capital, version=c["version"], mode=mode,
                  context_missing=missing, errors=errors, candidates=sum(map(len,batch.values())),
                  a_net=round(sum(t["net"] for t in done), 2), a_count=len(done),
                  a_one_lot=round(sum(one(t) for t in done), 2),
                  one_lot=None if result["unresolved"] else round(sum(t["one_lot"] for t in result["trades"]), 2))
    result["delta"] = None if result["net"] is None else round(result["net"]-result["a_net"], 2)
    return result


def after_close(engine, now):
    """Part of the existing close routine. Retain only small daily summaries and chosen trades."""
    from .books import cfg
    from lab import histwin
    source, day = engine.source, now.date().isoformat()
    if is_practice(source) or day < histwin.since().isoformat():
        return
    c = config()
    if now.timestamp() < session.bounds(day)[1] or day < c["valid_from"] or cfg().get("entry_only") != "five_conviction":
        return
    capital = float(engine.books.books["five_conviction"].cfg["capital"])
    directory = Path(engine.data_dir)/"buyer_trial"/c["version"]
    target = directory/f"{source}_{day}.json"
    if target.exists():
        return
    alerts = engine.store.alerts(day=day, limit=-1, source=source)
    trades = engine.store.trades(source=source+"#five_conviction", limit=-1)
    result = analyse(engine.data_dir, source, day, alerts, trades, capital, c)
    directory.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(result, allow_nan=False, separators=(",", ":")))
    os.replace(temp, target)
    engine.log(f"Buyer trial {result['mode']} {day}: paper A {result['a_net']}, shadow {result['net']}, "
               f"unresolved {len(result['unresolved'])}, errors {len(result['errors'])}")

    days = [json.loads(p.read_text()) for p in sorted(directory.glob(f"{source}_*.json"))]
    proof = comparison(days, c)
    engine.log("Buyer comparison " + json.dumps(proof, sort_keys=True))


def comparison(days, c):
    """Sign flip paired daily one-lot differences (blocks preserve within-day dependence)."""
    import random
    series = [r for r in days if r["version"] == c["version"] and r["mode"] != "diagnostic"]
    valid = [r for r in series if r["mode"] == "forward"]
    out = {"days": len(valid), "incomplete": len(series)-len(valid), "promotion": False}
    if not valid:
        return out
    for k in ("net", "a_net"):
        out[k] = dict(total=round(sum(r[k] for r in valid), 2), worst=min(r[k] for r in valid),
                      green=sum(r[k] > 0 for r in valid), hits=sum(r[k] >= c["minimum_net"] for r in valid))
    if out["incomplete"]:
        return out
    diffs = [round(100*(r["one_lot"]-r["a_one_lot"])) for r in valid]
    rng = random.Random(0)
    n = c["randomizations"]
    wins = sum(sum(rng.choice((-v, v)) for v in diffs) >= sum(diffs) for _ in range(n))
    out["paired_lot_delta"] = sum(diffs)/100
    out["adjusted_p"] = min(1., c["tested_portfolios"]*(wins+1)/(n+1))
    return out
