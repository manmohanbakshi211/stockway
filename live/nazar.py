"""Nazar list (3.43): one supervised list of indices, stocks and sectors, kept before, during and after the session.

Mandeep, 6 Dec 2026: "jaise hume co relation, news events or aur bhi jo new features add kiya hai toh kya ab app closed
market ya new session se pehle ya session ke dauran koi index, stocks or sectors ki watch list ka supervision mein
rakhega taaki agar koi movement aaye to pata chal jaaye".

What the research says this can do: WHERE the movement will be is partly knowable (results days and filings move a
stock ~3x its normal hour; after-close order wins and results gap the next morning ~3x; the 09:20 in-play rank finds
~2.5x the day's big movers; the big-move model ranks the next hour's size, AUC 0.81). WHICH WAY is not. So the list
says why a name is on it, and a movement notice says what happened; neither says buy or sell.

Phases (Indian time, trading days from rules/health.json):
  closed  after 15:30 and on holidays: the list for the NEXT session (4.01, live/nextday.py: the last session's chart, the
          headlines and filings since its close; its results and board meetings, names that broke from their peers, the
          day's hottest and coldest sectors, your watchlist, the indices)
  pre     07:30-09:15: the same plus where each stock should open (GIFT Nifty's gap x the stock's beta)
  live    09:15-15:30: the names picked before the open stay; plus the in-play rank, the movers, Focus alerts; every minute each listed name is checked for a
          movement (a break of the day's high / low, the opening range or yesterday's high / low, a volume burst, new
          filing, a break from its peers, a high big-move reading; a sector turning hot or cold)

Gun: this file. Bullets: rules/nazar.json (sources, weights, triggers, Telegram limits). Information only: nothing
here trades or sends an order.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
CFG_FILE = Path(__file__).resolve().parents[1] / "rules" / "nazar.json"
KEY = "nazar:state"
LABEL_KIND = {"Results": "results", "Order win": "order_win", "M&A": "acquisition", "Buyback": "buyback",
              "Fund raising": "fund_raise", "Resignation": "top_exit", "Red flag": "regulator_action"}
WHAT = {"day_break": "broke today's {side}", "orb_break": "broke the opening range {side}",
        "prev_break": "broke yesterday's {side}", "vol_burst": "volume burst", "news": "new filing",
        "peer_break": "broke from its peers", "bigmove": "big-move reading high", "sector_turn": "sector turned {word}"}


def cfg() -> dict:
    return json.loads(CFG_FILE.read_text())


def _hm(s: str) -> dt.time:
    h, m = s.split(":")
    return dt.time(int(h), int(m))


def _trading(day: dt.date) -> bool:
    try:
        from .health import is_trading_day
        return is_trading_day(day)
    except Exception:
        return day.weekday() < 5


def phase(now: dt.datetime, c: dict | None = None) -> str:
    c = c or cfg()
    t = now.time()
    if not _trading(now.date()):
        return "closed"
    if _hm(c.get("pre_from", "07:30")) <= t < dt.time(9, 15):
        return "pre"
    if dt.time(9, 15) <= t < dt.time(15, 30):
        return "live"
    return "closed"


def for_day(now: dt.datetime) -> dt.date:
    """The session the list is for: today until 15:30 on a trading day, else the next trading day."""
    d = now.date()
    if _trading(d) and now.time() < dt.time(15, 30):
        return d
    d += dt.timedelta(days=1)
    while not _trading(d):
        d += dt.timedelta(days=1)
    return d


def last_close(day: dt.date) -> float:
    """15:30 of the trading day before `day` (epoch seconds)."""
    d = day - dt.timedelta(days=1)
    while not _trading(d):
        d -= dt.timedelta(days=1)
    return dt.datetime.combine(d, dt.time(15, 30), IST).timestamp()


def _filing_ts(s) -> float | None:
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return dt.datetime.strptime(str(s), fmt).replace(tzinfo=IST).timestamp()
        except (TypeError, ValueError):
            continue
    return None


# ------------------------------------------------------------------ building the list
def build(e, now: dt.datetime, c: dict | None = None, carry: dict | None = None) -> dict:
    """{key: item} with each name's reasons (source, words, weight); indices always, then your watchlist, then the
    highest scores up to max_stocks, and the hottest / coldest sectors. carry: this session's list so far (4.01): during the
    session the names chosen before the open stay as they were."""
    c = c or cfg()
    src = c.get("sources") or {}
    ph = phase(now, c)
    day = for_day(now)
    items: dict = {}

    def add(sym, kind, sid, words, w=0.0, extra=None):
        if kind == "stock" and sid != "manual" and known and sym not in known:
            return                                          # F&O names only (the app's own universe)
        key = f"{kind}:{sym}"
        it = items.setdefault(key, {"key": key, "sym": sym, "kind": kind, "reasons": [], "score": 0.0})
        if any(r["src"] == sid for r in it["reasons"]):
            return
        it["reasons"].append({"src": sid, "words": words, **(extra or {})})
        it["score"] += float(w)

    known = set((getattr(e, "metrics", None) or {}).keys()) | set((getattr(e, "daily", None) or {}).keys())
    uni = getattr(e, "uni", None)
    if uni is not None:
        known |= set(getattr(uni, "underlyings", {}) or {})
    ix_known = set(known)
    known |= set(getattr(getattr(e, "context", None), "fo_symbols", None) or ())      # 4.01: also before the scanner starts
    em = {}
    try:
        em = e.expmove_now(now) or {}
    except Exception:
        em = {}
    og = None
    if ph in ("pre", "live"):
        try:
            og = e.opengap_now(now) or None
        except Exception:
            og = None
    for s in c.get("indices") or []:
        if ix_known and s not in ix_known:
            continue
        x = em.get(s) or {}
        if x.get("pct") is not None:
            add(s, "index", "expmove", f"expected move ±{x['pct']:.1f}% ({x.get('word', 'normal day')})", 0)
        else:
            add(s, "index", "index", "always watched", 0)
        if s == "NIFTY" and og and og.get("gap_pct") is not None:
            add(s, "index", "open_gap", f"GIFT Nifty says open {og['gap_pct']:+.2f}% ({og.get('word', '')})".replace(" ()", ""), 0)

    if (src.get("manual") or {}).get("on"):
        try:
            from . import watchlist
            for s in watchlist.manual(e.store):
                add(s, "index" if s in (c.get("indices") or []) else "stock", "manual", src["manual"].get("words", "on your watchlist"),
                    src["manual"].get("w", 5))
        except Exception:
            pass

    ctx = getattr(e, "context", None)
    if (src.get("results_day") or {}).get("on") and ctx is not None:
        for ev in getattr(ctx, "events_cal", []) or []:
            if ev.get("date") == day.isoformat() and ev.get("sym"):
                what = "Results" if ev.get("results") else "Board meeting"
                add(ev["sym"], "stock", "results_day", f"{what} {'today' if day == now.date() else day.strftime('%a %d %b')}"
                    + (f" ({str(ev.get('purpose'))[:40]})" if ev.get("purpose") and not ev.get("results") else ""),
                    src["results_day"].get("w", 4) if ev.get("results") else src["results_day"].get("w_other", 2))

    if (src.get("filing") or {}).get("on") and ctx is not None:
        since = last_close(day)
        labels = set(src["filing"].get("labels") or [])
        for f in list(getattr(ctx, "filings", []) or [])[:150]:
            ts = _filing_ts(f.get("time"))
            if not f.get("sym") or f.get("label") not in labels or ts is None or ts < since:
                continue
            hist = None
            try:
                from lab import newsreact as NR
                when = "market" if dt.time(9, 15) <= dt.datetime.fromtimestamp(ts, IST).time() < dt.time(15, 30) else "closed"
                hist = (NR.lookup(e.data_dir, LABEL_KIND.get(f["label"]), when) or {}).get("word")
            except Exception:
                hist = None
            add(f["sym"], "stock", "filing", f"{f['label']} filed {dt.datetime.fromtimestamp(ts, IST):%d %b %H:%M}"
                + (f": {hist}" if hist else ""), src["filing"].get("w", 4), {"seq": f.get("seq")})

    if (src.get("peer_break") or {}).get("on"):
        try:
            from lab import peers as PE
            net = (PE.view(e.data_dir) or {}).get("net") or {}
            moves = day_moves(e)
            for b in PE.today_breaks(net, moves, top=12) if net and moves else []:
                if abs(b["gap"]) >= float(src["peer_break"].get("min_gap_pct", 2.0)):
                    add(b["sym"], "stock", "peer_break", f"{b['move']:+.1f}% while its peers {b['peers_move']:+.1f}% "
                        f"({', '.join(b['peers'][:3])})", src["peer_break"].get("w", 3))
        except Exception:
            pass

    if ph in ("pre", "live") and (src.get("open_gap") or {}).get("on"):
        try:
            no = e.nextopen_now(now) or {}
            for r in (no.get("up") or []) + (no.get("down") or []):
                if abs(r.get("gap_pct") or 0) >= float(src["open_gap"].get("min_gap_pct", 0.8)):
                    add(r["sym"], "stock", "open_gap", f"expected to open {r['gap_pct']:+.1f}%"
                        + (f" ({r['size_x']}x its normal gap)" if r.get("size_x") else ""), src["open_gap"].get("w", 3))
        except Exception:
            pass

    if ph == "live":
        ip = getattr(e, "inplay", None) or {}
        if (src.get("inplay") or {}).get("on"):
            for s, rk in sorted(ip.items(), key=lambda kv: kv[1])[: int(src["inplay"].get("top", 10))]:
                add(s, "stock", "inplay", f"in play at 09:20 (rank {rk})", src["inplay"].get("w", 3))
        if (src.get("movers") or {}).get("on") and getattr(e, "metrics", None):
            try:
                for m in (e._movers().get("hot") or [])[: int(src["movers"].get("top", 6))]:
                    add(m["sym"], "stock", "movers", f"moving now {m.get('chg_pct') or 0:+.1f}%"
                        + (f", volume {m['rel_vol']:.1f}x" if m.get("rel_vol") else ""), src["movers"].get("w", 2))
            except Exception:
                pass
        if (src.get("focus") or {}).get("on"):
            try:
                from . import watchlist
                for p in watchlist.picks(e, set(), n=8):
                    if not p.get("why", "").startswith("Focus"):
                        continue
                    add(p["sym"], "stock", "focus", p["why"], src["focus"].get("w", 2))
            except Exception:
                pass

    sh = src.get("sector_heat") or {}
    if sh.get("on"):
        secs = ((getattr(e, "temperature", None) or {}).get("sectors")) or []
        hot = [s for s in secs if s.get("temp") is not None and s["temp"] >= float(sh.get("hot", 80))]
        cold = [s for s in secs if s.get("temp") is not None and s["temp"] <= float(sh.get("cold", 20))]
        for s in (hot[: int(c.get("max_sectors", 4)) // 2 or 1] + cold[::-1][: int(c.get("max_sectors", 4)) // 2 or 1]):
            word = "hot (most stocks up, above VWAP)" if s["temp"] >= float(sh.get("hot", 80)) else "cold (most stocks down, below VWAP)"
            add(s["sector"], "sector", "sector_heat", f"{word}: {s['chg']:+.1f}% on average, {s['n']} stocks", 0, {"temp": s["temp"]})

    nx = carried(items, carry) if carry and (ph == "live" or getattr(e, "_session_worker", False)) else next_reasons(e, now, day, c, items, known)       # 4.01

    keep = {k: v for k, v in items.items() if v["kind"] in ("index", "sector")}
    stocks = sorted((v for v in items.values() if v["kind"] == "stock"),
                    key=lambda v: (-any(r["src"] == "manual" for r in v["reasons"]), -v["score"], v["sym"]))
    stocks = [v for v in stocks if v["score"] > 0 or any(r["src"] == "manual" for r in v["reasons"])]
    for v in stocks[: int(c.get("max_stocks", 15))]:
        keep[v["key"]] = dict(v, base=True)                       # what the list was until 4.00 (the GPT account asks for it)
    for v in nx:
        keep.setdefault(v["key"], v)
    return keep


NEXT_SRC = ("chart", "headline", "filing", "results_day")


def carried(items: dict, carry: dict) -> list:
    """The names picked before the open, with the reasons they had then."""
    out = []
    for k, old in carry.items():
        if old.get("kind") != "stock" or not old.get("next"):
            continue
        it = items.setdefault(k, dict(key=k, sym=old["sym"], kind="stock", reasons=[], score=0.0))
        have = {r["src"] for r in it["reasons"]}
        it["reasons"] += [r for r in old.get("reasons") or [] if r["src"] in NEXT_SRC and r["src"] not in have]
        it.update(next=old["next"], **({"levels": old["levels"]} if old.get("levels") else {}))
        out.append(it)
    return out


def next_reasons(e, now: dt.datetime, day: dt.date, c: dict, items: dict, known: set) -> list:
    """4.01: the names for `day` by what is known before its open (live/nextday.py): adds the reasons, the "next" score and
    the last session's levels to `items`; returns the best next.max stocks. The other sources keep their own places."""
    x = c.get("next") or {}
    if not x.get("on"):
        return []
    from . import nextday as ND
    fo = ND.names(e) or {s for s in known if s not in ND.INDEX}
    a, z = last_close(day), dt.datetime.combine(day, dt.time(9, 15), IST).timestamp()
    prev = dt.datetime.fromtimestamp(a, IST).date().isoformat()
    try:
        ch = ND.chart(e.data_dir, prev, c)
    except Exception:
        ch = {}
    news = getattr(getattr(e, "news", None), "items", None) or []
    hl = ND.headlines([*news, *(getattr(e, "next_news", None) or [])], a, z, fo)
    fil: dict = {}
    for f in list(getattr(getattr(e, "context", None), "filings", None) or []):
        ts = _filing_ts(f.get("time"))
        if f.get("sym") in fo and f.get("label") and ts is not None and a <= ts < z:
            w = float((x.get("filing_w") or {}).get(f["label"], (x.get("filing_severity_w") or {}).get(str(f.get("severity") or 0), 0)))
            if w > (fil.get(f["sym"]) or (0,))[0]:
                fil[f["sym"]] = (w, f, ts)
    cal = {ev["sym"] for ev in getattr(getattr(e, "context", None), "events_cal", None) or []
           if ev.get("date") == day.isoformat() and ev.get("results") and ev.get("sym") in fo}
    out = []
    for s in sorted({s for s, r in ch.items() if r["score"] >= float(x.get("chart_min", 0.5)) and s in fo} | set(hl) | set(fil) | cal):
        key = f"stock:{s}"
        it = items.get(key) or dict(key=key, sym=s, kind="stock", reasons=[], score=0.0)
        have = {r["src"] for r in it["reasons"]}
        w = 0.0
        r = ch.get(s)
        if r:
            w += max(0.0, r["score"])
            it["levels"] = {"day": prev, "h": r["h"], "l": r["l"], "c": r["c"]}
            if r["score"] >= float(x.get("chart_min", 0.5)):
                it["reasons"].append({"src": "chart", "words": ND.words(r, prev)})
        if s in hl:
            h = hl[s]
            w += min(h["n"], int(x.get("headline_max", 3))) * float(x.get("headline_w", 1)) \
                + min(h["lists"], int(x.get("list_max", 2))) * float(x.get("list_w", 0.5))
            it["reasons"].append({"src": "headline", "words": ND.headline_words(h), "tone": h["tone"]})
        if s in fil:
            w += fil[s][0]
            if "filing" not in have:
                f = fil[s][1]
                it["reasons"].append({"src": "filing", "words": f"{f['label']} filed {dt.datetime.fromtimestamp(fil[s][2], IST):%d %b %H:%M}", "seq": f.get("seq")})
        if s in cal:
            w += float(x.get("results_day_w", 4))
        if w > 0:
            it["next"] = round(w, 3)
            items.setdefault(key, it)
            out.append(it)
    best = sorted(out, key=lambda v: (-ch.get(v["sym"], {}).get("score", 0), v["sym"]))[: int(x.get("chart_always", 0))]
    first = {v["sym"] for v in best if any(r["src"] == "chart" for r in v["reasons"])}
    out.sort(key=lambda v: (v["sym"] not in first, -v["next"], v["sym"]))
    return out[: int(x.get("max", 25))]


