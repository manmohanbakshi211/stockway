"""3.46: the app stays loopback-only and its secret files stay owner-only."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_server_bound_to_loopback():
    """The web app serves on 127.0.0.1 only; the phone-tunnel is the sanctioned alternative, not a bind address."""
    app_py = (ROOT / "app.py").read_text()
    assert 'HOST, PORT = "127.0.0.1", 8765' in app_py
    for f in [ROOT / "webapp" / "server.py", ROOT / "webapp" / "live_api.py"]:
        assert re.search(r"\b0\.0\.0\.0\b|\b'::'\b", f.read_text(errors="ignore")) is None, \
            f"{f.name} must never bind to a non-loopback address"


def test_secret_files_are_owner_only():
    """Secret-bearing files that exist must not be world/group readable."""
    candidates = [
        ROOT / "user_settings.json",
        ROOT / "data" / "upstox_token.json",
        ROOT / "data" / "kite_token.json",
    ]
    for p in candidates:
        if not p.exists():
            continue
        import stat
        bits = stat.S_IMODE(p.stat().st_mode)
        assert not (bits & 0o077), f"{p.name} is readable by group/other: {oct(bits)}"


def test_secret_files_are_gitignored():
    gi = (ROOT / ".gitignore").read_text()
    for name in ["user_settings.json", "data/upstox_token.json", "data/kite_token.json",
                 "data/dhan_*.json", "data/*.db", "data/live.db*", "data/bench.db*"]:
        assert name in gi or "data/*" in gi, f"{name} not covered by .gitignore"


def test_secret_writers_chmod_600():
    """Both places that write secret material must chmod the file owner-only (idempotent: fixes old files too)."""
    cfg = (ROOT / "radar" / "config.py").read_text()
    upstox = (ROOT / "live" / "upstox.py").read_text()
    assert "_write_private(USER_SETTINGS" in cfg and "p.chmod(0o600)" in cfg, "save_user_settings must lock down user_settings.json"
    assert "self.path.chmod(0o600)" in upstox, "TokenStore.save must lock down the token JSON"
    # 3.75: and neither file gets a secret any more (radar/vault.py: the Keychain)
    assert "vault.set_secret" in cfg and "vault.set_secret(self.secret" in upstox


def test_no_plaintext_secrets_committed():
    """Anything that looks like a real API key / token must not exist in tracked source."""
    SECRETISH = re.compile(r"(?i)\b(sk_live_[a-z0-9]{8,}|sk_test_[a-z0-9]{8,}|AIza[0-9A-Za-z\-_]{30,}|"
                           r"1[a-z0-9]{8,}\.[a-z0-9]{40,}\.[a-z0-9]{40,}|Bearer\s+[a-z0-9]{20,})")
    bad = []
    for f in ROOT.rglob("*.py"):
        if any(part in {"data", "webapp", ".git"} for part in f.parts[-1:]):
            continue
        for i, line in enumerate(f.read_text(errors="ignore").splitlines(), 1):
            if SECRETISH.search(line):
                bad.append(f"{f.name}:{i}: {line.strip()[:60]}")
    assert not bad, "Secret-looking material in tracked code:\n" + "\n".join(bad)
