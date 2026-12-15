"""3.75 (Mandeep, 15 Dec 2026): no credential readable or usable from the app folder. Every secret lives in the
Keychain (radar/vault.py, service "banknifty_radar") or a RADAR_<NAME> env var; files keep settings only; nothing
prints a value. These tests use the in-memory keyring from tests/conftest.py: no Keychain, no broker, no Telegram."""
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from radar import vault

ROOT = Path(__file__).resolve().parents[1]
FAKE = {                                                     # fake values, shaped like the real ones
    "live.upstox_api_key": "0000aaaa-1111-2222-3333-444455556666",
    "live.upstox_api_secret": "zz9x8w7v6u",
    "live.kite_api_key": "0000aaaa-1111-2222-3333-444455556666",     # a copy of the Upstox key (autofill)
    "live.kite_api_secret": "zz9x8w7v6u",
    "lab.dhan_client_id": "1100000009",
    "lab.dhan_token": "eyJ0eXAiOiJKV1QifQ.eyJleHAiOjE3OTk5OTk5OTl9.c2lnbmF0dXJlLW5vdC1yZWFs",
    "telegram.bot_token": "pw12345678",                              # not a bot token
    "telegram.chat_id": "0000aaaa-1111-2222-3333-444455556666",
    "ai.api_key": "",
}


# ------------------------------------------------------------------ the vault itself
def test_get_find_set_delete():
    assert vault.find_secret("upstox_api_key") is None
    with pytest.raises(vault.SecretMissing) as e:
        vault.get_secret("upstox_api_key")
    assert "keyring set banknifty_radar upstox_api_key" in str(e.value) and "RADAR_UPSTOX_API_KEY" in str(e.value)
    assert vault.set_secret("upstox_api_key", "  abc-key  ") == "keychain"
    assert vault.get_secret("upstox_api_key") == "abc-key" and vault.where("upstox_api_key") == "keychain"
    vault.set_secret("upstox_api_key", "")                    # empty deletes
    assert vault.find_secret("upstox_api_key") is None
    with pytest.raises(KeyError):
        vault.find_secret("not_a_name")


def test_env_fallback_and_legacy_dhan_entry(monkeypatch):
    monkeypatch.setenv("RADAR_AI_API_KEY", "env-value-123")
    vault.forget_cached()
    assert vault.get_secret("ai_api_key") == "env-value-123" and vault.where("ai_api_key") == "env RADAR_AI_API_KEY"
    vault._backend.set_password("Stockway Dhan auto-login", "pin", "135790")
    assert vault.find_secret("dhan_pin") == "135790" and "old Dhan" in vault.where("dhan_pin")
    vault.delete_secret("dhan_pin")                           # removes the old entry too
    assert vault._backend.get_password("Stockway Dhan auto-login", "pin") is None


def test_no_keychain_means_no_saving_and_no_file(monkeypatch, tmp_path):
    monkeypatch.setattr(vault, "_backend", None)
    monkeypatch.setattr(vault, "_real", False)
    with pytest.raises(vault.VaultError):
        vault.set_secret("dhan_access_token", "x" * 40)
    assert vault.migrate(tmp_path)[0].startswith("STOP")


def test_vault_never_prints_or_logs():
    src = (ROOT / "radar" / "vault.py").read_text()
    assert "print(" not in src and "logging" not in src and "log(" not in src


# ------------------------------------------------------------------ settings: secrets never reach the file
@pytest.fixture
def settings_file(tmp_path, monkeypatch):
    from radar import config as C
    f = tmp_path / "user_settings.json"
    monkeypatch.setattr(C, "USER_SETTINGS", f)
    C._PARSED.clear()
    return f


def test_save_sends_secrets_to_vault_and_load_reads_them(settings_file):
    from radar import config as C
    C.save_user_settings({"lab.dhan_token": "eyJ.tok.en", "lab.dhan_client_id": "1100000009", "live.paper.lots": 2})
    saved = json.loads(settings_file.read_text())
    assert saved == {"live.paper.lots": 2}
    assert oct(settings_file.stat().st_mode)[-3:] == "600"
    assert vault.find_secret("dhan_access_token") == "eyJ.tok.en"
    cfg = C.load_config()
    assert cfg["lab"]["dhan_token"] == "eyJ.tok.en" and cfg["lab"]["dhan_client_id"] == "1100000009"
    C.save_user_settings({"lab.dhan_token": ""})              # clearing it in the app deletes it
    assert vault.find_secret("dhan_access_token") is None


