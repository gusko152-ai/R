#!/usr/bin/env python3
"""Owner-only one-time key generator. Never commit generated files."""
import secrets, sqlite3, hashlib, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DB = DATA / "licenses.sqlite3"
OUT = ROOT / "Selteck_Keys.txt"
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

def make_key():
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(3))

def main():
    DATA.mkdir(exist_ok=True)
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS licenses(
      key_hash TEXT PRIMARY KEY, created_at INTEGER NOT NULL,
      activated_at INTEGER, device_hash TEXT, activation_count INTEGER NOT NULL DEFAULT 0)""")
    keys, now = [], int(time.time())
    while len(keys) < 2000:
        k = make_key()
        h = hashlib.sha256(k.encode("ascii")).hexdigest()
        try:
            con.execute("INSERT INTO licenses(key_hash,created_at) VALUES(?,?)",(h,now))
            keys.append(k)
        except sqlite3.IntegrityError:
            continue
    con.commit(); con.close()
    with OUT.open("x", encoding="utf-8") as f:
        f.write("SELTECK — PRIVATE LICENSE KEYS\nKEEP THIS FILE OFF GITHUB AND OUT OF THE MOD JAR\n\n")
        f.write("\n".join(keys))
        f.write("\n")
    try: OUT.chmod(0o600)
    except OSError: pass
    print(f"Created {len(keys)} keys: {OUT}")
    print("WARNING: store an encrypted backup. This file cannot be regenerated with the same keys.")

if __name__ == "__main__": main()
