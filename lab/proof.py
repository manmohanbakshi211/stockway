"""4.00 Proof: few setups, each written down before its test and judged only on the days after.

Mandeep, 27 Dec 2026, 23:03: "Chahe set-up kam hon but proven bane har din se hisab se, sectors ke hisab se, index ke hisab
se, news ke hisab se or Stocks ke hisab se" - and only on the live recorded days.

Why another judge: the Fusion Lab and the Multiverse search millions of combinations of the app's own alerts. On 11 to 24
Dec 2026 those alerts made about nothing before costs, and no stock, sector, news state or alert type that did well on the
days before did better on the next one. So the search moves from "which filter on the same alerts" to "which new entry",
with few cards and a bar that does not move.

A card = a setup + conditions + a date. The setup is a small grammar, so a new entry needs no code:
  at    minutes after the open when the day's list is made
  rank  what the list is ordered by (RANKS), top = how many stocks
  side  "with" the stock's move since the open, or "against" it
  go    "break" of the range so far, "now" (when the list is made), "pullback" to the average price and back
  until minutes after the open of the last buy
  when  up to three conditions on FACTS, all known at the minute of the buy
The option: at the money, nearest expiry, bought at the ask of the next minute, one lot, spread under the limit; sold at
the bid (stop, target, time, or 15:15), every charge taken. One trade per stock and day.

judge() counts only days from the card's "from" date on, and only on fixed days (20, 40, 60). Every night (lab/proc.py job "proof"); data/proof.json is what the
page shows, data/proof/<day>/ keeps each setup's trades of the day. Nothing trades from here.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
from pathlib import Path

import numpy as np

RULES = Path(__file__).resolve().parents[1] / "rules" / "proof.json"
DIR, OUT, CARDS = "proof", "proof.json", "proof/cards.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
INDEX = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX", "INDIAVIX")
RANKS = {"volume": "volume so far against the stock's usual", "move": "move since the open against its usual day range",
         "rel": "move against Nifty's, in its usual day ranges", "gap": "opening gap in its usual day ranges",
         "range": "range so far in its usual day ranges", "news": "headlines about the stock today",
         "nazar": "evidence on the Nazar List made before the open (last session's chart, news, filings)"}
SIDES = {"with": "with the stock's move since the open", "against": "against the stock's move since the open"}
GO = {"break": "when the range so far breaks", "now": "at once", "pullback": "when it comes back to its average price and turns"}
FACTS = {"nifty": "Nifty's move since the open, in the trade's direction, %",
         "nifty15": "Nifty's last 15 minutes, in the trade's direction, %",
         "breadth": "share of all F&O stocks that moved the trade's way since the open, %",
         "sector": "share of the other stocks of its sector that moved the trade's way, %",
         "sector_move": "the sector's middle stock since the open, in the trade's direction, %",
         "rel": "the stock's move minus Nifty's, in the trade's direction, %",
         "news_n": "headlines about the stock today before the buy",
         "news_tone": "the tone of the stock's headlines today, in the trade's direction (1 = helps, -1 = against)",
         "ratio": "volume at the list's minute against the usual", "rank": "place on the day's list",
         "used": "the stock's move so far, as a share of its usual day range (1 = all of it)", "gap": "opening gap in the trade's direction, %",
         "minute": "minutes after the open at the buy", "weekday": "1 = Monday ... 5 = Friday",
         "nifty_range": "Nifty's range so far, %", "premium": "the option's price against the stock's, %"}
VERSION = 3                                             # 2 (4.01): headlines tied to companies by the corrected names
#                                                         3 (4.03): the headline's tone by whole words, each contract's own lot
_C: dict = {}


class NotReady(ValueError):
    """The day has no complete recording (or no recorded contract list): it is left out, with the reason."""


def cfg() -> dict:
    mt = RULES.stat().st_mtime
    if _C.get("mt") != mt:
        _C.update(mt=mt, c=json.loads(RULES.read_text()))
    return _C["c"]


# ---------------------------------------------------------------- cards
def valid_setup(s) -> str | None:
    """None when the setup is inside the grammar, else what is wrong with it."""
    try:
        if s["rank"] not in RANKS or s["side"] not in SIDES or s["go"] not in GO:
            return "unknown word"
        if not (5 <= int(s["at"]) <= 240 and 3 <= int(s["top"]) <= 60 and int(s["at"]) < int(s["until"]) <= 330):
            return "number outside its range"
        x = s.get("exit") or {}
        if not isinstance(x, dict) or set(x) - {"stop", "target", "minutes"}:
            return "unknown exit"
        if not (10 <= float(x.get("stop") or 30) <= 60 and (x.get("target") is None or 5 <= float(x["target"]) <= 500)
                and (x.get("minutes") is None or 5 <= int(x["minutes"]) <= 360)):
            return "exit outside its range"
        return None
    except (KeyError, TypeError, ValueError) as e:
        return f"incomplete ({e})"


def valid_when(w) -> str | None:
    if not isinstance(w, list) or len(w) > 3:
        return "at most three conditions"
    for x in w:
        try:
            if x[0] not in FACTS or x[1] not in (">", "<") or len(x) != 3:
                return f"unknown condition {x}"
            float(x[2])
        except (TypeError, IndexError, ValueError):
            return f"unknown condition {x}"
    return None


def cards(data_dir, c: dict | None = None) -> list:
    """The written cards, then the AI's. A broken one is left out, the rest go on."""
    c = c or cfg()
    try:
        extra = json.loads((Path(data_dir) / CARDS).read_text())["cards"]
    except (OSError, ValueError, KeyError):
        extra = []
    out, ids = [], set()
    for x in [*c["cards"], *extra]:
        try:
            if x["id"] in ids or valid_setup(x["setup"]) or valid_when(x.get("when") or []):
                continue
            dt.date.fromisoformat(x["from"])
            ids.add(x["id"])
            out.append(x)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def key(setup: dict, c: dict) -> str:
    s = {k: setup[k] for k in ("at", "rank", "top", "side", "go", "until")}
    s["exit"] = {**c["exit"], **(setup.get("exit") or {})}
    s.update(v=VERSION, spread=c["max_spread_pct"], out=c["exit_hhmm"])
    return hashlib.sha1(json.dumps(s, sort_keys=True).encode()).hexdigest()[:12]


