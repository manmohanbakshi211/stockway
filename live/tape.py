"""Session recording. Sequential compressed market inputs and a separate audit of live decisions."""
from __future__ import annotations

from live import session_detail as detail

import datetime as dt
import hashlib
import json
import queue
import shutil
import struct
import threading
import time
import uuid
from collections import Counter
from pathlib import Path

from . import session

ROOT = Path(__file__).resolve().parents[1]
RULE = ROOT / "rules" / "session_tape.json"
ACTIVE = "session_tape"
READY = "Stockway-Archive/Ready"
HEADER = struct.Struct("<II")
MAX_FRAME = 64 * 1024 * 1024
INPUT = {"applied", "depth", "baseline", "scan", "fast", "news", "context", "chain", "initial_news", "daily", "greeks",
         "begin", "filled", "step",                # 3.96: what this recording holds; the candles and minutes a restart
#                                                    filled in; how far a look had come when the next prices arrived
         "outside"}                                # 3.97: an alert whose source is not the market feed (world move, filing)
FEEDS = {"dhan", "upstox", "kite", "applied"}
FIELDS = frozenset("key ltp cp vol oi iv atp bid ask bidq askq tbq tsq delta gamma theta vega day_o day_h day_l base_oi prev_oi ltq ltt".split())
CONTEXT = ("fii_dii", "participants", "mwpl", "deals", "global_", "filings", "events_cal", "updated", "sector_map", "weights")
EXCLUDE = ("token", "password", "secret", "authorization", "api_key", "apikey", "cookie", "client_id",
           "user_id", "headers", "webhook", "otp", "url", "link", "credential")


def cfg():
    return json.loads(RULE.read_text())


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp-" + uuid.uuid4().hex)
    tmp.write_text(json.dumps(value, ensure_ascii=False, default=str))
    tmp.replace(path)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def clean(v):
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.copy().items() if not any(s in str(k).lower() for s in EXCLUDE)}
    if isinstance(v, (list, tuple, set)):
        return [clean(x) for x in v]
    if isinstance(v, str) and ("Bearer " in v or "access_token=" in v or "api_key=" in v):
        return "[redacted]"
    return v


def records(path, cut=False):
    """Bounded streaming decoder. Never deserialize executable objects from an archive.
    cut (3.96): the app was closed while this part was being written, so its last frame may be half there: stop before it."""
    import pyarrow as pa
    from lab import histwin
    path = Path(path)
    day = dt.date.fromisoformat(path.parent.parent.name)
    if day < histwin.since():
        raise ValueError("Outside research window")
    if path.suffix == ".swp":                      # 3.96: packed after the close, every line the same (lab/tapepack.py)
        from lab import tapepack
        for line in tapepack.lines(path):
            yield json.loads(line)
        return
    with path.open("rb") as f:
        while header := f.read(HEADER.size):
            if len(header) != HEADER.size:
                if cut:
                    return
                raise ValueError("Truncated frame")
            raw, size = HEADER.unpack(header)
            if not (0 < raw <= MAX_FRAME and 0 < size <= MAX_FRAME):
                raise ValueError("Invalid frame")
            blob = f.read(size)
            if len(blob) != size:
                if cut:
                    return
                raise ValueError("Truncated recording")
            block = pa.decompress(blob, decompressed_size=raw, codec="zstd", asbytes=True)
            for line in block.splitlines():
                yield json.loads(line)


