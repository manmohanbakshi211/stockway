"""Set up the private cloud copy of the tick recording (3.96, lab/cloudcopy.py). Mandeep runs this himself in Terminal:

    cd ~/Documents/banknifty_radar && .venv/bin/python tools/cloud_setup.py

It asks for the two values Backblaze shows when a key is made, checks that the key opens one private bucket only, makes the
key that locks the recording, shows it ONCE to write on paper, and sends one small locked test piece. Everything goes into
the Mac's Keychain: never a file, a log or a chat. Running it again keeps the box key (old days stay readable).
"""
from __future__ import annotations

import getpass
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lab import cloudcopy as CC  # noqa: E402
from radar import vault  # noqa: E402


def main(ask=input, hidden=getpass.getpass, say=print, make=CC.B2) -> int:
    if not vault.keychain_ok():
        say("The Keychain is not available here. Run this on the Mac.")
        return 1
    say("Backblaze: Application Keys > Add a New Application Key > choose ONLY your bucket > Read and Write.")
    key_id = ask("keyID: ").strip()
    secret = hidden("applicationKey (stays hidden while you paste): ").strip()
    try:
        b2 = make(key_id, secret).sign_in()
        if not b2.private():
            say(f"Bucket {b2.bucket_name} is PUBLIC. Set it to Private in Backblaze, then run this again. Nothing was saved.")
            return 1
    except CC.CloudError as e:
        say(f"{e}. Nothing was saved.")
        return 1
    box = vault.find_secret("tape_box_key")
    if box:
        say("The box key is already in the Keychain: it stays the same.")
    else:
        old = ask("Do you have a box key on paper from before? Type it, or press Return for a new one: ").strip()
        try:
            CC.key_bytes(old) if old else None
        except CC.CloudError as e:
            say(f"{e}. Nothing was saved.")
            return 1
        box = old or CC.new_key()
        if not old:
            say("\nWRITE THIS ON PAPER NOW. Without it nobody, not even you, can open the cloud copy if this Mac is lost:\n")
            say("    " + box + "\n")
            if ask("Type the LAST group (after the last dash) to show it is written down: ").strip().upper() != box.split("-")[-1]:
                say("That is not the last group. Nothing was saved. Run this again.")
                return 1
    name = f"test/{int(time.time())}.box"
    try:
        b2.upload(name, CC.lock(CC.key_bytes(box), name, b"Stockway test piece"))
        if "readFiles" in b2.can and CC.unlock(CC.key_bytes(box), name, b2.download(name)) != b"Stockway test piece":
            say("The test piece came back different. Nothing was saved.")
            return 1
    except CC.CloudError as e:
        say(f"The test piece did not go through: {e}. Nothing was saved.")
        return 1
    vault.set_secret("b2_key_id", key_id)
    vault.set_secret("b2_app_key", secret)
    vault.set_secret("tape_box_key", box)
    say(f"\nReady. Bucket {b2.bucket_name} is private, the test piece went up" +
        (" and came back" if "readFiles" in b2.can else "") + ". The first day goes up after tonight's tests.")
    if "readFiles" not in b2.can or "listFiles" not in b2.can:
        say("This key cannot read: a day cannot be checked or brought back with it. Read and Write is better.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
