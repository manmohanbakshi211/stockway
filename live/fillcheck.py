"""4.05 The real quantity: what a paper trade's lots would have cost and brought at the quantity that was there
(gun; rules/real_quantity.json).

The paper accounts trade every lot at the best price, however few lots stand there. Dhan's full packet carries five
prices with their quantities on both sides of every option; until 4.04 the app read the first and dropped the rest.
Now the last packet's five prices are kept as they came (100 bytes an option, in memory) and, when a paper account buys
or sells, its lots are taken through them: the first price until its quantity is used up, then the next.

    paper price   what the account booked (unchanged)
    real price    the average over the lots taken through the five prices

One line a trade side goes to data/real_quantity/<day>.jsonl. The Paper page shows both results side by side.

What it does not know, said on the page:
  - no five prices within `max_age_s`, or far from the paper price: "not measured", the paper price stands;
  - more lots than all five prices hold: the rest counts `beyond_pct` worse than the fifth price, and is marked;
  - each account is measured as if it were alone in the market, and the charges stay those of the paper price.

Record only: it never changes a price, a size, an entry or an exit, and a fault here never reaches the paper book. The
simulator and a replay have no five prices and record nothing. No connection of its own, market data only.
"""
from __future__ import annotations

import json
import struct
import threading
import time
from pathlib import Path

CFG_FILE = Path(__file__).resolve().parents[1] / "rules" / "real_quantity.json"
FOLDER = "real_quantity"
DEFAULTS = {"on": False, "valid_from": "9999", "max_age_s": 120, "max_diff_pct": 3.0, "beyond_pct": 1.0, "lots_shown": 4,
            "judge": {}}
FIVE = struct.Struct("<" + "IIHHff" * 5)                  # bid qty, ask qty, bid orders, ask orders, bid, ask
_C: dict = {}
_L = threading.Lock()
LEVELS: dict = {}                                         # option key -> (received, the packet's 100 bytes)
_S: dict = {"dir": None, "fills": {}, "last": {}, "error": None, "n": 0}


def cfg() -> dict:
    try:
        m = CFG_FILE.stat().st_mtime
        if _C.get("m") != m:
            _C.update(m=m, v=json.loads(CFG_FILE.read_text()))
        return {**DEFAULTS, **_C["v"]}
    except Exception:
        return dict(DEFAULTS)


# ---------------------------------------------------------------- the five prices
def sides(raw: bytes) -> dict:
    """{"buy": [(ask, quantity), ...], "sell": [(bid, quantity), ...]}, best first, empty places left out."""
    v = FIVE.unpack(raw)
    out = {"buy": [], "sell": []}
    for k in range(0, 30, 6):
        bq, aq, _, _, bp, ap = v[k:k + 6]
        if ap > 0 and aq > 0:
            out["buy"].append((round(ap, 2), aq))
        if bp > 0 and bq > 0:
            out["sell"].append((round(bp, 2), bq))
    return out


def walk(prices: list, qty: int, side: str, beyond_pct: float = 1.0, used: int = 0) -> tuple | None:
    """(average price, how much of qty lay beyond the prices) for qty units taken from the best price on, after `used`
    units went to an earlier part of the same order. None without a price."""
    if not prices or qty <= 0:
        return None
    need, paid = int(qty), 0.0
    for px, there in prices:
        skip = min(used, there)
        used -= skip
        take = min(need, there - skip)
        paid += take * px
        need -= take
        if not need:
            break
    if need:
        paid += need * prices[-1][0] * (1 + (beyond_pct if side == "buy" else -beyond_pct) / 100)
    return paid / qty, need


# ---------------------------------------------------------------- the record
def start(data_dir, log=print):
    """The engine calls it when the real market's paper accounts are made: where to write, and the fills so far."""
    d = Path(data_dir) / FOLDER
    fills, first = {}, str(cfg()["valid_from"])
    for f in sorted(d.glob("????-??-??.jsonl")) if d.is_dir() else []:
        if f.stem < first:
            continue
        for line in f.read_text().splitlines():
            try:
                r = json.loads(line)
                fills.setdefault(_key(r["source"], r["key"], r["side"], r["ts"]), []).append(r)
            except (ValueError, KeyError):                 # a line cut off by a crash
                continue
    with _L:
        _S.update(dir=d, fills=fills, last={}, error=None, n=0, log=log)


def stop():
    with _L:
        _S["dir"] = None


def _key(source, key, side, ts) -> tuple:
    return source, key, side, round(float(ts), 2)