def words(x: dict) -> str:
    s = x["setup"]
    e = s.get("exit") or {}
    w = [f"{s['at']} min after the open: the {s['top']} stocks with the most {RANKS[s['rank']]}",
         f"buy {SIDES[s['side']]}, {GO[s['go']]}, until {_hm(s['until'])}"]
    if x.get("when"):
        w.append("only when " + " and ".join(_cond(*q) for q in x["when"]))
    w.append(f"out at −{e.get('stop') or cfg()['exit']['stop']}%"
             + (f", +{e['target']}%" if e.get("target") else "") + (f", after {e['minutes']} min" if e.get("minutes") else "")
             + f" or {cfg()['exit_hhmm']}")
    return "; ".join(w)


def _cond(fact: str, op: str, v: float) -> str:
    name, unit = (FACTS[fact][:-3], "%") if FACTS[fact].endswith(", %") else (FACTS[fact], "")
    return f"{name.split(' (')[0]} is {'above' if op == '>' else 'below'} {v:g}{unit}"


def _hm(minutes: int) -> str:
    m = 9 * 60 + 15 + int(minutes)
    return f"{m // 60:02d}:{m % 60:02d}"


# ---------------------------------------------------------------- one recorded day
class Day:
    """What the app recorded that day, laid out by minute. Everything a card reads at minute m comes from minutes <= m."""

    def __init__(self, data_dir, day: str, c: dict, source: str = "upstox"):
        import pandas as pd
        from live import session
        self.dir, self.day, self.c, self.source = Path(data_dir), day, c, source
        rec = self.dir / "recordings"
        self.start, end = session.bounds(day)
        self.n = int((end - self.start) // 60)
        if self.n < 300:
            raise NotReady("short session")
        try:
            b = pd.read_parquet(rec / f"{source}_{day}_bars.parquet", columns=["sym", "t", "o", "h", "l", "c", "v"])
            ch = pd.read_parquet(rec / f"{source}_{day}_chains.parquet", columns=["sym", "expiry", "strike", "side", "key"])
        except FileNotFoundError as e:
            raise NotReady("no candles or contract list recorded") from e
        b = b[(b.t >= self.start) & (b.t < end)].copy()
        b["m"] = ((b.t - self.start) // 60).astype(int)
        if b.m[b.m < 30].nunique() < 30 or b.m.nunique() < c["min_day_minutes"]:
            raise NotReady("the recording of the day is incomplete")
        p = {k: b.pivot_table(index="m", columns="sym", values=k, aggfunc="last").reindex(range(self.n)) for k in "ohlcv"}
        self.syms = list(p["c"].columns)
        self.at_ = {s: i for i, s in enumerate(self.syms)}
        self.have = p["c"].notna().values
        close = p["c"].ffill()
        self.C = close.values
        self.H, self.L = p["h"].fillna(close).values, p["l"].fillna(close).values
        self.V = p["v"].fillna(0).values
        self.O = b.sort_values("t").groupby("sym").o.first().reindex(self.syms).values
        self.hi, self.lo = np.fmax.accumulate(self.H, axis=0), np.fmin.accumulate(self.L, axis=0)
        cv = self.V.cumsum(axis=0)
        self.avg = np.where(cv > 0, (np.nan_to_num(self.C) * self.V).cumsum(axis=0) / np.where(cv > 0, cv, 1), np.nan)
        self.cv = cv
        ch = ch[ch.expiry.astype(str).str[:10] >= day].drop_duplicates("key")
        self.opt: dict = {}
        for r in ch.itertuples(index=False):
            self.opt.setdefault((r.sym, r.side), {}).setdefault(str(r.expiry)[:10], {})[float(r.strike)] = r.key
        self.lots = self._lots()
        try:
            self.sector = json.loads((self.dir / "context_cache.json").read_text()).get("sectors") or {}
        except (OSError, ValueError):
            self.sector = {}
        self.news: dict = {}
        try:
            from live.notify import tone
            for r in pd.read_parquet(rec / f"{source}_{day}_news.parquet").itertuples(index=False):
                m = (float(r.seen or r.ts) - self.start) / 60
                mood = float(tone(r.title) if getattr(r, "title", None) else r.tone or 0)
                for s in _about(self.dir, str(getattr(r, "title", "") or ""), str(getattr(r, "source", "") or ""), str(r.syms or "").split(",")):
                    self.news.setdefault(s.strip(), []).append((m, mood))
        except (OSError, AttributeError):
            pass
        try:                                            # 4.01: the Nazar List kept before that day's open
            self.nazar = {x["sym"]: float(x["score"]) for x in json.loads((self.dir / "nextday" / f"list_{day}.json").read_text())["list"]}
        except (OSError, ValueError, KeyError, TypeError):
            self.nazar = {}
        self.stock = np.array([s not in INDEX and (s, "CE") in self.opt for s in self.syms])
        self.mates = {s: np.array([self.stock[j] and j != i and self.sector.get(t) == self.sector.get(s)
                                   for j, t in enumerate(self.syms)]) for i, s in enumerate(self.syms)
                      if self.stock[i] and self.sector.get(s)}
        self._base: dict = {}

    def _lots(self) -> dict:
        import pandas as pd
        out = {}
        try:
            m = pd.read_parquet(self.dir / "recordings" / f"{self.source}_{self.day}_metrics.parquet", columns=["sym", "data"])
            for r in m.drop_duplicates("sym", keep="last").itertuples(index=False):
                lot = json.loads(r.data).get("lot")
                if lot:
                    out[r.sym] = int(lot)
        except (OSError, ValueError):
            pass
        return out

    def usual(self, minutes: int) -> dict:
        """sym -> [usual volume of the first `minutes`, usual day range %], from the complete recorded days before."""
        if minutes not in self._base:
            from live import openvol
            self._base[minutes] = openvol.baseline(self.dir, self.source, self.day, {
                "first_min": minutes, "history_days": self.c["history_days"], "min_history_days": self.c["min_history_days"],
                "min_day_minutes": self.c["min_day_minutes"]})["syms"]
        return self._base[minutes]

    def quotes(self, keys: list) -> dict:
        import pandas as pd
        q = pd.read_parquet(self.dir / "recordings" / f"{self.source}_{self.day}_minutes.parquet",
                            columns=["ts", "key", "bid", "ask"], filters=[("key", "in", sorted(set(keys)))])
        q["m"] = ((q.ts - self.start) // 60).astype(int)
        q = q[(q.m >= 0) & (q.m < self.n)].drop_duplicates(["key", "m"], keep="last")
        out = {}
        for k, g in q.groupby("key"):
            bid, ask = np.full(self.n, np.nan), np.full(self.n, np.nan)
            bid[g.m.values], ask[g.m.values] = g.bid.values, g.ask.values
            out[k] = (np.where(bid > 0, bid, np.nan), np.where(ask > 0, ask, np.nan))
        return out

    # what is known at the close of minute m
    def facts(self, sym: str, side: int, m: int, row: dict) -> dict:
        i, n = self.at_[sym], self.at_.get("NIFTY")
        ch = (self.C[m] / self.O - 1) * 100
        way = np.sign(ch) == side
        ok = self.stock & np.isfinite(ch)
        mates = self.mates.get(sym)
        mates = mates & np.isfinite(ch) if mates is not None else None
        some = mates is not None and mates.sum() >= 3
        news = [t for a, t in self.news.get(sym, []) if a <= m + 1]
        f = {"breadth": 100 * way[ok].mean() if ok.any() else None,
             "sector": 100 * way[mates].mean() if some else None,
             "sector_move": side * float(np.median(ch[mates])) if some else None,
             "news_n": len(news), "news_tone": side * float(np.sign(sum(news))) if news else 0.0,
             "ratio": row["ratio"], "rank": row["rank"], "used": abs(ch[i]) / row["range"], "minute": m + 1,
             "gap": side * row["gap"] if row["gap"] is not None else None,
             "weekday": dt.date.fromisoformat(self.day).isoweekday()}
        if n is not None and np.isfinite(ch[n]):
            f.update(nifty=side * ch[n], rel=side * (ch[i] - ch[n]), nifty_range=(self.hi[m, n] / self.lo[m, n] - 1) * 100,
                     nifty15=side * (self.C[m, n] / self.C[max(0, m - 15), n] - 1) * 100)
        return {k: (None if v is None or not np.isfinite(v) else round(float(v), 4)) for k, v in f.items()}


def _about(data_dir, title: str, source: str, was: list) -> list:
    """The companies a recorded headline is about, by today's names (rules/names.json): until 4.01 any headline with "bank"
    was about Bank of India. Dhan's own tags are kept, except for the names that were wrong."""
    try:
        from live.notify import _name_rules, match_symbols, symbol_words
        from live.universe import load
        k = str(data_dir)
        if _C.get("names_of") != k:
            uni = load(data_dir, fetch=False, log=lambda m: None)
            _C.update(names_of=k, names=symbol_words(uni), fixed=set(_name_rules()))
        keep = [s.strip() for s in was if s.strip() and s.strip() not in _C["fixed"]] if source.lower().startswith("dhan") else []
        return sorted(set(match_symbols(title, _C["names"], 12)) | set(keep))
    except Exception:
        return [s.strip() for s in was if s.strip()]


def _prev_close(d: Day) -> dict:
    """The last recorded close before this day, on today's scale (split / bonus)."""
    import pandas as pd
    from . import histwin
    from live import corpact, openvol
    since = histwin.since().isoformat()
    files = sorted(f for f in (d.dir / "recordings").glob(f"{d.source}_????-??-??_bars.parquet")
                   if since <= f.name[len(d.source) + 1:len(d.source) + 11] < d.day)
    if not files:
        return {}
    day = files[-1].name[len(d.source) + 1:len(d.source) + 11]
    b = pd.read_parquet(files[-1], columns=["sym", "t", "c"]).sort_values("t").groupby("sym").c.last()
    acts = corpact.load(d.dir).get("rows") or []
    return {s: float(v) * openvol._factor(acts, s, day, d.day) for s, v in b.items()}


def day_list(d: Day, s: dict) -> list:
    """The stocks of the day for a setup, ranked with what was known when the list is made."""
    at, usual = int(s["at"]), d.usual(int(s["at"]))
    prev = _prev_close(d)
    n = d.at_.get("NIFTY")
    rows = []
    for sym, (vol, rng) in usual.items():
        i = d.at_.get(sym)
        if i is None or not d.stock[i] or d.have[:at, i].sum() < at - 2 or vol <= 0 or rng <= 0:
            continue
        o, c = d.O[i], d.C[at - 1, i]
        move = (c / o - 1) * 100
        gap = (o / prev[sym] - 1) * 100 if prev.get(sym) else None
        nm = (d.C[at - 1, n] / d.O[n] - 1) * 100 if n is not None else 0.0
        ratio = float(d.cv[at - 1, i] / vol)
        by = {"volume": ratio if ratio >= 1 else None, "move": abs(move) / rng, "rel": abs(move - nm) / rng,
              "gap": abs(gap) / rng if gap is not None else None, "range": (d.hi[at - 1, i] / d.lo[at - 1, i] - 1) * 100 / rng,
              "news": sum(1 for a, _ in d.news.get(sym, []) if a <= at) or None, "nazar": d.nazar.get(sym)}[s["rank"]]
        side = int(move > 0) - int(move < 0)
        if by is None or not np.isfinite(by):
            continue
        rows.append({"sym": sym, "by": float(by), "ratio": round(ratio, 3), "range": rng, "gap": gap,
                     "side": side * (1 if s["side"] == "with" else -1)})
    rows.sort(key=lambda r: (-r["by"], -r["ratio"], r["sym"]))
    return [dict(r, rank=k) for k, r in enumerate(rows[: int(s["top"])], 1)]


def _entry(d: Day, r: dict, s: dict) -> int | None:
    """The minute whose close gives the signal."""
    i, side, at, until = d.at_[r["sym"]], r["side"], int(s["at"]), int(s["until"])
    if not side:
        return None
    if s["go"] == "now":
        return at - 1
    H, L, C, A = d.H[:, i], d.L[:, i], d.C[:, i], d.avg[:, i]
    if s["go"] == "break":
        lvl = d.hi[at - 1, i] if side > 0 else d.lo[at - 1, i]
        hit = (H[at:until] > lvl) if side > 0 else (L[at:until] < lvl)
        k = np.flatnonzero(hit)
        return at + int(k[0]) if len(k) else None
    touched = False
    for m in range(at, until):                               # pullback: it touches its average, then closes back on its side
        if not np.isfinite(A[m]):
            continue
        touched = touched or (L[m] <= A[m] if side > 0 else H[m] >= A[m])
        if touched and side * (C[m] - A[m]) > 0 and side * (C[m] - C[m - 1]) > 0:
            return m
    return None


def trades(d: Day, s: dict, c: dict) -> list:
    """One lot per signal: bought at the ask of the next minutes, sold at the bid, all charges."""
    from live.paper import costs
    from live.universe import contract_lot
    found = []
    for r in day_list(d, s):
        m = _entry(d, r, s)
        lot = d.lots.get(r["sym"])
        if m is None or not lot:
            continue
        ch = d.opt.get((r["sym"], "CE" if r["side"] > 0 else "PE")) or {}
        if not ch:
            continue
        near, lot = ch[min(ch)], contract_lot(r["sym"], min(ch), lot)
        spot = d.C[m, d.at_[r["sym"]]]
        k = min(near, key=lambda x: abs(x - spot))
        found.append((r, m, lot, near[k], k, spot))
    q = d.quotes([f[3] for f in found]) if found else {}
    x = {**c["exit"], **(s.get("exit") or {})}
    h, mi = map(int, c["exit_hhmm"].split(":"))
    last = min(d.n - 1, h * 60 + mi - 555)
    out = []
    for r, m, lot, k, strike, spot in found:
        if k not in q:
            continue
        bid, ask = q[k]
        e = next((j for j in range(m + 1, min(m + 1 + int(c["entry_within_min"]), last)) if ask[j] >= bid[j] > 0), None)
        if e is None or (ask[e] - bid[e]) / ((ask[e] + bid[e]) / 2) * 100 >= c["max_spread_pct"]:
            continue
        E = float(ask[e])
        end = min(last, e + int(x["minutes"])) if x.get("minutes") else last
        px, why, j = None, "time", e
        for j in range(e + 1, end + 1):
            if not bid[j] > 0:
                continue
            px = float(bid[j])
            if px <= E * (1 - x["stop"] / 100):
                why = "stop"
                break
            if x.get("target") and px >= E * (1 + x["target"] / 100):
                why = "target"
                break
        if px is None:
            continue
        net = (px - E) * lot - costs(E, px, lot)
        f = d.facts(r["sym"], r["side"], m, r)
        f["premium"] = round(E / spot * 100, 3)
        out.append({"sym": r["sym"], "side": r["side"], "sector": d.sector.get(r["sym"]) or "Other", "strike": strike,
                    "in": e, "entry": E, "out": j, "exit": px, "why": why, "lot": lot, "net": round(net),
                    "pct": round(net / (E * lot) * 100, 2), "f": f})
    return out


# ---------------------------------------------------------------- the verdict
def fits(t: dict, when: list) -> bool:
    for a, o, v in when or []:
        x = t["f"].get(a)
        if x is None or not (x > float(v) if o == ">" else x < float(v)):
            return False
    return True


def luck(days: list, n: int = 20000) -> float | None:
    """How often random signs on whole days do as well or better (one-sided)."""
    v = np.array([x for x in days if x], float)
    if len(v) < 5 or v.sum() <= 0:
        return None
    if len(v) <= 14:
        signs = np.array(np.meshgrid(*[[-1, 1]] * len(v))).T.reshape(-1, len(v))
    else:
        signs = np.random.default_rng(7).choice([-1, 1], (n, len(v)))
    return float((signs @ v >= v.sum() - 1e-9).mean())


def stats(rows: list, quick: bool = False) -> dict:
    """rows: [(day, trade)]; quick leaves the luck test out"""
    if not rows:
        return {"trades": 0, "days": 0}
    p = np.array([t["pct"] for _, t in rows])
    by: dict = {}
    for d, t in rows:
        by[d] = by.get(d, 0.0) + t["pct"]
    rest = np.sort(p)[:-3]
    return {"trades": len(p), "days": len(by), "avg": round(float(p.mean()), 2), "won": round(100 * float((p > 0).mean())),
            "rupees": int(sum(t["net"] for _, t in rows)), "green": sum(v > 0 for v in by.values()),
            "without_best3": round(float(rest.mean()), 2) if len(rest) else None, "luck": None if quick else luck(list(by.values())),
            "sd": round(float(p.std(ddof=1)), 2) if len(p) > 1 else None}


def judge(card: dict, rows: list, market_days: list, born: list, bar: dict) -> dict:
    """The card's verdict, on market days from its date on. `rows`: every trade of its setup on every day; `born`: the
    "from" date of every card ever written.

    It is looked at on fixed days only (bar["looks"]), each time on the days up to then, so a lucky evening in between
    cannot make it proven; the luck test is multiplied by the looks and by the cards written until then. A card that
    clearly loses goes earlier. The verdict of a day never changes later."""
    when = card.get("when") or []
    days = [d for d in market_days if d >= card["from"]]
    old = [x for x in rows if x[0] < card["from"] and fits(x[1], when)]
    new = [x for x in rows if x[0] >= card["from"]]
    yes, no = [x for x in new if fits(x[1], when)], [x for x in new if not fits(x[1], when)]
    looks = sorted(int(x) for x in bar["looks"])
    v = {"now": stats(yes), "without": stats(no) if when else None, "before": stats(old), "market_days": len(days),
         "state": "trial", "on": None, "missing": [], "luck_all": None, "next_look": next((k for k in looks if k > len(days)), None)}
    for k, day in enumerate(days, 1):
        s = stats([x for x in yes if x[0] <= day], quick=k not in looks)
        if s["trades"] >= bar["losing_after_trades"] and s["avg"] + 2 * (s["sd"] or 0) / s["trades"] ** 0.5 < 0:
            return {**v, "state": "dropped", "on": day,
                    "missing": [f"clearly losing: {s['avg']:+.1f}% a trade over {s['trades']} trades"]}
        if k not in looks:
            continue
        o = stats([x for x in no if x[0] <= day], quick=True) if when else {"trades": 0}
        n = max(1, sum(1 for x in born if x <= day)) * len(looks)
        p = None if s.get("luck") is None else round(min(1.0, s["luck"] * n), 4)
        checks = [(s["trades"] >= bar["trades"], f"{s['trades']} of {bar['trades']} trades"),
                  (s["trades"] > 0 and s["avg"] > 0, "no money after costs"),
                  ((s.get("without_best3") or -1) > 0, "no money without its best three trades"),
                  (not o["trades"] or not s["trades"] or s["avg"] > o["avg"], "no better than without the condition"),
                  (p is not None and p < bar["p"], "luck not ruled out"
                   + (f" ({100 * p:.0f}% chance, under {100 * bar['p']:.0f}% needed)" if p is not None else ""))]
        v["luck_all"], v["missing"] = p, [w for ok, w in checks if not ok]
        if not v["missing"]:
            return {**v, "state": "proven", "on": day}
        if k == looks[-1]:
            return {**v, "state": "dropped", "on": day, "missing": [f"no proof after {k} market days", *v["missing"]]}
    return v


def groups(rows: list, least: int) -> dict:
    """The setup's trades by day, sector, index, news, time and stock: to look at, never a verdict."""
    def cut(f, edges, names):
        def g(t):
            x = t["f"].get(f)
            return None if x is None else names[int(np.searchsorted(edges, x, side="right"))]
        return g
    by = {"sector": lambda t: t["sector"], "index": cut("nifty", [-0.1, 0.1], ["Nifty against it", "Nifty flat", "Nifty with it"]),
          "market": cut("breadth", [40, 60], ["most stocks against it", "mixed market", "most stocks with it"]),
          "news": lambda t: "no news" if not t["f"].get("news_n") else
          {1: "news helps", 0: "news neutral", -1: "news against it"}[int(np.sign(t["f"]["news_tone"] or 0))],
          "time": cut("minute", [45, 75, 165], ["before 10:00", "10:00 to 10:30", "10:30 to 12:00", "after 12:00"]),
          "weekday": lambda t: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][int(t["f"]["weekday"]) - 1],
          "stock": lambda t: t["sym"]}
    out = {}
    for name, g in by.items():
        b: dict = {}
        for d, t in rows:
            k = g(t)
            if k is not None:
                b.setdefault(k, []).append((d, t))
        x = [{"name": k, **{a: z for a, z in stats(v, quick=True).items() if a in ("trades", "days", "avg", "won")}} for k, v in b.items()]
        x.sort(key=lambda r: (-r["trades"], r["name"]))
        out[name] = [dict(r, few=r["trades"] < least) for r in x[:12]]
    return out


# ---------------------------------------------------------------- the nightly run
def recorded_days(data_dir, c: dict, source: str = "upstox") -> list:
    from . import histwin
    a = max(histwin.since().isoformat(), c["seen_from"])
    n = len(source) + 1
    return sorted(d for d in (f.name[n:n + 10] for f in (Path(data_dir) / "recordings").glob(f"{source}_????-??-??_chains.parquet")) if d >= a)


def run(data_dir, log=print, should_stop=lambda: False) -> dict:
    c, data_dir, t0 = cfg(), Path(data_dir), time.time()
    xs = cards(data_dir, c)
    setups = {key(x["setup"], c): x["setup"] for x in xs}
    rows: dict = {k: [] for k in setups}
    good, left_out = [], {}
    for day in recorded_days(data_dir, c):
        if should_stop():
            raise RuntimeError("stopped")
        folder, d, whole = data_dir / DIR / day, None, True
        for k, s in setups.items():
            f = folder / f"{k}.json"
            try:
                got = json.loads(f.read_text())["trades"]
            except (OSError, ValueError, KeyError):
                try:
                    d = d or Day(data_dir, day, c)
                    got = trades(d, s, c)
                except NotReady as e:
                    left_out[day], whole = str(e), False
                    break
                folder.mkdir(parents=True, exist_ok=True)
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps({"day": day, "setup": s, "made": time.time(), "trades": got}))
                tmp.replace(f)
                log(f"{day}: {s['rank']} at {s['at']} min, {s['go']}: {len(got)} trades")
            rows[k] += [(day, t) for t in got]
        if whole:
            good.append(day)
    born = [x["from"] for x in xs]
    out = [{**x, "words": words(x), "verdict": judge(x, rows[key(x["setup"], c)], good, born, c["bar"])} for x in xs]
    first = key(xs[0]["setup"], c) if xs else None
    res = {"ok": True, "as_of": time.time(), "seconds": round(time.time() - t0), "days": good, "left_out": left_out, "bar": c["bar"],
           "cards": out, "groups": {k: groups(v, c["group_min_trades"]) for k, v in rows.items()}, "shown": first,
           "keys": {x["id"]: key(x["setup"], c) for x in xs}, "facts": FACTS, "ai": _ai_note(data_dir)}
    p = data_dir / OUT
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(res))
    tmp.replace(p)
    n = {s: sum(1 for x in out if x["verdict"]["state"] == s) for s in ("proven", "trial", "dropped")}
    log(f"{len(good)} recorded days, {len(out)} cards: {n['proven']} proven, {n['trial']} on trial, {n['dropped']} dropped")
    return {"cards": len(out), **n}