def day_moves(e) -> dict:
    """symbol -> today's % move (live prices), else the last session's (daily candles)."""
    out = {}
    for sym, m in (getattr(e, "metrics", None) or {}).items():
        try:
            o, sp = m.get("day_o"), m.get("spot")
            if o and sp:
                out[sym] = (float(sp) / float(o) - 1) * 100
        except Exception:
            continue
    if out:
        return out
    for sym, d in (getattr(e, "daily", None) or {}).items():
        try:
            rows = (d or {}).get("d_ohlc") or []
            if len(rows) >= 2 and rows[-2][4] and rows[-1][4]:
                out[sym] = (float(rows[-1][4]) / float(rows[-2][4]) - 1) * 100
        except Exception:
            continue
    return out


# ------------------------------------------------------------------ movements (session only)
def opening_range(rows, start, minutes):
    """Require every distinct minute from the calendar open. Never slide a partial range."""
    import math
    end = start + 60 * minutes
    first = [r for r in rows if start <= float(r[0]) < end]
    if minutes < 1 or [float(r[0]) for r in first] != [start + 60 * i for i in range(minutes)]:
        return None
    pairs = [(float(r[2]), float(r[3])) for r in first]
    if any(not (math.isfinite(h) and 0 < l <= h) for h, l in pairs):
        return None
    return max(h for h, _ in pairs), min(l for _, l in pairs)


