@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (echo Install Python 3.10+ first & pause & exit /b 1)
py -m pip install -r requirements.txt
if not exist data\licenses.sqlite3 (
  echo First start: generating 2000 private keys...
  py generate_keys.py
  if errorlevel 1 pause & exit /b 1
)
start "Selteck License Server" /min py server.py
timeout /t 2 /nobreak >nul
where cloudflared >nul 2>nul
if errorlevel 1 (
  echo Server local: http://127.0.0.1:8787
  echo Install cloudflared for public HTTPS access.
  pause
) else (
  echo Starting temporary HTTPS tunnel. URL changes on each start:
  cloudflared tunnel --url http://127.0.0.1:8787
)
