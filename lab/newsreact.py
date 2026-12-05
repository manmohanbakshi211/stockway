"""News reaction book (3.31, Phase 2 of the 5 Dec plan): how did a stock and its options react to each kind of company
news, in market hours and when it came out while the market was shut?

Mandeep, 5 Dec 2026: news types graded "panic ya positive" from past data, their chart reaction recorded, the next
session set up from news that came while the market was closed. Media headlines are kept only ~5 weeks, so the history
is NSE's own corporate announcements (every F&O stock since Sep 2024, ~48K items) matched to the 1-minute option
history the big-move model reads (lab/bigmove.py moments: the stock's price every 5 minutes and what its at-the-money
call and put did in the next hour).

Gun: classify (NSE category + words -> a kind, bullets in rules/newsreact.json), fetch (NSE's announcements API, the
same browser-like session as live/context.py, per stock, only the days not fetched yet), react (each item -> the move
over 15 / 30 / 60 minutes in units of the stock's typical day, the options' 20%-before-20% result; for items while the
market was shut: the next open's gap and that day's range vs normal), table (per kind: how often it moved, which way,
next to the same stocks' ordinary moments, with a sign test). Information only: nothing here trades or orders.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CFG_FILE = ROOT / "rules" / "newsreact.json"
HIST = Path("news_hist")
OUT = "newsreact.json"
COLS = ("symbol", "desc", "attchmntText", "sort_date", "an_dt", "exchdisstime", "smIndustry")


def cfg() -> dict:
    try:
        return json.loads(CFG_FILE.read_text())
    except Exception:
        return {"kinds": []}


def classify(desc: str | None, text: str | None, c: dict | None = None) -> str | None:
    """The first kind whose NSE category matches (and, if it needs them, one of its words is in the text), else the
    first kind with one of its words in the text. None = not a kind we track."""
    c = c or cfg()
    d = (desc or "").strip().lower()
    t = (text or "").lower()
    for k in c.get("kinds", []):
        descs = [x.lower() for x in k.get("desc", [])]
        words = [w.lower() for w in k.get("words", [])]
        if descs and d in descs:
            if not k.get("need_words") or any(w in t for w in words):
                return k["kind"]
    for k in c.get("kinds", []):
        if k.get("need_words") and not k.get("desc"):
            continue
        if any(w.lower() in t for w in k.get("words", [])):
            return k["kind"]
    return None


def when_of(ts: pd.Timestamp) -> str:
    hm = ts.hour * 60 + ts.minute
    if ts.weekday() >= 5 or hm < 9 * 60 + 15 or hm >= 15 * 60 + 30:
        return "closed"
    return "market"


# ------------------------------------------------------------------ fetching (in the app, on the Mac)
def fetch(data_dir, syms, log=print, should_stop=lambda: False, nse=None, today: dt.date | None = None) -> int:
    """NSE announcements per stock, only the days after the newest one kept (data/news_hist/<SYM>.parquet)."""
    c = cfg()
    if nse is None:
        from live.context import NSE
        nse = NSE()
    today = today or dt.date.today()
    d0 = dt.date.fromisoformat(c.get("since", "2024-09-01"))
    folder = Path(data_dir) / HIST
    folder.mkdir(parents=True, exist_ok=True)
    added = 0
    for s in syms:
        if should_stop():
            break
        f = folder / f"{s}.parquet"
        old = pd.read_parquet(f) if f.exists() else pd.DataFrame(columns=list(COLS))
        start = d0
        if len(old):
            start = max(d0, dt.date.fromisoformat(str(old["sort_date"].max())[:10]))
        rows, ok = [], True
        a = start
        while a <= today and ok:
            b = min(today, a + dt.timedelta(days=int(c.get("window_days", 360))))
            path = (f"/api/corporate-announcements?index=equities&symbol={s.replace('&', '%26')}"
                    f"&from_date={a:%d-%m-%Y}&to_date={b:%d-%m-%Y}")
            try:
                got = nse.api(path) or []
                rows += [{k: r.get(k) for k in COLS} for r in got if isinstance(r, dict)]
            except Exception as e:
                log(f"news history for {s} not fetched ({str(e)[:80]})")
                ok = False
            time.sleep(float(c.get("pace_s", 0.4)))
            a = b + dt.timedelta(days=1)
        if rows:
            new = pd.DataFrame(rows)
            both = pd.concat([old, new], ignore_index=True).drop_duplicates(["sort_date", "desc", "attchmntText"])
            both.to_parquet(f, index=False)
            added += len(both) - len(old)
    return added


def load_ann(data_dir) -> pd.DataFrame:
    fs = sorted((Path(data_dir) / HIST).glob("*.parquet"))
    if not fs:
        return pd.DataFrame(columns=list(COLS))
    return pd.concat([pd.read_parquet(f) for f in fs], ignore_index=True)


# ------------------------------------------------------------------ reactions
def prepare(ann: pd.DataFrame, c: dict | None = None) -> pd.DataFrame:
    c = c or cfg()
    a = ann.copy()
    tcol = a["exchdisstime"].where(a["exchdisstime"].notna(), a["an_dt"])
    a["t"] = pd.to_datetime(tcol, format="%d-%b-%Y %H:%M:%S", errors="coerce")
    a["t"] = a["t"].fillna(pd.to_datetime(a["sort_date"], errors="coerce"))
    a = a[a["t"].notna()]
    a["kind"] = [classify(d, x, c) for d, x in zip(a["desc"], a["attchmntText"])]
    a = a[a["kind"].notna() & (a["kind"] != "noise")]
    a["when"] = [when_of(t) for t in a["t"]]
    a["sym"] = a["symbol"].astype(str)
    return a.drop_duplicates(["sym", "t", "kind"]).reset_index(drop=True)


def react(a: pd.DataFrame, mom: pd.DataFrame) -> pd.DataFrame:
    """mom: lab/bigmove moments after labels + day stats (sym, day, m, spot, open, med_dr, prev_c, win_CE, win_PE,
    flat). One row per item with what followed."""
    mom = mom.sort_values(["sym", "day", "m"])
    key = {(s, d): g for (s, d), g in mom.groupby(["sym", "day"], sort=False)}
    days_by_sym = {s: sorted(g["day"].unique()) for s, g in mom.groupby("sym", sort=False)}
    out = []
    for r in a.itertuples():
        day = r.t.date().isoformat()
        if r.when == "market":
            g = key.get((r.sym, day))
            if g is None:
                continue
            mins = r.t.hour * 60 + r.t.minute - (9 * 60 + 15)
            after = g[g["m"] >= mins]
            before = g[g["m"] < mins]
            if after.empty or not np.isfinite(after["med_dr"].iloc[0]) or after["med_dr"].iloc[0] <= 0:
                continue
            x0 = after.iloc[0]
            p0 = before["spot"].iloc[-1] if len(before) else x0["open"]
            md = float(x0["med_dr"])
            row = {"sym": r.sym, "kind": r.kind, "when": "market", "t": r.t, "m": int(x0["m"]),
                   "win_CE": int(x0["win_CE"]), "win_PE": int(x0["win_PE"]), "flat": int(x0["flat"])}
            for h in (15, 30, 60):
                y = g[g["m"] == x0["m"] + h]
                row[f"mv{h}"] = float((y["spot"].iloc[0] / p0 - 1) / md) if len(y) else np.nan
            out.append(row)
        else:
            ds = days_by_sym.get(r.sym) or []
            nxt = [d for d in ds if d > day or (d == day and r.t.hour < 9)]
            if not nxt:
                continue
            g = key[(r.sym, nxt[0])]
            x0 = g.iloc[0]
            md = float(x0["med_dr"]) if np.isfinite(x0["med_dr"]) else np.nan
            if not (md > 0) or not np.isfinite(x0.get("prev_c", np.nan)):
                continue
            first = g[g["m"] == 15]
            out.append({"sym": r.sym, "kind": r.kind, "when": "closed", "t": r.t, "day": nxt[0],
                        "gap": float((x0["open"] / x0["prev_c"] - 1) / md),
                        "range_x": float(((g["spot"].max() - g["spot"].min()) / x0["open"]) / md),
                        "win_CE": int(first["win_CE"].iloc[0]) if len(first) else np.nan,
                        "win_PE": int(first["win_PE"].iloc[0]) if len(first) else np.nan,
                        "flat": int(first["flat"].iloc[0]) if len(first) else np.nan})
    return pd.DataFrame(out)


def _sign_p(up: int, n: int, base: float = 0.5) -> float:
    """Two-sided test of the up share against the same stocks' ordinary up share (normal approximation, n >= 20)."""
    if n <= 0 or not 0 < base < 1:
        return 1.0
    z = abs(up - n * base) / math.sqrt(n * base * (1 - base))
    return float(math.erfc(z / math.sqrt(2)))


