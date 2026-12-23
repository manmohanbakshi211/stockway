"""Where Stockway keeps its secrets: the macOS Keychain (keyring service "banknifty_radar"), else an environment
variable RADAR_<NAME>. Never a file in this folder, never a log line, never a page.

Mandeep, 15 Dec 2026: the folder will also be opened by another AI session, so no credential may be readable or
usable from it. Rules for this module and its callers:
  - get_secret(name) for something the app cannot work without: it raises SecretMissing with the exact command to
    set it. find_secret(name) for an optional feature (Kite, Telegram, AI): None when it is not set.
  - set_secret / delete_secret are how the app's own login and token flows save (Upstox, Kite, Dhan): to the Keychain.
  - No function here prints, logs or returns a value to anything but its caller; status() and where() give names
    and places only (tools/check_secrets.py).
  - The settings file keeps only settings: radar/config.py fills the secret settings from here (CONFIG_KEYS).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

SERVICE = "banknifty_radar"

# every secret the app knows: name -> (what it is, needed for the app to run?)
NAMES = {
    "upstox_api_key": ("Upstox API key (live data login)", True),
    "upstox_api_secret": ("Upstox API secret", True),
    "upstox_access_token": ("Upstox access token (made by the daily login in the app)", False),
    "kite_api_key": ("Kite Connect API key (backup feed)", False),
    "kite_api_secret": ("Kite Connect API secret", False),
    "kite_access_token": ("Kite access token (made by the daily login in the app)", False),
    "dhan_client_id": ("Dhan client ID", True),
    "dhan_access_token": ("Dhan access token (pasted, renewed or made by TOTP login)", True),
    "dhan_api_key": ("Dhan API key (API-key login)", False),
    "dhan_api_secret": ("Dhan API secret (API-key login)", False),
    "dhan_pin": ("Dhan login PIN (TOTP auto-login)", False),
    "dhan_totp_secret": ("Dhan TOTP key (TOTP auto-login)", False),
    "telegram_bot_token": ("Telegram bot token (alerts on your phone)", False),
    "telegram_chat_id": ("Telegram chat ID", False),
    "ai_api_key": ("AI provider API key (Claude / Gemini)", False),
    "b2_key_id": ("Backblaze B2 key ID, for the one private bucket (3.96)", False),
    "b2_app_key": ("Backblaze B2 application key, for the one private bucket (3.96)", False),
    "tape_box_key": ("The key that locks the tick recording before it leaves this Mac (3.96)", False),
}

# settings (dotted names in config.yaml / user_settings.json) that are secrets: filled from here, never saved to a file
CONFIG_KEYS = {
    "live.upstox_api_key": "upstox_api_key",
    "live.upstox_api_secret": "upstox_api_secret",
    "live.kite_api_key": "kite_api_key",
    "live.kite_api_secret": "kite_api_secret",
    "lab.dhan_client_id": "dhan_client_id",
    "lab.dhan_token": "dhan_access_token",
    "lab.dhan_api_key": "dhan_api_key",
    "lab.dhan_api_secret": "dhan_api_secret",
    "telegram.bot_token": "telegram_bot_token",
    "telegram.chat_id": "telegram_chat_id",
    "ai.api_key": "ai_api_key",
}

# before 3.75 the Dhan auto-login kept its PIN and key under its own Keychain service: still read, so nothing breaks
LEGACY = {"dhan_pin": ("Stockway Dhan auto-login", "pin"),
          "dhan_totp_secret": ("Stockway Dhan auto-login", "totp_secret")}

TTL_S = 300                     # a value read from the Keychain is kept in memory this long (load_config runs often)


class SecretMissing(KeyError):
    """A secret the caller needs is not set. The message says how to set it (without any value)."""

    def __str__(self):
        return self.args[0] if self.args else "secret missing"


class VaultError(RuntimeError):
    """The Keychain could not be used to save a secret (no keyring backend on this computer)."""


def set_command(name: str) -> str:
    return f"keyring set {SERVICE} {name}"


def env_name(name: str) -> str:
    return "RADAR_" + name.upper()


# ----------------------------------------------------------------- the keyring backend
_backend = None                 # tests put an in-memory keyring here (tests/conftest.py); None = the real keyring
_real = None
_cache: dict = {}               # name -> (value or None, read at)
_lock = threading.Lock()


class MemoryKeyring:
    """An in-memory keyring with keyring's three calls: for tests and dry runs, never touches the Keychain."""

    def __init__(self):
        self.d: dict = {}

    def get_password(self, service, user):
        return self.d.get((service, user))

    def set_password(self, service, user, value):
        self.d[(service, user)] = value

    def delete_password(self, service, user):
        if (service, user) not in self.d:
            raise KeyError(user)
        del self.d[(service, user)]


