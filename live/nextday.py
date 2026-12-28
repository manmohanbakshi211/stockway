"""4.01 The next session's list: what the last session, the news and the filings say about it (for live/nazar.py).

Mandeep, 28 Dec 2026, 08:49: "nazar list humein session close hone ke baad se next session ke liye ... vo banti hi nahi ...
chart or price action agar last session mein bana toh next session mein agar move aa sakta ye bhi dekhna hai".

What was wrong: before the open the list had two names, neither in F&O. NSE's filings page gives only its newest 20 filings
when it is asked without dates, headlines read before the scanner started had no stock names on them, and the last
session's chart was not a reason at all.

What the recorded days say (4 Nov to 24 Dec 2026, 28 days with a history before them, 220 F&O stocks): the list of 25 below caught
5.7 of the day's 20 biggest moves (measured against each stock's usual range); 25 names drawn at random catch 2.3. Which way a
stock goes is not in the chart: after a big volume or a break it went on the same way in 45% of the cases.

  candles   one daily candle per F&O stock and day since the history window began: the day's own recording when it is whole,
            replaced by the exchange's official file (NSE's public MCP server: no login, end of day) when that is out
  chart     ln(volume against usual) + ln(range against usual) + 0.3 for a 20-day break (rules/nazar.json "next")
  freeze    the list as it stood before the open is kept (data/nextday/list_<day>.json) and graded after the close

Gun: this file. Information only: nothing here trades or sends an order.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import threading
import time
from pathlib import Path

from live import session_detail as detail

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DIR = "nextday"
_LOCK = threading.Lock()
_MEM: dict = {}
_CHART: dict = {}


def _file(data_dir) -> Path:
    return Path(data_dir) / DIR / "candles.json"


def load(data_dir) -> dict:
    """{"days": {day: {sym: [open, high, low, close, volume]}}, "src": {day: "NSE" | "recorded"}}"""
    f = _file(data_dir)
    try:
        mt = f.stat().st_mtime
        hit = _MEM.get(str(f))
        if hit and hit[0] == mt:
            return hit[1]
        d = json.loads(f.read_text())
        _MEM[str(f)] = (mt, d)
        return d
    except (OSError, ValueError):
        return {"days": {}, "src": {}}


def _save(data_dir, d: dict):
    f = _file(data_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d))
    tmp.replace(f)


def closed_days(now: dt.datetime, n: int) -> list:
    """The last n finished sessions, oldest first, none before the history window."""
    from lab import histwin
    from .nazar import _trading
    d, out = now.date(), []
    if not (_trading(d) and now.time() >= dt.time(15, 40)):
        d -= dt.timedelta(days=1)
    while len(out) < n and d >= histwin.since():
        if _trading(d):
            out.append(d.isoformat())
        d -= dt.timedelta(days=1)
    return out[::-1]


def recorded(data_dir, day: str, source: str = "upstox") -> dict:
    """The day's candles from its own recording; {} when the recording does not cover the whole session."""
    import pandas as pd
    from . import session
    f = Path(data_dir) / "recordings" / f"{source}_{day}_bars.parquet"
    if not f.exists():
        return {}
    a, z = session.bounds(day)
    b = pd.read_parquet(f, columns=["sym", "t", "o", "h", "l", "c", "v"])
    b = b[(b.t >= a) & (b.t < z)].sort_values("t")
    want = (z - a) / 60
    if b.t.nunique() < 0.98 * want or b[b.t < a + 1800].t.nunique() < 30:
        return {}
    g = b.groupby("sym")
    x = g.agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), v=("v", "sum"), n=("t", "nunique"))
    x = x[(x.n >= 0.9 * want) & (x.l > 0)]
    return {s: [float(r.o), float(r.h), float(r.l), float(r.c), float(r.v)] for s, r in x.iterrows()}


