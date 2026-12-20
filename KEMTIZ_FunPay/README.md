# KEMTIZ FunPay

Windows desktop starter. Features: local SQLite product catalog, template-based listing draft generator, embedded FunPay login browser with persistent local session. Payments are manual only. No card details are collected.

## Build locally

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean --windowed --name KEMTIZ_FunPay --collect-all PySide6 main.py
```

Output: `dist/KEMTIZ_FunPay.exe`.

Account login is performed manually in the embedded browser. Session data is stored under `%LOCALAPPDATA%\KEMTIZ_FunPay\browser_profile`. Do not share that folder. This starter does not publish listings or automate marketplace actions.

The Windows build is produced by GitHub Actions.
