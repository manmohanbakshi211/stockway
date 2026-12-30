"""Activity (3.34): everything the app runs, on the page it belongs to, with its state, progress and numbers.

Mandeep, 5 Dec 2026: "puri app mein jo bhi chal rha hai vo apne sahi category ke page mein dikhe chahe shadow chahe rest
in bg sab pata chalna chahiye or jis process mein progress baar chahiye ya numbers chahiye sab pata chale. Par clean uiux
ke hisab ye sab banao".

One registry (ITEMS): what each process is, which page it belongs to, what kind it is (live: runs with the scanner;
shadow: computes and records, nothing trades on it; background: its own thread / timer; nightly: a Lab job after the
close) and how to read its state. Readers only look at what the app already keeps in memory or in its own output files;
they never call a broker, never open the live database and never read a token's contents. A reader that fails shows
"unknown", never an error on the page.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

from .clock import IST

NIGHTLY = "nightly"               # a process kind (not an alert kind: kept out of the alert registry's scan)
PAGES = {"live": ("Live", "#/live"), "alerts": ("Alerts", "#/alerts"), "paper": ("Paper trades", "#/paper"),
         "market": ("Day read and market", "#/dayread"), "lab": ("Research", "#/lab"), "results": ("Evidence", "#/scorecard"),
         "swing": ("Swing", "#/swing"), "system": ("System", "#/system")}
# 3.67: the menu's new groups (Day read, Evidence, Research) map onto the same categories
ROUTE_PAGE = {"live": "live", "pro": "live", "chart": "live", "sym": "live", "lens": "live", "scanner": "live",
              "watchlist": "live", "alerts": "alerts", "paper": "paper", "swing": "swing", "swingfo": "swing",
              "dayread": "market", "grand": "market", "tomorrow": "market", "history": "market", "biggest": "market",
              "drivers": "market", "check": "market",
              "context": "market", "moves": "market", "world": "market", "insiders": "market", "briefs": "market",
              "lab": "lab", "timemachine": "lab", "fusion": "lab", "proof": "lab", "replaylab": "lab", "desk": "lab", "ghanshyam": "lab",
              "scoreboard": "results", "calendar": "results", "board": "results",
              "strict": "results", "quality": "results", "scorecard": "results",
              "system": "system", "connect": "system", "data": "system", "activity": "system"}

# Lab jobs: page, name, what, output file in the data folder (its "as_of" / "ok" are read when present)
JOBS = {
    "bigmove": ("market", "Big move ahead (model)", "chance of a 20% option move in the next hour; shadow", "bigmove.json"),
    "reach": ("market", "How far it can go (odds tables)", "target odds, day's high / low already in", "reach.json"),
    "nextopen": ("market", "Next opening map", "each stock's opening from Nifty's gap x its beta", "nextopen.json"),
    "peers": ("market", "Stocks that move together", "the correlation map", "peers.json"),
    "expmove": ("market", "Expected move today (model)", "size of the index's day from pre-open facts", "expmove.json"),
    "newsreact": ("market", "News reaction book", "NSE announcements x price and options", "newsreact.json"),
    "fusion": ("lab", "Fusion Lab", "every combination on every recorded day; the AI's ideas", "fusion.json"),
    "proof": ("lab", "Proof", "the few written setups, judged on the days after they were written; new ones from the AI once "
              "a week", "proof.json"),                                                               # 4.00
    "daytype": ("lab", "Day-type forecaster", "trend / range / quiet day at 09:45", "daytype.json"),
    "disha": ("lab", "Disha direction read", "will the index close above here", "disha.json"),
    "disha_data": ("lab", "Disha data sources", "participant OI, global markets, bhavcopy", None),
    "extremes": ("lab", "11:00 check study", "has the day's low / high been made", "lab/extremes.json"),
    "router_lab": ("lab", "Day Router test", "the router's policy on unseen days", None),
    "mass": ("lab", "Mass search", "every single / paired condition", None),
    "factory": ("lab", "Strategy factory", "new rules tried and scored", None),
    "situation": ("lab", "Situation picker", "which Lab rule fits today", "situation.json"),
    "mlstrat": ("lab", "ML strategies", "model-based strategies", None),
    "rider": ("lab", "Trend Rider test", "Trend Rider on every Lab day", None),
    "patlearn": ("lab", "Pattern learning", "which candle patterns pay", None),
    "multiverse": ("lab", "Multiverse", "every bench signal down every timeline", "multiverse.json"),
    "candlecast": ("lab", "Candle forecast models", "the Fortune chart's forecast", None),
    "paths": ("lab", "Trade journeys", "paths from the day's recording", None),
    "scenario": ("lab", "Scenario engine test", "analogs' daily check", None),
    "radar_indices": ("lab", "Daily Radar (all indices)", "the radar models", None),
    "replay_lab": ("lab", "Replay Lab", "each recorded day replayed unseen through the whole system, its branches and "
                   "its pattern; the walk-forward picker", "replay_lab.json"),                       # 3.69
    "tape_cloud": ("lab", "Tick recording: pack and cloud copy", "the day's ticks packed with every line checked, then a "
                   "locked copy in the private Backblaze bucket", "cloud/state.json"),               # 3.96
    "swing": ("swing", "Daily candles and share analysis", "NSE's daily files, every share's facts and rank, the frozen lists "
              "(evening); today's facts of the F&O shares (15:18)", "swing/view.json"),              # 4.07
}

# 3.65 (claude/fit_audit_1213.md item 6): everything added since 3.26 that runs after the close (not a Lab job), on its page
AFTER = {
    "excursion": ("paper", "Excursion book", "what each closed paper trade could have made, and how much was kept", "excursion.json"),
    "strict": ("results", "Strict track", "which alert types beat luck after every cost (holdout + luck test)", "strict.json"),
    "exit_shadow": ("paper", "Shadow tests: exits and gates", "the five accounts' trades with other exits (half / all trail, "
                    "doors, regime, size switch) and gates (gap day, delta, Greek check)", "exit_shadow.json"),
    "doors": ("market", "Opening doors", "where each symbol opened against yesterday's value area; graded on the day", "doors.json"),
    "regime": ("market", "Market regime clusters", "the last half hour's regime (k-means, walk-forward); graded on the day", "regime.json"),
    "effort": ("market", "Effort vs result (footprint)", "absorption at a level, then the other side takes over", "effort.json"),
    "open_facts": ("market", "Opening facts", "opening size (first 15 minutes), gap fill by size, VIX/16", "open_facts.json"),
    "greek_check": ("results", "Greek check and the alert grade by expiry", "expiry day, IV / HV, IV falling, theta share; "
                    "worked / failed / neither and the money by days to expiry", "greek_check.json"),
    "closes": ("system", "Closing prices", "the close after the closing auction, then the official close", "closes.json"),
}


def _ago(ts) -> str | None:
    try:
        s = time.time() - float(ts)
    except (TypeError, ValueError):
        try:                                                # 3.65: ISO times too (strict.json "made")
            import datetime as _dt
            s = time.time() - _dt.datetime.fromisoformat(str(ts)).timestamp()
        except Exception:
            return None
    if s < 90:
        return "just now"
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 48 * 3600:
        return f"{int(s // 3600)} h ago"
    return f"{int(s // 86400)} days ago"


def _json(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


def _today(e) -> list:
    day = dt.datetime.now(IST).date().isoformat()
    return [a for a in list(getattr(e, "alerts_mem", []) or []) if a.get("day") == day]


def _shadow_count(e, key: str) -> tuple[int, int]:
    al = [a for a in _today(e) if a.get("direction") in ("up", "down")]
    return sum(1 for a in al if (a.get("data") or {}).get(key)), len(al)


def _job(e, job: str) -> dict:
    from lab import proc
    page, name, what, out = JOBS[job] if job in JOBS else AFTER[job]
    r = proc.RUNNING.get(job)
    h = proc.HISTORY.get(job) or {}
    row = {"id": f"job:{job}", "name": name, "page": page, "kind": NIGHTLY, "what": what}
    st = proc.STATE if proc.STATE.get("job") == job else {}
    if r:
        row.update(state="waiting" if st.get("paused") else "running", text=(r.get("msg") or "running")[:120],
                   progress=r.get("progress"), at=_ago(r.get("since")))
        if st.get("paused"):
            row["text"] = "paused for market hours: continues after the close"
        return row
    info = _json(Path(e.data_dir) / out) if out else None
    when = h.get("at") or (info or {}).get("as_of") or (info or {}).get("made")      # 3.65: the after-close builds
    if h and not h.get("ok"):
        row.update(state="failed", text=(h.get("msg") or "the last run failed")[:120], at=_ago(h.get("at")))
    elif info is not None and info.get("ok") is False:
        row.update(state="never" if not when else "idle", text=info.get("why") or "not ready", at=_ago(when))
    elif when:
        row.update(state="ok", text=f"last run {_ago(when)}" + (f" ({h['secs']:.0f} s)" if h.get("secs") else ""), at=_ago(when))
    else:
        row.update(state="never", text="runs after the close (or once on the first start)")
    row["next"] = "tonight, after the close"
    row["num"] = _job_num(job, info)
    return row


def _job_num(job: str, v: dict | None) -> str | None:
    if not v or not v.get("ok", True):
        return None
    try:
        if job == "bigmove":
            return f"AUC {v['test']['y_any']['auc']} on {v.get('symbols')} symbols"
        if job == "reach":
            return f"{v['rows']:,} moments"
        if job == "nextopen":
            return f"{len(v.get('betas') or {})} stocks"
        if job == "peers":
            return f"{v.get('stocks')} stocks"
        if job == "expmove":
            return f"{v.get('days')} index-days"
        if job == "replay_lab":
            u = v.get("unseen") or {}
            return f"{v.get('days', 0)} days replayed ({u.get('days', 0)} unseen), {len(v.get('waiting') or [])} waiting"
        if job == "tape_cloud":
            return v.get("error") or f"{len(v.get('packed') or {})} days packed, {len(v.get('uploaded') or [])} uploaded, " \
                                     f"{v.get('used_gb', 0)} GB in the bucket"
        if job == "exit_shadow":
            t = v.get("total") or {}
            return f"{t.get('trades', 0)} trades, own exit Rs{t.get('actual', 0):,.0f}" if t else None
        if job in ("doors", "greek_check"):
            return f"{v.get('n', 0):,} graded on {v.get('days', 0)} days" if v.get("n") else None
        if job == "regime":
            return f"{v.get('n', 0):,} symbol-days on {v.get('days', 0)} days" if v.get("n") else None
        if job == "open_facts":
            return f"{v.get('days', 0)} days, {v.get('size_n', 0):,} size reads"
        if job == "closes":
            lr = v.get("last") or {}
            return f"{lr.get('day')}: {lr.get('n')} symbols, median gap {lr.get('median_pct')}%" if lr else None
        if job == "strict":
            return f"{len(v.get('passing') or [])} of {v.get('k', 0)} setups pass"
        if job == "fusion":
            return f"{v.get('setups'):,} setups, {v.get('passes')} passed"
        if job == "newsreact":
            return f"{v.get('matched'):,} announcements"
    except Exception:
        return None
    return None


def _safe(fn, e) -> dict:
    try:
        return fn(e) or {}
    except Exception as ex:
        return {"state": "unknown", "text": f"could not read ({type(ex).__name__})"}


# ------------------------------------------------------------------ live, shadow and background readers
def _scanner(e):
    s = getattr(e, "status", {}) or {}
    st = s.get("state")
    return {"state": "running" if st == "running" else "off" if st in ("stopped", None) else st,
            "text": s.get("message") or st, "num": s.get("source")}


def _temperature(e):
    t = getattr(e, "temperature", None)
    if not t:
        return {"state": "off", "text": "starts with the scanner"}
    return {"state": "running", "text": t.get("text") or "", "num": f"temp {t.get('temp')}, heat {t.get('heat') if t.get('heat') is not None else '–'}", "at": _ago(t.get("at"))}


def _expmove(e):
    c = getattr(e, "_em_cache", None) or {}
    if c.get("out"):
        n = c["out"].get("NIFTY") or {}
        return {"state": "ok", "text": f"today: {n.get('word', '')}", "num": f"Nifty ~{n.get('pct')}%", "at": _ago(c.get("at"))}
    return {"state": "idle", "text": "made from 08:30 before the open"}


def _gap(e):
    g = getattr(e, "_opengap_last", None)
    if g:
        return {"state": "ok", "text": f"{g.get('word')}: {g.get('pts'):+} points ({g.get('src')})", "at": g.get("at")}
    return {"state": "idle", "text": "08:30 to 09:15 from GIFT Nifty and the pre-open"}


def _inplay(e):
    rows = getattr(e, "inplay", None) or {}
    return {"state": "ok" if rows else "idle", "text": "picked at 09:20" if rows else "picked at 09:20 on a market day",
            "num": f"{len(rows)} stocks" if rows else None}


def _nazar(e):
    n = getattr(e, "nazar", None)
    st = getattr(n, "state", None) or {}
    items = st.get("items") or {}
    if not items:
        return {"state": "idle", "text": "built after the close, refreshed before the open and in the session"}
    feed_today = [f for f in st.get("feed") or [] if f.get("ts", 0) > time.time() - 86400]
    return {"state": "ok", "text": f"for {st.get('for_day')} ({st.get('phase')})", "at": st.get("built_at"),
            "num": f"{len(items)} names, {len(feed_today)} movements"}


def _gift(e):
    g = getattr(e, "gift", None)
    v = (g.get() or {}) if g is not None else {}
    return {"state": "ok" if v.get("spot") else "idle", "text": f"{v.get('spot'):,}" if v.get("spot") else "no quote yet",
            "at": _ago(v.get("ts"))}


def _alerts(e):
    al = _today(e)
    return {"state": "running" if (getattr(e, "status", {}) or {}).get("state") == "running" else "idle",
            "text": "every symbol checked every few seconds", "num": f"{len(al)} alerts today"}


def _shadow(key, label):
    def f(e):
        k, n = _shadow_count(e, key)
        if n and not k:
            return {"state": "idle", "text": f"none of today's {n} directional alerts has it yet (its model or table "
                                             f"may not be learnt yet)", "num": f"0/{n}"}
        return {"state": "running" if k else "idle", "text": f"kept on {k} of {n} directional alerts today" if n else
                "kept on each directional alert", "num": f"{k}/{n}" if n else None}
    return f


def _books(e):
    b = getattr(e, "books", None)
    if b is None:
        return {"state": "off", "text": "starts with the scanner"}
    on = len(getattr(b, "books", {}) or {})
    return {"state": "running", "text": "every account checks every alert", "num": f"{on + 1} accounts on"}


def _trials(name):
    def f(e):
        return {"state": "running" if getattr(e, name, None) is not None else "off",
                "text": "recording and grading" if getattr(e, name, None) is not None else "starts with the scanner"}
    return f


def _events(e):
    ev = getattr(e, "events", None)
    if ev is None:
        return {"state": "off", "text": "off"}
    st = getattr(ev, "status", {}) or {}
    ok = sum(1 for v in st.values() if v.get("ok"))
    last = max([v.get("at") or 0 for v in st.values()] or [0])
    return {"state": "ok" if ok == len(st) and st else "failed" if st and not ok else "running",
            "text": f"{ok} of {len(st)} feeds answered" if st else "first read soon", "at": _ago(last) if last else None,
            "num": f"{len(getattr(ev, 'items', []) or [])} items"}


def _news(e):
    n = getattr(e, "news", None)
    items = getattr(n, "items", []) if n is not None else []
    return {"state": "running" if items else "idle", "text": "headlines from RSS and Dhan", "num": f"{len(items)} headlines"}


def _world(e):
    w = getattr(e, "world", None)
    rows = getattr(w, "rows", {}) if w is not None else {}
    return {"state": "ok" if rows else "idle", "text": "global markets, currencies, ADRs", "num": f"{len(rows)} markets" if rows else None}


def _insiders(e):
    i = getattr(e, "insiders", None)
    if i is None:
        return {"state": "off", "text": "off"}
    v = {}
    try:
        v = i.view(days=30) or {}
    except Exception:
        v = {}
    if v.get("running"):
        return {"state": "running", "text": v.get("progress") or "reading NSE disclosures"}
    return {"state": "ok" if v.get("updated") else "idle", "text": "every 3 hours" if v.get("updated") else "first read on the Insider page",
            "at": _ago(v.get("updated")) if isinstance(v.get("updated"), (int, float)) else None}


def _recorder(e):
    r = getattr(e, "recorder", None)
    return {"state": "running" if r is not None and getattr(e, "running", False) else "idle",
            "text": "the day's minute prices, chains, news (data/recordings)" if r is not None else "starts with the scanner"}


def _health(e):
    return {"state": "running" if getattr(e, "health", None) is not None else "off", "text": "login, database and feed notices"}


def _speed(e):
    return {"state": "running" if getattr(e, "speed", None) is not None else "off", "text": "every live part against its time budget"}


def _backups(e):
    d = Path(e.data_dir) / "backups"
    try:
        fs = sorted(d.glob("*"), key=lambda p: p.stat().st_mtime)
    except Exception:
        fs = []
    if not fs:
        return {"state": "idle", "text": "no backup yet"}
    return {"state": "ok", "text": "database backups", "at": _ago(fs[-1].stat().st_mtime), "num": f"{len(fs)} kept"}


LIVE = [
    ("scanner", "Live scanner", "live", "live", "prices of every F&O symbol and its options", _scanner),
    ("temperature", "Market temperature", "live", "live", "red / green side and heat, every minute", _temperature),
    ("opengap", "Opening estimate", "live", "background", "where Nifty opens, graded at 9:15", _gap),
    ("expmove_now", "Expected move today", "live", "background", "today's index size before the open", _expmove),
    ("inplay", "In play today", "live", "live", "stocks most likely to make the big moves", _inplay),
    ("nazar", "Nazar list", "live", "live", "indices, sectors and stocks under watch; a notice when one moves", _nazar),
    ("gift", "GIFT Nifty", "live", "background", "NSE IX near-month future", _gift),
    ("alerts", "Alert detectors", "alerts", "live", "every detector on every symbol", _alerts),
    ("s_bigmove", "Big move reading", "alerts", "shadow", "chance of a 20% option move, on each alert", _shadow("bigmove", "")),
    ("s_peers", "Peer agreement", "alerts", "shadow", "how many close peers and Nifty agree", _shadow("peers", "")),
    ("s_reach", "Target odds", "alerts", "shadow", "target / stop within the hour, day's high / low in", _shadow("reach", "")),
    ("s_quality", "Alert quality score", "alerts", "shadow", "from the alert type's own record", _shadow("quality", "")),
    ("s_model", "Conviction model", "alerts", "shadow", "model_p on each alert", _shadow("model_p", "")),
    ("mind", "MindGame grading", "alerts", "shadow", "every behaviour graded a few candles later", _trials("mind")),
    ("books", "Paper accounts", "paper", "live", "each account takes the alerts it wants", _books),
    ("bench", "Test bench", "paper", "shadow", "an honest paper trade for every signal", _trials("bench")),
    ("coin", "Coin-flip yardstick", "results", "shadow", "random trades the strict test compares with", _trials("coin")),
    ("trials", "Bullets on trial", "results", "shadow", "new ideas recorded and graded only", _trials("trials")),
    ("events", "Official feeds", "market", "background", "RBI, SEBI, Government, NSE, BSE", _events),
    ("news", "Headlines", "market", "background", "news for every symbol", _news),
    ("world", "World monitor", "market", "background", "global markets, ADRs, calendars", _world),
    ("insiders", "Insider trades", "market", "background", "SEBI insider disclosures on NSE", _insiders),
    ("recorder", "Data vault", "system", "background", "today's recording for replays and research", _recorder),
    ("health", "Health monitor", "system", "background", "notices when something needs you", _health),
    ("speed", "Speed guard", "system", "background", "time budget of every live part", _speed),
    ("backups", "Backups", "system", "background", "copies of the database", _backups),
]


def items(e) -> list:
    out = []
    for iid, name, page, kind, what, fn in LIVE:
        out.append({"id": iid, "name": name, "page": page, "kind": kind, "what": what, **_safe(fn, e)})
    for job in (*JOBS, *AFTER):                      # 3.65: the after-close builds too
        try:
            out.append(_job(e, job))
        except Exception as ex:
            spec = JOBS.get(job) or AFTER[job]
            out.append({"id": f"job:{job}", "name": spec[1], "page": spec[0], "kind": NIGHTLY,
                        "state": "unknown", "text": f"could not read ({type(ex).__name__})"})
    return out


def view(e, page: str | None = None) -> dict:
    rows = items(e)
    if page:
        cat = ROUTE_PAGE.get(page, page)
        rows = [r for r in rows if r["page"] == cat]
    groups = []
    for key, (label, href) in PAGES.items():
        g = [r for r in rows if r["page"] == key]
        if g:
            groups.append({"page": key, "label": label, "href": href, "items": g})
    return {"groups": groups, "running": sum(1 for r in rows if r.get("state") == "running"),
            "problems": sum(1 for r in rows if r.get("state") in ("failed", "unknown")),
            "shadow": sum(1 for r in rows if r.get("kind") == "shadow"), "n": len(rows), "at": time.time()}
