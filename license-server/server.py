#!/usr/bin/env python3
"""Selteck license server. Python 3.10+, SQLite, Ed25519 signed licenses."""
from __future__ import annotations
import base64, hashlib, json, os, re, sqlite3, time
from collections import defaultdict, deque
from pathlib import Path
from threading import Lock
from flask import Flask, jsonify, request
from waitress import serve
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("SELTECK_DATA_DIR", ROOT / "data"))
DB = DATA / "licenses.sqlite3"
PRIVATE_KEY = DATA / "signing_ed25519.pem"
PUBLIC_KEY = DATA / "signing_ed25519.pub"
PORT = int(os.environ.get("SELTECK_PORT", "8787"))
TOKEN_DAYS = int(os.environ.get("SELTECK_TOKEN_DAYS", "30"))
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4096
db_lock = Lock()
rate_lock = Lock()
attempts = defaultdict(deque)

def limited(ip: str) -> bool:
    now = time.time()
    with rate_lock:
        q = attempts[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= 12:
            return True
        q.append(now)
        return False

def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

def unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

def connect():
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=15, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con

def signing_key():
    DATA.mkdir(parents=True, exist_ok=True)
    if PRIVATE_KEY.exists():
        return serialization.load_pem_private_key(PRIVATE_KEY.read_bytes(), password=None)
    key = Ed25519PrivateKey.generate()
    PRIVATE_KEY.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    try:
        os.chmod(PRIVATE_KEY, 0o600)
    except OSError:
        pass
    PUBLIC_KEY.write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    return key

def init_db():
    with connect() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS licenses(
            key_hash TEXT PRIMARY KEY, created_at INTEGER NOT NULL,
            activated_at INTEGER, device_hash TEXT, activation_count INTEGER NOT NULL DEFAULT 0
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL,
            event TEXT NOT NULL, key_prefix TEXT, detail TEXT
        )""")

def key_hash(key: str) -> str:
    return hashlib.sha256(key.upper().encode("ascii", "ignore")).hexdigest()

def device_hash(device_id: str) -> str:
    return hashlib.sha256(device_id.encode("utf-8")).hexdigest()

def issue_token(kh: str, dh: str) -> str:
    now = int(time.time())
    payload = {"iss":"Selteck","sub":kh[:16],"device":dh,"iat":now,
               "exp":now + TOKEN_DAYS*86400,"offline_until":now + (TOKEN_DAYS+7)*86400}
    message = b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    signature = signing_key().sign(message.encode())
    return message + "." + b64(signature)

@app.get("/health")
def health():
    return jsonify({"service":"Selteck License Server","status":"ok"})

@app.get("/v1/public-key")
def public_key():
    signing_key()
    return jsonify({"algorithm":"Ed25519","public_key_pem":PUBLIC_KEY.read_text()})

@app.post("/v1/activate")
def activate():
    if limited(request.remote_addr or "unknown"):
        return jsonify({"ok":False,"error":"RATE_LIMITED"}), 429
    body = request.get_json(silent=True) or {}
    key = str(body.get("key", "")).strip().upper()
    device = str(body.get("device_id", "")).strip()
    if not re.fullmatch(r"[A-Z0-9]{4}(?:-[A-Z0-9]{4}){2}", key):
        return jsonify({"ok":False,"error":"INVALID_KEY_FORMAT"}), 400
    if not 16 <= len(device) <= 256:
        return jsonify({"ok":False,"error":"INVALID_DEVICE_ID"}), 400
    kh, dh, now = key_hash(key), device_hash(device), int(time.time())
    with db_lock, connect() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT * FROM licenses WHERE key_hash=?", (kh,)).fetchone()
        if row is None:
            con.execute("INSERT INTO events(at,event,key_prefix,detail) VALUES(?,?,?,?)",
                        (now,"rejected",key[:4],"unknown key"))
            con.execute("COMMIT")
            return jsonify({"ok":False,"error":"KEY_NOT_FOUND"}), 404
        if row["device_hash"] and row["device_hash"] != dh:
            con.execute("INSERT INTO events(at,event,key_prefix,detail) VALUES(?,?,?,?)",
                        (now,"rejected",key[:4],"already bound"))
            con.execute("COMMIT")
            return jsonify({"ok":False,"error":"KEY_ALREADY_BOUND"}), 409
        con.execute("UPDATE licenses SET activated_at=COALESCE(activated_at,?), device_hash=?, activation_count=activation_count+1 WHERE key_hash=?",
                    (now,dh,kh))
        con.execute("INSERT INTO events(at,event,key_prefix,detail) VALUES(?,?,?,?)",
                    (now,"activated",key[:4],"license issued"))
        con.execute("COMMIT")
    return jsonify({"ok":True,"license":issue_token(kh,dh),"algorithm":"Ed25519",
                    "token_days":TOKEN_DAYS,"offline_grace_days":7})

@app.post("/v1/verify")
def verify():
    body = request.get_json(silent=True) or {}
    token, device = str(body.get("license","")), str(body.get("device_id",""))
    try:
        payload_part, sig_part = token.split(".",1)
        payload = json.loads(unb64(payload_part))
        signing_key().public_key().verify(unb64(sig_part), payload_part.encode())
        if payload.get("iss") != "Selteck" or payload.get("device") != device_hash(device):
            raise ValueError("identity mismatch")
        if int(payload.get("offline_until",0)) < int(time.time()):
            return jsonify({"ok":False,"error":"LICENSE_EXPIRED"}), 401
        return jsonify({"ok":True,"expires_at":payload["exp"],
                        "offline_until":payload["offline_until"]})
    except Exception:
        return jsonify({"ok":False,"error":"INVALID_LICENSE"}), 401

@app.errorhandler(413)
def too_large(_):
    return jsonify({"ok":False,"error":"REQUEST_TOO_LARGE"}), 413

if __name__ == "__main__":
    init_db()
    signing_key()
    print(f"Selteck license server listening on 0.0.0.0:{PORT}")
    serve(app, host="0.0.0.0", port=PORT, threads=8)
