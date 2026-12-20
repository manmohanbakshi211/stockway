"""Audit market response bodies, feed frames and scanner calculations during a live session."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import struct

# One live engine per process. Replay runs elsewhere. Never wrap a global HTTP client.
_active = None
SOCKETS = {"upstox", "dhan", "kite", "index200", "book200", "book20", "auction", "options"}
DHAN = {"/optionchain", "/optionchain/expirylist", "/marketfeed/quote", "/marketfeed/ltp",
        "/marketfeed/ohlc", "/charts/intraday", "/charts/historical", "/charts/rollingoption",
        "/data/technical", "/data/companyinfo", "/data/newsheadline", "/data/marketmovers"}
PUBLIC = {"nse.participants", "nse.mwpl", "nse.actions", "world.chart", "world.calendar",
          "world.download", "gift", "news.rss", "events.rss", "master.dhan", "master.upstox", "master.kite"}
NSE = {"/api/fiidiiTradeReact", "/api/corporate-announcements", "/api/corporates-corporateActions",
       "/api/event-calendar", "/api/corporate-board-meetings"}
# Private strings, including escaped JSON field names after parsing. Never log a rejected value.
PRIVATE = re.compile(rb"(?i)bearer\s|(?:access|refresh|request|session|auth|id)[_-]?token|"
                     rb"client[_-]?id|user[_-]?id|api[_-]?key|authorization|password|set-cookie|"
                     rb"secret|(?:^|[^\w])(?:token|cookie|otp|totp|pin|credentials?|headers?|email|mobile)\s*[\"']?\s*[:=]")
EXTRA = ("market", "regimes", "ixflow", "xreads", "inplay", "temperature", "open_marks",
         "_opengap_last", "_opengap_gift")


def attach(rec):
    global _active
    if rec.c.get("market_detail"):
        _active = rec


def detach(rec):
    global _active
    if _active is rec:
        _active = None


def active():
    return _active is not None and not _active.error and not _active.closing.is_set()


def endpoint(source, path):
    route = path.split("?", 1)[0]
    if source in PUBLIC:
        return source
    if (source == "dhan" and route in DHAN) or (source == "nse" and route in NSE):
        return source + route
    if source == "upstox":
        if route in ("/v3/market-quote/quotes", "/v2/option/chain"):
            return source + route
        if route.startswith(("/v3/historical-candle/", "/v2/historical-candle/")):
            return "upstox.candles"
    return None


def response(source, r, path=""):
    """Called only on explicit market routes. No URLs, request bodies, cookies or headers."""
    rec = _active
    if rec is None or rec.error:
        return r
    try:
        label = endpoint(source, path)
        if label:
            status = int(r.status_code)
            body = bytes(r.content) if 200 <= status < 300 else b""
            rec.put("http", (label, status, body))
    except Exception:
        rec.drops += 1
    return r


def table(df):
    if active():
        try:
            _active.put("http", ("world.download", 200, df.to_json(orient="split", date_format="iso",
                                                                    double_precision=15).encode()))
        except Exception:
            if _active:
                _active.drops += 1
    return df


def frame(source, body, at=None):
    rec = _active
    if rec is None or rec.error or not body or source not in SOCKETS:
        return
    try:
        rec.put("wire", (source, 0, bytes(body)), at)
    except Exception:
        rec.drops += 1


PACKET = struct.Struct("<dI")


def dhan_frames(frames):
    """One queue item and checksum per existing feed batch, with each receive time intact."""
    rec = _active
    if rec is None or rec.error or not frames:
        return
    try:
        if len(frames) == 1:
            frame("dhan", frames[0][1], frames[0][0])
        else:
            rec.put("batch", frames, frames[0][0])
    except Exception:
        rec.drops += 1


def unpack(body):
    pos = 0
    while pos < len(body):
        if len(body) - pos < PACKET.size:
            raise ValueError("Truncated feed time")
        ts, size = PACKET.unpack_from(body, pos)
        pos += PACKET.size
        if not 0 < size <= len(body) - pos:
            raise ValueError("Truncated feed packet")
        yield ts, body[pos:pos + size]
        pos += size


def safe_body(source, body):
    if not body:
        return False
    if source in SOCKETS:
        # Binary market payloads only. Exclude text control/error/postback messages.
        if source in ("dhan", "options", "auction"):
            return body[0] in (2, 4, 5, 6, 8, 9, 10, 50) and len(body) >= 8
        return not body.startswith((b"{", b"[", b"<")) and not PRIVATE.search(body)
    if source.startswith("master.") or source == "nse.mwpl":
        if source == "nse.mwpl":
            return body.startswith(b"PK")
        if source == "master.upstox":
            return body.startswith(b"\x1f\x8b")
        return b"," in body[:2048] and not PRIVATE.search(body[:2048])
    data = body.lstrip()
    if source in ("news.rss", "events.rss"):
        return data.lstrip(b"\xef\xbb\xbf").startswith((b"<?xml", b"<rss", b"<feed", b"<rdf:")) and not PRIVATE.search(body)
    if source == "nse.participants":
        return b"," in data[:2048] and not data.startswith(b"<") and not PRIVATE.search(body)
    if source == "nse.actions" and data.startswith((b"event:", b"data:")):
        data = b"\n".join(row[5:] for row in data.splitlines() if row.startswith(b"data:"))
    try:
        obj = json.loads(data)
        if not isinstance(obj, (dict, list)) or PRIVATE.search(body):
            return False
        if isinstance(obj, dict) and (obj.get("status") in ("failure", "error") or obj.get("error")):
            return False
        return not PRIVATE.search(json.dumps(obj, ensure_ascii=False).encode())
    except (TypeError, ValueError, RecursionError):
        return False


def encode(item, counts, batch=False):
    if batch:
        source, status = "dhan", 0
        body = (b"".join(PACKET.pack(ts, len(data)) + data for ts, data in item)
                if all(safe_body(source, data) for _, data in item) else b"")
    else:
        source, status, body = item
    out = {"source": source, "status": status}
    if batch:
        out["packets"] = len(item)
    if status and not 200 <= status < 300:
        state = "http_error"
    elif not body or (not batch and not safe_body(source, body)):
        state = "withheld"
    else:
        state = "saved"
        out.update(payload=base64.b64encode(body).decode("ascii"), size=len(body),
                   sha256=hashlib.sha256(body).hexdigest())
    counts[source + ":" + state] += out.get("packets", 1)
    return dict(out, state=state)


def decode(row):
    if row["state"] != "saved":
        return None
    raw = base64.b64decode(row["payload"], validate=True)
    if len(raw) != row["size"] or hashlib.sha256(raw).hexdigest() != row["sha256"]:
        raise ValueError("Market response differs")
    if "packets" in row and sum(1 for _ in unpack(raw)) != row["packets"]:
        raise ValueError("Unexpected feed packet count")
    return raw


def snapshot(e):
    # Freeze nested values before any later tick mutates them. No engine, client or settings objects.
    return json.dumps({"symbols": e.metrics, "market": {k: getattr(e, k, None) for k in EXTRA}},
                      separators=(",", ":"), default=str, ensure_ascii=False).encode()


def check(ts, data):
    return [ts, hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                         ensure_ascii=False).encode()).hexdigest()]


def trace(e, alert, now, reason):
    rec = getattr(e, "_tape", None)
    if rec is not None and rec.c.get("market_detail"):
        try:
            rec.put("detector", {"sym": alert.get("sym"), "kind": alert.get("kind"),
                                "direction": alert.get("direction"), "price": alert.get("price"),
                                "severity": alert.get("severity"), "outcome": reason}, now.timestamp())
        except Exception:
            rec.drops += 1