def nse(tool: str, args: dict, url: str, post=None) -> dict:
    """One question to NSE's official market-data server (JSON-RPC over HTTP, public, no login, read-only)."""
    import requests
    post = post or (lambda body, headers: requests.post(url, json=body, headers=headers, timeout=30))
    r = detail.response("nse.candles", post({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}},
                                            {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}))
    r.raise_for_status()
    t = r.text
    if not t.lstrip().startswith("{"):
        t = [x[5:] for x in t.splitlines() if x.startswith("data:")][-1]
    out = (json.loads(t).get("result") or {}).get("content") or []
    return json.loads("".join(x.get("text", "") for x in out) or "{}")


def _candle(r: dict) -> list | None:
    try:
        v = [float(r[k]) for k in ("open", "high", "low", "close", "volume")]
        return v if v[2] > 0 and v[1] >= v[2] else None
    except (KeyError, TypeError, ValueError):
        return None


def checked(got: dict, days: dict, day: str, acts: list) -> dict:
    """4.02: NSE's server keeps one price per name and day, and for a company with listed bonds that can be the bond's (28 Dec
    2026: Britannia at 29 instead of 4,900 on 577 days) or the block-deal window's (Divi's Lab on 24 Dec 2026). A price far from
    the app's own recording of the day or from the last close before it, or a volume far too small, is not taken: the own
    recording stays, or the stock has no candle that day."""
    from .openvol import _factor
    own = days.get(day) or {}
    before = [k for k in sorted(days) if k < day]
    out = {}
    for s, r in got.items():
        if s in own:
            out[s] = r if abs(r[3] / own[s][3] - 1) <= 0.03 and r[4] >= 0.5 * own[s][4] else own[s]
            continue
        k = next((k for k in reversed(before) if days[k].get(s)), None)
        f = _factor(acts, s, k, day) if k else 1.0
        if k is None or (abs(r[3] / (days[k][s][3] * f) - 1) <= 0.35 and r[1] > r[2]
                         and r[4] >= 0.05 * days[k][s][4] / f):        # one single price all day = the block window
            out[s] = r
    return {**{s: v for s, v in own.items() if s not in got}, **out}


def refresh(data_dir, now: dt.datetime, symbols, c: dict, log=print, ask=None, sleep=time.sleep) -> dict:
    """Bring the candles up to the last finished session. Returns {"days": n, "added": [...], "last": src of the last day}."""
    x = c.get("next") or {}
    ask = ask or (lambda tool, args: nse(tool, args, x["nse_url"]))
    want = closed_days(now, int(x.get("days", 24)))
    if not want or not symbols:
        return {"days": 0, "added": [], "last": None}
    d = load(data_dir)
    days, src, added = dict(d["days"]), dict(d["src"]), []
    for day in want:
        if day not in days:
            got = recorded(data_dir, day)
            if len(got) >= 0.8 * len(symbols):
                days[day], src[day] = got, "recorded"
                added.append(day)
    last, syms = want[-1], sorted(symbols)
    err = None
    if x.get("nse", True) and src.get(last) != "NSE":
        got = {}
        try:
            for i in range(0, len(syms), 50):                       # the server answers 50 names at a time
                for q in ask("get_bulk_quote", {"symbols": syms[i: i + 50]}).get("quotes") or []:
                    if q.get("date") == last and _candle(q):
                        got[q["symbol"]] = _candle(q)
                sleep(float(x.get("pace_s", 0.5)))
        except Exception as e:
            err = str(e)[:120]
        if len(got) >= 0.8 * len(syms):
            days[last], src[last] = checked(got, days, last, _actions(data_dir)), "NSE"
            added.append(last)
    miss = [k for k in want if k not in days]
    if x.get("nse", True) and miss and not err and d.get("filled") != now.date().isoformat():
        d["filled"] = now.date().isoformat()                         # older days: asked for once a day, one stock at a time
        got = {k: {} for k in miss}
        try:
            for s in syms:
                for r in ask("get_stock_history", {"symbol": s, "months": 2}).get("data") or []:
                    if r.get("date") in got and r.get("series") in ("EQ", "BE") and _candle(r):
                        got[r["date"]][s] = _candle(r)
                sleep(float(x.get("pace_s", 0.5)))
        except Exception as e:
            err = str(e)[:120]
        for k, v in got.items():
            if len(v) >= 0.8 * len(syms):
                days[k], src[k] = v, "NSE"
                added.append(k)
    keep = sorted(days)[-60:]
    with _LOCK:
        _save(data_dir, {"days": {k: days[k] for k in keep}, "src": {k: src.get(k) for k in keep}, "filled": d.get("filled"),
                         "updated": time.time(), "error": err})
    if added:
        log(f"Next-session list: daily candles of {', '.join(sorted(set(added))[-5:])} ({len(set(added))} days; last day from {src.get(last) or 'nowhere yet'})")
    return {"days": len(keep), "added": sorted(set(added)), "last": src.get(last), "error": err}


