#!/usr/bin/env python3
"""Choose the code that unlocks ORION's beast mode.

Beast mode switches off ORION's yes/no questions before risky actions until you turn it off again. It is unlocked in
the ORION window (Settings > Beast mode) or on Telegram with the code you choose here.

The code itself is never stored: only a salted PBKDF2-SHA256 hash (200,000 rounds) goes into ~/.orion_keys.json,
which only your user account can read. A running ORION picks up the new code at once.

Usage:  python3 ~/Desktop/orion/set_beast_code.py
Python 3.9 compatible, stdlib only.
"""
import getpass, hashlib, json, os, secrets, sys

KEYS_FILE = os.path.expanduser("~/.orion_keys.json")


def main():
    try:
        with open(KEYS_FILE) as f:
            d = json.load(f)
        if not isinstance(d, dict):
            print("%s is not in the expected format; fix or remove it first." % KEYS_FILE)
            return 1
    except FileNotFoundError:
        d = {}                                  # ORION adds its own values to this file when it first starts
    except Exception as e:
        print("Could not read %s (%s); fix or remove it first." % (KEYS_FILE, e))
        return 1

    if d.get("beast_hash"):
        a = input("A beast mode code is already set. Replace it? [y/N] ").strip().lower()
        if not a.startswith("y"):
            print("Kept the current code.")
            return 0

    code = getpass.getpass("New beast mode code (at least 4 characters, digits are easiest to say): ").strip()
    if len(code) < 4:
        print("Too short: use at least 4 characters. Nothing was changed.")
        return 1
    if getpass.getpass("Type it again: ").strip() != code:
        print("The two codes differ. Nothing was changed.")
        return 1

    salt = secrets.token_hex(16)
    d["beast_salt"] = salt
    d["beast_hash"] = hashlib.pbkdf2_hmac("sha256", code.encode(), salt.encode(), 200000).hex()
    tmp = KEYS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, KEYS_FILE)
    print("Saved. Unlock beast mode in the ORION window (Settings > Beast mode) with this code.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