def test_old_file_values_are_taken_out_on_next_save(settings_file):
    from radar import config as C
    settings_file.write_text(json.dumps({"telegram.bot_token": "123456789:" + "A" * 35, "live.paper.lots": 1}))
    C.save_user_settings({"telegram.bot_token": "123456789:" + "B" * 35})
    assert "telegram.bot_token" not in json.loads(settings_file.read_text())


def test_settings_page_masks_every_secret(settings_file):
    from radar import config as C
    from webapp import server
    C.save_user_settings({"live.upstox_api_key": FAKE["live.upstox_api_key"], "lab.dhan_client_id": "1100000009"})
    m = server.masked_settings()
    assert m["live.upstox_api_key"].startswith("••••") and m["lab.dhan_client_id"].startswith("••••")
    assert FAKE["live.upstox_api_key"] not in json.dumps(m) and "1100000009" not in json.dumps(m)
    assert C.SECRET_KEYS == set(vault.CONFIG_KEYS)


# ------------------------------------------------------------------ daily tokens
def test_upstox_token_in_keychain_file_has_dates_only(tmp_path):
    from live.upstox import TokenStore
    st = TokenStore(tmp_path / "upstox_token.json")
    st.save({"access_token": "eyJ.upstox.tok", "user_name": "M"})
    on_disk = json.loads((tmp_path / "upstox_token.json").read_text())
    assert "access_token" not in on_disk and on_disk["token_in"] == "keychain"
    assert oct((tmp_path / "upstox_token.json").stat().st_mode)[-3:] == "600"
    assert st.load()["access_token"] == "eyJ.upstox.tok"
    st.clear()
    assert st.load() is None and vault.find_secret("upstox_access_token") is None


def test_upstox_token_file_from_before_is_moved(tmp_path):
    from live.upstox import IST, TokenStore
    f = tmp_path / "upstox_token.json"
    exp = (dt.datetime.now(IST) + dt.timedelta(hours=3)).isoformat()
    f.write_text(json.dumps({"access_token": "eyJ.old.tok", "user": "M", "expires_at": exp}))
    assert TokenStore(f).load()["access_token"] == "eyJ.old.tok"
    assert "access_token" not in json.loads(f.read_text())
    assert vault.find_secret("upstox_access_token") == "eyJ.old.tok"


def test_expired_token_is_not_used(tmp_path):
    from live.upstox import IST, TokenStore
    f = tmp_path / "upstox_token.json"
    vault.set_secret("upstox_access_token", "eyJ.tok")
    f.write_text(json.dumps({"user": "M", "expires_at": (dt.datetime.now(IST) - dt.timedelta(minutes=1)).isoformat()}))
    assert TokenStore(f).load() is None


def test_kite_token_keeps_its_own_expiry(tmp_path):
    from live import kite as K
    st = K.KiteTokenStore(tmp_path / "kite_token.json")
    st.save({"access_token": "kite-tok-abc", "user_id": "AB1234"})
    rec = json.loads((tmp_path / "kite_token.json").read_text())
    assert "access_token" not in rec and dt.datetime.fromisoformat(rec["expires_at"]).hour == 6
    assert st.load()["access_token"] == "kite-tok-abc" and vault.find_secret("kite_access_token") == "kite-tok-abc"


def test_dhan_auto_login_uses_the_vault(tmp_path):
    from lab import dhan_auto
    dhan_auto.setup(tmp_path)
    assert dhan_auto.store("135790", "GEZDGNBVGY3TQOJQ") == "macOS Keychain"
    assert dhan_auto.load() == ("135790", "GEZDGNBVGY3TQOJQ")
    assert not (tmp_path / ".dhan_auto").exists()
    dhan_auto.clear()
    assert dhan_auto.load() is None