def table(rx: pd.DataFrame, mom: pd.DataFrame, c: dict | None = None) -> dict:
    c = c or cfg()
    fwd = mom.groupby(["sym", "day"])["spot"].transform(lambda s: s.shift(-12) / s - 1) / mom["med_dr"]
    base_m = {"flat": float(mom["flat"].mean()), "win_CE": float(mom["win_CE"].mean()), "win_PE": float(mom["win_PE"].mean()),
              "absmv60": float(fwd.abs().median()), "up_share": float((fwd.dropna() > 0).mean())}
    first = mom[mom["m"] == 15]
    dd = mom.groupby(["sym", "day"]).agg(o=("open", "first"), pc=("prev_c", "first"), md=("med_dr", "first"),
                                         hi=("spot", "max"), lo=("spot", "min")).dropna()
    base_c = {"absgap": float(((dd.o / dd.pc - 1).abs() / dd.md).median()),
              "range_x": float((((dd.hi - dd.lo) / dd.o) / dd.md).median()),
              "flat": float(first["flat"].mean()), "win_CE": float(first["win_CE"].mean()), "win_PE": float(first["win_PE"].mean()),
              "up_share": float(((dd.o / dd.pc - 1) > 0).mean())}
    rows = []
    for (k, w), g in rx.groupby(["kind", "when"]):
        n = len(g)
        r = {"kind": k, "when": w, "n": n, "stocks": int(g["sym"].nunique()), "enough": n >= int(c.get("min_n", 30))}
        if w == "market":
            mv = g["mv60"].dropna()
            up = int((mv > 0).sum())
            r.update(absmv60=round(float(mv.abs().median()), 3) if len(mv) else None,
                     up_share=round(up / len(mv), 3) if len(mv) else None, mean_mv60=round(float(mv.mean()), 3) if len(mv) else None,
                     p_dir=round(_sign_p(up, len(mv), base_m["up_share"]), 4), base_up=round(base_m["up_share"], 3),
                     flat=round(float(g["flat"].mean()), 3), win_CE=round(float(g["win_CE"].mean()), 3),
                     win_PE=round(float(g["win_PE"].mean()), 3))
            r["moves_x"] = round(r["absmv60"] / base_m["absmv60"], 2) if r["absmv60"] is not None and base_m["absmv60"] else None
        else:
            gp = g["gap"].dropna()
            up = int((gp > 0).sum())
            r.update(absgap=round(float(gp.abs().median()), 3) if len(gp) else None, up_share=round(up / len(gp), 3) if len(gp) else None,
                     mean_gap=round(float(gp.mean()), 3) if len(gp) else None, p_dir=round(_sign_p(up, len(gp), base_c["up_share"]), 4),
                     base_up=round(base_c["up_share"], 3),
                     range_x=round(float(g["range_x"].median()), 3), flat=round(float(g["flat"].mean()), 3),
                     win_CE=round(float(g["win_CE"].mean()), 3), win_PE=round(float(g["win_PE"].mean()), 3))
            r["gap_x"] = round(r["absgap"] / base_c["absgap"], 2) if r["absgap"] is not None and base_c["absgap"] else None
            r["range_vs_normal"] = round(r["range_x"] / base_c["range_x"], 2) if base_c["range_x"] else None
        r["word"] = word(r)
        rows.append(r)
    rows.sort(key=lambda r: (r["when"], -(r["n"])))
    return {"base_market": {k: round(v, 3) for k, v in base_m.items()}, "base_closed": {k: round(v, 3) for k, v in base_c.items()},
            "rows": rows}


