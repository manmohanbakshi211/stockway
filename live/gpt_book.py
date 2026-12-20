"""GPT paper book. Rank confirmed buyer-trial signals once per minute and use the native paper ledger."""
from __future__ import annotations

from . import buyer_trial as trial, nazar, session
from .practice import is_practice


def spec(policy):
    c = trial.config()
    return {"name": policy["name"], "short": "Ranked option buys", "review": "show", "ranked": True,
            "explain": policy["explain"], "pick": {"own_risk": True},
            "paper": {"max_trades_day": c["max_trades"], "max_open": c["max_open"],
                      "risk_pct": c["risk"]*100, "max_daily_loss_pct": c["loss_budget"]*100,
                      "stop_pct": c["hard_stop"]*100, "max_hold_min": c["max_minutes"],
                      "reversal": {"tf_min": 5, "arm_pct": c["arm"]*100}, "paper_slip": c["slip"]}}


class RankedBuys:
    def __init__(self, group, policy):
        self.group, self.policy = group, policy
        self.id = policy["id"]
        self.pending = []
        self.halt = None
        self.last_minute = None
        self.c = dict(trial.config(), opening_minutes=int(nazar.cfg()["triggers"]["orb_break"]["orb_min"]))

    def _enabled(self, now):
        g = self.group
        return not is_practice(g.source) or (g.source == "replay" and g.replay_day == now.date().isoformat())

    def _record(self, alert, now, why):
        if self.group.record_ranked:
            try:
                self.group.record_ranked(alert, now, self.id, why or "taken")
            except Exception as exc:
                self.group.log(f"GPT decision unavailable: {exc}")

    def offer(self, alert, charts, now):
        """Freeze the score when the alert arrives. Never reconstruct a missed signal at startup."""
        day = now.date().isoformat()
        c = self.c
        ctx = alert.get("data", {}).get("trial_context") or {}
        if (not self._enabled(now) or alert.get("source") != self.group.source or alert.get("day") != day
                or day < max(c["valid_from"], self.policy["valid_from"]) or not alert.get("id")
                or not alert.get("option")):
            return
        if not ctx.get("observed"):
            if ((alert.get("data") or {}).get("ta") or {}).get("grade") not in c["grades"]:
                return "technical grade"
            return "signal context missing"
        if not ctx.get("quoted"):
            return "no quote at signal"
        start, end = map(int, session.bounds(day))
        observed = max(alert["ts"], ctx["observed"], now.timestamp())
        at = int(observed//60+1)*60
        if alert["ts"] < start+c["first_minute"]*60 or at >= end-c["last_before_close"]*60:
            self.group._count(self.id, now, "outside entry window")
            return "outside entry window"
        bars = trial.aggregate(charts.today_bars(alert["sym"]), start, end)
        watch = {"made": alert["ts"], "names": [alert["sym"]]} if alert["data"].get("inplay") else {}
        row = trial.evaluate(alert, bars, start, watch, c)
        if isinstance(row, str):
            self.group._count(self.id, now, row)
            return row
        self.pending.append((at, row, {**alert, "option": dict(alert["option"]), "data": dict(alert["data"])}))

    def _quote(self, state, key, now):
        q = state.get(key)
        if q is None or not trial.positive(q.ask) or not trial.positive(q.bid) or q.ask < q.bid:
            return None
        age = now.timestamp() - (getattr(q, "_qt", None) or 0)
        return q if 0 <= age <= self.policy["quote_max_seconds"] else None

    def flush(self, state, now):
        g, c = self.group, self.c
        minute = int(now.timestamp()//60)*60
        if self.last_minute == minute or not self._enabled(now):
            return
        self.last_minute = minute
        for t, _, a in self.pending:
            if t < minute:
                self._record(a, now, "missed entry minute")
        due = [(r,a) for t,r,a in self.pending if t == minute]
        self.pending = [(t,r,a) for t,r,a in self.pending if t > minute]
        bk = g.books.get(self.id)
        if not bk or not bk.allow_entries or not bk.cfg.get("auto"):
            for _, a in due:
                self._record(a, now, "paper entries disabled")
            return
        day = now.date().isoformat()
        held = bk.open_trades()
        stale = False
        for p in held:
            key = p["opt_key"]
            if self._quote(state, key, now) is None:
                stale = True
                last = max(getattr(state.get(key), "_qt", None) or 0, p["entry_ts"])
                if now.timestamp()-last >= c["max_quote_gap"]*60:
                    self.halt = day
                    g.store.put(f"gpt-halt:{g.source}", day)
        if not due:
            return
        if stale or self.halt == day or g.store.get(f"gpt-halt:{g.source}") == day:
            for _, a in due:
                self._record(a, now, "open quote stale or gap halt")
            g._count(self.id, now, "open quote stale or gap halt")
            return
        pool = []
        for r,a in due:
            q = self._quote(state, r["key"], now)
            if q is None or q._qt <= a["data"]["trial_context"]["observed"]:
                g._count(self.id, now, "no fresh quote after alert")
                self._record(a, now, "no fresh quote after alert")
                continue
            spread = (q.ask-q.bid)/q.ask
            if spread > c["index_spread" if r["index"] else "stock_spread"]:
                g._count(self.id, now, "spread")
                self._record(a, now, "spread")
                continue
            pool.append((r,a,spread))
        taken = 0
        ranked = sorted(pool, key=trial.priority, reverse=True)
        if getattr(g.store, "_tape", None):
            from .tape import emit
            emit(g.store, "ranking", [(r, spread) for r, _, spread in ranked], now.timestamp())
        for row,a,_ in ranked:
            if taken >= c["per_bar"]:
                g._count(self.id, now, "lower rank")
                self._record(a, now, "lower rank")
                continue
            try:
                why = self._enter(bk, row, a, state, now)
            except Exception as exc:
                g.log(f"GPT candidate failed: {exc}")
                why = "candidate error"
            g._count(self.id, now, why)
            self._record(a, now, why)
            if why is None:
                taken += 1

    def _enter(self, bk, r, a, state, now):
        c, day = self.c, now.date().isoformat()
        today = [t for t in bk.store.trades(source=bk.source, limit=500) if t["day"] == day]
        if any(t["sym"] == r["sym"] or t["opt_key"] == r["key"] for t in today):
            return "already traded today"
        held = [t for t in today if t["status"] == "open"]
        if c["one_sector"] and r["sector"] and any((t.get("mode") or "").split(":",2)[-1] == r["sector"] for t in held):
            return "sector already open"
        und = state.get(a.get("und_key"))
        if not und or not trial.positive(und.ltp) or r["side"]*(und.ltp-r["stop"]) <= 0:
            return "chart invalidated"
        lv = a["data"]["levels"]
        if r["side"]*(lv["target"]-und.ltp) < c["min_reward_risk"]*abs(und.ltp-r["stop"]):
            return "reward no longer sufficient"
        if self.group.risk_for:
            gate = self.group.risk_for(a,now,book=bk)
            if gate.get("verdict") != "PASS":
                return "risk gate"
        q = self._quote(state, r["key"], now)
        if not q or (q.ask-q.bid)/q.ask > c["index_spread" if r["index"] else "stock_spread"]:
            return "quote changed"
        risk = sum(t["lots"]*trial.lot_loss(t["entry"], t["lot"], day, c) for t in held)
        net = sum(t.get("net") or 0 for t in today if t["status"] == "closed")
        cap = bk.cfg["capital"]
        px = q.ask*(1+c["slip"])
        free = min(bk.free_cash(state), cap+net-sum(t["entry"]*t["qty"] for t in held))
        lots = trial.size_lots(cap, net, risk, free, px, r["lot"], day, c)
        lots = min(lots, int(bk.cfg["max_lots"]))
        if lots < 1:
            return "risk or capital"
        plan = {"style":"lvl", "ustop":r["stop"], "tf":5}
        factory = {"premium":True, "plan":plan, "exit":[None,c["hard_stop"]*100,c["max_minutes"],c["arm"]*100,c["keep"]]}
        alert = {**a, "data":{**a["data"], "factory":factory, "risk":{"verdict":"PASS","lots":lots}}}
        tag = f"gpt:{r['setup']}:{r['sector'] or ''}"
        tid = bk.try_open(alert, state, now, route=tag, max_entry=px)
        return None if tid else (bk.last_why or "paper guard")