# ------------------------------------------------------------------ the one-time move and the checker
def _folder(tmp_path):
    from live.upstox import IST
    (tmp_path / "data").mkdir()
    (tmp_path / "user_settings.json").write_text(json.dumps({**FAKE, "live.paper.lots": 1}))
    exp = (dt.datetime.now(IST) + dt.timedelta(hours=3)).isoformat()
    (tmp_path / "data" / "upstox_token.json").write_text(json.dumps({"access_token": "eyJ.daily.tok", "expires_at": exp}))
    vault._backend.set_password("Stockway Dhan auto-login", "pin", "135790")
    vault._backend.set_password("Stockway Dhan auto-login", "totp_secret", "GEZDGNBVGY3TQOJQ")
    return tmp_path


def test_migrate_dry_run_changes_nothing(tmp_path):
    root = _folder(tmp_path)
    before = (root / "user_settings.json").read_text()
    rep = vault.migrate(root, dry=True)
    assert (root / "user_settings.json").read_text() == before
    assert vault._backend.get_password("banknifty_radar", "upstox_api_key") is None
    assert any(r.startswith("would move to Keychain: upstox_api_key") for r in rep)


def test_migrate_moves_real_ones_drops_copies_and_never_reports_a_value(tmp_path):
    root = _folder(tmp_path)
    rep = vault.migrate(root)
    text = "\n".join(rep)
    for v in list(FAKE.values()) + ["eyJ.daily.tok", "135790", "GEZDGNBVGY3TQOJQ"]:
        assert not v or v not in text, "a value reached the report"
    left = json.loads((root / "user_settings.json").read_text())
    assert left == {"ai.api_key": "", "live.paper.lots": 1}
    assert "access_token" not in json.loads((root / "data" / "upstox_token.json").read_text())
    kr = vault._backend
    assert kr.get_password("banknifty_radar", "upstox_api_key") == FAKE["live.upstox_api_key"]
    assert kr.get_password("banknifty_radar", "dhan_access_token") == FAKE["lab.dhan_token"]
    assert kr.get_password("banknifty_radar", "upstox_access_token") == "eyJ.daily.tok"
    assert kr.get_password("banknifty_radar", "dhan_pin") == "135790"
    for name in ("kite_api_key", "kite_api_secret", "telegram_bot_token", "telegram_chat_id"):
        assert kr.get_password("banknifty_radar", name) is None, name     # the autofill copies are not saved
    assert any("NOT saved: telegram.bot_token" in r for r in rep)
    assert vault.file_leftovers(root) == []
    assert vault.migrate(root)[-1].startswith("copied") or "nothing to move" in vault.migrate(root)[-1]


def test_file_leftovers_names_only(tmp_path):
    root = _folder(tmp_path)
    left = vault.file_leftovers(root)
    assert ("user_settings.json", "lab.dhan_token") in left and ("data/upstox_token.json", "access_token") in left
    assert all(v not in json.dumps(left) for v in FAKE.values() if v)


def test_check_secrets_prints_names_never_values():
    vault.set_secret("upstox_api_key", "VALUE-THAT-MUST-NOT-PRINT-123")
    sys.path.insert(0, str(ROOT / "tools"))
    import check_secrets
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        check_secrets.main()
    out = buf.getvalue()
    assert "VALUE-THAT-MUST-NOT-PRINT" not in out
    assert "OK       upstox_api_key" in out and "MISSING  upstox_api_secret" in out
    assert "keyring set banknifty_radar upstox_api_secret" in out


# ------------------------------------------------------------------ the folder's guards
def test_gitignore_covers_secret_files():
    gi = (ROOT / ".gitignore").read_text()
    for pat in (".env*", "*.session", "*.session-journal", "*token*.json", "*credential*", ".dhan_auto",
                ".claude/settings.local.json", "user_settings.json"):
        assert pat in gi, pat


def test_claude_md_security_section():
    md = (ROOT / "CLAUDE.md").read_text()
    assert "## Security" in md and "vault.get_secret" in md and "never read, print or hardcode" in md.lower()


def test_no_file_fallback_left():
    for f in ("lab/dhan_auto.py", "live/upstox.py", "live/kite.py", "radar/config.py"):
        src = (ROOT / f).read_text()
        assert 'json.dump({"pin"' not in src and '"access_token": body["access_token"]' not in src, f


def test_selfcheck_vault_entry():
    from live import selfcheck
    c = [x for x in selfcheck.static_checks() if x.get("id") == "vault_375"]
    assert c, "selfcheck vault_375 missing"
