"""3.96: a finished session recording, packed to about a fifth of its size. Nothing is lost.

Mandeep, 23 Dec 2026: the Mac records every tick, the tests run after the close, then the day goes to the cloud. A full day
is about 23 GB as it is recorded (live/tape.py), too much to keep or to upload.

How: the recorded lines are taken in blocks of `block_mb`. A tick's fields go into one column per field and instrument, a
value that did not change is left empty, the brokers' packets are stored as the bytes they are (not as base64), and every
column is compressed by itself. A line that does not come back byte for byte this way is stored as it is.

The pack counts only when it was read back from the disk and every line's checksum is the recording's (`pack` does this
before it gives the file its final name). `lines` reads a pack back; live.tape.records takes both kinds of file.
"""
from __future__ import annotations

import array
import base64
import hashlib
import json
import os
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MAGIC = b"SWPACK1\n"
SUFFIX = ".swp"
TICKS = ("applied", "dhan", "upstox")
PACKETS = ("wire", "http")
LEN = struct.Struct("<I")
MAX_PART = 2 ** 30


def cfg() -> dict:
    return json.loads((ROOT / "rules" / "tape_cloud.json").read_text())["pack"]


def _dumps(o) -> str:
    return json.dumps(o, separators=(",", ":"), default=str)


def raw_lines(path, cut=False):
    """The recorded lines of a .swz as they were written (bytes, without the line end)."""
    import pyarrow as pa
    from live.tape import HEADER, MAX_FRAME
    with open(path, "rb") as f:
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
            yield from pa.decompress(blob, decompressed_size=raw, codec="zstd", asbytes=True).splitlines()


class Block:
    """One block of lines, in columns."""

    def __init__(self):
        self.n = self.raw = 0
        self.sha = hashlib.sha256()
        self.kind, self.head, self.other, self.packets = [], [], {}, {}
        self.t = {k: {"n": array.array("I"), "inst": array.array("I"), "tmpl": array.array("I"), "I": {}, "T": {}, "last": {},
                      "col": {}} for k in TICKS}

    def add(self, line: bytes):
        self.n += 1
        self.raw += len(line) + 1
        self.sha.update(line + b"\n")
        i = line.index(b',"') + 2
        kind = line[i:line.index(b'"', i)].decode()
        if kind in TICKS and self._ticks(kind, line) or kind in PACKETS and self._packet(kind, line):
            return
        self.kind.append("=" + kind)
        self.other.setdefault(kind, []).append(line)

    def _ticks(self, kind, line) -> bool:
        seq, ts, _, rows = json.loads(line)
        if not isinstance(rows, list) or _dumps((seq, ts, kind, rows)).encode() != line \
                or not all(isinstance(d, dict) and isinstance(d.get("key"), str) for d in rows):
            return False
        t = self.t[kind]
        ids, shapes, last, cols = t["I"], t["T"], t["last"], t["col"]
        self.kind.append(kind)
        self.head.append(f"{seq} {ts!r}")
        t["n"].append(len(rows))
        for d in rows:
            a = ids.setdefault(d["key"], len(ids))
            t["inst"].append(a)
            t["tmpl"].append(shapes.setdefault(tuple(d), len(shapes)))
            for f, v in d.items():
                if f == "key":
                    continue
                w = _dumps(v)
                if last.get((a, f)) == w:
                    w = ""
                else:
                    last[a, f] = w
                cols.setdefault(f, {}).setdefault(a, []).append(w)
        return True

    def _packet(self, kind, line) -> bool:
        seq, ts, _, o = json.loads(line)
        if not isinstance(o, dict) or o.get("state") != "saved" or not isinstance(o.get("payload"), str):
            return False
        try:
            b = base64.b64decode(o["payload"], validate=True)
        except ValueError:
            return False
        meta = dict(o, payload=0, sha256=0) if "sha256" in o else dict(o, payload=0)
        if _packet_line(seq, repr(ts), kind, meta, b) != line:
            return False
        self.kind.append(kind)
        self.head.append(f"{seq} {ts!r}")
        self.other.setdefault(kind + "_about", []).append(_dumps(meta).encode())
        self.packets.setdefault(f"{kind}:{o.get('source')}", []).append(b)
        return True

    def parts(self):
        yield "order", "\n".join(self.kind).encode()
        yield "head", "\n".join(self.head).encode()
        for k, rows in self.other.items():
            yield "lines:" + k, b"\n".join(rows)
        for k, rows in self.packets.items():
            yield "packets:" + k, b"".join(LEN.pack(len(b)) + b for b in rows)
        for k, t in self.t.items():
            if not len(t["n"]):
                continue
            for f in ("n", "inst", "tmpl"):
                yield f"{k}:{f}", _le(t[f])
            yield k + ":dict", _dumps([list(t["I"]), [list(x) for x in t["T"]]]).encode()
            for f, c in t["col"].items():
                yield f"{k}.{f}", "\n".join("\n".join(c[a]) for a in sorted(c)).encode()


