#!/data/data/com.termux/files/usr/bin/bash
set -e
cd "$(dirname "$0")"
pkg install -y python cloudflared >/dev/null 2>&1 || true
python -m pip install -r requirements.txt
python -c "import sqlite3; print('SQLite ready')"
if [ ! -f data/licenses.sqlite3 ]; then
  echo "First start: generating 2000 private keys..."
  python generate_keys.py
fi
python server.py &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT INT TERM
sleep 2
if command -v cloudflared >/dev/null 2>&1; then
  echo "Starting temporary HTTPS tunnel. URL changes on each start:"
  cloudflared tunnel --url http://127.0.0.1:8787
else
  echo "Server is local at http://127.0.0.1:8787 (cloudflared not installed)"
  wait "$SERVER_PID"
fi