def word(r: dict) -> str:
    """One plain line: does this kind move the stock more than usual, and does it lean one way?"""
    if not r.get("enough"):
        return "too few to say"
    size = r.get("moves_x") if r["when"] == "market" else r.get("range_vs_normal")
    bits = []
    if size is not None:
        bits.append(f"moves {size:.1f}x a normal hour" if r["when"] == "market" else f"next day's range {size:.1f}x normal")
    if r.get("p_dir") is not None and r["p_dir"] < 0.05 and r.get("up_share") is not None:
        b = r.get("base_up") or 0.5
        bits.append(f"leans {'up' if r['up_share'] > b else 'down'} ({round(100 * r['up_share'])}% up vs {round(100 * b)}% on other days)")
    else:
        bits.append("no reliable direction")
    return "; ".join(bits)


def run(data_dir, log=print, should_stop=lambda: False, fetch_new: bool = True) -> dict:
    """Nightly: fetch new announcements, react them against the big-move moments, save data/newsreact.json."""
    from . import bigmove as B
    t0 = time.time()
    syms = [s for s in B.sources(data_dir) if s not in B.INDEX]
    if fetch_new:
        try:
            n = fetch(data_dir, syms, log=log, should_stop=should_stop)
            if n:
                log(f"news history: {n} new NSE announcements")
        except Exception as e:
            log(f"news history not fetched: {e}")
    ann = load_ann(data_dir)
    if not len(ann):
        return save(data_dir, {"ok": False, "why": "no announcements yet", "as_of": time.time()})
    mom = B.extract(data_dir, log=log, should_stop=should_stop)
    if not len(mom):
        return save(data_dir, {"ok": False, "why": "no option history yet", "as_of": time.time()})
    res = study(ann, mom)
    res["secs"] = round(time.time() - t0)
    return save(data_dir, res)