def _kr():
    """The keyring to use, or None when this computer has no usable one (then only RADAR_* env vars are read)."""
    global _real
    if _backend is not None:
        return _backend
    if _real is None:
        try:
            import keyring
            from keyring.backends import fail
            k = keyring.get_keyring()
            _real = False if isinstance(k, fail.Keyring) else keyring
        except Exception:
            _real = False
    return _real or None


def _check(name: str):
    if name not in NAMES:
        raise KeyError(f"unknown secret name '{name}' (known: {', '.join(sorted(NAMES))})")


def _read(name: str) -> tuple:
    """(value or None, where) straight from the sources, no memory."""
    kr = _kr()
    if kr is not None:
        try:
            v = kr.get_password(SERVICE, name)
            if v:
                return v, "keychain"
        except Exception:
            pass
        if name in LEGACY:
            try:
                v = kr.get_password(*LEGACY[name])
                if v:
                    return v, "keychain (old Dhan auto-login entry)"
            except Exception:
                pass
    v = os.environ.get(env_name(name))
    if v:
        return v, f"env {env_name(name)}"
    return None, None


# ----------------------------------------------------------------- the API
def find_secret(name: str) -> str | None:
    """The secret, or None when it is not set (for optional features). Kept in memory for TTL_S."""
    _check(name)
    now = time.time()
    with _lock:
        hit = _cache.get(name)
        if hit and now - hit[1] < TTL_S:
            return hit[0]
    v, _ = _read(name)
    with _lock:
        _cache[name] = (v, now)
    return v


def get_secret(name: str) -> str:
    """The secret; raises SecretMissing with the command that sets it when it is not set."""
    v = find_secret(name)
    if not v:
        what = NAMES[name][0]
        raise SecretMissing(f"Secret '{name}' ({what}) is not set. Set it in Terminal with:  {set_command(name)}  "
                            f"(it asks for the value; or set the environment variable {env_name(name)}).")
    return v


def set_secret(name: str, value: str) -> str:
    """Save to the Keychain (an empty value deletes). Returns where it went. Never writes a file."""
    _check(name)
    value = "" if value is None else str(value).strip()
    if not value:
        delete_secret(name)
        return "deleted"
    kr = _kr()
    if kr is None:
        raise VaultError(f"No keychain on this computer to keep '{name}' in. On the Mac: install the app's requirements "
                         f"(keyring), or set the environment variable {env_name(name)}.")
    kr.set_password(SERVICE, name, value)
    with _lock:
        _cache[name] = (value, time.time())
    return "keychain"


def delete_secret(name: str, legacy: bool = True):
    """Remove it from the Keychain (and the old Dhan entry). An env var, if any, stays: that is yours to unset."""
    _check(name)
    kr = _kr()
    if kr is not None:
        for svc, user in [(SERVICE, name)] + ([LEGACY[name]] if legacy and name in LEGACY else []):
            try:
                kr.delete_password(svc, user)
            except Exception:
                pass
    with _lock:
        _cache.pop(name, None)


def where(name: str) -> str | None:
    """Where the secret is set ("keychain", "env RADAR_...") or None. Never the value."""
    _check(name)
    return _read(name)[1]


def forget_cached():
    """Drop the in-memory copies (after `keyring set` in Terminal while the app runs, or in tests)."""
    with _lock:
        _cache.clear()


def keychain_ok() -> bool:
    return _kr() is not None


# ----------------------------------------------------------------- secrets still sitting in files (names only)
def file_leftovers(root: Path) -> list:
    """[(file, key)] for every secret still in a file of this folder: the settings file, the token files, the old
    Dhan auto-login file. Names only."""
    root = Path(root)
    out = []
    us = root / "user_settings.json"
    try:
        s = json.loads(us.read_text()) if us.exists() else {}
    except Exception:
        s = {}
    for k in CONFIG_KEYS:
        if s.get(k) not in (None, ""):
            out.append(("user_settings.json", k))
    for f in ("data/upstox_token.json", "data/kite_token.json"):
        try:
            if json.loads((root / f).read_text()).get("access_token"):
                out.append((f, "access_token"))
        except Exception:
            pass
    try:
        j = json.loads((root / "data" / ".dhan_auto").read_text())
        if j.get("pin") or j.get("secret"):
            out.append(("data/.dhan_auto", "pin / TOTP key"))
    except Exception:
        pass
    return out


