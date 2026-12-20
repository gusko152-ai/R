import sys, sqlite3, webbrowser
from pathlib import Path
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QTextEdit, QComboBox, QDoubleSpinBox, QMessageBox, QTabWidget, QTableWidget, QTableWidgetItem
from PySide6.QtCore import Qt

APP_DIR = Path.home() / "AppData" / "Local" / "KEMTIZ_FunPay"
APP_DIR.mkdir(parents=True, exist_ok=True)
DB = APP_DIR / "kemtiz.db"
PROFILE = APP_DIR / "browser_profile"

def init_db():
    with sqlite3.connect(DB) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, category TEXT, name TEXT, description TEXT, cost REAL, price REAL, created TEXT DEFAULT CURRENT_TIMESTAMP)""")

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("KEMTIZ FunPay")
        self.resize(1050, 720)
        init_db()
        tabs = QTabWidget()
        tabs.addTab(self.products_tab(), "Товары")
        tabs.addTab(self.account_tab(), "Аккаунт FunPay")
        tabs.addTab(self.about_tab(), "Настройки")
        self.setCentralWidget(tabs)

    def products_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        root.addWidget(QLabel("<h2>Генератор карточек товара</h2>"))
        self.category = QComboBox(); self.category.addItems(["Steam", "Roblox", "Standoff 2", "PUBG Mobile", "Free Fire", "Другое"])
        self.name = QLineEdit(); self.name.setPlaceholderText("Что именно продаёшь (точное название и объём)")
        self.details = QLineEdit(); self.details.setPlaceholderText("Регион, способ получения, ограничения")
        row = QHBoxLayout()
        self.cost = QDoubleSpinBox(); self.cost.setMaximum(10000000); self.cost.setSuffix(" ₽ закупка")
        self.price = QDoubleSpinBox(); self.price.setMaximum(10000000); self.price.setSuffix(" ₽ цена продажи")
        row.addWidget(self.cost); row.addWidget(self.price)
        self.description = QTextEdit(); self.description.setPlaceholderText("Сгенерированное описание появится здесь. Проверь его перед использованием.")
        gen = QPushButton("Создать название и описание"); gen.clicked.connect(self.generate)
        save = QPushButton("Сохранить товар"); save.clicked.connect(self.save_product)
        root.addWidget(QLabel("Категория")); root.addWidget(self.category)
        root.addWidget(QLabel("Название/содержание товара")); root.addWidget(self.name)
        root.addWidget(QLabel("Условия и характеристики")); root.addWidget(self.details)
        root.addLayout(row); root.addWidget(gen); root.addWidget(self.description); root.addWidget(save)
        self.table = QTableWidget(0, 4); self.table.setHorizontalHeaderLabels(["Категория","Товар","Закупка","Продажа"])
        root.addWidget(self.table); self.load_products()
        return w

    def generate(self):
        item = self.name.text().strip()
        if not item:
            QMessageBox.warning(self, "Нет товара", "Укажи точное название товара."); return
        details = self.details.text().strip() or "Условия получения уточняются в описании лота."
        title = f"{item} | цифровой товар"
        desc = (f"Товар: {item}\nКатегория: {self.category.currentText()}\n\n"
                f"Информация о товаре:\n{details}\n\n"
                "Перед оплатой внимательно ознакомьтесь с условиями. "
                "Выдача и сроки выполнения соответствуют фактическому наличию и правилам выбранной категории. "
                "Не указывайте данные аккаунта или платёжные сведения в сообщениях.")
        self.description.setPlainText(title + "\n\n" + desc)

    def save_product(self):
        if not self.name.text().strip() or not self.description.toPlainText().strip():
            QMessageBox.warning(self, "Недостаточно данных", "Заполни товар и сначала создай описание."); return
        with sqlite3.connect(DB) as c:
            c.execute("INSERT INTO products(category,name,description,cost,price) VALUES(?,?,?,?,?)",
                      (self.category.currentText(), self.name.text().strip(), self.description.toPlainText(), self.cost.value(), self.price.value()))
        self.load_products(); QMessageBox.information(self, "Готово", "Карточка сохранена локально. Публикация на FunPay не выполнялась.")

    def load_products(self):
        if not hasattr(self, "table"): return
        with sqlite3.connect(DB) as c: rows = c.execute("SELECT category,name,cost,price FROM products ORDER BY id DESC").fetchall()
        self.table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,val in enumerate(row): self.table.setItem(i,j,QTableWidgetItem(str(val)))

    def account_tab(self):
        w=QWidget(); l=QVBoxLayout(w)
        l.addWidget(QLabel("<h2>Подключение аккаунта FunPay</h2>"))
        l.addWidget(QLabel("Откроется официальный сайт FunPay. Войди вручную в своём браузере. Не передавай приложению пароль или код 2FA."))
        b=QPushButton("Открыть FunPay для входа"); b.clicked.connect(lambda: webbrowser.open("https://funpay.com/"))
        l.addWidget(b)
        l.addWidget(QLabel("Состояние: вход выполняется на официальном сайте. Эта версия не считывает пароль, не хранит cookies и не выполняет действия от имени аккаунта."))
        l.addStretch()
        return w

    def about_tab(self):
        w=QWidget(); l=QVBoxLayout(w)
        l.addWidget(QLabel("<h2>KEMTIZ FunPay</h2>"))
        l.addWidget(QLabel("Локальный каталог товаров, калькулятор цен и генератор черновиков. Оплата поставщикам — вручную через доступные российские способы (карта/СБП). Приложение не хранит банковские данные и не совершает платежи."))
        l.addWidget(QLabel("Важно: автоматически сгенерированные карточки нужно проверить на точность и соответствие правилам FunPay."))
        l.addStretch(); return w

app=QApplication(sys.argv)
window=MainWindow(); window.show()
sys.exit(app.exec())