def _states(data_dir) -> dict:
    try:
        return {x["id"]: x["verdict"]["state"] for x in json.loads((Path(data_dir) / OUT).read_text())["cards"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def view(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / OUT).read_text())
    except (OSError, ValueError):
        c = cfg()
        return {"ok": False, "why": "The first run comes tonight after the close.", "bar": c["bar"], "facts": FACTS,
                "cards": [{**x, "words": words(x), "verdict": None} for x in cards(data_dir, c)], "ai": _ai_note(data_dir)}


# ---------------------------------------------------------------- the AI's weekly job: new entries, not new filters
def _ai_file(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / CARDS).read_text())
    except (OSError, ValueError):
        return {"cards": [], "asked": []}


def _ai_note(data_dir) -> dict:
    f = _ai_file(data_dir)
    return {"cards": len(f.get("cards") or []), "last": (f.get("asked") or [None])[-1]}


def next_market_day(after: dt.date) -> str:
    from live import session
    d = after + dt.timedelta(days=1)
    while session.session(d) is None:
        d += dt.timedelta(days=1)
    return d.isoformat()


def prompt(v: dict, c: dict) -> str:
    have = "\n".join(f"- {x['id']}: {x['words']} | since {x['from']}: "
                     + (f"{x['verdict']['now'].get('trades', 0)} trades, {x['verdict']['now'].get('avg', 0)}% a trade, {x['verdict']['state']}"
                        if x.get("verdict") else "not run") for x in v["cards"])
    g = (v.get("groups") or {}).get(v.get("shown")) or {}
    seen = "\n".join(f"- by {k}: " + "; ".join(f"{r['name']} {r['avg']:+.1f}% x{r['trades']}" for r in rows[:8] if r["trades"] >= 3)
                     for k, rows in g.items() if k != "stock")
    return (
        "You are the researcher of an Indian F&O paper-trading app (no real orders). It buys at-the-money stock options for the day; "
        "a trade costs about 2-3% of the premium, so a setup needs a real, repeated move of the stock. Combining the app's own alerts "
        "has been tried on 1.6 million setups: nothing passed. Do NOT propose filters on alerts.\n"
        f"Find at most {c['ai']['cards']} NEW intraday entry ideas with published evidence (academic papers, exchange or broker studies, "
        "tested trading research). Search the web if you can. Prefer ideas about which stocks have a reason to move today and which way. "
        "Say no idea rather than a weak one.\n\nEach idea must fit this grammar exactly:\n"
        "setup: at (5-240, minutes after 09:15 when the list is made), rank (" + "; ".join(f"{k} = {w}" for k, w in RANKS.items()) + "), "
        "top (3-60 stocks), side (with | against the stock's move since the open), go (break = the range so far breaks; now; pullback = back to "
        "the average price and turning), until (minutes after the open of the last buy, at most 330), exit {stop % 10-60, target % or null, "
        "minutes or null}\nwhen: 0 to 3 conditions [fact, \">\" or \"<\", number], facts: "
        + "; ".join(f"{k} = {w}" for k, w in FACTS.items())
        + f"\n\nCards already written (do not repeat them):\n{have}\n\nHow the first setup did so far, one lot, after costs (few trades, not proof):\n{seen or '- nothing yet'}"
        "\n\nEach idea is tested only on days after today. Answer with strict JSON only: {\"cards\": [{\"name\": short plain English, \"setup\": {..}, "
        "\"when\": [..], \"why\": \"one or two sentences: why it should make money for a buyer\", \"source\": \"title, year, link\"}]}")


