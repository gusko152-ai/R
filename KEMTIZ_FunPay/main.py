import sys, sqlite3
from pathlib import Path
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QTextEdit, QComboBox, QDoubleSpinBox, QMessageBox, QTabWidget, QTableWidget, QTableWidgetItem
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineProfile

APP_DIR = Path.home() / "AppData" / "Local" / "KEMTIZ_FunPay"
APP_DIR.mkdir(parents=True, exist_ok=True)
DB = APP_DIR / "kemtiz.db"
PROFILE_DIR = APP_DIR / "browser_profile"

def init_db():
    with sqlite3.connect(DB) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, category TEXT, name TEXT, description TEXT, cost REAL, price REAL, created TEXT DEFAULT CURRENT_TIMESTAMP)""")

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("KEMTIZ FunPay")
        self.resize(1100, 760)
        init_db()
        self.profile = QWebEngineProfile("KEMTIZ-FunPay", self)
        self.profile.setPersistentStoragePath(str(PROFILE_DIR))
        self.profile.setCachePath(str(PROFILE_DIR / "cache"))
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
        tabs = QTabWidget()
        tabs.addTab(self.products_tab(), "Товары")
        tabs.addTab(self.account_tab(), "Аккаунт FunPay")
        tabs.addTab(self.about_tab(), "Настройки")
        self.setCentralWidget(tabs)

    def products_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        root.addWidget(QLabel("<h2>Генератор карточек товара</h2>"))
        self.category = QComboBox(); self.category.addItems(["Steam", "Roblox", "Standoff 2", "PUBG Mobile", "Free Fire", "Другое"])
        self.name = QLineEdit(); self.name.setPlaceholderText("Точное название и объём товара")
        self.details = QLineEdit(); self.details.setPlaceholderText("Регион, способ получения, ограничения")
        row = QHBoxLayout()
        self.cost = QDoubleSpinBox(); self.cost.setMaximum(10000000); self.cost.setSuffix(" ₽ закупка")
        self.price = QDoubleSpinBox(); self.price.setMaximum(10000000); self.price.setSuffix(" ₽ цена продажи")
        row.addWidget(self.cost); row.addWidget(self.price)
        self.description = QTextEdit(); self.description.setPlaceholderText("Черновик названия и описания появится здесь.")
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
        details = self.details.text().strip() or "Условия получения нужно указать до публикации."
        title = f"{item} — цифровой товар"
        desc = (f"Название: {title}\nКатегория: {self.category.currentText()}\n\n"
                f"Характеристики и условия:\n{details}\n\n"
                "Перед оплатой внимательно ознакомьтесь с описанием и регионом товара. "
                "Сроки и способ выдачи должны соответствовать фактическому наличию. "
                "Пожалуйста, не отправляйте пароли и платёжные данные в переписке.")
        self.description.setPlainText(title + "\n\n" + desc)

    def save_product(self):
        if not self.name.text().strip() or not self.description.toPlainText().strip():
            QMessageBox.warning(self, "Недостаточно данных", "Заполни товар и создай описание."); return
        with sqlite3.connect(DB) as c:
            c.execute("INSERT INTO products(category,name,description,cost,price) VALUES(?,?,?,?,?)",
                      (self.category.currentText(), self.name.text().strip(), self.description.toPlainText(), self.cost.value(), self.price.value()))
        self.load_products()
        QMessageBox.information(self, "Готово", "Карточка сохранена локально. Публикация не выполнялась.")

    def load_products(self):
        if not hasattr(self, "table"): return
        with sqlite3.connect(DB) as c: rows = c.execute("SELECT category,name,cost,price FROM products ORDER BY id DESC").fetchall()
        self.table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,val in enumerate(row): self.table.setItem(i,j,QTableWidgetItem(str(val)))

    def account_tab(self):
        w=QWidget(); l=QVBoxLayout(w)
        l.addWidget(QLabel("<h2>Подключение аккаунта FunPay</h2>"))
        l.addWidget(QLabel("Войди вручную в окне ниже. Сессия сохраняется локально на этом ПК. KEMTIZ не видит и не сохраняет пароль отдельно."))
        self.browser = QWebEngineView()
        self.browser.setPage(__import__("PySide6.QtWebEngineWidgets", fromlist=["QWebEnginePage"]).QWebEnginePage(self.profile, self.browser))
        self.browser.setUrl("https://funpay.com/")
        l.addWidget(self.browser, 1)
        row=QHBoxLayout()
        refresh=QPushButton("Обновить"); refresh.clicked.connect(self.browser.reload)
        home=QPushButton("Открыть FunPay"); home.clicked.connect(lambda:self.browser.setUrl("https://funpay.com/"))
        row.addWidget(home); row.addWidget(refresh); l.addLayout(row)
        l.addWidget(QLabel("Для отключения аккаунта выйди из FunPay в этом окне или удали локальную папку browser_profile."))
        return w

    def about_tab(self):
        w=QWidget(); l=QVBoxLayout(w)
        l.addWidget(QLabel("<h2>KEMTIZ FunPay</h2>"))
        l.addWidget(QLabel("Каталог товаров, генератор черновиков и встроенный браузер с сохраняемой сессией FunPay. Закупки оплачиваются вручную через доступные российские способы — карта Т-Банка или СБП."))
        l.addWidget(QLabel("Приложение не хранит банковские данные и не совершает платежи. Автоматическая публикация и управление лотами пока не реализованы. Проверяй каждую карточку и правила площадки."))
        l.addStretch(); return w

app=QApplication(sys.argv)
window=MainWindow(); window.show()
sys.exit(app.exec())