def _le(a) -> bytes:
    if sys.byteorder == "big":
        a = array.array("I", a)
        a.byteswap()
    return a.tobytes()


def _ints(b: bytes):
    a = array.array("I", b)
    if sys.byteorder == "big":
        a.byteswap()
    return a


def _packet_line(seq, ts, kind, meta, b: bytes) -> bytes:
    o = dict(meta, payload=base64.b64encode(b).decode())
    if "sha256" in o:
        o["sha256"] = hashlib.sha256(b).hexdigest()
    return f'[{seq},{ts},"{kind}",{_dumps(o)}]'.encode()


def _split(b: bytes):
    out, i = [], 0
    while i < len(b):
        n = LEN.unpack_from(b, i)[0]
        out.append(b[i + 4:i + 4 + n])
        i += 4 + n
    return out


def _rebuild(parts: dict):
    """The block's lines again, from its parts."""
    order = parts["order"].decode().split("\n") if parts["order"] else []
    head = iter(parts["head"].decode().split("\n"))
    other = {k[6:]: iter(v.split(b"\n")) for k, v in parts.items() if k.startswith("lines:")}
    packets = {k[8:]: iter(_split(v)) for k, v in parts.items() if k.startswith("packets:")}
    ticks = {}
    for k in TICKS:
        if k + ":n" not in parts:
            continue
        keys, shapes = json.loads(parts[k + ":dict"])
        inst, tmpl = _ints(parts[k + ":inst"]), _ints(parts[k + ":tmpl"])
        count = {}                                       # how many values each field has for each instrument
        for a, s in zip(inst, tmpl):
            count[a, s] = count.get((a, s), 0) + 1
        per = {}
        for (a, s), n in count.items():
            for f in shapes[s]:
                if f != "key":
                    per.setdefault(f, {})[a] = per.get(f, {}).get(a, 0) + n
        cols = {}
        for f, c in per.items():
            v, i = parts[f"{k}.{f}"].decode().split("\n"), 0
            for a in sorted(c):
                cols[a, f] = iter(v[i:i + c[a]])
                i += c[a]
            if i != len(v):
                raise ValueError("Pack columns do not add up")
        ticks[k] = {"n": iter(_ints(parts[k + ":n"])), "row": iter(zip(inst, tmpl)), "keys": [json.dumps(x) for x in keys],
                    "shapes": [[(f, json.dumps(f)) for f in s] for s in shapes], "cols": cols, "last": {}}
    for k in order:
        if k[0] == "=":
            yield next(other[k[1:]])
            continue
        seq, ts = next(head).split(" ")
        if k in PACKETS:
            meta = json.loads(next(other[k + "_about"]))
            yield _packet_line(seq, ts, k, meta, next(packets[f"{k}:{meta.get('source')}"]))
            continue
        t = ticks[k]
        rows, cols, last, keys, shapes = [], t["cols"], t["last"], t["keys"], t["shapes"]
        for _ in range(next(t["n"])):
            a, s = next(t["row"])
            d = []
            for f, name in shapes[s]:
                if f == "key":
                    d.append(name + ":" + keys[a])
                    continue
                w = next(cols[a, f])
                if w:
                    last[a, f] = w
                else:
                    w = last[a, f]
                d.append(name + ":" + w)
            rows.append("{" + ",".join(d) + "}")
        yield f'[{seq},{ts},"{k}",[{",".join(rows)}]]'.encode()


