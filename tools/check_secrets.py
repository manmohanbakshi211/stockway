"""Which secrets the app has, and where: OK / MISSING per name. Never prints a value.

Run on the Mac, from the app folder:
    .venv/bin/python tools/check_secrets.py

Exit code 0 when every needed secret is set and none is left in a file; 1 otherwise.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from radar import vault  # noqa: E402


def main() -> int:
    vault.forget_cached()
    print(f"Keychain (service \"{vault.SERVICE}\"): {'available' if vault.keychain_ok() else 'NOT available here'}")
    bad = 0
    w = max(len(n) for n in vault.NAMES)
    for name, (what, needed) in vault.NAMES.items():
        where = vault.where(name)
        if where:
            line = f"OK       {name:<{w}}  {where}"
        else:
            line = f"MISSING  {name:<{w}}  {'needed' if needed else 'optional'}: {vault.set_command(name)}"
            bad += needed
        print(f"{line}   ({what})")
    left = vault.file_leftovers(ROOT)
    for f, k in left:
        print(f"IN FILE  {f}: {k}   -> run: .venv/bin/python tools/migrate_secrets.py")
    print(f"{bad} needed secret(s) missing; {len(left)} secret(s) still in files.")
    return 0 if not bad and not left else 1


if __name__ == "__main__":
    sys.exit(main())
