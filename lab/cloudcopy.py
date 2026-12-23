"""3.96: a second copy of each packed tick recording in Mandeep's own private Backblaze B2 bucket.

Mandeep, 23 Dec 2026: "what if we use Backblaze B2 from starting as it's not that much cost" / "okay go with it".

- Everything is encrypted on this Mac first (AES-256-GCM, `cryptography`), with a key made here and kept only in the Mac's
  Keychain and on the paper Mandeep keeps. Backblaze, or anyone who gets into that account, sees unreadable pieces.
- Only the market recording goes: the packed ticks and answers, that day's recorded candles / chains / lists and that
  morning's model files (SUPPORT). Never live.db, a setting, a token or a log.
- A piece counts as uploaded when Backblaze returns the checksum of exactly what was sent; the day counts when its
  contents list, sent last, is there too. Interrupted: the next run goes on with the missing pieces.
- This code never deletes, hides or overwrites anything in the bucket (there is no such call here), uses a key that works
  for one bucket only, and stops at `max_gb`.
- `restore` brings a day back, decrypts it and checks every file against its checksum.
Off until the three secrets are in the Keychain (tools/cloud_setup.py, typed by Mandeep in Terminal).
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import io
import json
import os
import random
import re
import sys
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DIR = "cloud"                                        # data/cloud: which pieces are there; no secrets
STATE = "state.json"
AUTH = "https://api.backblazeb2.com/b2api/v2/b2_authorize_account"
HOSTS = (".backblazeb2.com", ".backblaze.com")
KEYS = ("b2_key_id", "b2_app_key", "tape_box_key")
MAGIC = b"SWBOX1\n"
SUPPORT = ("recordings/upstox_{day}_*.parquet", "depth/{day}.parquet", "inplay/{day}.json", "book/{day}.parquet",
           "instruments/NSE_{day}.json.gz", "dhan_technical/{day}.jsonl", "open_facts/upstox_{day}.json",
           "replay_lab/tick/{day}.json", "model_snapshots/{day}/*.joblib", "model_snapshots/{day}/*.json",
           "model_snapshots/{day}/lab/*.json")
NEVER = ("token", "secret", "settings", "login", "password", "live.db", "bench.db", "keyring")


class CloudError(RuntimeError):
    """What went wrong, in words fit for the System page (never a key or a token)."""


def cfg() -> dict:
    return json.loads((ROOT / "rules" / "tape_cloud.json").read_text())["cloud"]


def ready() -> bool:
    from radar import vault
    return all(vault.find_secret(k) for k in KEYS)


# ------------------------------------------------------------------ the box
def new_key() -> str:
    """A new 256-bit key as text for the Keychain and for the paper: 4-character groups, no look-alike letters."""
    raw = base64.b32encode(os.urandom(32)).decode().rstrip("=")
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def key_bytes(text: str) -> bytes:
    s = re.sub(r"[\s-]", "", str(text)).upper()
    try:
        b = base64.b32decode(s + "=" * (-len(s) % 8))
    except Exception:
        b = b""
    if len(b) != 32:
        raise CloudError("The box key is not complete (52 letters and digits)")
    return b


def key_id(key: bytes) -> str:
    """Says which key locked a day, without saying anything about the key."""
    return hashlib.sha256(b"stockway box key id" + key).hexdigest()[:12]


def lock(key: bytes, name: str, data: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, name.encode())


def unlock(key: bytes, name: str, box: bytes) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not box.startswith(MAGIC):
        raise CloudError(f"{name} is not a Stockway box")
    n = len(MAGIC)
    try:
        return AESGCM(key).decrypt(box[n:n + 12], box[n + 12:], name.encode())
    except InvalidTag:
        raise CloudError(f"{name}: wrong key, or the piece was changed") from None


# ------------------------------------------------------------------ Backblaze
class B2:
    """The few calls this needs: sign in, look at the bucket, list, upload, download. No delete, no hide."""

    def __init__(self, key: str, secret: str, http=None, sleep=time.sleep):
        import requests
        self._key, self._secret = key, secret
        self.http, self.sleep = http or requests.Session(), sleep
        self.api = self.token = self.down = self.account = self.bucket = self.bucket_name = None
        self.can: list = []
        self._slot = None

    def _host(self, url: str) -> str:
        p = urllib.parse.urlparse(url or "")
        if p.scheme != "https" or not (p.hostname or "").endswith(HOSTS):
            raise CloudError("Backblaze answered with an address that is not its own")
        return url.rstrip("/")

    def _send(self, method, url, tries=6, **kw):
        """Busy or a broken line: wait and try again. A refusal is an error with Backblaze's own short code."""
        wait = 1.0
        for n in range(tries):
            try:
                r = self.http.request(method, url, timeout=(20, 300), allow_redirects=False, **kw)
            except Exception as e:
                r, why = None, type(e).__name__
            if r is not None:
                if r.status_code == 200:
                    return r
                try:
                    why = str(r.json().get("code") or r.status_code)[:60]
                except Exception:
                    why = str(r.status_code)
                if r.status_code not in (408, 429) and r.status_code < 500:
                    raise CloudError(f"Backblaze said no: {why}")
            if n + 1 < tries:
                self.sleep(wait + random.random())
                wait = min(60.0, wait * 2)
        raise CloudError(f"Backblaze not reachable ({why})")

    def sign_in(self):
        basic = base64.b64encode(f"{self._key}:{self._secret}".encode()).decode()
        j = self._send("GET", AUTH, headers={"Authorization": "Basic " + basic}).json()
        a = j.get("allowed") or {}
        self.api, self.down = self._host(j["apiUrl"]), self._host(j["downloadUrl"])
        self.token, self.account, self.can = j["authorizationToken"], j["accountId"], list(a.get("capabilities") or [])
        self.bucket, self.bucket_name = a.get("bucketId"), a.get("bucketName")
        if not self.bucket or not self.bucket_name:
            raise CloudError("This key opens the whole account. Make one for the single bucket only")
        if "writeFiles" not in self.can:
            raise CloudError("This key cannot upload")
        return self

    def _call(self, name, body):
        for again in (True, False):
            try:
                return self._send("POST", f"{self.api}/b2api/v2/{name}", headers={"Authorization": self.token}, json=body).json()
            except CloudError as e:
                if not again or "auth_token" not in str(e):
                    raise
                self.sign_in()                       # a sign-in lasts 24 hours

    def private(self) -> bool:
        """The bucket must not be public. A key that may not look at the bucket is refused."""
        if "listBuckets" not in self.can:
            raise CloudError("This key may not look at its bucket (listBuckets), so it cannot be checked that it is private")
        rows = self._call("b2_list_buckets", {"accountId": self.account, "bucketId": self.bucket}).get("buckets") or []
        return len(rows) == 1 and rows[0].get("bucketType") == "allPrivate"

    def upload(self, name: str, data: bytes) -> dict:
        sha = hashlib.sha1(data).hexdigest()         # Backblaze's own checksum; the contents carry SHA-256
        why, wait = "", 1.0
        for n in range(6):
            slot = self._slot or self._call("b2_get_upload_url", {"bucketId": self.bucket})
            self._slot = None
            try:
                # 3.97: as a file, so it goes out in small blocks. Given as one piece, all of it had to leave within the 20 s that are
                # meant for one step: on 23 Dec 2026 no 64 MB piece did on Mandeep's line ("ConnectionError", six times).
                r = self._send("POST", self._host(slot["uploadUrl"]), tries=1, data=io.BytesIO(data), headers={
                    "Authorization": slot["authorizationToken"], "X-Bz-File-Name": urllib.parse.quote(name),
                    "Content-Type": "application/octet-stream", "Content-Length": str(len(data)), "X-Bz-Content-Sha1": sha}).json()
            except CloudError as e:                  # any trouble with an upload address: take a new one
                why = str(e)
                if "cap_exceeded" in why:
                    raise CloudError("Backblaze: the spending or storage cap set there is reached") from None
                self.sleep(wait + random.random())
                wait = min(60.0, wait * 2)
                continue
            if r.get("contentSha1") != sha or int(r.get("contentLength") or -1) != len(data) or r.get("fileName") != name:
                why = "the stored piece is not what was sent"
                continue
            self._slot = slot
            return {"id": r["fileId"], "sha1": sha, "bytes": len(data)}
        raise CloudError(f"Upload failed: {why}")

    def listing(self, prefix: str) -> dict:
        out, start = {}, None
        while True:
            j = self._call("b2_list_file_names", {"bucketId": self.bucket, "prefix": prefix, "maxFileCount": 1000,
                                                  "startFileName": start})
            for f in j.get("files") or []:
                out[f["fileName"]] = {"bytes": f.get("contentLength"), "sha1": f.get("contentSha1")}
            start = j.get("nextFileName")
            if not start:
                return out

    def download(self, name: str) -> bytes:
        url = f"{self.down}/file/{urllib.parse.quote(self.bucket_name)}/{urllib.parse.quote(name)}"
        r = self._send("GET", url, headers={"Authorization": self.token})
        if hashlib.sha1(r.content).hexdigest() != r.headers.get("x-bz-content-sha1"):
            raise CloudError(f"{name} arrived damaged")
        return r.content


