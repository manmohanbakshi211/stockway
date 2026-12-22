"""Forward A/F checks on existing live paper evidence. Read once, in arrival order, after close."""
from __future__ import annotations

import datetime as dt
import json
import math
from collections import Counter, deque
from pathlib import Path

from lab import histwin
from lab.engine import charge_amount
from live import buyer_trial


def config():
    c = json.loads((Path(__file__).resolve().parents[1] / "rules/af_shadow.json").read_text())
    dt.date.fromisoformat(c["valid_from"])
    k = c["keep"]
    if not (c["shadow"] is True and 0 < k["trend"] < k["range"] < k["reversal"] < 1
            and 0 < c["risk"] <= c["max_direction_risk"] <= c["max_open_risk"] <= c["loss_budget"] < 1
            and 0 < c["max_premium"] < 1 and 0 < c["arm_gain"] < 1
            and 0 < c["max_scan_age_s"] <= c["confirmation_s"] and min(c["review_days"], c["minimum_pairs"]) > 0):
        raise ValueError("invalid A/F shadow policy")
    return c


def pnl(t, lots, bid):
    if not lots:
        return 0.
    qty = lots * t["lot"]
    fees = round(charge_amount(t["entry"] * qty, bid * qty, 2, t["day"]), 2)
    return round(round((bid - t["entry"]) * qty, 2) - fees, 2)


def budget(t, held, net, c):
    """Never exceed actual lots. Reserve premium stop distance plus fees, not an inferred delta."""
    cap, price, lot = t["acct_capital"], t["entry"], t["lot"]
    if not (cap > 0 and 0 < t["stop"] < price and lot > 0):
        raise ValueError("missing stop or capital")
    rule = dict(c, hard_stop=1 - t["stop"] / price)
    risk = sum(p["risk"] for p in held)
    cash = cap + net - sum(p["cash"] for p in held)
    lots = buyer_trial.size_lots(cap, net, risk, cash, price, lot, t["day"], rule)
    unit = buyer_trial.lot_loss(price, lot, t["day"], rule)
    return max(0, min(t["lots"], lots)), unit


def select(t, a, metrics, c):
    """All filters use observations already available when the trade was taken."""
    data = a["data"]
    ctx = data.get("trial_context") or {}
    sign = 1 if t["side"] == "CE" else -1
    checks = {r["id"]: r.get("ok") for r in (data.get("ta") or {}).get("checks", [])}
    idx = ctx.get("index") or metrics.get("is_index")
    if idx:
        ix = data.get("ixflow") or {}
        if sign * (ix.get("breadth") or 0) <= 0 or sign * (ix.get("delta_5m") or 0) <= 0:
            return "index flow"
        if (ix.get("rvol_bar") or 0) < c["index_volume_pace"]:
            return "index volume"
    elif not (checks.get("volume") is True and checks.get("flow") is True):
        return "volume or order flow"
    if t["kind"] in c["breakouts"]:
        level = data.get("level")
        if not level or not t.get("und_entry") or sign * (t["und_entry"] - level) <= 0:
            return "unconfirmed breakout"
    if ctx.get("trend") == -sign:
        return "against day trend"
    if c["accounts"][t["source"].partition("#")[2]] == "F":
        if not metrics or any(sign * (metrics.get(k) or 0) <= 0 for k in ("ret_5m", "vs_vwap_pct")):
            return "F momentum or VWAP"
    return None


