import sys
import sqlite3
import traceback
from pathlib import Path
from urllib.parse import quote

import keyring
from PySide6.QtCore import QThread, Signal, QUrl, QSettings
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QLineEdit, QTextEdit, QComboBox, QDoubleSpinBox, QMessageBox,
    QTabWidget, QTableWidget, QTableWidgetItem, QFormLayout, QDialog,
    QDialogButtonBox, QSpinBox, QHeaderView, QSplitter
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile

try:
    from FunPayAPI import Account
except Exception:
    Account = None

APP_DIR = Path.home() / "AppData" / "Local" / "KEMTIZ_FunPay"
APP_DIR.mkdir(parents=True, exist_ok=True)
DB = APP_DIR / "kemtiz.db"
KEYRING_SERVICE = "KEMTIZ_FunPay"
DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")


def db_connect():
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS products(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL,
        cost REAL NOT NULL DEFAULT 0, price REAL NOT NULL DEFAULT 0,
        supplier_url TEXT NOT NULL DEFAULT '', created TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    return con


def money(value):
    return f"{float(value):,.2f}".replace(",", " ").replace(".", ",")


class ApiWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, action, cookie, user_agent, *args):
        super().__init__()
        self.action = action
        self.cookie = cookie
        self.user_agent = user_agent
        self.args = args

    def run(self):
        try:
            if Account is None:
                raise RuntimeError("FunPayAPI не установлена. Перезапусти сборку или установи зависимости.")
            account = Account(golden_key=self.cookie, user_agent=self.user_agent,
                              requests_timeout=20, locale="ru")
            account.get()
            if self.action == "connect":
                self.done.emit({"username": account.username, "id": account.id,
                                "balance": account.total_balance, "currency": str(account.currency)})
                return
            if self.action == "lots":
                profile = account.get_user(account.id)
                rows = []
                for lot in profile.get_lots():
                    rows.append({
                        "id": int(lot.id), "title": lot.description or "",
                        "price": float(lot.price), "amount": lot.amount,
                        "url": lot.public_link
                    })
                self.done.emit(rows)
                return
            if self.action == "save_lot":
                lot_id, title, description, price, amount, active = self.args
                fields = account.get_lot_fields(int(lot_id))
                fields.title_ru = title
                fields.description_ru = description
                fields.price = float(price)
                if amount is not None:
                    fields.amount = int(amount)
                fields.active = bool(active)
                account.save_lot(fields)
                self.done.emit({"saved": True, "lot_id": int(lot_id)})
                return
            raise RuntimeError("Неизвестная операция.")
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class ProductDialog(QDialog):
    def __init__(self, parent=None, product=None):
        super().__init__(parent)
        self.setWindowTitle("Карточка товара")
        self.resize(520, 520)
        self.product = product
        form = QFormLayout(self)
        self.category = QComboBox()
        self.category.addItems(["Steam", "Roblox", "Standoff 2", "PUBG Mobile", "Free Fire", "Другое"])
        self.name = QLineEdit()
        self.details = QTextEdit()
        self.description = QTextEdit()
        self.cost = QDoubleSpinBox(); self.cost.setMaximum(10000000); self.cost.setSuffix(" ₽")
        self.price = QDoubleSpinBox(); self.price.setMaximum(10000000); self.price.setSuffix(" ₽")
        self.supplier = QLineEdit()
        self.supplier.setPlaceholderText("Ссылка на поставщика (необязательно)")
        form.addRow("Категория", self.category)
        form.addRow("Название товара", self.name)
        form.addRow("Характеристики / условия", self.details)
        form.addRow("Описание для FunPay", self.description)
        prices = QHBoxLayout(); prices.addWidget(self.cost); prices.addWidget(self.price)
        form.addRow("Закупка / продажа", prices)
        form.addRow("Ссылка поставщика", self.supplier)
        gen = QPushButton("Сгенерировать черновик")
        gen.clicked.connect(self.generate)
        form.addRow(gen)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        if product:
            self.category.setCurrentText(product["category"])
            self.name.setText(product["name"])
            self.description.setPlainText(product["description"])
            self.cost.setValue(product["cost"])
            self.price.setValue(product["price"])
            self.supplier.setText(product.get("supplier_url", ""))

    def generate(self):
        item = self.name.text().strip()
        if not item:
            QMessageBox.warning(self, "Нет названия", "Сначала укажи название товара.")
            return
        details = self.details.toPlainText().strip() or "Условия получения уточняются до оплаты."
        title = f"{item} | Цифровой товар"
        self.description.setPlainText(
            f"{title}\n\n"
            f"Категория: {self.category.currentText()}\n\n"
            f"Описание и условия:\n{details}\n\n"
            "Перед оплатой проверьте характеристики и регион товара. "
            "Выдача выполняется после подтверждения оплаты. "
            "Не отправляйте пароли и платёжные данные в переписке."
        )


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("KEMTIZ FunPay")
        self.resize(1240, 820)
        self.settings = QSettings("KEMTIZ", "FunPay")
        self.worker = None
        self.account_cookie = keyring.get_password(KEYRING_SERVICE, "golden_key") or ""
        self.user_agent = self.settings.value("user_agent", DEFAULT_UA)
        self.web_profile = QWebEngineProfile("KEMTIZ-FunPay", self)
        web_dir = APP_DIR / "web_profile"
        web_dir.mkdir(parents=True, exist_ok=True)
        self.web_profile.setPersistentStoragePath(str(web_dir))
        self.web_profile.setCachePath(str(web_dir / "cache"))
        self.web_profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
        self.web_profile.cookieStore().cookieAdded.connect(self.capture_funpay_cookie)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.products_tab(), "Каталог")
        self.tabs.addTab(self.lots_tab(), "Мои лоты")
        self.tabs.addTab(self.account_tab(), "Аккаунт")
        self.tabs.addTab(self.market_tab(), "FunPay")
        self.setCentralWidget(self.tabs)
        self.statusBar().showMessage("Готово. Подключи аккаунт FunPay во вкладке «Аккаунт».")

    def products_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        bar = QHBoxLayout()
        add = QPushButton("Добавить товар"); add.clicked.connect(self.add_product)
        edit = QPushButton("Изменить"); edit.clicked.connect(self.edit_product)
        delete = QPushButton("Удалить"); delete.clicked.connect(self.delete_product)
        bar.addWidget(add); bar.addWidget(edit); bar.addWidget(delete); bar.addStretch()
        root.addLayout(bar)
        self.products = QTableWidget(0, 6)
        self.products.setHorizontalHeaderLabels(["ID", "Категория", "Товар", "Закупка", "Продажа", "Прибыль*"])
        self.products.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.products.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.products.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        root.addWidget(self.products)
        root.addWidget(QLabel("* Прибыль указана до комиссии FunPay и других расходов."))
        self.load_products()
        return w

    def load_products(self):
        with db_connect() as con:
            rows = con.execute("SELECT id,category,name,cost,price FROM products ORDER BY id DESC").fetchall()
        self.products.setRowCount(len(rows))
        for i, row in enumerate(rows):
            pid, cat, name, cost, price = row
            vals = [pid, cat, name, money(cost) + " ₽", money(price) + " ₽", money(price-cost) + " ₽"]
            for j, val in enumerate(vals):
                self.products.setItem(i, j, QTableWidgetItem(str(val)))

    def selected_product_id(self):
        row = self.products.currentRow()
        if row < 0:
            return None
        return int(self.products.item(row, 0).text())

    def add_product(self):
        dlg = ProductDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if not dlg.name.text().strip() or not dlg.description.toPlainText().strip():
            QMessageBox.warning(self, "Проверь данные", "Название и описание обязательны.")
            return
        with db_connect() as con:
            con.execute("""INSERT INTO products(category,name,description,cost,price,supplier_url)
                           VALUES(?,?,?,?,?,?)""",
                        (dlg.category.currentText(), dlg.name.text().strip(),
                         dlg.description.toPlainText(), dlg.cost.value(),
                         dlg.price.value(), dlg.supplier.text().strip()))
        self.load_products()

    def edit_product(self):
        pid = self.selected_product_id()
        if pid is None:
            QMessageBox.information(self, "Выбери товар", "Сначала выбери строку каталога.")
            return
        with db_connect() as con:
            row = con.execute("SELECT category,name,description,cost,price,supplier_url FROM products WHERE id=?",
                              (pid,)).fetchone()
        product = dict(zip(["category","name","description","cost","price","supplier_url"], row))
        dlg = ProductDialog(self, product)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        with db_connect() as con:
            con.execute("""UPDATE products SET category=?,name=?,description=?,cost=?,price=?,supplier_url=?
                           WHERE id=?""",
                        (dlg.category.currentText(), dlg.name.text().strip(),
                         dlg.description.toPlainText(), dlg.cost.value(),
                         dlg.price.value(), dlg.supplier.text().strip(), pid))
        self.load_products()

    def delete_product(self):
        pid = self.selected_product_id()
        if pid is None:
            return
        answer = QMessageBox.question(self, "Удалить товар?", "Удалить выбранную карточку из локального каталога?")
        if answer == QMessageBox.StandardButton.Yes:
            with db_connect() as con:
                con.execute("DELETE FROM products WHERE id=?", (pid,))
            self.load_products()

    def lots_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        bar = QHBoxLayout()
        refresh = QPushButton("Загрузить мои лоты"); refresh.clicked.connect(self.load_lots)
        edit = QPushButton("Изменить выбранный лот"); edit.clicked.connect(self.edit_lot)
        open_lot = QPushButton("Открыть лот"); open_lot.clicked.connect(self.open_selected_lot)
        bar.addWidget(refresh); bar.addWidget(edit); bar.addWidget(open_lot); bar.addStretch()
        root.addLayout(bar)
        self.lots = QTableWidget(0, 5)
        self.lots.setHorizontalHeaderLabels(["ID", "Название", "Цена", "Количество", "Ссылка"])
        self.lots.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.lots.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.lots.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        root.addWidget(self.lots)
        root.addWidget(QLabel("Редактирование отправляет изменения непосредственно в FunPay. Перед сохранением проверь данные."))
        return w

    def account_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        root.addWidget(QLabel("<h2>Подключение аккаунта FunPay</h2>"))
        root.addWidget(QLabel("Вставь golden_key из cookies FunPay. Это токен доступа к аккаунту — не отправляй его никому. Он хранится локально в Windows Credential Manager."))
        self.cookie = QLineEdit(self.account_cookie); self.cookie.setEchoMode(QLineEdit.EchoMode.Password)
        self.cookie.setPlaceholderText("golden_key")
        self.ua = QLineEdit(str(self.user_agent))
        self.ua.setPlaceholderText("User-Agent браузера")
        row = QHBoxLayout()
        connect = QPushButton("Проверить и подключить"); connect.clicked.connect(self.connect_account)
        disconnect = QPushButton("Отключить"); disconnect.clicked.connect(self.disconnect_account)
        row.addWidget(connect); row.addWidget(disconnect)
        root.addWidget(QLabel("golden_key")); root.addWidget(self.cookie)
        root.addWidget(QLabel("User-Agent")); root.addWidget(self.ua)
        root.addLayout(row)
        self.account_info = QLabel("Аккаунт не проверен.")
        root.addWidget(self.account_info)
        root.addWidget(QLabel("Проще: открой вкладку FunPay, войди на сайт — KEMTIZ автоматически сохранит golden_key в Windows Credential Manager. Ручная вставка cookie тоже поддерживается."))
        root.addStretch()
        return w

    def market_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        root.addWidget(QLabel("<h2>Поиск и работа на FunPay</h2>"))
        row = QHBoxLayout()
        self.search = QLineEdit(); self.search.setPlaceholderText("Поиск товара на FunPay")
        go = QPushButton("Искать"); go.clicked.connect(self.search_funpay)
        row.addWidget(self.search); row.addWidget(go)
        root.addLayout(row)
        self.browser = QWebEngineView()
        self.browser.setPage(QWebEnginePage(self.web_profile, self.browser))
        if self.ua.text().strip() == DEFAULT_UA:
            self.ua.setText(self.browser.page().profile().httpUserAgent())
        self.browser.setUrl(QUrl("https://funpay.com/"))
        root.addWidget(self.browser, 1)
        return w

    def start_worker(self, action, *args):
        if not self.cookie.text().strip():
            QMessageBox.warning(self, "Нет подключения", "Сначала добавь golden_key во вкладке «Аккаунт».")
            self.tabs.setCurrentIndex(2)
            return
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Подожди", "Предыдущий запрос ещё выполняется.")
            return
        self.worker = ApiWorker(action, self.cookie.text().strip(), self.ua.text().strip() or DEFAULT_UA, *args)
        self.worker.done.connect(self.worker_done)
        self.worker.failed.connect(self.worker_failed)
        self.worker.start()
        self.statusBar().showMessage("Запрос к FunPay выполняется…")

    def capture_funpay_cookie(self, cookie):
        try:
            name = bytes(cookie.name()).decode("utf-8", "ignore")
            value = bytes(cookie.value()).decode("utf-8", "ignore")
            domain = cookie.domain().lower()
            if name == "golden_key" and value and "funpay.com" in domain:
                keyring.set_password(KEYRING_SERVICE, "golden_key", value)
                self.account_cookie = value
                if hasattr(self, "cookie"):
                    self.cookie.setText(value)
                self.statusBar().showMessage("Сессия FunPay сохранена локально. Нажми «Проверить и подключить».", 8000)
        except Exception as exc:
            self.statusBar().showMessage(f"Не удалось сохранить сессию: {exc}", 8000)

    def connect_account(self):
        cookie = self.cookie.text().strip()
        if not cookie:
            QMessageBox.warning(self, "Нет cookie", "Вставь golden_key.")
            return
        self.start_worker("connect")

    def disconnect_account(self):
        try:
            keyring.delete_password(KEYRING_SERVICE, "golden_key")
        except keyring.errors.PasswordDeleteError:
            pass
        self.cookie.clear()
        self.account_info.setText("Аккаунт отключён. Локальный токен удалён.")
        self.account_cookie = ""

    def worker_done(self, result):
        self.statusBar().showMessage("Запрос завершён.", 5000)
        if isinstance(result, dict) and "username" in result:
            keyring.set_password(KEYRING_SERVICE, "golden_key", self.cookie.text().strip())
            self.account_cookie = self.cookie.text().strip()
            self.user_agent = self.ua.text().strip() or DEFAULT_UA
            self.settings.setValue("user_agent", self.user_agent)
            self.account_info.setText(
                f"Подключено: {result['username']} (ID {result['id']}). "
                f"Баланс: {result.get('balance', 0)} {result.get('currency', '')}"
            )
            QMessageBox.information(self, "FunPay подключён", f"Аккаунт {result['username']} успешно проверен.")
        elif isinstance(result, list):
            self.lots.setRowCount(len(result))
            for i, lot in enumerate(result):
                vals = [lot["id"], lot["title"], money(lot["price"]),
                        lot["amount"] if lot["amount"] is not None else "—", lot["url"]]
                for j, val in enumerate(vals):
                    self.lots.setItem(i, j, QTableWidgetItem(str(val)))
            self.statusBar().showMessage(f"Загружено лотов: {len(result)}", 5000)
        elif isinstance(result, dict) and result.get("saved"):
            QMessageBox.information(self, "Готово", f"Лот #{result['lot_id']} обновлён на FunPay.")
            self.load_lots()

    def worker_failed(self, error):
        self.statusBar().showMessage("Ошибка запроса.", 5000)
        QMessageBox.critical(self, "Ошибка FunPay", error)

    def load_lots(self):
        self.start_worker("lots")

    def selected_lot_id(self):
        row = self.lots.currentRow()
        if row < 0:
            return None
        return int(self.lots.item(row, 0).text())

    def open_selected_lot(self):
        row = self.lots.currentRow()
        if row < 0:
            return
        QDesktopServices.openUrl(QUrl(self.lots.item(row, 4).text()))

    def edit_lot(self):
        lot_id = self.selected_lot_id()
        if lot_id is None:
            QMessageBox.information(self, "Выбери лот", "Сначала загрузи и выбери свой лот.")
            return
        dlg = LotEditDialog(self, lot_id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.start_worker("save_lot", lot_id, dlg.title.text().strip(),
                              dlg.description.toPlainText(), dlg.price.value(),
                              dlg.amount.value() if dlg.amount_enabled.isChecked() else None,
                              dlg.active.isChecked())

    def search_funpay(self):
        query = self.search.text().strip()
        if not query:
            return
        self.browser.setUrl(QUrl("https://funpay.com/lots/?q=" + quote(query)))
        self.tabs.setCurrentIndex(3)


class LotEditDialog(QDialog):
    def __init__(self, parent, lot_id):
        super().__init__(parent)
        self.setWindowTitle(f"Редактирование лота #{lot_id}")
        self.resize(560, 560)
        self.fields = None
        try:
            from FunPayAPI import Account
            account = Account(golden_key=parent.cookie.text().strip(),
                              user_agent=parent.ua.text().strip() or DEFAULT_UA,
                              requests_timeout=20, locale="ru")
            account.get()
            self.fields = account.get_lot_fields(lot_id)
        except Exception as exc:
            QMessageBox.critical(parent, "Не удалось открыть лот", str(exc))
            self.reject()
            return
        form = QFormLayout(self)
        self.title = QLineEdit(self.fields.title_ru)
        self.description = QTextEdit(); self.description.setPlainText(self.fields.description_ru)
        self.price = QDoubleSpinBox(); self.price.setMaximum(10000000); self.price.setDecimals(2); self.price.setValue(float(self.fields.price or 0))
        self.amount_enabled = QPushButton("Количество редактируется отдельно")
        self.amount_enabled.setCheckable(True); self.amount_enabled.setChecked(self.fields.amount is not None)
        self.amount = QSpinBox(); self.amount.setMaximum(100000000); self.amount.setValue(int(self.fields.amount or 0))
        self.active = QPushButton("Активен"); self.active.setCheckable(True); self.active.setChecked(bool(self.fields.active))
        form.addRow("Название", self.title)
        form.addRow("Описание", self.description)
        form.addRow("Цена", self.price)
        form.addRow("Указать количество", self.amount_enabled)
        form.addRow("Количество", self.amount)
        form.addRow("Активность", self.active)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        form.addRow(buttons)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("KEMTIZ FunPay")
    base_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    icon_path = base_dir / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