def study(ann: pd.DataFrame, mom: pd.DataFrame) -> dict:
    from . import bigmove as B
    mom = mom[~mom["sym"].isin(B.INDEX)]
    mom = B.labels(mom.merge(B.day_stats(mom), on=["sym", "day"], how="left"))
    a = prepare(ann)
    a = a[a["sym"].isin(set(mom["sym"]))]
    rx = react(a, mom)
    out = table(rx, mom)
    out.update(ok=True, as_of=time.time(), items=int(len(a)), matched=int(len(rx)),
               first=str(a["t"].min())[:10] if len(a) else None, last=str(a["t"].max())[:10] if len(a) else None)
    return out


def save(data_dir, res: dict) -> dict:
    p = Path(data_dir) / OUT
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, default=str))
    tmp.replace(p)
    return res


def view(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / OUT).read_text())
    except Exception:
        return {"ok": False, "why": "not studied yet"}


def lookup(data_dir, kind: str | None, when: str) -> dict | None:
    """The table row for a live item's kind (for the event feed), or None."""
    if not kind:
        return None
    for r in view(data_dir).get("rows") or []:
        if r["kind"] == kind and r["when"] == when:
            return {k: r.get(k) for k in ("kind", "when", "n", "word", "up_share", "flat", "win_CE", "win_PE", "enough")}
    return None