def _rows(e, sym: str, now_ts: float) -> list:
    st = getattr(e, "state", None)
    if st is None:
        return []
    try:
        with st.lock:
            b = st.bars.get(sym)
            rows = [list(x) for x in tuple(b.bars)] if b and b.bars else []
    except Exception:
        return []
    return [r for r in rows if float(r[0]) + 60 <= now_ts]


def check(e, item: dict, now: dt.datetime, fired: dict, c: dict) -> list:
    """Movements of one listed stock or index right now: [{kind, side, words}], each once a day each way (or after
    repeat_min for a volume burst). `fired` (key -> epoch) is updated."""
    tg = c.get("triggers") or {}
    out = []
    now_ts = now.timestamp()
    sym = item["sym"]

    def fire(kind, side, words, repeat_min=None):
        k = f"{item['key']}|{kind}|{side}"
        last = fired.get(k)
        if last and (repeat_min is None or now_ts - last < 60 * float(repeat_min)):
            return
        fired[k] = now_ts
        out.append({"mv": kind, "side": side, "words": words})

    if now.time() < _hm(tg.get("after", "09:30")):
        return out
    from .session import bounds
    t0, end = bounds(now.astimezone(IST).date())
    rows = [r for r in _rows(e, sym, now_ts) if t0 <= float(r[0]) < end]
    m = (getattr(e, "metrics", None) or {}).get(sym) or {}
    if len(rows) >= 3:
        last = rows[-1]
        cl, before = float(last[4]), rows[:-1]
        hi_b, lo_b = max(float(r[2]) for r in before), min(float(r[3]) for r in before)
        if (tg.get("day_break") or {}).get("on"):
            if cl > hi_b:
                fire("day_break", "up", f"broke today's high {hi_b:,.2f} (now {cl:,.2f})")
            elif cl < lo_b:
                fire("day_break", "down", f"broke today's low {lo_b:,.2f} (now {cl:,.2f})")
        ob = tg.get("orb_break") or {}
        if ob.get("on"):
            minutes = int(ob.get("orb_min", 15))
            orb = opening_range(rows, t0, minutes)
            if orb and float(last[0]) >= t0 + minutes * 60:
                oh, ol = orb
                if cl > oh:                                   # beyond it now (once a day each way)
                    fire("orb_break", "up", f"broke the opening range high {oh:,.2f}")
                elif cl < ol:
                    fire("orb_break", "down", f"broke the opening range low {ol:,.2f}")
        pv = (((getattr(e, "daily", None) or {}).get(sym) or {}).get("prev")) or {}
        if (tg.get("prev_break") or {}).get("on") and pv.get("h") and pv.get("l"):
            ph_, pl_ = float(pv["h"]), float(pv["l"])
            # beyond yesterday's level now, after a close on the other side today (a gap that opened beyond it is not a break)
            if cl > ph_ and any(float(r[4]) <= ph_ for r in before):
                fire("prev_break", "up", f"broke yesterday's high {ph_:,.2f}")
            elif cl < pl_ and any(float(r[4]) >= pl_ for r in before):
                fire("prev_break", "down", f"broke yesterday's low {pl_:,.2f}")
        vb = tg.get("vol_burst") or {}
        if vb.get("on") and len(rows) >= 6:
            r5 = (cl / float(rows[-6][4]) - 1) * 100 if float(rows[-6][4]) else 0
            rv = m.get("rel_vol")
            if rv is not None and rv >= float(vb.get("rel_vol", 3.0)) and abs(r5) >= float(vb.get("ret5_pct", 0.6)):
                fire("vol_burst", "up" if r5 > 0 else "down", f"{r5:+.1f}% in 5 min on {rv:.1f}x volume",
                     repeat_min=vb.get("repeat_min", 30))
    if (tg.get("news") or {}).get("on") and getattr(e, "context", None) is not None and item["kind"] == "stock":
        since = dt.datetime.combine(now.date(), dt.time(9, 15), IST).timestamp()
        for f in list(getattr(e.context, "filings", []) or [])[:60]:
            ts = _filing_ts(f.get("time"))
            if f.get("sym") == sym and f.get("label") and ts and ts >= since:
                fire("news", f"seq{f.get('seq')}", f"new filing: {f['label']} ({str(f.get('desc') or '')[:60]})")
    return out