def names(e) -> set:
    fo = set(getattr(getattr(e, "context", None), "fo_symbols", None) or ())
    return {s for s in fo if s not in INDEX}


INDEX = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX", "INDIAVIX", "NIFTYFPI"}


def _actions(data_dir) -> list:
    try:
        from . import corpact
        return corpact.load(Path(data_dir)).get("rows") or []
    except Exception:
        return []


def chart(data_dir, day: str, c: dict | None = None, upto: dict | None = None) -> dict:
    """What `day`'s candle looked like against the stock's own days before: {sym: {score, vx, rx, ret, pos, brk, h, l, c}}."""
    from .openvol import _factor
    x = (c or {}).get("next") or {}
    d = (upto or load(data_dir))["days"]
    if day not in d:
        return {}
    acts = _actions(data_dir)
    k0 = None if upto else (str(data_dir), day, (_MEM.get(str(_file(data_dir))) or (0,))[0], len(acts), x.get("min_days"))
    if k0 and _CHART.get("k") == k0:
        return _CHART["v"]
    look = [k for k in sorted(d) if k < day][-20:]
    out = {}
    for s, (o, h, l, cl, v) in d[day].items():
        old = []
        for k in look:
            r = d[k].get(s)
            if r:
                f = _factor(acts, s, k, day)                          # a split or bonus since then: today's scale
                old.append([r[0] * f, r[1] * f, r[2] * f, r[3] * f, r[4] / f])
        if len(old) < int(x.get("min_days", 5)):
            continue
        pc = old[-1][3]
        rng = lambda a, b, p: (max(a, p) - min(b, p)) / p * 100
        rs = [rng(old[i][1], old[i][2], old[i - 1][3]) for i in range(1, len(old))][-14:]
        ur, uv = sum(rs) / len(rs), sum(r[4] for r in old[-14:]) / len(old[-14:])
        if ur <= 0 or uv <= 0 or not v:
            continue
        rx, vx = rng(h, l, pc) / ur, v / uv
        hh, ll = max(r[1] for r in old), min(r[2] for r in old)
        brk = 0 if len(old) < 10 else 1 if cl > hh else -1 if cl < ll else 0
        sc = math.log(min(8, max(.3, vx))) + math.log(min(5, max(.3, rx))) + (0.3 if brk else 0)
        out[s] = {"score": round(sc, 3), "vx": round(vx, 2), "rx": round(rx, 2), "ret": round((cl / pc - 1) * 100, 2),
                  "pos": round((cl - l) / (h - l), 2) if h > l else None, "brk": brk, "h": h, "l": l, "c": cl, "ur": round(ur, 3)}
    if k0:
        _CHART.update(k=k0, v=out)
    return out


def words(r: dict, day: str) -> str:
    d = dt.date.fromisoformat(day)
    w = [f"{d:%d %b}: {r['ret']:+.1f}% on {r['vx']:.1f}x volume, {r['rx']:.1f}x its usual range"]
    if r["brk"]:
        w.append("closed above its 20-day high" if r["brk"] > 0 else "closed below its 20-day low")
    elif r["pos"] is not None and (r["pos"] >= .8 or r["pos"] <= .2):
        w.append("closed near the day's high" if r["pos"] >= .8 else "closed near the day's low")
    return ", ".join(w)