def connect() -> tuple:
    from radar import vault
    if not ready():
        raise CloudError("Not set up yet (tools/cloud_setup.py)")
    b2 = B2(vault.get_secret("b2_key_id"), vault.get_secret("b2_app_key")).sign_in()
    if not b2.private():
        raise CloudError("The bucket is public. Set it to Private in Backblaze first")
    return b2, key_bytes(vault.get_secret("tape_box_key"))


# ------------------------------------------------------------------ one day
def unpacked(day_dir) -> list:
    """The day's recordings that have no checked pack yet."""
    return [f for f in Path(day_dir).glob("[0-9]*/*.swz") if not f.with_suffix(".swp").is_file()]


def files_of(data_dir, day: str) -> list:
    """What goes up for a day: [(name inside data/, path)]. The recording itself must be packed already."""
    from live import tape
    root = Path(data_dir).resolve()
    out = []
    folder = root / tape.ACTIVE / day
    if folder.is_dir() and unpacked(folder):
        raise CloudError(f"{day} is not packed yet")
    for p in sorted(folder.glob("[0-9]*")) if folder.is_dir() else []:
        if not p.is_dir() or p.is_symlink():
            continue
        out += [f for f in sorted(p.iterdir()) if f.suffix in (".swp", ".json")]
    if not out:
        return []
    for pat in SUPPORT:
        out += sorted(root.glob(pat.format(day=day)))
    good = []
    for f in out:
        rel = f.relative_to(root).as_posix() if f.is_absolute() else f.as_posix()
        if f.is_symlink() or not f.is_file() or not f.resolve().is_relative_to(root) or any(w in rel.lower() for w in NEVER):
            continue
        good.append((rel, f))
    return good


