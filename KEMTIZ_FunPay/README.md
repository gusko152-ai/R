# KEMTIZ FunPay

Windows desktop app for managing a local digital-goods catalogue and connecting to a FunPay account.

## Features
- Local product catalogue (SQLite): add, edit, delete.
- Template-based title and description drafts.
- Cost/sale price tracking and gross profit calculation.
- FunPay account connection using the `golden_key` cookie.
- Credential stored in Windows Credential Manager through `keyring`.
- Load your own FunPay lots, open public lot pages, edit title, description, price, quantity and active state.
- Embedded FunPay browser for manual supplier search and account actions.

## Important
FunPay does not provide a stable public seller API. The included community adapter is unofficial and may break if FunPay changes its website. Use it at your own risk and respect FunPay rules and rate limits. The app does not store your FunPay password, does not request bank-card details, and does not make T-Bank/SBP payments. Supplier purchases are manual.

New lot creation is not automated in this build because FunPay's form fields depend on the selected category and can change. Create a new lot in the embedded FunPay browser; then use **My Lots** to manage it.

## Build
GitHub Actions builds a Windows x64 one-file executable. Open the repository Actions tab and download the artifact named `KEMTIZ_FunPay-Windows-x64`.

Local build (Python 3.12, Windows):
```powershell
python -m pip install -r requirements.txt
git clone --depth 1 https://github.com/MorikTV/FunPayAPI.git FunPayAPI
python -m PyInstaller --noconfirm --clean --onefile --windowed --name KEMTIZ_FunPay --collect-all PySide6.QtWebEngineCore --collect-all PySide6.QtWebEngineWidgets --collect-all keyring --hidden-import=FunPayAPI.account --hidden-import=FunPayAPI.types main.py
```

Data location: `%LOCALAPPDATA%\KEMTIZ_FunPay\kemtiz.db`.