# ----------------------------------------------------------------- the one-time move (tools/migrate_secrets.py)
_TG_TOKEN = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{30,}$")
_TG_CHAT = re.compile(r"^(-?\d{5,16}|@[A-Za-z][A-Za-z0-9_]{4,31})$")      # a number, or @channelname


def _private_write(p: Path, text: str):
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    os.chmod(tmp, 0o600)
    tmp.replace(p)


def migrate(root: Path, dry: bool = False) -> list:
    """Move every secret out of the files into the Keychain. Each value is saved, read back and compared before it is
    taken out of its file; a value that fails stays where it was. Values that are not real secrets (a copy of the
    Upstox key typed into the Kite or Telegram fields, a "bot token" that is not one) are taken out of the file but not
    saved. Returns report lines with names only."""
    root = Path(root)
    rep = []
    if _kr() is None:
        return ["STOP: no keychain available here, nothing was moved. Run this on the Mac with the app's Python "
                "(.venv/bin/python tools/migrate_secrets.py)."]

    def move(name, value):
        if dry:
            return True
        set_secret(name, value)
        back, _ = _read(name)
        if back != value:
            raise VaultError(f"{name}: the Keychain gave back something else")
        return True

    us = root / "user_settings.json"
    if us.exists():
        s = json.loads(us.read_text())
        up_key, up_sec = str(s.get("live.upstox_api_key") or ""), str(s.get("live.upstox_api_secret") or "")
        changed = False
        for k, name in CONFIG_KEYS.items():
            v = s.get(k)
            if v in (None, ""):
                continue
            v = str(v).strip()
            junk = None
            if name == "kite_api_key" and v == up_key:
                junk = "a copy of the Upstox API key, not a Kite key"
            elif name == "kite_api_secret" and v == up_sec:
                junk = "a copy of the Upstox API secret, not a Kite secret"
            elif name == "telegram_bot_token" and not _TG_TOKEN.match(v):
                junk = "not a Telegram bot token (wrong shape)"
            elif name == "telegram_chat_id" and not _TG_CHAT.match(v):
                junk = "not a Telegram chat ID (wrong shape)"
            if junk:
                rep.append(f"removed from user_settings.json, NOT saved: {k} ({junk})")
            else:
                try:
                    move(name, v)
                    rep.append(f"moved to Keychain: {name}  (was {k} in user_settings.json)")
                except Exception as e:
                    rep.append(f"FAILED, left in the file: {k} ({type(e).__name__})")
                    continue
            s.pop(k, None)
            changed = True
        if changed and not dry:
            _private_write(us, json.dumps(s, indent=2))
    for f, name in (("data/upstox_token.json", "upstox_access_token"), ("data/kite_token.json", "kite_access_token")):
        p = root / f
        try:
            rec = json.loads(p.read_text())
        except Exception:
            continue
        tok = rec.get("access_token")
        if not tok:
            continue
        try:
            move(name, tok)
        except Exception as e:
            rep.append(f"FAILED, left in the file: {f} access_token ({type(e).__name__})")
            continue
        rec.pop("access_token", None)
        rec["token_in"] = "keychain"
        if not dry:
            _private_write(p, json.dumps(rec))
        rep.append(f"moved to Keychain: {name}  (was in {f}; the file keeps only its date and expiry)")
    kr = _kr()
    for name, (svc, user) in LEGACY.items():
        try:
            if kr.get_password(SERVICE, name):
                continue
            v = kr.get_password(svc, user)
        except Exception:
            v = None
        if v:
            try:
                move(name, v)
                rep.append(f"copied to Keychain: {name}  (from the old \"{svc}\" entry, which stays until you delete it)")
            except Exception as e:
                rep.append(f"FAILED: {name} from the old Dhan entry ({type(e).__name__}); the app still reads the old entry")
    old = root / "data" / ".dhan_auto"
    try:
        j = json.loads(old.read_text())
    except Exception:
        j = {}
    if j.get("pin") and j.get("secret"):
        try:
            move("dhan_pin", str(j["pin"]))
            move("dhan_totp_secret", str(j["secret"]))
            if not dry:
                _private_write(old, "{}")
            rep.append("moved to Keychain: dhan_pin, dhan_totp_secret  (data/.dhan_auto now holds nothing)")
        except Exception as e:
            rep.append(f"FAILED, left in the file: data/.dhan_auto ({type(e).__name__})")
    if not rep:
        rep.append("nothing to move: no secret is left in a file")
    if dry:
        rep = [r.replace("moved to Keychain", "would move to Keychain").replace("copied to Keychain", "would copy to Keychain")
               .replace("removed from user_settings.json, NOT saved", "would remove from user_settings.json, NOT save")
               for r in rep]
    forget_cached()
    return rep