# ---------------------------------------------------------------- headlines
_LISTS = re.compile(r"stocks? (?:to watch|in (?:focus|news)|on radar)|buzzing stocks|top stocks", re.I)


def headlines(items: list, since: float, until: float, known: set) -> dict:
    """{sym: {"n", "lists", "tone", "title"}}: headlines from the close to the open that name the stock. "lists" counts the
    media's own "stocks to watch" lists it is on."""
    out: dict = {}
    for n in items or []:
        ts = float(n.get("ts") or 0)
        syms = [s for s in n.get("syms") or [] if s in known and s not in INDEX]
        if not syms or not since <= ts < until:
            continue
        lst = bool(_LISTS.search(n.get("title") or "")) and len(syms) > 1
        for s in syms:
            x = out.setdefault(s, {"n": 0, "lists": 0, "tone": 0, "title": None, "ts": 0})
            x["lists" if lst else "n"] += 1
            if not lst:
                x["tone"] += int(n.get("tone") or 0)
                if ts > x["ts"]:
                    x.update(title=str(n.get("title"))[:110], ts=ts)
    return out


def headline_words(x: dict) -> str:
    w = []
    if x["title"]:
        w.append(f"News: {x['title']}" + (f" (+{x['n'] - 1} more)" if x["n"] > 1 else ""))
    if x["lists"]:
        w.append(f"on {x['lists']} \"stocks to watch\" list{'s' if x['lists'] > 1 else ''} in the media")
    return "; ".join(w)


# ---------------------------------------------------------------- how good was the list
def _list_file(data_dir, day: str) -> Path:
    return Path(data_dir) / DIR / f"list_{day}.json"


def freeze(data_dir, day: str, items: dict) -> bool:
    """Keep the list as it stood before the open, once a day; the grade is only worth something for a list made before."""
    f = _list_file(data_dir, day)
    if f.exists():
        return False
    rows = [{"sym": v["sym"], "score": round(float(v.get("next") or 0), 3), "why": [r["src"] for r in v.get("reasons") or []]}
            for v in items.values() if v["kind"] == "stock" and v.get("next")]
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"day": day, "made": time.time(), "list": sorted(rows, key=lambda r: -r["score"])}))
    return True


def grade(data_dir, log=print) -> int:
    """Every kept list whose day is over: how many of the day's 20 biggest moves (range against the stock's usual) it had."""
    d = load(data_dir)
    done = 0
    for f in sorted((Path(data_dir) / DIR).glob("list_*.json")):
        try:
            x = json.loads(f.read_text())
            day = x["day"]
            if x.get("grade") or day not in d["days"]:
                continue
            ch = chart(data_dir, day)
            if len(ch) < 60:
                continue
            top = sorted(ch, key=lambda s: -ch[s]["rx"])[:20]
            on = [r["sym"] for r in x["list"] if r["sym"] in ch]
            by: dict = {}
            for r in x["list"]:
                for w in r["why"]:
                    b = by.setdefault(w, [0, 0])
                    b[0] += 1
                    b[1] += r["sym"] in top
            x["grade"] = {"names": len(on), "hit": sum(s in top for s in on), "chance": round(20 * len(on) / len(ch), 1), "top": top,
                          "missed": [s for s in top if s not in on], "by": by}
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(x))
            tmp.replace(f)
            done += 1
            log(f"Next-session list of {day}: {x['grade']['hit']} of its {len(on)} names were among the day's 20 biggest moves (chance alone: {x['grade']['chance']})")
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return done


def record(data_dir, n: int = 20) -> dict | None:
    """The last n graded lists together."""
    rows = []
    for f in sorted((Path(data_dir) / DIR).glob("list_*.json"))[-3 * n:]:
        try:
            x = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if x.get("grade"):
            rows.append({"day": x["day"], **x["grade"]})
    rows = rows[-n:]
    if not rows:
        return None
    return {"days": len(rows), "names": sum(r["names"] for r in rows), "hit": sum(r["hit"] for r in rows),
            "chance": round(sum(r["chance"] for r in rows), 1), "last": rows[-1]}
