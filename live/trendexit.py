"""Paired exit shadow for option buys using completed bars and recorded executable bids."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

import numpy as np

from lab import exits, histwin
from . import exitshadow, session, store, tape
from lab.engine import charge_amount

RULE = Path(__file__).resolve().parents[1] / "rules" / "trend_exit.json"
DIR = "trend_exit"


def cfg():
    return json.loads(RULE.read_text())


def valid(c):
    return (
        c["shadow"] is True
        and c["style"] in exits.STYLES
        and 0 < c["keep"] < 1
        and c["arm_pct"] > 0
        and c["reversal_minutes"] > 0
        and bool(c["windows"])
        and min(c["windows"]) >= 2 * c["reversal_minutes"]
        and len(c["windows"]) == len(set(c["windows"]))
        and c["research_from"] <= c["valid_from"]
        and min(c["review_days"], c["review_switches"]) > 0
    )


def positive(x):
    return x is not None and math.isfinite(x) and x > 0


def compare(r, bars, vwaps, bids, minutes, c, slip):
    """Keep the original book in charge until the switch. The recorded exit is only a censoring boundary."""
    start, close = session.bounds(r["day"])
    cutoff = close - c["before_close"] * 60
    entry, closed = r["entry_ts"], r["exit_ts"]
    premium, stop = r["entry"], r["stop"]
    if (
        not all(positive(v) for v in (premium, entry, closed, stop, r["lot"], r["lots"]))
        or not start <= entry <= closed
        or r["side"] not in ("CE", "PE")
        or r["net"] is None
    ):
        return {"missing": "trade details"}
    plan_data = json.loads(r.get("plan") or "{}") or {}
    level = plan_data.get("ustop") if plan_data.get("style") == "lvl" else None
    original = {"result": "unchanged", "net": r["net"], "delta": 0.0}
    if closed <= start + (minutes + 1) * 60 or entry >= cutoff:
        return original
    d = 1 if r["side"] == "CE" else -1
    t, h, l, p = bars
    plan = None
    switch = None
    peak = premium
    k = int(c["reversal_minutes"])
    high, low = -math.inf, math.inf
    for i, ts in enumerate(range(int(start) + 60, int(cutoff) + 1, 60)):
        if plan is None and ts >= closed:
            return original
        if i >= len(t) or t[i] != ts - 60 or not all(positive(v) for v in (h[i], l[i], p[i])):
            return {"missing": "bar gap", "at": ts}
        fresh = h[i] > high if d > 0 else l[i] < low
        high, low = max(high, h[i]), min(low, l[i])
        if i + 1 == minutes:
            edge = high if d > 0 else low
        if ts <= entry:
            continue
        bid = bids.get(ts)
        # Prices prior to an eventual switch matter for the premium protection as well.
        if not positive(bid):
            return {"missing": "missing bid", "at": ts}
        peak = max(peak, bid)
        if plan is None:
            if i < minutes or not fresh or d * (p[i] - edge) <= 0:
                continue
            vwap = vwaps.get(ts)
            if not positive(vwap):
                return {"missing": "missing VWAP", "at": ts}
            if d * (p[i] - vwap) <= 0 or ts >= cutoff:
                continue
            # No bar from after this close can influence ATR or set the switch.
            atr = exitshadow._atr(tuple(v[: i + 1] for v in bars), ts, r["day"])
            if not positive(atr):
                return {"missing": "ATR", "at": ts}
            risk = exits.risk_pts(c["style"], p[i], d, atr)
            if not positive(risk):
                return {"missing": "chart risk", "at": ts}
            plan = exits.LivePlan(
                c["style"],
                float(p[i]),
                d,
                risk,
                premium,
                ts,
                protect={"fast_lock": {"arm_pct": c["arm_pct"], "keep": c["keep"]}},
            )
            plan.premium_lock(peak, ts)
            switch = ts
        reason = "original stop" if bid <= stop else plan.check(float(p[i]), bid, ts)
        if level and (i + 1) % int(plan_data.get("tf") or k) == 0 and d * (p[i] - level) < 0:
            reason = reason or "chart stop"
        if not reason and (i + 1) % k == 0 and i + 1 >= 2 * k and ts > switch:
            prev = slice(i + 1 - 2 * k, i + 1 - k)
            if (d > 0 and p[i] < min(l[prev])) or (d < 0 and p[i] > max(h[prev])):
                reason = "confirmed reversal"
        if reason or ts >= cutoff:
            price = bid * (1 - slip)
            qty = r["lot"] * r["lots"]
            net = round(
                round((price - premium) * qty, 2)
                - round(charge_amount(premium * qty, price * qty, 2, r["day"]), 2),
                2,
            )
            return dict(
                result="switched",
                switch=switch,
                exit_ts=ts,
                exit=price,
                reason=reason or "end of day",
                net=net,
                delta=round(net - r["net"], 2),
            )
    return original if plan is None else {"missing": "no close"}


def day_rows(folder, day, trades, c):
    """Minute marks use the snapshot stamped at the end of the completed bar. Never substitute LTP for bid."""
    import pyarrow.parquet as pq

    if day < max(histwin.since().isoformat(), c["research_from"]):
        return []
    syms = sorted({r["sym"] for r in trades})
    keys = sorted({r["opt_key"] for r in trades if r["opt_key"]})
    start, _ = session.bounds(day)

    def table(name, cols, key, values):
        return pq.read_table(
            folder / f"upstox_{day}_{name}.parquet", columns=cols, filters=[(key, "in", values)]
        ).to_pandas()

    bars = table("bars", ["t", "sym", "h", "l", "c"], "sym", syms)
    bars = {
        sym: tuple(g[k].to_numpy(float) for k in ("t", "h", "l", "c"))
        for sym, g in bars[bars.t >= start].sort_values("t").groupby("sym")
    }
    bids, vwap = defaultdict(dict), defaultdict(dict)
    for ts, key, bid in table("minutes", ["ts", "key", "bid"], "key", keys).itertuples(index=False, name=None):
        bids[key][ts] = bid
    for ts, sym, raw in table("metrics", ["ts", "sym", "data"], "sym", syms).itertuples(index=False, name=None):
        vwap[sym][ts] = json.loads(raw).get("vwap")
    slip = json.loads((RULE.parent / "buyer_trial.json").read_text())["slip"]
    rows = []
    for r in trades:
        for window in c["windows"]:
            out = (
                compare(
                    r,
                    bars[r["sym"]],
                    vwap[r["sym"]],
                    bids[r["opt_key"]],
                    window,
                    c,
                    slip if str(r["mode"]).startswith("gpt:") else 0.0,
                )
                if r["sym"] in bars
                else {"missing": "no bars"}
            )
            asset = "index" if r["sym"] in c["indices"] else "stock"
            rows.append(
                dict(
                    asset=asset,
                    id=r["id"],
                    day=day,
                    account=c["accounts"][r["account"]],
                    window=window,
                    sym=r["sym"],
                    key=r["opt_key"],
                    entry_ts=r["entry_ts"],
                    own=r["net"],
                    **out,
                )
            )
    return rows


def summarize(rows, c):
    groups = defaultdict(list)
    for r in rows:
        groups[r["day"] >= c["valid_from"], r["account"], r["asset"], r["window"]].append(r)
    out = []
    for (forward, account, asset, window), group in sorted(groups.items()):
        pairs = [r for r in group if "delta" in r]
        switched = [r for r in pairs if r["result"] == "switched"]
        days = len({r["day"] for r in switched})
        total = lambda k: round(sum(r[k] for r in pairs), 2)
        delta = total("delta")
        by_day = defaultdict(float)
        for row in switched:
            by_day[row["day"]] += row["delta"]
        out.append(
            dict(
                account=account,
                asset=asset,
                better_days=sum(v > 0 for v in by_day.values()),
                forward=forward,
                window=window,
                trades=len(group),
                paired=len(pairs),
                missing=len(group) - len(pairs),
                switched=len(switched),
                days=days,
                own=total("own"),
                net=total("net"),
                delta=delta,
                improved=sum(r["delta"] > 0 for r in switched),
                worse=sum(r["delta"] < 0 for r in switched),
                without_best=round(delta - max([0.0] + [r["delta"] for r in switched]), 2),
                gaps=dict(Counter(r["missing"] for r in group if "missing" in r)),
                review_due=forward and days >= c["review_days"] and len(switched) >= c["review_switches"],
            )
        )
    return out


def build(data_dir, source, log=print):
    """Extend the nightly exit comparison in isolation. Only local, closed automatic paper buys."""
    root = Path(data_dir)
    c = cfg()
    if source != "upstox" or not c["on"] or not valid(c) or not (root / "live.db").is_file():
        return {}
    start = max(histwin.since().isoformat(), c["research_from"])
    by_day = defaultdict(list)
    with closing(store.db_ro(root / "live.db")) as db:
        for trade in db.execute(
            """SELECT id,day,source,sym,opt_key,side,entry_ts,exit_ts,entry,lot,lots,stop,mode,net,plan
                FROM paper WHERE day>=? AND status='closed' AND dir=1 AND manual IN (0,3)
                AND source LIKE 'upstox#%' ORDER BY day,entry_ts,id""",
            (start,),
        ):
            acct = trade["source"].split("#", 1)[1]
            if acct in c["accounts"] and not str(trade["mode"]).startswith("leg:"):
                by_day[trade["day"]].append(dict(trade, account=acct))
    cache = root / exitshadow.DIR / DIR
    folder = root / "recordings"
    rows, held = [], []
    for day, trades in by_day.items():
        try:
            files = [folder / f"upstox_{day}_{name}.parquet" for name in ("bars", "metrics", "minutes")]
            tag = hashlib.sha256(
                json.dumps(
                    [
                        c,
                        trades,
                        [(p.stat().st_size, p.stat().st_mtime_ns) for p in files],
                        *[tape.digest(RULE.parent / name) for name in ("buyer_trial.json", "costs.json")],
                        tape.digest(Path(__file__)),
                        tape.digest(Path(exits.__file__)),
                        tape.digest(Path(exitshadow.__file__)),
                    ],
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            file = cache / day / (tag + ".json")
            if file.exists():
                items = json.loads(file.read_text())
            else:
                items = day_rows(folder, day, trades, c)
                tape.write_json(file, items)
            rows.extend(items)
        except Exception as exc:
            held.append(day)
            log(f"Trend exit comparison held for {day} ({type(exc).__name__})")
    report = dict(
        version=c["version"],
        forward_from=c["valid_from"],
        promotion=False,
        held=held,
        groups=summarize(rows, c),
        review_days=c["review_days"],
        review_switches=c["review_switches"],
        keep_pct=round(c["keep"] * 100),
        arm_pct=c["arm_pct"],
    )
    tape.write_json(cache / "latest.json", report)
    return report


def summary(root):
    try:
        c = cfg()
        report = json.loads((Path(root) / exitshadow.DIR / DIR / "latest.json").read_text())
        if c["on"] and valid(c) and report["version"] == c["version"]:
            return report
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return {}