class Capture:
    """One writer per recording segment. Producers never wait for compression or disk."""
    def __init__(self, data, day, log, settings=None):
        self.c = settings or cfg()
        self.log, self.day = log, day
        self.folder = Path(data) / ACTIVE / day / f"{time.time_ns()}-{uuid.uuid4().hex[:8]}"
        self.folder.mkdir(mode=0o700, parents=True)
        self.queue = queue.Queue(maxsize=self.c["queue_events"])
        self.lock = threading.Lock()
        self.closing = threading.Event()
        self.seq = self.drops = self.ticks = self.units = 0
        self.lost, self.said = 0, None                   # 3.98: how many of the drops a replay needs (INPUT); last word on it
        self.received = Counter()
        self.responses = Counter()
        self.detailed = False
        self.pulses = []
        self.highwater = 0
        self.error = self.last_drop = None
        self.recovered = 0
        self.complete = False
        self.started = time.time()
        self.counts, self.minutes = Counter(), set()
        self.last_context = None
        self.outside = {}                                # 3.98: which calendar, movers and events are already in the recording
        self.worker = threading.Thread(target=self._run, daemon=True, name="session-tape")
        self.worker.start()

    def put(self, kind, data, at=None):
        if self.error or self.closing.is_set():
            return
        why = None
        try:
            with self.lock:
                if self.closing.is_set():
                    return
                self.seq += 1
                # A full option batch must not count as a single tiny heartbeat in the memory budget.
                units = (len(data) + sum(len(pkt) for _, pkt in data) // 256 if kind == "batch" else
                         1 + len(data[2]) // 256 if kind in ("wire", "http") else
                         1 + len(data) // 256 if kind == "detail" else
                         len(data) if kind in FEEDS or kind == "greeks" else
                         10000 if kind in ("daily", "context", "chain") else
                         2 * len(data) if kind == "analysis" else
                         1 + sum(len(r) for part in data.values() for r in (part.values() if isinstance(part, dict) else part)) // 8
                         if kind == "filled" else
                         100 if kind in ("depth", "alert") else 1)
                # 3.98: when the writer is behind, the evidence beside the prices goes first; what a replay needs has all the room
                share = 1 if kind in INPUT else float(self.c.get("audit_share", .7))
                if self.units + units > share * self.c["queue_units"] or self.queue.qsize() >= share * self.c["queue_events"]:
                    why = "the writer was behind"
                else:
                    self.queue.put_nowait((self.seq, time.time() if at is None else at, kind, data, units))
                    self.units += units
                    self.highwater = max(self.highwater, self.units)
        except Exception as exc:
            why = type(exc).__name__
        if why:
            self.skip(kind, why)

    def skip(self, kind, why):
        """3.98: a batch is not in the recording. Said in the log at once and then every 5 minutes: on 24 Dec 2026 39 were missing and
        nothing told Mandeep before the session's end."""
        with self.lock:
            self.drops += 1
            self.lost += kind in INPUT
            self.last_drop = f"{kind}: {why}"
            now = time.monotonic()
            say = self.said is None or now - self.said >= 300
            if say:
                self.said = now
        if say:
            self.log(f"Session recording: {self.drops} batch(es) not recorded so far, {self.lost} of them needed by the replay "
                     f"(last: {self.last_drop}).")

    def close(self, complete=False):
        detail.detach(self)
        with self.lock:
            self.complete = complete
            self.closing.set()
        self.worker.join(timeout=8)
        if self.worker.is_alive():
            self.log("Session recording still flushing. Archive will wait.")

    def status(self):
        return dict(day=self.day, events=self.seq, dropped=self.drops, dropped_inputs=self.lost, ticks=self.ticks,
                    backlog=self.queue.qsize(), peak_units=self.highwater,
                    sources=dict(self.received), error=self.error, last_drop=self.last_drop, recovered=self.recovered)

    def _run(self):
        try:
            self._write()
        except Exception as exc:
            self.error = type(exc).__name__
            self.log(f"Session recording paused ({self.error}). Scanner continues. Day incomplete.")

    def _encode(self, seq, ts, kind, obj):
        counts = None
        if kind == "scan" and obj is not None and (not isinstance(obj, dict) or "ended" not in obj):
            raise ValueError("invalid scan")
        if kind in FEEDS:
            obj = [{k: v for k, v in t.items() if k in FIELDS} for t in obj]
        elif kind in ("http", "wire", "batch"):
            counts = Counter()
            obj = detail.encode(obj, counts, kind == "batch")
            if kind == "batch":
                kind = "wire"
        elif kind not in ("depth", "analysis", "baseline", "health", "detail"):
            obj = clean(obj)
        if kind == "step":
            line = b'[%d,%s,"step",' % (seq, str(ts).encode()) + json.dumps(obj).encode() + b"]"
        elif kind == "detail":
            line = b'[%d,%s,"detail",' % (seq, str(ts).encode()) + obj + b"]"
        else:
            line = json.dumps((seq, ts, kind, obj), separators=(",", ":"), default=str).encode()
        if len(line) > MAX_FRAME - 2**21:
            raise ValueError("oversize event")
        return kind, line, counts

    def _write(self):
        import pyarrow as pa
        from contextlib import ExitStack
        streams = ("inputs", "audit")
        sums = {s: hashlib.sha256() for s in streams}
        pending = {s: bytearray() for s in streams}
        last = 0
        start, end = session.bounds(self.day)
        first = final = None
        regular_scans = 0
        scan_minutes = set()
        with ExitStack() as stack:
            files = {s: stack.enter_context((self.folder / (s + ".swz")).open("xb")) for s in streams}

            def flush():
                nonlocal last
                if shutil.disk_usage(self.folder).free < self.c["reserve_gib"] * 2**30:
                    raise OSError("disk reserve")
                for s, buf in pending.items():
                    if not buf:
                        continue
                    compressed = pa.compress(bytes(buf), codec="zstd", asbytes=True)
                    if max(len(buf), len(compressed)) > MAX_FRAME:
                        raise ValueError("oversize recording")
                    block = HEADER.pack(len(buf), len(compressed)) + compressed
                    files[s].write(block)
                    files[s].flush()
                    sums[s].update(block)
                    buf.clear()
                last = time.monotonic()

            flush()
            while not self.closing.is_set() or not self.queue.empty():
                try:
                    seq, ts, kind, obj, units = self.queue.get(timeout=.25)
                    with self.lock:
                        self.units -= units
                except queue.Empty:
                    if time.monotonic() - last >= self.c["flush_s"]:
                        flush()
                    continue
                # Retry a transient mutation once, before updating any counters. A poison
                # event invalidates the day but must not end capture of all later prices.
                try:
                    try:
                        encoded = self._encode(seq, ts, kind, obj)
                    except RuntimeError:
                        encoded = self._encode(seq, ts, kind, obj)
                        self.recovered += 1
                    kind, line, counts = encoded
                except Exception as exc:
                    self.drops += 1
                    self.lost += kind in INPUT
                    self.last_drop = f"{kind} #{seq} ({type(exc).__name__})"
                    if self.drops == 1 or self.drops % 100 == 0:
                        self.log(f"Session recording skipped {self.last_drop}. Continuing with incomplete evidence.")
                    continue
                if counts:
                    self.responses.update(counts)
                if kind in FEEDS:
                    self.received[kind] += len(obj)
                    if kind == "applied" and obj:
                        self.ticks += len(obj)
                        self.minutes.add(int(ts // 60))
                if kind == "scan":
                    scan_minutes.add(int(ts // 60))
                    regular_scans += int(not obj["ended"] if obj is not None else ts < end)
                    first = first if first is not None else ts
                    final = ts
                stream = "inputs" if kind in INPUT else "audit"
                if kind == "context":
                    value = line.split(b",", 3)[-1]
                    if value == self.last_context:
                        continue
                    self.last_context = value
                pending[stream].extend(line + b"\n")
                self.counts[kind] += 1
                if len(pending[stream]) >= 2**20 or time.monotonic() - last >= self.c["flush_s"]:
                    flush()
            flush()
        missing = sorted(set(range(int(start // 60), int(end // 60))) - self.minutes)
        missing_scans = sorted(set(range(int(start // 60), int(end // 60))) - scan_minutes)
        ok = (not missing_scans and self.complete and not self.drops and first is not None and first <= start + 60
              and final >= end and not missing and self.counts["analysis"] >= regular_scans
              and (not self.detailed or (self.counts["detail"] == regular_scans
                   and any(self.responses[s + ":saved"] for s in ("dhan", "upstox", "kite")))))
        checksums = {s+".swz": h.hexdigest() for s, h in sums.items()}
        if self.detailed:
            timing = self.folder / "pulse.json"
            write_json(timing, self.pulses)
            checksums[timing.name] = digest(timing)
        write_json(self.folder / "manifest.json", dict(self.status(), version=1, started=self.started,
                   responses=self.responses, detailed=self.detailed,
                   counts=self.counts, scans=regular_scans, closed=self.complete, usable=bool(ok), missing_minutes=missing, missing_scans=missing_scans,
                   sha256=checksums))
        self.log(f"Session recording {self.day}: {self.ticks:,} applied updates, {self.drops} dropped batches, "
                 f"{len(missing)} missing minutes, {'ready for replay' if ok else 'incomplete'}")


def emit(owner, kind, obj, at=None):
    """Fail open for the live scanner, fail closed for evidence."""
    t = getattr(owner, "_tape", None)
    if t is None or t.error or t.closing.is_set():
        return
    try:
        if kind in FEEDS:
            obj = [row.copy() for row in obj]
        elif kind == "daily":
            # OHLC arrays are immutable here. The daily loader extends the outer map and
            # adds iv_hist to individual symbol maps after intermediate publications.
            obj = {k: v.copy() if isinstance(v, dict) else v for k, v in obj.copy().items()}
        elif kind == "greeks":
            obj = {k: {f: g[f] for f in ("delta", "gamma", "theta", "vega", "iv") if f in g}
                   for k, g in obj.items()}
        elif kind in ("alert", "outside"):
            # The engine adds more evidence to an alert after it has been stored.
            obj = json.loads(json.dumps(obj, default=str))
        t.put(kind, obj, at)
    except Exception:
        t.drops += 1
        t.lost = getattr(t, "lost", 0) + (kind in INPUT)


def summary(engine, day):
    """A healthy minute recorder cannot certify the independent tick stream."""
    rec = getattr(engine, "_tape", None)
    folder = Path(engine.data_dir) / ACTIVE / day
    parts = list(folder.glob("[0-9]*")) if folder.exists() else []
    if len(parts) > 1:
        return f"Tick recording in {len(parts)} parts (the app was started again). The tick replay plays each part."
    if rec and rec.day == day:
        if rec.error or rec.drops or not rec.worker.is_alive():
            return f"Tick recording incomplete ({rec.error or rec.last_drop or 'check dropped events'})."
        return "Tick recording in progress. Final verification pending."
    if len(parts) == 1 and (parts[0] / "manifest.json").is_file():
        info = json.loads((parts[0] / "manifest.json").read_text())
        if info.get("day") == day and info.get("usable"):
            return "Tick recording closed. See the separate replay verdict."
    return "Tick recording missing or incomplete."


def start(e, day, lc):
    if e.source != "upstox":
        return
    try:
        c = cfg()
        ses = session.session(dt.date.fromisoformat(day))
        if not c["on"] or day < c["valid_from"] or not ses or e.clock.now() >= ses["record_until"]:
            return
        rec = Capture(e.data_dir, day, e.log, c)
        e._tape = e.store._tape = rec
        if getattr(e, "state", None) is not None:
            e.state._tape = rec
        rec.put("begin", {"version": (ROOT / "VERSION").read_text().strip(), "fills": True, "steps": True, "resumes": True,
                          "bars": True})
        rec.detailed = bool(c.get("market_detail"))
        detail.attach(rec)
        rec.put("settings", {"version": (ROOT / "VERSION").read_text().strip(),
                             "config": {k: lc[k] for k in ("paper", "books", "detectors", "option_budget",
                                        "stock_strikes", "index_strikes", "paper_watch_ms") if k in lc},
                             "rules": {p.name: digest(p) for p in (ROOT / "rules").glob("*.json")}})
        rec.put("initial_news", list(e.news.items))
        rec.put("nazar", e.store.get("nazar:state", {}))
        e.log("Session recording on. Market inputs and paper decisions are stored separately.")
    except Exception as exc:
        if getattr(e, "_tape", None):
            e._tape.drops += 1
        e.log(f"Session recording startup failed ({type(exc).__name__}). Scanner continues.")


def step(e, name: str):
    """3.96: one look at the market takes 1 to 3 seconds and prices keep coming in meanwhile: the last symbols, the alerts and
    the fills see newer prices than the first. Live notes each step between the prices; the tick replay takes in the prices
    up to the same step."""
    if getattr(e, "_session_worker", False):
        scan = getattr(e, "_scan_turns", None)
        if scan is not None and threading.current_thread() is scan.thread:
            scan.step(name)
        else:
            e.feed.step(name)
        return
    t = getattr(e, "_tape", None)
    if t is not None and not t.error:
        t.put("step", name)


def alert_step(a: dict) -> str:
    return f"alert:{a.get('sym')}:{a.get('kind')}:{a.get('direction')}"


# 3.98: what the app reads beside the prices, and a replay had no source for (24 Dec 2026: the conviction of the same alert
# was up to 22 points apart). Each is a new object whenever it changed.
OUTSIDE = {"calendar": lambda e: getattr(getattr(e, "world", None), "calendar", None),
           "movers": lambda e: getattr(getattr(e, "dhan_intel", None), "movers", None) or None,
           "events": lambda e: getattr(getattr(e, "events", None), "items", None),
           # 3.99: what is usual for each stock, made in the morning from the days recorded before
           "opening_volume": lambda e: getattr(getattr(getattr(e, "books", None), "openvol", None), "base", None)}


def _outside(e, name, value):
    if name == "movers":
        return {"lists": value, "at": e.dhan_intel.movers_at}
    if name == "events":                                 # the official news of the last two days, with what the event risk reads
        return [{k: x.get(k) for k in ("id", "ts", "who", "title", "impact", "syms")} for x in value
                if (x.get("ts") or 0) > time.time() - 2 * 86400]
    return value


def capture_scan(e, now, ended=False):
    t = getattr(e, "_tape", None)
    if not t or t.error:
        return
    try:
        router = e.feed
        t.put("health", {"connected": bool(router.connected), "upstox": router.primary_last,
                         "active": router.active, "dhan": router.dhan_ok, "dhan_guard": bool(router.dhan_bad),
                         "routing": dict(router.n), "pending": t.queue.qsize(), "drops": t.drops})
    except Exception:
        # The optional feed status must never prevent the capture of a scan boundary.
        pass
    try:
        # Market-only projections, never serialize a broker object, request or account settings.
        ctx = {k: getattr(e.context, k, None) for k in CONTEXT}
        stamp = (tuple((ctx["updated"] or {}).items()), len(ctx["filings"] or ()),
                 id(ctx["fii_dii"]), id(ctx["participants"]), id(ctx["mwpl"]), id(ctx["deals"]),
                 id(ctx["global_"]), id(ctx["events_cal"]), id(ctx["filings"]))
        if stamp != getattr(t, "stamp", None):
            t.put("context", {"nse": json.loads(json.dumps(ctx, default=str))})
            t.stamp = stamp
        corr = getattr(e.world, "corr", None)
        if corr and id(corr) != getattr(t, "corr_id", None):     # 3.96: it was the one fact of the world row not recorded
            t.put("context", {"corr": json.loads(json.dumps(corr, default=str))})
            t.corr_id = id(corr)
        for name, get in OUTSIDE.items():                # 3.98: facts of the conviction model and of the event risk
            now_ = get(e)
            if now_ is not None and id(now_) != t.outside.get(name):
                t.put("context", {name: json.loads(json.dumps(_outside(e, name, now_), default=str))})
                t.outside[name] = id(now_)
        t.put("context", {"world": {k: dict(v) for k, v in e.world.rows.items()},
                          "gift": dict(e.gift.row or {}) if e.gift else {}})
        with e.state.lock:
            t.put("scan", {"open": bool(getattr(e, "trading_open", False)), "ended": ended}, now.timestamp())
    except Exception:
        t.drops += 1
        t.lost = getattr(t, "lost", 0) + 1


def market_pulse(e, now):
    """Only the schedule crosses into the worker. Recompute breadth and regime from local metrics."""
    if getattr(e, "_session_worker", False):
        schedule = getattr(e.feed, "pulse_times", None)
        if schedule is not None:
            return now.timestamp() in schedule
        return e._every("pulse", 5, clock_time=True)
    due = e._every("pulse", 5, clock_time=False)
    rec = getattr(e, "_tape", None)
    if due and rec and rec.detailed and not rec.error:
        rec.pulses.append(now.timestamp())
    return due


def analysis(e, now):
    t = getattr(e, "_tape", None)
    if getattr(e, "_session_worker", False):
        payload = {s: e.record_view(m) for s, m in e.metrics.items()}
        e._analysis_checks.append(signature(now.timestamp(), payload))
        if hasattr(e, "_detail_checks"):
            e._detail_checks.append(detail.check(now.timestamp(), json.loads(detail.snapshot(e))))
    if not t or t.error:
        return
    try:
        t.put("analysis", {s: e.record_view(m) for s, m in e.metrics.items()}, now.timestamp())
        if t.detailed:
            t.put("detail", detail.snapshot(e), now.timestamp())
    except Exception:
        t.drops += 1


def signature(ts, payload):
    return [ts, hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()]