def note(source: str, key: str, side: str, qty: int, lot: int, price: float, ts: float, day: str) -> None:
    """A paper account bought or sold `qty` of an option at `price`. Never raises."""
    try:
        if _S["dir"] is None or not qty or not price or str(source).split("#")[0] in ("sim", "replay"):
            return
        c = cfg()
        if not c["on"] or day < str(c["valid_from"]):
            return
        r = {"source": source, "key": key, "side": side, "ts": round(float(ts), 2), "qty": int(qty), "lot": int(lot),
             "paper": round(float(price), 2), "real": None}
        got = LEVELS.get(key)
        age = None if got is None else float(ts) - got[0]
        if got is None or not -5 <= age <= float(c["max_age_s"]):
            r["why"] = "no five prices" if got is None else "the five prices are too old"
        else:
            px = sides(got[1])[side]
            with _L:                                       # two parts sold at the same moment: the second gets what is left
                was = _S["last"].get((source, key, side))
                used = was[1] if was and was[0] == r["ts"] else 0
                _S["last"][(source, key, side)] = (r["ts"], used + int(qty))
            w = walk(px, int(qty), side, float(c["beyond_pct"]), used)
            if w is None:
                r["why"] = "nobody on the other side"
            elif abs(px[0][0] / float(price) - 1) * 100 > float(c["max_diff_pct"]):
                r["why"] = "the five prices are far from the paper price"
            else:
                r.update(real=round(w[0], 4), best=px[0][0], best_qty=px[0][1], beyond=int(w[1]), age=round(age, 1))
        with _L:
            d = _S["dir"]
            if d is None:
                return
            _S["fills"].setdefault(_key(source, key, side, ts), []).append(r)
            _S["n"] += 1
            d.mkdir(parents=True, exist_ok=True)
            with open(d / f"{day}.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        _S["error"] = None
    except Exception as e:
        try:
            from . import errlog
            _S["error"] = str(e)[:160]
            errlog.note("Real quantity record", _S["error"], _S.get("log"))
        except Exception:
            pass


# ---------------------------------------------------------------- the second result
def _fill(source, key, side, ts, qty=None) -> dict | None:
    if ts is None:
        return None
    rows = _S["fills"].get(_key(source, key, side, ts)) or []
    if qty is not None:
        rows = [r for r in rows if r["qty"] == int(qty)]
    if len(rows) > 1 and qty is not None:                  # two equal parts at one moment: each gets their average
        if any(r["real"] is None for r in rows):
            return None
        return {**rows[0], "real": sum(r["real"] for r in rows) / len(rows), "beyond": max(r["beyond"] for r in rows)}
    return rows[0] if rows else None


def cost(t: dict) -> dict | None:
    """What the real quantity took from a closed paper trade: {"cost": rupees, "beyond": units outside the five prices}.
    None: one of its two sides was not measured. A part's buy is the whole order it was bought with."""
    d = int(t.get("dir") or 1)
    a = _fill(t["source"], t["opt_key"], "buy" if d > 0 else "sell", t.get("entry_ts"))
    b = _fill(t["source"], t["opt_key"], "sell" if d > 0 else "buy", t.get("exit_ts"), int(t["lot"]) * int(t["lots"]))
    if not a or not b or a["real"] is None or b["real"] is None:
        return None
    qty = int(t["lot"]) * int(t["lots"])
    c = d * ((a["real"] - float(t["entry"])) + (float(t["exit"]) - b["real"])) * qty
    return {"cost": round(c, 2), "beyond": int(a["beyond"] + b["beyond"])}


def add(out: dict, closed: list, source: str) -> dict:
    """The account's page gets the second result: a line for the account, a figure for each trade shown."""
    try:
        c = cfg()
        first = str(c["valid_from"])
        if not c["on"] or _S["dir"] is None or source.split("#")[0] in ("sim", "replay"):
            return out
        rows = [t for t in closed if str(t.get("day")) >= first]
        if not rows:
            return out
        n, lost, beyond, net = 0, 0.0, 0, 0.0
        for t in rows:
            net += t["net"] or 0
            x = cost(t)
            if x is None:
                continue
            n += 1
            lost += x["cost"]
            beyond += bool(x["beyond"])
            t["real_net"] = round((t["net"] or 0) - x["cost"], 2)
        bid = source.split("#")[1] if "#" in source else "main"
        out["real_quantity"] = {"since": first, "n": len(rows), "measured": n, "paper": round(net, 2), "real": round(net - lost, 2),
                                "cost": round(lost, 2), "beyond": beyond, "judge": (c.get("judge") or {}).get(bid)}
    except Exception as e:
        from . import errlog
        errlog.note("Real quantity page", e, _S.get("log"))
    return out


def view() -> dict:
    now = time.time()
    return {"on": bool(cfg()["on"]) and _S["dir"] is not None, "options": len(LEVELS),
            "fresh": sum(1 for v in list(LEVELS.values()) if now - v[0] <= 120), "noted": _S["n"], "error": _S["error"]}