def _state(data_dir, name: str) -> Path:
    return Path(data_dir) / DIR / name


def load(data_dir, name: str) -> dict:
    try:
        return json.loads(_state(data_dir, name).read_text())
    except (OSError, ValueError):
        return {}


def save(data_dir, name: str, value: dict):
    from live.tape import write_json
    write_json(_state(data_dir, name), value)


def used(data_dir) -> int:
    return sum(sum(p["bytes"] for p in (load(data_dir, f.name).get("pieces") or {}).values())
               for f in (Path(data_dir) / DIR).glob("????-??-??.json"))


def upload_day(data_dir, day: str, b2, key: bytes, c: dict | None = None, log=print, should_stop=lambda: False) -> dict | None:
    """Encrypt and upload one packed day. Goes on where an earlier try stopped. None when it was stopped."""
    from live.tape import digest
    c = c or cfg()
    files = files_of(data_dir, day)
    if not files:
        raise CloudError(f"Nothing recorded for {day}")
    st = load(data_dir, day + ".json")
    if st.get("key") not in (None, key_id(key)) or st.get("bucket") not in (None, b2.bucket):
        st = {}                                      # another key or bucket: this day starts again there, the old one stays
    if st.get("done"):
        return st
    size = int(c["piece_mb"] * 1e6)
    pieces = (st.get("pieces") or {}) if st.get("piece_bytes") == size else {}      # 3.97: other cuts have the same names
    st = {"day": day, "key": key_id(key), "bucket": b2.bucket, "piece_bytes": size, "pieces": pieces}
    left = c["max_gb"] * 1e9 - used(data_dir)
    index, sent, t0 = [], 0, time.time()
    total, said = sum(p.stat().st_size for _, p in files), t0
    there = sum(p["bytes"] for p in pieces.values())
    for rel, path in files:
        sha, n = digest(path), path.stat().st_size
        names = []
        with path.open("rb") as f:
            for k in range(max(1, -(-n // size))):
                data = f.read(size)
                name = f"tape/{day}/{sha[:16]}/{k + 1:05d}.box"      # the content's own name: a changed file gets a new one
                names.append(name)
                if name in pieces:
                    continue
                if should_stop():
                    save(data_dir, day + ".json", st)
                    return None
                box = lock(key, name, data)
                if sent + len(box) > left:
                    save(data_dir, day + ".json", st)
                    raise CloudError(f"The app's own limit of {c['max_gb']} GB is reached (rules/tape_cloud.json)")
                pieces[name] = b2.upload(name, box)
                sent += len(box)
                save(data_dir, day + ".json", st)
                if time.time() - said >= 300:            # 3.97: a day can take hours on a slow line: say how far it is
                    said = time.time()
                    log(f"Cloud copy {day}: {(there + sent) / 1e9:.2f} of {total / 1e9:.2f} GB is there, "
                        f"{sent * 8 / 1e6 / (said - t0):.1f} Mbit/s")
        if digest(path) != sha:
            raise CloudError(f"{rel} changed during the upload")
        index.append({"file": rel, "bytes": n, "sha256": sha, "pieces": names})
    name = f"tape/{day}/contents.box"
    body = json.dumps({"day": day, "made": time.time(), "files": index}, separators=(",", ":")).encode()
    contents = b2.upload(name, lock(key, name, body))
    if "listFiles" in b2.can:                        # ask Backblaze what it holds, instead of believing our own list
        there = b2.listing(f"tape/{day}/")
        for x in {n for f in index for n in f["pieces"]} | {name}:
            want = contents if x == name else pieces[x]
            if there.get(x) != {"bytes": want["bytes"], "sha1": want["sha1"]}:
                pieces.pop(x, None)
                save(data_dir, day + ".json", st)
                raise CloudError(f"{day}: a piece is missing or different in the bucket, it goes up again next time")
    st.update(done=time.time(), contents=contents, files=len(index), raw_bytes=sum(f["bytes"] for f in index),
              packs={f["file"]: f["sha256"] for f in index if f["file"].endswith(".swp")}, checked="listFiles" in b2.can)
    save(data_dir, day + ".json", st)
    log(f"Cloud copy {day}: {len(index)} files, {sent / 1e9:.2f} GB sent in {(time.time() - t0) / 60:.0f} min")
    return st


def restore(day: str, dest, b2, key: bytes, log=print) -> int:
    """A day back from the bucket into an empty folder, decrypted, every file checked."""
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise CloudError("Give an empty folder")
    name = f"tape/{day}/contents.box"
    index = json.loads(unlock(key, name, b2.download(name)))
    for f in index["files"]:
        rel = Path(f["file"])
        if rel.is_absolute() or ".." in rel.parts:
            raise CloudError("The contents list names a place outside the folder")
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256()
        with out.open("wb") as w:
            for piece in f["pieces"]:
                data = unlock(key, piece, b2.download(piece))
                h.update(data)
                w.write(data)
        if h.hexdigest() != f["sha256"]:
            raise CloudError(f"{f['file']} came back different")
        log(f"{f['file']}  {f['bytes'] / 1e6:.1f} MB")
    return len(index["files"])


# ------------------------------------------------------------------ the nightly step
def pack_days(data_dir, now: dt.datetime, log=print, should_stop=lambda: False) -> dict:
    """Pack every finished part of finished days. keep_raw_days: null keeps the unpacked .swz for good; a number removes it that
    many recorded days later, and only when its pack was read back and every line was right."""
    from lab import histwin, replaylab as RL, tapepack
    from live import tape
    c, done = tapepack.cfg(), {}
    root = Path(data_dir) / tape.ACTIVE
    if not c["on"] or not root.is_dir():
        return done
    today = now.date().isoformat()
    days = sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and re.fullmatch(r"\d{4}-\d\d-\d\d", p.name))
    keep = c["keep_raw_days"]
    old = set() if keep is None else {d.name for d in (days[:-int(keep)] if int(keep) else days)}
    for d in days:
        if d.name < histwin.since().isoformat() or d.name > today or (d.name == today and not RL._ready_today(data_dir, now, RL.cfg())):
            continue
        for f in sorted(d.glob("[0-9]*/*.swz")):
            if should_stop():
                return done
            if f.is_symlink():
                continue
            man = f.parent / "manifest.json"
            known = (json.loads(man.read_text()).get("sha256") or {}).get(f.name) if man.is_file() else None
            swp = f.with_suffix(tapepack.SUFFIX)
            try:
                r = tapepack.facts(swp) if swp.is_file() else None
                if r is None:
                    t0 = time.time()
                    r = tapepack.pack(f, cut=known is None)
                    done.setdefault(d.name, []).append(f.name)
                    log(f"Packed {d.name} {f.name}: {r['source_bytes'] / 1e9:.2f} GB is now {r['packed_bytes'] / 1e9:.2f} GB, "
                        f"every line checked ({(time.time() - t0) / 60:.0f} min)")
                if known not in (None, r["source_sha256"]) or r["source_bytes"] != f.stat().st_size:
                    raise ValueError("the pack is of another recording")
                if d.name in old:
                    f.unlink()
            except Exception as e:
                log(f"Packing {d.name} {f.name} failed, the recording stays as it is ({type(e).__name__}: {e})")
    return done


def rotate(data_dir, c: dict, b2, today: str, log=print) -> list:
    """Old packs leave the Mac only when Backblaze, asked again now, holds every piece of that day."""
    from live import tape
    from live.tape import digest
    keep, gone = int(c["keep_local_days"]), []
    root = Path(data_dir) / tape.ACTIVE
    days = sorted(p.name for p in root.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d\d-\d\d", p.name)) if root.is_dir() else []
    if keep < 3 or "listFiles" not in b2.can:
        return gone
    for day in days[:-keep]:
        st = load(data_dir, day + ".json")
        if not st.get("done") or not st.get("packs") or st.get("bucket") != b2.bucket or day >= today:
            continue
        there = b2.listing(f"tape/{day}/")
        want = dict(st["pieces"], **{f"tape/{day}/contents.box": st["contents"]})
        if any(there.get(n) != {"bytes": p["bytes"], "sha1": p["sha1"]} for n, p in want.items()):
            log(f"Cloud copy {day}: not complete in the bucket, the Mac's copy stays")
            continue
        for rel, sha in st["packs"].items():
            f = Path(data_dir) / rel
            if f.is_file() and not f.is_symlink() and f.suffix == ".swp" and digest(f) == sha:
                f.unlink()
        gone.append(day)
        log(f"Cloud copy {day}: checked again in the bucket, the Mac's packed ticks of that day are removed")
    return gone


def run(data_dir, now: dt.datetime | None = None, log=print, should_stop=lambda: False) -> dict:
    """After the evening's replay: pack, then upload the days that are not there yet, oldest first."""
    from lab import histwin
    from live import tape
    now = now or dt.datetime.now(histwin.IST)
    c = cfg()
    out = {"at": time.time(), "packed": pack_days(data_dir, now, log, should_stop), "uploaded": [], "error": None}
    try:
        out["ready"] = bool(c["on"]) and ready()
        if out["ready"] and not should_stop():
            b2, key = connect()
            out["bucket"], out["can_delete"] = b2.bucket_name, "deleteFiles" in b2.can
            root = Path(data_dir) / tape.ACTIVE
            for d in sorted(p.name for p in root.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d\d-\d\d", p.name)) if root.is_dir() else []:
                if d < c["valid_from"] or load(data_dir, d + ".json").get("done") or unpacked(root / d) \
                        or not any((root / d).glob("[0-9]*/*.swp")):
                    continue
                if upload_day(data_dir, d, b2, key, c, log, should_stop) is None:
                    break
                out["uploaded"].append(d)
            out["removed"] = rotate(data_dir, c, b2, now.date().isoformat(), log)
    except CloudError as e:
        out["error"] = str(e)
        log(f"Cloud copy: {e}")
    except Exception as e:
        out["error"] = type(e).__name__
        log(f"Cloud copy failed ({type(e).__name__}). The recording on this Mac is untouched.")
    out["used_gb"] = round(used(data_dir) / 1e9, 2)
    save(data_dir, STATE, out)
    return out


def view(data_dir) -> dict:
    """The System page's card: names, numbers and the last error. Never a secret."""
    c = cfg()
    days = []
    for f in sorted((Path(data_dir) / DIR).glob("????-??-??.json"), reverse=True)[:30]:
        x = load(data_dir, f.name)
        days.append({"day": f.stem, "done": x.get("done"), "gb": round(sum(p["bytes"] for p in (x.get("pieces") or {}).values()) / 1e9, 2),
                     "checked": x.get("checked")})
    return {"on": bool(c["on"]), "ready": ready(), "last": load(data_dir, STATE), "days": days, "max_gb": c["max_gb"],
            "keep_local_days": c["keep_local_days"]}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Bring a day back from the bucket into an empty folder")
    ap.add_argument("restore", choices=["restore"])
    ap.add_argument("day")
    ap.add_argument("--to", required=True)
    a = ap.parse_args()
    try:
        box = connect()
        print(restore(a.day, a.to, *box), "files are back and checked")
    except CloudError as e:
        sys.exit(str(e))
