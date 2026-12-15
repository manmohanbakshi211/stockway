"""One-time move of every secret out of this folder's files into the macOS Keychain (radar/vault.py, service
"banknifty_radar"). Prints names only, never a value.

What it moves: the secret settings in user_settings.json (Upstox / Kite / Dhan keys, the Dhan token, Telegram, AI key),
the daily tokens in data/upstox_token.json and data/kite_token.json, and the Dhan PIN / TOTP key (from the Keychain
entry used before 3.75, and from data/.dhan_auto if it exists). Each value is saved, read back and compared before it
is taken out of its file; one that fails stays where it was. Values that are not real secrets (a copy of the Upstox
key in the Kite or Telegram fields, a "bot token" of the wrong shape) are taken out of the file and not saved.

Stop the app first (so it doesn't write the settings file at the same moment), then on the Mac:
    .venv/bin/python tools/migrate_secrets.py --dry-run     # shows what it would do, changes nothing
    .venv/bin/python tools/migrate_secrets.py
    .venv/bin/python tools/check_secrets.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from radar import vault  # noqa: E402


def main(argv: list) -> int:
    dry = "--dry-run" in argv
    if dry:
        print("DRY RUN: nothing is saved or changed.")
    lines = vault.migrate(ROOT, dry=dry)
    for line in lines:
        print(line)
    return 1 if any(line.startswith(("STOP", "FAILED")) for line in lines) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