def _write_block(out, b: Block, codec):
    blobs, index = [], []
    for name, data in b.parts():
        c = codec.compress(data, asbytes=True) if data else b""
        index.append([name, len(data), len(c)])
        blobs.append(c)
    head = _dumps({"lines": b.n, "raw": b.raw, "sha256": b.sha.hexdigest(), "parts": index}).encode()
    out.write(LEN.pack(len(head)) + head)
    for c in blobs:
        out.write(c)


def blocks(path):
    """(block facts, its parts) one after the other, then (the file's facts, None)."""
    import pyarrow as pa
    with open(path, "rb") as f:
        if f.read(len(MAGIC)) != MAGIC:
            raise ValueError("Not a Stockway pack")
        while True:
            n = f.read(LEN.size)
            if len(n) != LEN.size:
                raise ValueError("Pack cut off")
            info = json.loads(f.read(LEN.unpack(n)[0]))
            if "parts" not in info:
                yield info, None
                return
            parts = {}
            for name, raw, size in info["parts"]:
                if not (0 <= raw <= MAX_PART and 0 <= size <= MAX_PART):
                    raise ValueError("Invalid pack")
                blob = f.read(size)
                if len(blob) != size:
                    raise ValueError("Pack cut off")
                parts[name] = pa.decompress(blob, decompressed_size=raw, codec="zstd", asbytes=True) if raw else b""
            yield info, parts


def lines(path):
    """Every recorded line of a pack, checked block by block against its checksum."""
    total = hashlib.sha256()
    n = 0
    for info, parts in blocks(path):
        if parts is None:
            if n != info["lines"] or total.hexdigest() != info["lines_sha256"]:
                raise ValueError("Pack checksum failed")
            return
        h = hashlib.sha256()
        for line in _rebuild(parts):
            h.update(line + b"\n")
            total.update(line + b"\n")
            n += 1
            yield line
        if h.hexdigest() != info["sha256"]:
            raise ValueError("Pack checksum failed")


def facts(path) -> dict:
    """The file's own facts (its last block), without unpacking anything."""
    with open(path, "rb") as f:
        if f.read(len(MAGIC)) != MAGIC:
            raise ValueError("Not a Stockway pack")
        while True:
            info = json.loads(f.read(LEN.unpack(f.read(LEN.size))[0]))
            if "parts" not in info:
                return info
            f.seek(sum(p[2] for p in info["parts"]), os.SEEK_CUR)


def pack(src, dest=None, cut=False, level=None, block_mb=None) -> dict:
    """Pack a finished .swz, read the pack back from the disk, compare every line, only then give it its name."""
    import pyarrow as pa
    from live.tape import digest
    c = cfg()
    src = Path(src)
    dest = Path(dest) if dest else src.with_suffix(SUFFIX)
    tmp = dest.with_suffix(".packing")
    codec = pa.Codec("zstd", compression_level=int(level or c["level"]))
    limit = int((block_mb or c["block_mb"]) * 1e6)
    total, n, raw, b = hashlib.sha256(), 0, 0, Block()
    first = scan = None                                  # when it starts, and its last scan (lab/tapeparts.py asks)
    source = digest(src)
    try:
        with tmp.open("wb") as out:
            out.write(MAGIC)
            for line in raw_lines(src, cut):
                b.add(line)
                total.update(line + b"\n")
                if first is None or b',"scan",' in line[:64]:
                    at = json.loads(line)[1]
                    first, scan = at if first is None else first, at if b',"scan",' in line[:64] else scan
                if b.raw >= limit:
                    _write_block(out, b, codec)
                    n, raw, b = n + b.n, raw + b.raw, Block()
            if b.n:
                _write_block(out, b, codec)
                n, raw = n + b.n, raw + b.raw
            end = {"lines": n, "raw": raw, "lines_sha256": total.hexdigest(), "source": src.name,
                   "source_sha256": source, "source_bytes": src.stat().st_size, "cut": bool(cut), "first": first, "last_scan": scan}
            head = _dumps(end).encode()
            out.write(LEN.pack(len(head)) + head)
            out.flush()
            os.fsync(out.fileno())
        back = hashlib.sha256()
        m = 0
        for line in lines(tmp):
            back.update(line + b"\n")
            m += 1
        if m != n or back.hexdigest() != total.hexdigest() or digest(src) != source:
            raise ValueError("The pack is not the recording")
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dict(end, packed_bytes=dest.stat().st_size, sha256=digest(dest))