def due(data_dir, today: dt.date, c: dict | None = None) -> str | None:
    """None when the AI should be asked today, else why not."""
    c = c or cfg()
    a = c["ai"]
    if not (c.get("on") and a.get("on")):
        return "switched off"
    f = _ai_file(data_dir)
    asked = [x for x in f.get("asked") or [] if x.get("ok")]
    if asked and (today - dt.date.fromisoformat(asked[-1]["day"])).days < int(a["every_days"]):
        return f"last asked on {asked[-1]['day']}, every {a['every_days']} days"
    st = _states(data_dir)
    if sum(1 for x in cards(data_dir, c) if st.get(x["id"], "trial") == "trial") >= int(c["max_open_cards"]):
        return f"{c['max_open_cards']} cards are on trial already"
    return None


def ask_ideas(data_dir, ai, today: dt.date | None = None, log=print) -> dict:
    """At most three new cards a week. Each is checked against the grammar and tested from the next market day on."""
    c = cfg()
    today = today or dt.datetime.now(IST).date()
    why = due(data_dir, today, c)
    if why:
        return {"new": 0, "why": why}
    v = view(data_dir)
    txt, web = None, False
    if c["ai"].get("web"):
        txt = ai.ask(prompt(v, c), 3000, task="proof_ideas", budget=("proof ideas", 2), web=True)
        web = bool(txt)
    txt = txt or ai.ask(prompt(v, c), 3000, task="proof_ideas", budget=("proof ideas", 2))
    note = {"day": today.isoformat(), "at": time.time(), "web": web, "ok": False, "new": 0, "refused": []}
    f = _ai_file(data_dir)
    kept = f.get("cards") or []
    if not txt:
        note["why"] = str(getattr(ai, "last_error", None) or "no answer")[:200]
    else:
        try:
            got = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])["cards"]
            note["ok"] = True
        except (ValueError, KeyError, TypeError):
            got, note["why"] = [], "the answer was not readable"
        st = _states(data_dir)
        have = {(key(x["setup"], c), json.dumps(x.get("when") or [])) for x in cards(data_dir, c)}
        room = int(c["max_open_cards"]) - sum(1 for x in cards(data_dir, c) if st.get(x["id"], "trial") == "trial")
        for x in got if isinstance(got, list) else []:
            name = str(x.get("name") or "")[:80] if isinstance(x, dict) else ""
            bad = "no name" if not name else valid_setup(x.get("setup")) or valid_when(x.get("when") or [])
            if not bad:
                s = {k: x["setup"][k] for k in ("at", "rank", "top", "side", "go", "until", "exit") if x["setup"].get(k) is not None}
                w = [[a, o, float(n)] for a, o, n in x.get("when") or []]
                bad = "already written" if (key(s, c), json.dumps(w)) in have else \
                    "no room" if note["new"] >= min(int(c["ai"]["cards"]), room) else None
            if bad:
                note["refused"].append({"name": name or "?", "why": bad})
                continue
            have.add((key(s, c), json.dumps(w)))
            kept.append({"id": f"ai_{today:%y%m%d}_{note['new'] + 1}", "name": name, "by": "Claude in the app", "from": next_market_day(today),
                         "setup": s, "when": w, "why": str(x.get("why") or "")[:400], "source": str(x.get("source") or "")[:240]})
            note["new"] += 1
    p = Path(data_dir) / CARDS
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"cards": kept, "asked": [*(f.get("asked") or []), note][-60:]}, indent=1))
    tmp.replace(p)
    log(f"{note['new']} new cards" + (f", {len(note['refused'])} refused" if note["refused"] else "") + (f" ({note['why']})" if note.get("why") else ""))
    return note