class Review:
    """Entry stream is fixed. Each counterfactual has its own cash, exposure and release times."""
    def __init__(self, day):
        self.c = config()
        self.enabled = day >= max(self.c["valid_from"], histwin.since().isoformat())
        self.day = day
        self.active, self.signals, self.rows = {}, {}, []
        self.market, self.asof = {}, None
        self.quote_gap = False
        self.problem = None

    def feed(self, ts, kind, obj):
        if self.problem or not self.enabled:
            return
        try:
            if kind == "analysis":
                self.market, self.asof = obj, ts
            elif kind == "alert" and obj.get("option"):
                # Keep a small entry projection, not a second copy of all raw evidence.
                d = obj.get("data") or {}
                self.signals[obj["id"]] = dict(ts=obj["ts"], sym=obj["sym"], key=obj["option"].get("key"),
                                               data={k: d.get(k) for k in ("trial_context", "ta", "ixflow", "level")})
            elif kind == "trade":
                self.open(obj)
            elif kind == "exit_check":
                if isinstance(obj, list):
                    if obj[1] in self.active:
                        p = self.active[obj[1]]
                        p["path"].clear()
                        p["since"] = None
                        p["row"]["quote_waits"] += 1
                        if len(obj) < 5 or obj[4]:
                            self.quote_gap = True
                elif obj["trade"] in self.active:
                    self.mark(ts, self.active[obj["trade"]], obj)
            elif kind == "change" and obj[0] in self.active and obj[1].get("status"):
                self.close(self.active.pop(obj[0]), obj[1])
        except Exception as exc:
            self.problem = f"{kind} {type(exc).__name__}"

    def open(self, t):
        src, _, name = t["source"].partition("#")
        book = self.c["accounts"].get(name)
        if src != "upstox" or not book or t.get("manual") or t.get("dir") != 1:
            return
        a = self.signals[t["alert_id"]]
        if (t["day"] != self.day or a["ts"] > t["entry_ts"] or a["sym"] != t["sym"]
                or a["key"] != t["opt_key"] or t["side"] not in ("CE", "PE")):
            raise ValueError("signal mismatch")
        data = a["data"]
        ctx = data.get("trial_context") or {}
        fresh = self.asof is not None and 0 <= t["entry_ts"] - self.asof <= self.c["max_scan_age_s"]
        skip = select(t, a, self.market.get(t["sym"], {}) if fresh else {}, self.c)
        r = dict(id=t["id"], book=book, symbol=t["sym"], kind=t["kind"], route=t["mode"],
                 lots=t["lots"], side=t["side"], sector=ctx.get("sector"), skip=skip, quote_waits=0)
        for branch in ("size", "combined"):
            held = [p[branch] for p in self.active.values() if p["row"]["book"] == book and p[branch]["lots"]]
            net = sum(row[branch] for row in self.rows if row["book"] == book)
            if branch == "combined":
                net += sum(p["early_net"] for p in self.active.values()
                           if p["row"]["book"] == book and "early_net" in p)
            lots, unit = budget(t, held, net, self.c)
            if branch == "combined":
                same = [h for h in held if h["side"] == t["side"]]
                room = self.c["max_direction_risk"] * t["acct_capital"] - sum(h["risk"] for h in same)
                if r["sector"] and self.c["one_per_sector_side"] and any(h["sector"] == r["sector"] for h in same):
                    r["skip"] = r["skip"] or "sector concentration"
                if not lots:
                    r["skip"] = r["skip"] or "risk or capital"
                lots = max(0, min(lots, int(room // unit)))
                if not lots:
                    r["skip"] = r["skip"] or "direction risk"
                if r["skip"]:
                    lots = 0
            r[branch + "_lots"] = lots
            r[branch + "_risk"] = round(unit * lots, 2)
        p = dict(t=t, row=r, peak=t["entry"], since=None, path=deque(), level=data.get("level"))
        for branch in ("size", "combined"):
            n = r[branch + "_lots"]
            p[branch] = dict(lots=n, risk=r[branch + "_risk"], cash=n * t["lot"] * t["entry"],
                             sector=r["sector"], side=t["side"])
        self.active[t["id"]] = p

    def mark(self, ts, p, q):
        if "early_net" in p:
            return
        if q.get("stale"):
            p["path"].clear()
            p["since"] = None
            return
        t, r = p["t"], p["row"]
        bid, spot = q["bid"], q["underlying"]
        if not (bid and spot and min(bid, spot) > 0 and math.isfinite(bid + spot) and ts >= t["entry_ts"]):
            raise ValueError("unpriced exit")
        sign = 1 if t["side"] == "CE" else -1
        p["peak"] = max(p["peak"], bid)
        path = p["path"]
        if path and ts - path[-1][0] > self.c["max_scan_age_s"]:
            path.clear()
            p["since"] = None
        path.append((ts, spot))
        cutoff = ts - self.c["confirmation_s"]
        while len(path) > 1 and path[1][0] <= cutoff:
            path.popleft()
        level = p["level"] if t["kind"] in self.c["breakouts"] else None
        failed = level and sign * (spot - level) <= 0
        p["since"] = (p["since"] or ts) if failed else None
        confirmed = path[0][0] <= cutoff
        move = sign * (spot - path[0][1]) if confirmed else 0
        regime = "range"
        if move < 0 or failed:
            regime = "reversal"
        elif move > 0 and sign * (spot - t["und_entry"]) > 0:
            regime = "trend"
        gain = p["peak"] - t["entry"]
        if p["since"] is not None and p["since"] <= cutoff:
            reason = "failed breakout"
        elif gain >= t["entry"] * self.c["arm_gain"] and bid <= t["entry"] + gain * self.c["keep"][regime]:
            reason = "protect " + regime
        else:
            return
        r.update(trigger=reason, shadow_price=bid, shadow_ts=ts)
        p["early_net"] = pnl(t, r["combined_lots"], bid)
        p["combined"]["lots"] = 0

    def close(self, p, result):
        r, t = p["row"], p["t"]
        if result["status"] != "closed" or result["exit_ts"] < r.get("shadow_ts", t["entry_ts"]):
            raise ValueError("unverifiable close")
        px = result["exit"]
        r.update(actual=result["net"], exit_only=pnl(t, t["lots"], r.get("shadow_price", px)),
                 size=pnl(t, r["size_lots"], px), combined=p.get("early_net", pnl(t, r["combined_lots"], px)))
        self.rows.append(r)

    def report(self):
        if self.problem or self.active:
            return dict(held=self.problem or "open trade", promotion=False)
        accounts = {}
        for book in self.c["accounts"].values():
            rows = [r for r in self.rows if r["book"] == book]
            accounts[book] = dict(pairs=len(rows), skips=dict(Counter(r["skip"] for r in rows if r["skip"])),
                                  quote_waits=sum(r["quote_waits"] for r in rows),
                                  **{k: round(sum(r[k] for r in rows), 2) for k in ("actual", "exit_only", "size", "combined")})
        return dict(version=self.c["version"], promotion=False, accounts=accounts, trades=self.rows,
                    held="quote gap" if self.quote_gap else None)


def forward(reports):
    """One row per distinct session. An incomplete replay cannot contribute even a winning trade."""
    c = config()
    result = dict(version=c["version"], promotion=False, days=[], held={}, accounts={})
    for date, report in sorted(reports.items()):
        if date < max(c["valid_from"], histwin.since().isoformat()):
            continue
        f = report.get("fidelity") or {}
        test = (f.get("analysis") or {}).get("af_shadow") or {}
        if (not report.get("complete") or not f.get("pass") or not (f.get("analysis") or {}).get("full")
                or test.get("version") != c["version"] or test.get("held")):
            result["held"][date] = test.get("held") or "replay unverified"
            continue
        if any(test["accounts"][b]["pairs"] != sum(
                g["trades"] for k, g in report.get("live", {}).items() if k.startswith(name + "/"))
               for name, b in c["accounts"].items()):
            result["held"][date] = "paper count mismatch"
            continue
        result["days"].append(date)
        for book, row in test["accounts"].items():
            agg = result["accounts"].setdefault(book, dict(days=0, pairs=0, positive_days=0))
            agg["days"] += int(row["pairs"] > 0)
            agg["positive_days"] += int(row["combined"] > 0)
            for key in ("pairs", "actual", "exit_only", "size", "combined"):
                agg[key] = round(agg.get(key, 0) + row[key], 2)
            agg["review_due"] = agg["days"] >= c["review_days"] and agg["pairs"] >= c["minimum_pairs"]
    return result