class Nazar:
    """Keeps the list and the movement feed; tick() from the engine's loops (outside and inside the session)."""

    def __init__(self, e):
        self.e = e
        self.lock = threading.Lock()
        st = {}
        try:
            st = e.store.get(KEY, {}) or {}
        except Exception:
            st = {}
        self.state = {"for_day": st.get("for_day"), "items": st.get("items") or {}, "built_at": st.get("built_at"),
                      "phase": st.get("phase"), "feed": st.get("feed") or [], "fired": st.get("fired") or {},
                      "sent": st.get("sent") or [], "list_sent": st.get("list_sent"), "feed_day": st.get("feed_day")}
        self._last_check = 0.0
        self._last_bm = 0.0
        self._next_at = 0.0
        self._next_news()

    # ---- 4.01: what is gathered between the sessions
    def _next_file(self) -> Path:
        return Path(self.e.data_dir) / "nextday" / "headlines.json"

    def _next_news(self, fetch: bool = False, since: float = 0.0):
        """The headlines since the last close from the list's own feeds (rules/nazar.json next.feeds), kept across
        restarts. They only make the list: no alert comes from them."""
        kept = []
        try:
            kept = json.loads(self._next_file().read_text())
        except (OSError, ValueError):
            pass
        if fetch:
            from .notify import News, match_symbols
            words = getattr(self.e, "words", None) or {}
            n = News(getattr(self.e, "log", print), (cfg().get("next") or {}).get("feeds") or {})
            n.seen = {x["title"] for x in kept}
            kept = [x for x in [*n.fetch({}), *kept] if x["ts"] >= since]
            for x in kept:
                if words:
                    x["syms"] = match_symbols(x["title"], words, 12)
            self.news_errors = dict(n.errors)
            self._next_file().parent.mkdir(parents=True, exist_ok=True)
            self._next_file().write_text(json.dumps(kept[:1500]))
        self.e.next_news = kept

    def _gather(self, now: dt.datetime, ph: str, c: dict):
        """Outside the session, every refresh_min: the feeds, the daily candles, and the grade of the lists that are over."""
        x = c.get("next") or {}
        every = 60 * float((x.get("refresh_min") or {}).get(ph, 0) or 0)
        if not x.get("on") or not every or time.time() - self._next_at < every or not getattr(self.e, "words", None):
            return
        self._next_at = time.time()
        from . import nextday as ND

        def run():
            try:
                self._next_news(True, last_close(for_day(now)))
                ND.refresh(self.e.data_dir, now, ND.names(self.e), c, log=getattr(self.e, "log", print))
                ND.grade(self.e.data_dir, getattr(self.e, "log", print))
                with self.lock:
                    self.state["built_at"] = None                       # the list is made again with it at the next look
            except Exception as ex:
                getattr(self.e, "log", print)(f"Nazar list, gathering for the next session: {ex}")
        if getattr(self, "_gathering", None) is None or not self._gathering.is_alive():
            self._gathering = threading.Thread(target=run, daemon=True, name="nazar-gather")
            self._gathering.start()

    def _save(self):
        try:
            self.e.store.put(KEY, self.state)
        except Exception:
            pass

    def tick(self, now: dt.datetime | None = None):
        c = cfg()
        now = now or dt.datetime.now(IST)
        ph = phase(now, c)
        day = for_day(now).isoformat()
        with self.lock:
            if self.state.get("feed_day") != now.date().isoformat() and ph == "live":
                self.state.update(feed=[], fired={}, sent=[], feed_day=now.date().isoformat())
            due = (self.state.get("for_day") != day or self.state.get("phase") != ph or not self.state.get("built_at")
                   or time.time() - float(self.state["built_at"]) > 60 * float((c.get("rebuild_min") or {}).get(ph, 15)))
        if due:
            with self.lock:
                same = self.state.get("for_day") == day
                carry = {k: v for k, v in (self.state.get("items") or {}).items() if v.get("next")} if same else {}
            items = build(self.e, now, c, carry)
            with self.lock:
                old = self.state.get("items") or {}
                for k, v in items.items():
                    v["since"] = (old.get(k) or {}).get("since") or time.time()
                    v["last"] = (old.get(k) or {}).get("last")
                self.state.update(items=items, for_day=day, phase=ph, built_at=time.time())
            self._save()
        own = not getattr(self.e, "_session_worker", False)            # a replay of a recorded day gathers and keeps nothing
        if own and ph in ("closed", "pre"):
            self._gather(now, ph, c)
        if own and (c.get("next") or {}).get("on") and _trading(now.date()) and dt.time(9, 8) <= now.time() < dt.time(9, 15):
            self._freeze(now)
        if ph == "pre":
            self._send_list(now, c)                                 # 4.01: before the open, not in the first minute after it
        if ph == "live":
            self._send_list(now, c)
            if time.time() - self._last_check >= float(c.get("check_s", 60)):
                self._last_check = time.time()
                self._movements(now, c)

    def _freeze(self, now: dt.datetime):
        from . import nextday as ND
        try:
            with self.lock:
                items = {k: dict(v) for k, v in (self.state.get("items") or {}).items()}
            if ND.freeze(self.e.data_dir, now.date().isoformat(), items):
                getattr(self.e, "log", print)(f"Nazar list for today kept: {sum(1 for v in items.values() if v.get('next'))} names from the last session, the news and the filings")
        except Exception as ex:
            getattr(self.e, "log", print)(f"Nazar list not kept: {ex}")

    def _movements(self, now: dt.datetime, c: dict):
        new = []
        with self.lock:
            items = dict(self.state.get("items") or {})
            fired = self.state.setdefault("fired", {})
        for key, it in items.items():
            if it["kind"] == "sector":
                continue
            try:
                for mv in check(self.e, it, now, fired, c):
                    new.append((it, mv))
            except Exception:
                continue
        new += self._peer_and_sector(now, items, fired, c)
        new += self._bigmove(now, items, fired, c)
        if not new:
            return
        rows = []
        for it, mv in new:
            m = (getattr(self.e, "metrics", None) or {}).get(it["sym"]) or {}
            rows.append({"ts": time.time(), "key": it["key"], "sym": it["sym"], "kind": it["kind"], "what": mv["mv"],
                         "side": mv["side"], "words": mv["words"], "chg_pct": m.get("chg_pct"), "spot": m.get("spot"),
                         "why_listed": [r["words"] for r in it.get("reasons") or []][:3]})
        with self.lock:
            self.state["feed"] = (rows[::-1] + (self.state.get("feed") or []))[: int(c.get("keep_feed", 300))]
            for r in rows:
                if r["key"] in self.state["items"]:
                    self.state["items"][r["key"]]["last"] = {"ts": r["ts"], "words": r["words"], "side": r["side"]}
        self._save()
        for r in rows:
            self._telegram(r, c)

    def _peer_and_sector(self, now, items, fired, c) -> list:
        out = []
        tg = c.get("triggers") or {}
        now_ts = now.timestamp()
        if (tg.get("peer_break") or {}).get("on"):
            try:
                from lab import peers as PE
                net = (PE.view(self.e.data_dir) or {}).get("net") or {}
                br = {b["sym"]: b for b in PE.today_breaks(net, day_moves(self.e), top=40)} if net else {}
                for it in items.values():
                    b = br.get(it["sym"])
                    if it["kind"] == "stock" and b and abs(b["gap"]) >= float(tg["peer_break"].get("gap_pct", 2.5)):
                        k = f"{it['key']}|peer_break|{'up' if b['gap'] > 0 else 'down'}"
                        if k not in fired:
                            fired[k] = now_ts
                            out.append((it, {"mv": "peer_break", "side": "up" if b["gap"] > 0 else "down",
                                             "words": f"{b['move']:+.1f}% while its peers {b['peers_move']:+.1f}%"}))
            except Exception:
                pass
        st = tg.get("sector_turn") or {}
        if st.get("on"):
            secs = {s["sector"]: s for s in ((getattr(self.e, "temperature", None) or {}).get("sectors") or [])}
            for name, s in secs.items():
                if s.get("temp") is None:
                    continue
                side = "up" if s["temp"] >= float(st.get("hot", 80)) else "down" if s["temp"] <= float(st.get("cold", 20)) else None
                if not side:
                    continue
                k = f"sector:{name}|sector_turn|{side}"
                if k in fired:
                    continue
                fired[k] = now_ts
                it = items.get(f"sector:{name}") or dict(key=f"sector:{name}", sym=name, kind="sector", reasons=[])
                out.append((it, {"mv": "sector_turn", "side": side,
                                 "words": f"sector turned {'hot' if side == 'up' else 'cold'}: {s['chg']:+.1f}% on average, "
                                          f"{s['temp']} of 100 ({s['n']} stocks)"}))
        return out

    def _bigmove(self, now, items, fired, c) -> list:
        bm = (c.get("triggers") or {}).get("bigmove") or {}
        if not bm.get("on") or time.time() - self._last_bm < 60 * float(bm.get("every_min", 5)):
            return []
        self._last_bm = time.time()
        out = []
        try:
            if getattr(self.e, "_bigmove", None) is None:
                from .bigmove import BigMove
                self.e._bigmove = BigMove(self.e)
            for it in items.values():
                if it["kind"] != "stock":
                    continue
                r = self.e._bigmove.score(it["sym"], now) or {}
                if r.get("band") == bm.get("band", "high"):
                    k = f"{it['key']}|bigmove|x"
                    if k not in fired:
                        fired[k] = now.timestamp()
                        out.append((it, {"mv": "bigmove", "side": "x",
                                         "words": f"big-move reading high: {round(100 * (r.get('p') or 0))}% chance of a 20% option move within the hour (size, not direction)"}))
        except Exception:
            pass
        return out

    def _telegram(self, r: dict, c: dict):
        t = c.get("telegram") or {}
        tg = getattr(self.e, "telegram", None)
        if not t.get("on") or tg is None or r["what"] not in set(t.get("kinds") or []):
            return
        now = time.time()
        with self.lock:
            sent = [x for x in (self.state.get("sent") or []) if now - x[0] < 3600]
            if len(sent) >= int(t.get("max_per_hour", 6)):
                return
            if any(x[1] == r["key"] and now - x[0] < 60 * float(t.get("cooldown_min", 30)) for x in sent):
                return
            sent.append([now, r["key"]])
            self.state["sent"] = sent
        arrow = "🟢" if r["side"] == "up" else "🔴" if r["side"] == "down" else "🟡"
        why = "; ".join(r.get("why_listed") or [])
        txt = (f"👀 <b>Nazar</b> {arrow} <b>{_esc(r['sym'])}</b> {_esc(r['words'])}"
               + (f" ({r['chg_pct']:+.1f}% today)" if isinstance(r.get("chg_pct"), (int, float)) else "")
               + (f"\nOn the list: {_esc(why)}" if why else "") + "\nInformation only, not a trade.")
        try:
            tg.send(txt)
        except Exception:
            pass

    def _send_list(self, now: dt.datetime, c: dict):
        t = c.get("telegram") or {}
        tg = getattr(self.e, "telegram", None)
        day = now.date().isoformat()
        if not t.get("on") or tg is None or self.state.get("list_sent") == day or now.time() < _hm(t.get("list_at", "09:00")):
            return
        with self.lock:
            self.state["list_sent"] = day
        self._save()
        try:
            tg.send(list_text(self.state.get("items") or {}, now))
        except Exception:
            pass

    def view(self, now: dt.datetime | None = None) -> dict:
        now = now or dt.datetime.now(IST)
        c = cfg()
        with self.lock:
            items = [dict(v) for v in (self.state.get("items") or {}).values()]
            feed = list(self.state.get("feed") or [])
            st = {k: self.state.get(k) for k in ("for_day", "built_at", "phase")}
        mets = getattr(self.e, "metrics", None) or {}
        for v in items:
            m = mets.get(v["sym"]) or {}
            v.update(chg_pct=m.get("chg_pct"), spot=m.get("spot"), rel_vol=m.get("rel_vol"))
        order = {"index": 0, "sector": 1, "stock": 2}
        ix = {s_: i for i, s_ in enumerate(c.get("indices") or [])}
        by = "score" if phase(now, c) == "live" else "next"
        items.sort(key=lambda v: (order.get(v["kind"], 3), ix.get(v["sym"], 99), -(v.get(by) or 0), -v.get("score", 0), v["sym"]))
        rec, src = None, {}
        try:
            from . import nextday as ND
            rec, src = ND.record(self.e.data_dir), ND.load(self.e.data_dir)
        except Exception:
            pass
        last = max(src.get("days") or {"": 0})
        return {"phase": phase(now, c), "phase_words": PHASE_WORDS.get(phase(now, c)), **st, "items": items, "feed": feed[:100],
                "next": {"record": rec, "candles": {"day": last or None, "src": (src.get("src") or {}).get(last), "error": src.get("error")},
                         "headlines": len(getattr(self.e, "next_news", None) or []), "feed_errors": getattr(self, "news_errors", {}),
                         "filings": len(getattr(getattr(self.e, "context", None), "filings", None) or [])},
                "telegram": (c.get("telegram") or {}).get("on"), "rules": {k: c.get(k) for k in ("max_stocks", "max_sectors")}}


PHASE_WORDS = {"closed": "Market closed: the list for the next session (the last session's chart, news and filings since the "
                         "close, results, your watchlist)",
               "pre": "Before the open: the last session's chart, news and filings since its close, and where each stock should "
                      "open (GIFT Nifty x its beta)",
               "live": "Session: every listed name checked every minute for a movement"}


def _esc(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def list_text(items: dict, now: dt.datetime) -> str:
    v = sorted(items.values(), key=lambda x: ({"index": 0, "sector": 1, "stock": 2}.get(x["kind"], 3), -x.get("score", 0)))
    lines = [f"👀 <b>Nazar list for {now:%a %d %b}</b> (information only)"]
    for x in v[:20]:
        if x["kind"] == "index" and len(x.get("reasons") or []) <= 1 and (x["reasons"] or [{}])[0].get("src") == "index":
            continue
        lines.append(f"• <b>{_esc(x['sym'])}</b>: {_esc('; '.join(r['words'] for r in (x.get('reasons') or [])[:2]))}")
    return "\n".join(lines)
