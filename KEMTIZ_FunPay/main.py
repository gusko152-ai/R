from __future__ import annotations

import importlib.util
import json
import logging
import os
import sys
import faulthandler
import re
import shutil
import sqlite3
import time
import traceback
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import keyring
import requests
from bs4 import BeautifulSoup
from PySide6.QtCore import QThread, Signal, QUrl, QSettings, Qt
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QLineEdit, QTextEdit, QComboBox, QDoubleSpinBox, QMessageBox,
    QTabWidget, QTableWidget, QTableWidgetItem, QFormLayout, QDialog,
    QDialogButtonBox, QSpinBox, QHeaderView, QSplitter, QFileDialog,
    QCheckBox, QGroupBox, QListWidget, QListWidgetItem, QGridLayout,
    QAbstractItemView
)

try:
    from FunPayAPI import Account
    from FunPayAPI.types import LotFields, ChipOffer
    from FunPayAPI.common.enums import SubCategoryTypes
    from FunPayAPI.updater.runner import Runner
    from FunPayAPI.updater.events import NewMessageEvent, NewOrderEvent
    FUNPAY_IMPORT_ERROR = None
except Exception as import_error:
    Account = None
    LotFields = None
    ChipOffer = None
    SubCategoryTypes = None
    Runner = None
    NewMessageEvent = None
    NewOrderEvent = None
    FUNPAY_IMPORT_ERROR = str(import_error)

APP_NAME = "KEMTIZ FunPay"
APP_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "KEMTIZ_FunPay"
APP_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = APP_DIR / "app.log"
CRASH_PATH = APP_DIR / "crash.log"
logging.basicConfig(
    filename=LOG_PATH, level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    encoding="utf-8"
)
_CRASH_FILE = open(CRASH_PATH, "a", encoding="utf-8", buffering=1)
try:
    faulthandler.enable(file=_CRASH_FILE, all_threads=True)
except Exception:
    pass


def _handle_uncaught_exception(exc_type, exc_value, exc_tb):
    logging.critical("Unhandled exception", exc_info=(exc_type, exc_value, exc_tb))
    try:
        _CRASH_FILE.write("".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
    except Exception:
        pass


sys.excepthook = _handle_uncaught_exception

DB_PATH = APP_DIR / "kemtiz.db"
PLUGIN_DIR = APP_DIR / "plugins"
PLUGIN_DIR.mkdir(parents=True, exist_ok=True)
KEYRING_SERVICE = "KEMTIZ_FunPay"
AI_KEYRING_SERVICE = "KEMTIZ_FunPay_AI"
DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")


def db_connect():
    con = sqlite3.connect(DB_PATH, timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS accounts(
        account_key TEXT PRIMARY KEY, username TEXT NOT NULL, fp_id TEXT NOT NULL,
        currency TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS products(
        id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL DEFAULT '',
        name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
        cost REAL NOT NULL DEFAULT 0, price REAL NOT NULL DEFAULT 0,
        supplier_url TEXT NOT NULL DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS lot_costs(
        account_key TEXT NOT NULL, lot_id TEXT NOT NULL, lot_title TEXT NOT NULL DEFAULT '',
        cost_per_unit REAL NOT NULL DEFAULT 0, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(account_key, lot_id)
    );
    CREATE TABLE IF NOT EXISTS sales(
        account_key TEXT NOT NULL, order_id TEXT NOT NULL, sale_date TEXT NOT NULL,
        buyer TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '',
        subcategory TEXT NOT NULL DEFAULT '', amount INTEGER NOT NULL DEFAULT 1,
        revenue REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT '',
        PRIMARY KEY(account_key, order_id)
    );
    CREATE TABLE IF NOT EXISTS plugins(
        plugin_id TEXT PRIMARY KEY, name TEXT NOT NULL, version TEXT DEFAULT '1.0',
        plugin_type TEXT NOT NULL, path TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS app_settings(
        setting_key TEXT PRIMARY KEY, setting_value TEXT NOT NULL
    );
    """)
    con.commit()
    return con


def money(value, currency="₽"):
    if value is None:
        return "—"
    try:
        return f"{float(value):,.2f}".replace(",", " ").replace(".", ",") + (f" {currency}" if currency else "")
    except (TypeError, ValueError):
        return str(value)


def text_value(value):
    return "" if value is None else str(value)


def get_setting(key, default=""):
    with db_connect() as con:
        row = con.execute("SELECT setting_value FROM app_settings WHERE setting_key=?", (key,)).fetchone()
    return row["setting_value"] if row else default


def set_setting(key, value):
    with db_connect() as con:
        con.execute("INSERT INTO app_settings(setting_key,setting_value) VALUES(?,?) "
                    "ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value",
                    (key, str(value)))


def account_rows():
    with db_connect() as con:
        return [dict(row) for row in con.execute(
            "SELECT account_key,username,fp_id,currency FROM accounts ORDER BY username COLLATE NOCASE"
        ).fetchall()]


def safe_plugin_id(value):
    value = re.sub(r"[^a-zA-Z0-9_.-]+", "-", str(value or "")).strip("-.")
    return value[:64] or "plugin"


def _extract_form(form_html, account, subcategory):
    soup = BeautifulSoup(form_html, "lxml")
    form = soup.find("form", class_="form-offer-editor") or soup.find("form")
    if form is None:
        message = soup.find("p", class_="lead")
        raise RuntimeError(message.get_text(" ", strip=True) if message else
                           "FunPay не вернул форму создания лота для этой подкатегории.")
    values = {}
    for el in form.find_all("input"):
        name = el.get("name")
        if not name or name == "query":
            continue
        kind = (el.get("type") or "text").lower()
        if kind in ("submit", "button", "file", "image", "reset"):
            continue
        if kind == "checkbox":
            if el.has_attr("checked"):
                values[name] = "on"
            else:
                values[name] = ""
        elif kind == "radio":
            if el.has_attr("checked"):
                values[name] = el.get("value", "")
        else:
            values[name] = el.get("value", "")
    for el in form.find_all("textarea"):
        name = el.get("name")
        if name:
            values[name] = el.get_text()
    for el in form.find_all("select"):
        name = el.get("name")
        if not name:
            continue
        selected = el.find("option", selected=True) or el.find("option")
        values[name] = selected.get("value", "") if selected else ""
    values["node_id"] = str(subcategory.id)

    skip_names = {
        "fields[summary][ru]", "fields[summary][en]", "fields[desc][ru]",
        "fields[desc][en]", "fields[payment_msg][ru]", "fields[payment_msg][en]",
        "fields[images]", "price", "amount", "active", "auto_delivery",
        "deactivate_after_sale", "secrets", "csrf_token", "offer_id", "node_id",
        "game", "chip", "query"
    }
    dynamic = []
    for group in form.find_all("div", class_="form-group"):
        control = group.find(["input", "select", "textarea"])
        if not control:
            continue
        name = control.get("name")
        if not name or name in skip_names or name.startswith("fields[summary]") or name.startswith("fields[desc]"):
            continue
        kind = (control.get("type") or control.name or "text").lower()
        if kind in ("hidden", "submit", "button", "file", "image"):
            continue
        label_el = group.find("label")
        label = label_el.get_text(" ", strip=True).rstrip("*").strip() if label_el else name
        options = []
        if control.name == "select":
            options = [{"value": opt.get("value", ""),
                        "label": opt.get_text(" ", strip=True) or "— Не выбрано —"}
                       for opt in control.find_all("option") if opt.get("value") is not None]
        elif kind == "radio":
            options = []
            for radio in group.find_all("input", {"type": "radio"}):
                radio_label = group.find("label", attrs={"for": radio.get("id")}) if radio.get("id") else None
                options.append({"value": radio.get("value", ""),
                                "label": radio_label.get_text(" ", strip=True) if radio_label else radio.get("value", "")})
        required = ("required" in group.get("class", []) or control.has_attr("required")
                    or bool(label_el and (label_el.find("span", class_="text-danger") or "*" in label_el.get_text())))
        dynamic.append({
            "name": name, "label": label or name, "kind": kind,
            "value": values.get(name, ""), "options": options, "required": bool(required)
        })
    return values, dynamic, {
        "supports_amount": "amount" in values,
        "supports_auto_delivery": "auto_delivery" in values,
        "supports_active": "active" in values,
        "supports_title_ru": "fields[summary][ru]" in values,
        "supports_title_en": "fields[summary][en]" in values,
        "supports_description_ru": "fields[desc][ru]" in values,
        "supports_description_en": "fields[desc][en]" in values,
        "supports_text": any(name in values for name in (
            "fields[summary][ru]", "fields[summary][en]",
            "fields[desc][ru]", "fields[desc][en]"
        ))
    }


def _categories_for(account):
    result = []
    for cat in account.categories:
        subs = []
        for sub in cat.get_subcategories():
            subs.append({
                "id": int(sub.id), "name": sub.name,
                "type": "currency" if getattr(sub, "is_currency", False) else "common",
                "url": sub.public_link
            })
        result.append({"id": int(cat.id), "name": cat.name, "subcategories": subs})
    return result


class _SafeFormat(dict):
    def __missing__(self, key):
        return "{" + key + "}"


class ApiWorker(QThread):
    done = Signal(str, object)
    failed = Signal(str, str)

    def __init__(self, action, account_key=None, payload=None, token_override=None, user_agent=None):
        super().__init__()
        self.action = action
        self.account_key = account_key
        self.payload = payload or {}
        self.token_override = token_override
        self.user_agent = user_agent or DEFAULT_UA

    def _account(self):
        if Account is None:
            raise RuntimeError("FunPayAPI не загружена: " + (FUNPAY_IMPORT_ERROR or "неизвестная ошибка"))
        token = self.token_override
        if not token and self.account_key:
            token = keyring.get_password(KEYRING_SERVICE, self.account_key)
        if not token and self.account_key == "legacy":
            token = keyring.get_password(KEYRING_SERVICE, "golden_key")
        if not token:
            raise RuntimeError("Для выбранного аккаунта не найден golden_key. Подключи аккаунт заново.")
        account = Account(golden_key=token, user_agent=self.user_agent,
                          requests_timeout=25, locale="ru")
        account.get()
        return account

    def run(self):
        try:
            if self.action == "ai_generate":
                self.done.emit(self.action, self._generate_ai(self.payload))
                return

            account = self._account()
            if self.action == "connect":
                self.done.emit(self.action, {
                    "username": account.username, "id": str(account.id),
                    "currency": str(account.currency), "balance": account.total_balance,
                    "token": self.token_override, "user_agent": self.user_agent,
                    "categories": _categories_for(account)
                })
            elif self.action == "categories":
                self.done.emit(self.action, _categories_for(account))
            elif self.action == "lots":
                profile = account.get_user(account.id)
                rows = []
                for lot in profile.get_lots():
                    sub = lot.subcategory
                    category_name = sub.category.name if sub else "Без категории"
                    sub_name = sub.name if sub else ""
                    rows.append({
                        "id": str(lot.id), "title": lot.description or "",
                        "price": float(lot.price or 0), "amount": lot.amount,
                        "url": lot.public_link, "category": category_name,
                        "subcategory": sub_name,
                        "subcategory_id": int(sub.id) if sub else None,
                        "type": "currency" if sub and getattr(sub, "is_currency", False) else "common",
                        "active": bool(getattr(lot, "active", True)),
                        "auto": bool(getattr(lot, "auto", False))
                    })
                self.done.emit(self.action, rows)
            elif self.action == "new_lot_form":
                sub = account.get_subcategory(SubCategoryTypes.COMMON, int(self.payload["subcategory_id"]))
                if not sub:
                    raise RuntimeError("Подкатегория больше не найдена. Обнови список категорий.")
                response = account.method("get", f"lots/offerEdit?node={sub.id}", {}, {}, raise_not_200=True)
                values, dynamic, support = _extract_form(response.content.decode("utf-8", "replace"), account, sub)
                self.done.emit(self.action, {"fields": values, "dynamic": dynamic, "support": support, "kind": "common"})
            elif self.action == "calc":
                sub_type = SubCategoryTypes.CURRENCY if self.payload.get("type") == "currency" else SubCategoryTypes.COMMON
                result = account.calc(
                    sub_type,
                    subcategory_id=int(self.payload["subcategory_id"]) if sub_type == SubCategoryTypes.COMMON else None,
                    game_id=int(self.payload["category_id"]) if sub_type == SubCategoryTypes.CURRENCY else None,
                    price=float(self.payload["price"])
                )
                methods = [{"name": m.name or "Способ оплаты", "price": float(m.price),
                            "currency": str(m.currency)} for m in result.methods]
                self.done.emit(self.action, {"methods": methods, "commission_percent": result.commission_percent})
            elif self.action == "create_lot":
                sub_id = int(self.payload["subcategory_id"])
                cat_id = int(self.payload["category_id"])
                price = float(self.payload["price"])
                if self.payload.get("type") == "currency":
                    fields = account.get_chip_fields(sub_id)
                    used = []
                    for offer_id in fields.chip_offers:
                        suffix = offer_id.split("-")[3:]
                        if suffix and suffix[-1].isdigit():
                            used.append(int(suffix[-1]))
                    next_index = max(used, default=-1) + 1
                    offer_id = f"{account.id}-{cat_id}-{sub_id}-{next_index}"
                    fields.chip_offers[offer_id] = ChipOffer(
                        offer_id, active=True, price=price,
                        amount=int(self.payload["amount"]) if self.payload.get("amount_enabled") else None
                    )
                    account.save_chip(fields)
                else:
                    from FunPayAPI.types import Currency
                    sub = account.get_subcategory(SubCategoryTypes.COMMON, sub_id)
                    response = account.method("get", f"lots/offerEdit?node={sub_id}", {}, {}, raise_not_200=True)
                    raw, _dynamic, _support = _extract_form(response.content.decode("utf-8", "replace"), account, sub)
                    lot_fields = LotFields(0, raw, sub, account.currency)
                    if "fields[summary][ru]" in raw:
                        lot_fields.title_ru = self.payload.get("title_ru", "").strip()
                    if "fields[summary][en]" in raw:
                        lot_fields.title_en = self.payload.get("title_en", "").strip()
                    if "fields[desc][ru]" in raw:
                        lot_fields.description_ru = self.payload.get("description_ru", "").strip()
                    if "fields[desc][en]" in raw:
                        lot_fields.description_en = self.payload.get("description_en", "").strip()
                    if "fields[payment_msg][ru]" in raw:
                        lot_fields.payment_msg_ru = self.payload.get("payment_msg_ru", "")
                    if "fields[payment_msg][en]" in raw:
                        lot_fields.payment_msg_en = self.payload.get("payment_msg_en", "")
                    lot_fields.price = price
                    lot_fields.active = bool(self.payload.get("active", True))
                    if "amount" in raw:
                        lot_fields.amount = int(self.payload["amount"]) if self.payload.get("amount_enabled") else None
                    if "auto_delivery" in raw:
                        lot_fields.auto_delivery = bool(self.payload.get("auto_delivery"))
                    dynamic_values = self.payload.get("dynamic_values", {})
                    lot_fields.edit_fields({str(k): str(v) for k, v in dynamic_values.items()})
                    image_ids = []
                    for image_path in self.payload.get("images", []):
                        image_ids.append(account.upload_image(image_path, type_="offer"))
                    if image_ids:
                        lot_fields.images = image_ids
                    if lot_fields.auto_delivery is not None and lot_fields.auto_delivery:
                        lot_fields.secrets = [str(x).strip() for x in self.payload.get("secrets", []) if str(x).strip()]
                        if not lot_fields.secrets:
                            raise ValueError("Для автоматической выдачи добавь хотя бы один код или секрет, по одному на строку.")
                    account.save_lot(lot_fields)
                self.done.emit(self.action, {"saved": True, "message": "Запрос сохранения отправлен FunPay."})
            elif self.action == "chip_data":
                subcategory_id = int(self.payload["subcategory_id"])
                offer_id = str(self.payload["lot_id"])
                fields = account.get_chip_fields(subcategory_id)
                offer = fields.chip_offers.get(offer_id)
                if offer is None:
                    raise RuntimeError("Валютное предложение не найдено. Обнови список лотов.")
                self.done.emit(self.action, {
                    "lot_id": offer_id, "subcategory_id": subcategory_id,
                    "price": float(offer.price or 0), "amount": offer.amount,
                    "active": bool(offer.active), "min_sum": fields.min_sum
                })
            elif self.action == "edit_chip":
                subcategory_id = int(self.payload["subcategory_id"])
                offer_id = str(self.payload["lot_id"])
                fields = account.get_chip_fields(subcategory_id)
                offer = fields.chip_offers.get(offer_id)
                if offer is None:
                    raise RuntimeError("Валютное предложение не найдено. Обнови список лотов.")
                offer.price = float(self.payload["price"])
                offer.amount = int(self.payload["amount"]) if self.payload.get("amount_enabled") else None
                offer.active = bool(self.payload["active"])
                account.save_chip(fields)
                self.done.emit(self.action, {"saved": True, "lot_id": offer_id})
            elif self.action == "lot_data":
                fields = account.get_lot_fields(int(self.payload["lot_id"]))
                self.done.emit(self.action, {
                    "lot_id": int(self.payload["lot_id"]),
                    "title_ru": fields.title_ru, "title_en": fields.title_en,
                    "description_ru": fields.description_ru, "description_en": fields.description_en,
                    "payment_msg_ru": fields.payment_msg_ru, "payment_msg_en": fields.payment_msg_en,
                    "price": float(fields.price or 0), "amount": fields.amount,
                    "active": bool(fields.active), "type": "common"
                })
            elif self.action == "edit_lot":
                fields = account.get_lot_fields(int(self.payload["lot_id"]))
                fields.title_ru = self.payload["title_ru"]
                fields.title_en = self.payload["title_en"]
                fields.description_ru = self.payload["description_ru"]
                fields.description_en = self.payload["description_en"]
                fields.payment_msg_ru = self.payload.get("payment_msg_ru", "")
                fields.payment_msg_en = self.payload.get("payment_msg_en", "")
                fields.price = float(self.payload["price"])
                fields.active = bool(self.payload["active"])
                if self.payload.get("amount_enabled"):
                    fields.amount = int(self.payload["amount"])
                account.save_lot(fields)
                self.done.emit(self.action, {"saved": True, "lot_id": self.payload["lot_id"]})
            elif self.action == "delete_lot":
                if self.payload.get("type") == "currency":
                    offer_id = str(self.payload["lot_id"])
                    parts = offer_id.split("-")
                    if len(parts) < 4:
                        raise RuntimeError("Не удалось определить ID валютного предложения.")
                    fields = account.get_chip_fields(int(parts[2]))
                    offer = fields.chip_offers.get(offer_id)
                    if offer is None:
                        raise RuntimeError("Валютное предложение не найдено.")
                    offer.active = False
                    account.save_chip(fields)
                    self.done.emit(self.action, {"deleted": True, "deactivated": True, "lot_id": offer_id})
                else:
                    account.delete_lot(int(self.payload["lot_id"]))
                    self.done.emit(self.action, {"deleted": True, "lot_id": self.payload["lot_id"]})
            elif self.action == "finances":
                next_id = None
                sales = []
                for page in range(20):
                    next_id, batch, _locale, _subcategories = account.get_sales(start_from=next_id, include_refunded=False)
                    sales.extend(batch)
                    if not next_id or not batch:
                        break
                    time.sleep(0.25)
                details = {}
                ids = [str(x.id) for x in sales]
                for start in range(0, min(len(ids), 200), 10):
                    try:
                        chunk = ids[start:start + 10]
                        if chunk:
                            for order_id, order in account.get_orders_by_ids(*chunk).items():
                                details[str(order_id)] = getattr(order, "short_description", None) or ""
                    except Exception:
                        pass
                sale_rows = []
                for sale in sales:
                    date_value = sale.date.isoformat(sep=" ") if getattr(sale, "date", None) else datetime.now().isoformat(sep=" ")
                    sale_rows.append({
                        "id": str(sale.id), "date": date_value,
                        "buyer": sale.buyer_username or "", "title": details.get(str(sale.id)) or sale.description or "",
                        "subcategory": sale.subcategory_name or "",
                        "amount": int(sale.amount or 1), "revenue": float(sale.price or 0),
                        "status": str(sale.status)
                    })
                currency_code = account.currency.code if getattr(account.currency, "code", None) else ""
                balance = {
                    "total": float(account.total_balance or 0), "available": None,
                    "currency": currency_code.upper() if currency_code else str(account.currency)
                }
                try:
                    profile = account.get_user(account.id)
                    normal_lot = next((x for x in profile.get_lots()
                                       if x.subcategory and getattr(x.subcategory, "is_common", False)), None)
                    if normal_lot:
                        b = account.get_balance(int(normal_lot.id))
                        if currency_code:
                            balance = {
                                "total": getattr(b, "total_" + currency_code),
                                "available": getattr(b, "available_" + currency_code),
                                "currency": currency_code.upper()
                            }
                except Exception:
                    pass
                self.done.emit(self.action, {"sales": sale_rows, "balance": balance,
                                             "loaded_pages_limit": 20})
            else:
                raise RuntimeError("Неизвестная операция: " + self.action)
        except Exception as exc:
            self.failed.emit(self.action, f"{type(exc).__name__}: {exc}")

    @staticmethod
    def _generate_ai(payload):
        facts = payload.get("facts", {})
        context = dict(facts)
        for plugin in payload.get("plugins", []):
            if not plugin.get("enabled"):
                continue
            try:
                if plugin.get("type") == "json" and isinstance(plugin.get("listing_template"), dict):
                    template = plugin["listing_template"]
                    generated = {}
                    for key in ("short_ru", "description_ru", "short_en", "description_en"):
                        value = template.get(key)
                        if value is not None:
                            generated[key] = str(value).format_map(_SafeFormat(context))
                    if len(generated) == 4 and all(generated.values()):
                        return generated
                elif plugin.get("type") == "python":
                    entry = Path(plugin.get("path", ""))
                    if entry.is_file():
                        spec = importlib.util.spec_from_file_location("kemtiz_listing_plugin_" + plugin["id"], entry)
                        if spec and spec.loader:
                            module = importlib.util.module_from_spec(spec)
                            spec.loader.exec_module(module)
                            callback = getattr(module, "generate_listing", None)
                            if callable(callback):
                                generated = callback(dict(context))
                                if isinstance(generated, dict) and all(
                                    str(generated.get(key, "")).strip()
                                    for key in ("short_ru", "description_ru", "short_en", "description_en")
                                ):
                                    return {key: str(generated[key]) for key in
                                            ("short_ru", "description_ru", "short_en", "description_en")}
            except Exception:
                continue

        api_key = keyring.get_password(AI_KEYRING_SERVICE, "api_key") or ""
        endpoint = payload.get("endpoint", "https://api.openai.com/v1").rstrip("/")
        model = payload.get("model", "gpt-4o-mini")
        if not api_key:
            raise RuntimeError("Сначала укажи API-ключ ИИ во вкладке «Настройки».")
        prompt = (
            "Create a truthful marketplace listing from the supplied facts. Do not invent delivery "
            "times, guarantees, stock, platform permissions or included items. Return only valid JSON "
            "with keys short_ru, description_ru, short_en, description_en. Russian and English must "
            "both be complete. Organize detailed text with Description, Conditions, Rules sections. "
            "Facts: " + json.dumps(facts, ensure_ascii=False)
        )
        response = requests.post(
            endpoint + "/chat/completions",
            headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
            json={"model": model, "messages": [{"role": "user", "content": prompt}],
                  "temperature": 0.5},
            timeout=50
        )
        response.raise_for_status()
        body = response.json()
        text = body["choices"][0]["message"]["content"]
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            raise RuntimeError("ИИ не вернул JSON. Попробуй повторить генерацию.")
        return json.loads(match.group(0))


class AddAccountDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Подключить аккаунт FunPay")
        self.resize(520, 220)
        layout = QFormLayout(self)
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText("Вставь значение cookie golden_key")
        self.ua = QLineEdit(DEFAULT_UA)
        layout.addRow("golden_key", self.token)
        layout.addRow("User-Agent", self.ua)
        layout.addRow(QLabel("Ключ хранится в Windows Credential Manager. Никому его не отправляй."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Проверить и добавить")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)


class LotEditDialog(QDialog):
    def __init__(self, lot):
        super().__init__()
        self.setWindowTitle("Редактирование лота #" + str(lot["lot_id"]))
        self.resize(680, 720)
        form = QFormLayout(self)
        self.title_ru = QLineEdit(lot["title_ru"])
        self.title_en = QLineEdit(lot["title_en"])
        self.desc_ru = QTextEdit(); self.desc_ru.setPlainText(lot["description_ru"])
        self.desc_en = QTextEdit(); self.desc_en.setPlainText(lot["description_en"])
        self.msg_ru = QTextEdit(); self.msg_ru.setPlainText(lot["payment_msg_ru"])
        self.msg_en = QTextEdit(); self.msg_en.setPlainText(lot["payment_msg_en"])
        self.price = QDoubleSpinBox(); self.price.setRange(0.01, 100000000); self.price.setDecimals(2); self.price.setValue(lot["price"])
        self.amount_enabled = QCheckBox("Изменить количество")
        self.amount = QSpinBox(); self.amount.setRange(0, 100000000)
        if lot["amount"] is not None:
            self.amount_enabled.setChecked(True); self.amount.setValue(int(lot["amount"]))
        self.active = QCheckBox("Активный лот"); self.active.setChecked(lot["active"])
        form.addRow("Краткое описание — русский", self.title_ru)
        form.addRow("Краткое описание — English", self.title_en)
        form.addRow("Подробное описание — русский", self.desc_ru)
        form.addRow("Подробное описание — English", self.desc_en)
        form.addRow("Сообщение после оплаты — русский", self.msg_ru)
        form.addRow("Сообщение после оплаты — English", self.msg_en)
        form.addRow("Цена продавца", self.price)
        form.addRow(self.amount_enabled, self.amount)
        form.addRow(self.active)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def payload(self, lot_id):
        return {
            "lot_id": lot_id, "title_ru": self.title_ru.text().strip(),
            "title_en": self.title_en.text().strip(),
            "description_ru": self.desc_ru.toPlainText(),
            "description_en": self.desc_en.toPlainText(),
            "payment_msg_ru": self.msg_ru.toPlainText(),
            "payment_msg_en": self.msg_en.toPlainText(),
            "price": self.price.value(), "amount_enabled": self.amount_enabled.isChecked(),
            "amount": self.amount.value(), "active": self.active.isChecked()
        }


class ChipEditDialog(QDialog):
    def __init__(self, lot):
        super().__init__()
        self.lot = lot
        self.setWindowTitle("Редактирование валютного предложения")
        form = QFormLayout(self)
        self.price = QDoubleSpinBox(); self.price.setRange(0.01, 100000000); self.price.setDecimals(2); self.price.setValue(lot["price"])
        self.amount_enabled = QCheckBox("Указать количество")
        self.amount = QSpinBox(); self.amount.setRange(0, 100000000)
        if lot["amount"] is not None:
            self.amount_enabled.setChecked(True); self.amount.setValue(int(lot["amount"]))
        self.active = QCheckBox("Активно"); self.active.setChecked(lot["active"])
        form.addRow("Цена продавца", self.price)
        form.addRow(self.amount_enabled, self.amount)
        form.addRow(self.active)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); form.addRow(buttons)

    def payload(self):
        return {
            "lot_id": self.lot["lot_id"], "subcategory_id": self.lot["subcategory_id"],
            "price": self.price.value(), "amount_enabled": self.amount_enabled.isChecked(),
            "amount": self.amount.value(), "active": self.active.isChecked()
        }


class DynamicFieldPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.form = QFormLayout(self)
        self.widgets = {}
        self.definitions = []

    def clear_fields(self):
        while self.form.count():
            item = self.form.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        self.widgets.clear()
        self.definitions = []

    def set_definitions(self, definitions):
        self.clear_fields()
        self.definitions = definitions or []
        for definition in self.definitions:
            name = definition["name"]
            kind = definition.get("kind", "text")
            value = definition.get("value", "")
            if kind in ("select", "radio") and definition.get("options"):
                widget = QComboBox()
                for option in definition["options"]:
                    widget.addItem(option["label"], option["value"])
                index = widget.findData(value)
                if index >= 0:
                    widget.setCurrentIndex(index)
            elif kind == "checkbox":
                widget = QCheckBox()
                widget.setChecked(value == "on")
            elif kind == "textarea":
                widget = QTextEdit()
                widget.setPlainText(str(value))
                widget.setMaximumHeight(100)
            else:
                widget = QLineEdit(str(value))
            label = definition.get("label", name)
            if definition.get("required"):
                label += " *"
            self.form.addRow(label, widget)
            self.widgets[name] = widget

    def values(self):
        result = {}
        for definition in self.definitions:
            name = definition["name"]
            widget = self.widgets[name]
            if isinstance(widget, QComboBox):
                value = widget.currentData()
            elif isinstance(widget, QCheckBox):
                value = "on" if widget.isChecked() else ""
            elif isinstance(widget, QTextEdit):
                value = widget.toPlainText()
            else:
                value = widget.text()
            if definition.get("required") and not str(value).strip():
                raise ValueError("Заполни обязательное поле: " + definition.get("label", name))
            result[name] = str(value)
        return result


class PublishTab(QWidget):
    request = Signal(str, object)

    def __init__(self, parent):
        super().__init__(parent)
        self.owner = parent
        self.categories = []
        self.dynamic_values = {}
        self.image_paths = []
        self.form_support = {}
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.category = QComboBox()
        self.subcategory = QComboBox()
        top.addWidget(QLabel("Категория"))
        top.addWidget(self.category, 2)
        top.addWidget(QLabel("Подкатегория"))
        top.addWidget(self.subcategory, 3)
        root.addLayout(top)
        self.category.currentIndexChanged.connect(self.category_changed)
        self.subcategory.currentIndexChanged.connect(self.subcategory_changed)

        self.currency_hint = QLabel("")
        root.addWidget(self.currency_hint)
        self.dynamic_box = QGroupBox("Поля выбранной категории FunPay")
        self.dynamic_panel = DynamicFieldPanel()
        dyn_layout = QVBoxLayout(self.dynamic_box)
        dyn_layout.addWidget(self.dynamic_panel)
        root.addWidget(self.dynamic_box)

        self.lang_tabs = QTabWidget()
        ru = QWidget(); ru_form = QFormLayout(ru)
        self.title_ru = QLineEdit()
        self.desc_ru = QTextEdit()
        ru_form.addRow("Краткое описание (RU) *", self.title_ru)
        ru_form.addRow("Подробное описание (RU) *", self.desc_ru)
        en = QWidget(); en_form = QFormLayout(en)
        self.title_en = QLineEdit()
        self.desc_en = QTextEdit()
        en_form.addRow("Short description (EN) *", self.title_en)
        en_form.addRow("Detailed description (EN) *", self.desc_en)
        self.lang_tabs.addTab(ru, "По-русски")
        self.lang_tabs.addTab(en, "По-английски")
        root.addWidget(self.lang_tabs)

        self.msg_ru = QTextEdit(); self.msg_en = QTextEdit()
        self.msg_ru.setMaximumHeight(70); self.msg_en.setMaximumHeight(70)
        msg_box = QGroupBox("Сообщение покупателю после оплаты (необязательно)")
        msg_form = QFormLayout(msg_box)
        msg_form.addRow("Русский", self.msg_ru)
        msg_form.addRow("English", self.msg_en)
        root.addWidget(msg_box)

        row = QHBoxLayout()
        self.price = QDoubleSpinBox(); self.price.setRange(0.01, 100000000); self.price.setDecimals(2); self.price.setValue(100)
        self.quantity_enabled = QCheckBox("Указать наличие")
        self.quantity_enabled.setChecked(True)
        self.quantity = QSpinBox(); self.quantity.setRange(0, 100000000); self.quantity.setValue(1)
        self.auto_delivery = QCheckBox("Автоматическая выдача FunPay")
        self.secrets = QTextEdit()
        self.secrets.setPlaceholderText("Один код / ключ / секрет на каждой строке")
        self.secrets.setMaximumHeight(100)
        self.secrets_box = QGroupBox("Данные для автоматической выдачи")
        secrets_layout = QVBoxLayout(self.secrets_box)
        secrets_layout.addWidget(self.secrets)
        self.secrets_box.setVisible(False)
        self.auto_delivery.toggled.connect(self.secrets_box.setVisible)
        self.active = QCheckBox("Активный лот"); self.active.setChecked(True)
        row.addWidget(QLabel("Цена за 1 шт."))
        row.addWidget(self.price)
        row.addWidget(self.quantity_enabled)
        row.addWidget(self.quantity)
        root.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(self.auto_delivery)
        row2.addWidget(self.active)
        root.addLayout(row2)
        root.addWidget(self.secrets_box)

        images_row = QHBoxLayout()
        self.images_label = QLabel("Изображения не выбраны")
        choose_images = QPushButton("Добавить картинки")
        choose_images.clicked.connect(self.choose_images)
        images_row.addWidget(choose_images)
        images_row.addWidget(self.images_label, 1)
        root.addLayout(images_row)

        ai_row = QHBoxLayout()
        generate = QPushButton("Сгенерировать RU + EN с ИИ")
        generate.clicked.connect(self.generate_text)
        calc = QPushButton("Рассчитать цену покупателя")
        calc.clicked.connect(self.calculate)
        ai_row.addWidget(generate)
        ai_row.addWidget(calc)
        root.addLayout(ai_row)
        self.commission = QLabel("Выбери категорию, чтобы загрузить её параметры и рассчитать комиссию.")
        root.addWidget(self.commission)
        self.payment_table = QTableWidget(0, 2)
        self.payment_table.setHorizontalHeaderLabels(["Способ оплаты", "Цена покупателю"])
        self.payment_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.payment_table.setMaximumHeight(150)
        root.addWidget(self.payment_table)
        self.publish_button = QPushButton("Опубликовать лот на FunPay")
        self.publish_button.clicked.connect(self.publish)
        root.addWidget(self.publish_button)
        root.addStretch()
        self.price.editingFinished.connect(self.calculate)

    def set_categories(self, categories):
        self.categories = categories or []
        self.category.blockSignals(True)
        self.category.clear()
        for cat in self.categories:
            self.category.addItem(cat["name"], cat["id"])
        self.category.blockSignals(False)
        self.category_changed()

    def category_changed(self, *_):
        cat_id = self.category.currentData()
        category = next((x for x in self.categories if x["id"] == cat_id), None)
        self.subcategory.blockSignals(True)
        self.subcategory.clear()
        if category:
            for sub in category["subcategories"]:
                self.subcategory.addItem(sub["name"], sub)
        self.subcategory.blockSignals(False)
        self.subcategory_changed()

    def subcategory_changed(self, *_):
        sub = self.subcategory.currentData()
        self.dynamic_panel.clear_fields()
        self.payment_table.setRowCount(0)
        if not sub:
            self.currency_hint.setText("Сначала выбери подкатегорию.")
            return
        if sub["type"] == "currency":
            self.currency_hint.setText("Категория валюты/чипсов: используются специальные поля FunPay. Автоматическая выдача для этого типа формы отключена.")
            self.dynamic_box.setVisible(False)
            self.quantity_enabled.setVisible(True)
            self.quantity.setVisible(True)
            self.quantity_enabled.setChecked(True)
            self.auto_delivery.setVisible(False)
            self.secrets_box.setVisible(False)
        else:
            self.currency_hint.setText("Поля ниже получены из формы выбранной категории FunPay.")
            self.dynamic_box.setVisible(True)
            self.auto_delivery.setVisible(True)
            self.secrets_box.setVisible(self.auto_delivery.isChecked())
            self.owner.start_api("new_lot_form", {"subcategory_id": sub["id"]})

    def set_dynamic_form(self, data):
        if data.get("kind") == "common":
            self.dynamic_panel.set_definitions(data.get("dynamic", []))
            support = data.get("support", {})
            self.form_support = dict(support)
            supports_text = bool(support.get("supports_text"))
            self.lang_tabs.setVisible(supports_text)
            self.lang_tabs.setTabText(0, "По-русски")
            self.lang_tabs.setTabText(1, "По-английски")
            supports_amount = bool(support.get("supports_amount"))
            supports_auto = bool(support.get("supports_auto_delivery"))
            self.quantity_enabled.setVisible(supports_amount)
            self.quantity.setVisible(supports_amount)
            self.quantity_enabled.setChecked(supports_amount)
            if not supports_amount:
                self.quantity_enabled.setChecked(False)
            self.auto_delivery.setVisible(supports_auto)
            if not supports_auto:
                self.auto_delivery.setChecked(False)
            self.secrets_box.setVisible(supports_auto and self.auto_delivery.isChecked())
        self.calculate()

    def choose_images(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Выбрать изображения", "", "Изображения (*.png *.jpg *.jpeg *.webp)")
        if paths:
            self.image_paths = paths[:10]
            self.images_label.setText(", ".join(Path(x).name for x in self.image_paths))

    def calculate(self):
        sub = self.subcategory.currentData()
        if not sub or not self.owner.current_account_key:
            return
        self.owner.start_api("calc", {
            "subcategory_id": sub["id"], "category_id": self.category.currentData(),
            "type": sub["type"], "price": self.price.value()
        })

    def show_calculation(self, data):
        # User-provided observed FunPay ratio: 100 RUB seller price -> 122 RUB buyer price.
        seller_price = float(self.price.value())
        buyer_price = round(seller_price * 1.22, 2)
        self.payment_table.setRowCount(1)
        self.payment_table.setItem(0, 0, QTableWidgetItem("Цена для покупателя (единый расчёт)"))
        self.payment_table.setItem(0, 1, QTableWidgetItem(money(buyer_price)))
        self.commission.setText(
            "Надбавка к цене продавца: 22%. Например, 100 ₽ продавцу → 122 ₽ покупателю. "
            "Это +22% к цене продавца; доля надбавки в цене покупателя — 18,03%."
        )

    def generate_text(self):
        try:
            dynamic_fields = self.dynamic_panel.values()
        except Exception:
            dynamic_fields = {}
        if not self.form_support.get("supports_text", True):
            QMessageBox.information(self, "ИИ", "В выбранной категории FunPay нет полей описания. Заполни только обязательные параметры категории.")
            return
        facts = {
            "game": self.category.currentText(), "category": self.subcategory.currentText(),
            "short_description": self.title_ru.text(), "details": self.desc_ru.toPlainText(),
            "payment_message": self.msg_ru.toPlainText(), "category_attributes": dynamic_fields
        }
        self.owner.start_api("ai_generate", {
            "facts": facts,
            "plugins": [dict(x) for x in self.owner.plugin_cache if x.get("enabled")],
            "endpoint": self.owner.ai_endpoint.text().strip() or "https://api.openai.com/v1",
            "model": self.owner.ai_model.text().strip() or "gpt-4o-mini"
        })

    def publish(self):
        try:
            sub = self.subcategory.currentData()
            if not sub:
                raise ValueError("Выбери категорию и подкатегорию.")
            payload = {
                "category_id": int(self.category.currentData()),
                "subcategory_id": int(sub["id"]), "type": sub["type"],
                "price": self.price.value(), "amount_enabled": self.quantity_enabled.isChecked(),
                "amount": self.quantity.value(), "active": self.active.isChecked(),
                "auto_delivery": self.auto_delivery.isChecked(), "images": list(self.image_paths),
                "secrets": [line.strip() for line in self.secrets.toPlainText().splitlines() if line.strip()]
            }
            if sub["type"] == "common":
                payload.update({
                    "title_ru": self.title_ru.text().strip(), "title_en": self.title_en.text().strip(),
                    "description_ru": self.desc_ru.toPlainText().strip(),
                    "description_en": self.desc_en.toPlainText().strip(),
                    "payment_msg_ru": self.msg_ru.toPlainText(),
                    "payment_msg_en": self.msg_en.toPlainText(),
                    "dynamic_values": self.dynamic_panel.values(),
                    "form_support": dict(self.form_support)
                })
                required = []
                for key, field in (
                    ("title_ru", "supports_title_ru"), ("title_en", "supports_title_en"),
                    ("description_ru", "supports_description_ru"), ("description_en", "supports_description_en")
                ):
                    if self.form_support.get(field):
                        required.append(key)
                if any(not payload[k] for k in required):
                    raise ValueError("Заполни только те языковые поля, которые требует выбранная категория FunPay.")
            if payload["price"] <= 0:
                raise ValueError("Цена должна быть больше нуля.")
            if payload["auto_delivery"] and not payload["secrets"]:
                raise ValueError("Добавь хотя бы один код для автоматической выдачи.")
            self.owner.start_api("create_lot", payload)
        except Exception as exc:
            QMessageBox.warning(self, "Проверь данные", str(exc))


class AutomationThread(QThread):
    status = Signal(str)
    error = Signal(str)
    message_sent = Signal(str)

    def __init__(self, account_key, mode, fixed_text, interval, after_purchase,
                 plugins, ai_config):
        super().__init__()
        self.account_key = account_key
        self.mode = mode
        self.fixed_text = fixed_text
        self.interval = max(10, int(interval))
        self.after_purchase = after_purchase
        self.plugins = plugins
        self.ai_config = ai_config
        self._running = True
        self.processed = set()

    def stop(self):
        self._running = False
        self.requestInterruption()

    def run(self):
        try:
            token = keyring.get_password(KEYRING_SERVICE, self.account_key)
            if not token:
                raise RuntimeError("Не найден golden_key выбранного аккаунта.")
            account = Account(golden_key=token, user_agent=DEFAULT_UA, requests_timeout=25, locale="ru")
            account.get()
            runner = Runner(account)
            self.status.emit("Автоматизация подключена. Ожидание новых событий…")
            while self._running and not self.isInterruptionRequested():
                try:
                    update = runner.get_updates()
                    events = runner.parse_updates(update.get("objects", []))
                    for event in events:
                        if not self._running:
                            break
                        if NewMessageEvent and isinstance(event, NewMessageEvent):
                            msg = event.message
                            if msg.author_id == account.id or not msg.text:
                                continue
                            marker = (str(msg.chat_id), int(msg.id))
                            if marker in self.processed:
                                continue
                            self.processed.add(marker)
                            reply = self._make_reply(msg, event)
                            if reply:
                                account.send_message(msg.chat_id, reply,
                                    chat_name=msg.chat_name, interlocutor_id=msg.interlocutor_id)
                                self.message_sent.emit("Ответ отправлен: " + str(msg.chat_name or msg.chat_id))
                        elif NewOrderEvent and isinstance(event, NewOrderEvent) and self.after_purchase:
                            order = event.order
                            reply = self._make_order_reply(order)
                            if reply:
                                account.send_message(order.chat_id, reply,
                                    chat_name=order.buyer_username, interlocutor_id=order.buyer_id)
                                self.message_sent.emit("Отправлено сообщение после заказа #" + str(order.id))
                except Exception as exc:
                    self.error.emit(f"Событие FunPay: {type(exc).__name__}: {exc}")
                for _ in range(self.interval):
                    if not self._running or self.isInterruptionRequested():
                        break
                    time.sleep(1)
            self.status.emit("Автоматизация остановлена.")
        except Exception as exc:
            self.error.emit(f"{type(exc).__name__}: {exc}")
            self.status.emit("Автоматизация завершилась с ошибкой.")

    @staticmethod
    def _format(template, data):
        try:
            return template.format(**data)
        except Exception:
            return template

    def _make_reply(self, message, event):
        context = {
            "buyer": message.chat_name or "",
            "text": message.text or "",
            "chat_id": message.chat_id
        }
        if self.mode == "fixed":
            return self._format(self.fixed_text, context) if self.fixed_text.strip() else None
        if self.mode == "ai":
            return self._ai_reply(message)
        for plugin in self.plugins:
            if not plugin.get("enabled"):
                continue
            try:
                if plugin["type"] == "json":
                    for rule in plugin.get("rules", []):
                        pattern = str(rule.get("pattern", ""))
                        text = message.text or ""
                        match = rule.get("match", "contains")
                        haystack = text if rule.get("case_sensitive") else text.lower()
                        needle = pattern if rule.get("case_sensitive") else pattern.lower()
                        matched = (haystack == needle if match == "equals" else
                                   haystack.startswith(needle) if match == "starts_with" else
                                   bool(re.search(pattern, text, re.I if not rule.get("case_sensitive") else 0)) if match == "regex" else
                                   needle in haystack)
                        if matched:
                            return self._format(str(rule.get("reply", "")), context)
                elif plugin["type"] == "python":
                    entry = Path(plugin["path"])
                    spec = importlib.util.spec_from_file_location("kemtiz_plugin_" + plugin["id"], entry)
                    if not spec or not spec.loader:
                        continue
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    callback = getattr(module, "on_message", None)
                    if callable(callback):
                        result = callback(message, context)
                        if result:
                            return str(result)
            except Exception as exc:
                self.error.emit(f"Плагин {plugin.get('name', plugin['id'])}: {exc}")
        return None

    def _make_order_reply(self, order):
        context = {
            "buyer": order.buyer_username or "",
            "product": order.description or "",
            "order_id": order.id
        }
        if self.mode == "fixed":
            return self._format(self.fixed_text, context) if self.fixed_text.strip() else None
        if self.mode == "ai":
            return self._ai_order_reply(order)
        for plugin in self.plugins:
            if not plugin.get("enabled"):
                continue
            try:
                if plugin["type"] == "json":
                    for rule in plugin.get("order_rules", []):
                        pattern = str(rule.get("pattern", ""))
                        haystack = (order.description or "").casefold()
                        needle = pattern.casefold()
                        matched = (haystack == needle if rule.get("match") == "equals" else
                                   haystack.startswith(needle) if rule.get("match") == "starts_with" else
                                   needle in haystack)
                        if matched:
                            return self._format(str(rule.get("reply", "")), context)
                elif plugin["type"] == "python":
                    entry = Path(plugin["path"])
                    spec = importlib.util.spec_from_file_location("kemtiz_plugin_" + plugin["id"], entry)
                    if not spec or not spec.loader:
                        continue
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    callback = getattr(module, "on_order", None)
                    if callable(callback):
                        result = callback(order, context)
                        if result:
                            return str(result)
            except Exception as exc:
                self.error.emit(f"Плагин {plugin.get('name', plugin['id'])}: {exc}")
        return None

    def _ai_order_reply(self, order):
        key = keyring.get_password(AI_KEYRING_SERVICE, "api_key") or ""
        if not key:
            return None
        endpoint = self.ai_config.get("endpoint", "https://api.openai.com/v1").rstrip("/")
        model = self.ai_config.get("model", "gpt-4o-mini")
        system_text = self.ai_config.get("system", "Ты помощник продавца цифровых товаров. Не проси пароли и платёжные данные; не выдумывай факт выдачи.")
        response = requests.post(endpoint + "/chat/completions",
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
            json={"model": model, "messages": [
                {"role": "system", "content": system_text},
                {"role": "user", "content": "Новый оплаченный заказ #" + str(order.id) +
                 " от " + str(order.buyer_username) + ". Товар: " + str(order.description) +
                 ". Составь краткое сообщение покупателю о дальнейших действиях, не утверждая, что товар уже выдан."}
            ], "temperature": 0.3}, timeout=35)
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"].strip()

    def _ai_reply(self, message):
        key = keyring.get_password(AI_KEYRING_SERVICE, "api_key") or ""
        if not key:
            return None
        endpoint = self.ai_config.get("endpoint", "https://api.openai.com/v1").rstrip("/")
        model = self.ai_config.get("model", "gpt-4o-mini")
        system_text = self.ai_config.get("system", "Ты вежливый помощник продавца цифровых товаров. Не проси пароли и платёжные данные. Не обещай того, чего продавец не подтвердил. При спорных вопросах передай диалог человеку.")
        response = requests.post(endpoint + "/chat/completions",
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
            json={"model": model, "messages": [
                {"role": "system", "content": system_text},
                {"role": "user", "content": "Покупатель " + str(message.chat_name) + ": " + str(message.text)}
            ], "temperature": 0.3}, timeout=35)
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"].strip()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1420, 900)
        self.settings = QSettings("KEMTIZ", "FunPay")
        self.user_agent = self.settings.value("user_agent", DEFAULT_UA)
        self.current_account_key = get_setting("active_account", "")
        self.worker = None
        self.api_queue = []
        self.automation_worker = None
        self.lots_data = []
        self.finance_balance = {}
        self.category_cache = []
        self.plugin_cache = []
        self._loading_accounts = False

        self.tabs = QTabWidget()
        self.setCentralWidget(self._build_central())
        self._apply_theme()
        self.load_accounts()
        if self.current_account_key:
            self.start_api("categories", {})
        else:
            old_token = keyring.get_password(KEYRING_SERVICE, "golden_key")
            if old_token:
                self.statusBar().showMessage("Найден старый токен KEMTIZ. Добавь его как аккаунт в разделе «Аккаунт».")
        self.statusBar().showMessage("Готово. Подключи аккаунт FunPay.")

    def _build_central(self):
        base = QWidget()
        layout = QVBoxLayout(base)
        header = QHBoxLayout()
        brand = QLabel("<b style='font-size:20px'>KEMTIZ</b> <span style='color:#27c6b3'>FUNPAY</span>")
        header.addWidget(brand)
        header.addStretch()
        header.addWidget(QLabel("Активный аккаунт:"))
        self.account_selector = QComboBox()
        self.account_selector.setMinimumWidth(220)
        self.account_selector.currentIndexChanged.connect(self.account_selected)
        header.addWidget(self.account_selector)
        refresh = QPushButton("Обновить данные")
        refresh.clicked.connect(self.refresh_all)
        header.addWidget(refresh)
        layout.addLayout(header)

        self.tabs.addTab(self._build_lots_tab(), "Активные лоты")
        self.tabs.addTab(self._build_accounts_tab(), "Аккаунт")
        self.tabs.addTab(self._build_plugins_tab(), "Плагины")
        self.tabs.addTab(self._build_settings_tab(), "Настройки")
        self.publish_tab = PublishTab(self)
        self.tabs.addTab(self.publish_tab, "Выставить лот")
        self.tabs.addTab(self._build_finances_tab(), "Финансы")
        self.tabs.addTab(self._build_automation_tab(), "Автоматизация")
        layout.addWidget(self.tabs)
        return base

    def _build_lots_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        bar = QHBoxLayout()
        refresh = QPushButton("Загрузить активные лоты"); refresh.clicked.connect(self.load_lots)
        edit = QPushButton("Изменить"); edit.clicked.connect(self.edit_selected_lot)
        delete = QPushButton("Удалить"); delete.clicked.connect(self.delete_selected_lot)
        cost = QPushButton("Указать закупочную цену"); cost.clicked.connect(self.set_selected_lot_cost)
        open_button = QPushButton("Открыть в браузере"); open_button.clicked.connect(self.open_selected_lot)
        for button in (refresh, edit, delete, cost, open_button):
            bar.addWidget(button)
        root.addLayout(bar)
        self.lots_table = QTableWidget(0, 8)
        self.lots_table.setHorizontalHeaderLabels(["ID", "Категория", "Подкатегория", "Краткое описание", "Цена продавца", "Наличие", "Статус", "Автовыдача"])
        self.lots_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.lots_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.lots_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.lots_table.doubleClicked.connect(self.open_selected_lot)
        root.addWidget(self.lots_table)
        root.addWidget(QLabel("Лоты отсортированы по категориям FunPay. Двойной щелчок открывает публичную страницу лота."))
        return w

    def _build_accounts_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        bar = QHBoxLayout()
        add = QPushButton("Добавить аккаунт"); add.clicked.connect(self.add_account)
        verify = QPushButton("Проверить выбранный"); verify.clicked.connect(self.verify_selected_account)
        activate = QPushButton("Сделать активным"); activate.clicked.connect(self.activate_selected_account)
        remove = QPushButton("Удалить аккаунт"); remove.clicked.connect(self.remove_selected_account)
        browser = QPushButton("Открыть FunPay в браузере"); browser.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://funpay.com/")))
        for btn in (add, verify, activate, remove, browser):
            bar.addWidget(btn)
        root.addLayout(bar)
        self.accounts_list = QListWidget()
        self.accounts_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.accounts_list.setUniformItemSizes(True)
        root.addWidget(self.accounts_list)
        root.addWidget(QLabel("Можно подключить несколько аккаунтов. golden_key хранится отдельно в Windows Credential Manager и не записывается в SQLite."))
        return w

    def _build_plugins_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        bar = QHBoxLayout()
        install = QPushButton("Установить плагин (.zip / .json / .py)"); install.clicked.connect(self.install_plugin)
        edit = QPushButton("Изменить выбранный"); edit.clicked.connect(self.open_selected_plugin)
        toggle = QPushButton("Включить / выключить"); toggle.clicked.connect(self.toggle_plugin)
        remove = QPushButton("Удалить"); remove.clicked.connect(self.remove_plugin)
        folder = QPushButton("Открыть папку плагинов"); folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(PLUGIN_DIR))))
        for btn in (install, edit, toggle, remove, folder):
            bar.addWidget(btn)
        root.addLayout(bar)
        self.plugins_table = QTableWidget(0, 5)
        self.plugins_table.setHorizontalHeaderLabels(["Название", "ID", "Версия", "Тип", "Состояние"])
        self.plugins_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.plugins_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.plugins_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        root.addWidget(self.plugins_table)
        root.addWidget(QLabel("JSON-плагины используют правила команд. Python-плагины расширяемые, но запускают код автора с правами текущего пользователя Windows — устанавливай только доверенные файлы."))
        self.load_plugins()
        return w

    def _build_settings_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        form = QFormLayout()
        self.theme = QComboBox(); self.theme.addItems(["Тёмная", "Светлая"])
        self.theme.setCurrentText(self.settings.value("theme", "Тёмная"))
        self.ai_endpoint = QLineEdit(self.settings.value("ai_endpoint", "https://api.openai.com/v1"))
        self.ai_model = QLineEdit(self.settings.value("ai_model", "gpt-4o-mini"))
        self.ai_key = QLineEdit()
        self.ai_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ai_key.setPlaceholderText("Вставь API-ключ ИИ (хранится в Credential Manager)")
        self.ai_system = QTextEdit(self.settings.value("ai_system", "Ты вежливый помощник продавца. Не проси пароли и платёжные данные. Не выдумывай условия заказа."))
        self.ai_system.setMaximumHeight(100)
        self.poll_interval = QSpinBox(); self.poll_interval.setRange(10, 300)
        self.poll_interval.setValue(int(self.settings.value("poll_interval", 20)))
        form.addRow("Тема", self.theme)
        form.addRow("AI API endpoint", self.ai_endpoint)
        form.addRow("AI model", self.ai_model)
        form.addRow("AI API key", self.ai_key)
        form.addRow("Инструкция ИИ для чатов", self.ai_system)
        form.addRow("Интервал проверки сообщений (сек.)", self.poll_interval)
        root.addLayout(form)
        save = QPushButton("Сохранить настройки"); save.clicked.connect(self.save_settings)
        root.addWidget(save)
        root.addWidget(QLabel("ИИ-генерация требует собственного API-ключа и оплачиваемого доступа провайдера. Без ключа автоматическая ИИ-генерация не запускается."))
        root.addStretch()
        return w

    def _build_finances_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        top = QHBoxLayout()
        refresh = QPushButton("Синхронизировать продажи и баланс"); refresh.clicked.connect(self.load_finances)
        self.finance_range = QComboBox()
        self.finance_range.addItems(["Сегодня", "7 дней", "30 дней", "Год", "Всё время"])
        self.finance_range.currentIndexChanged.connect(self.update_finance_view)
        top.addWidget(refresh); top.addStretch(); top.addWidget(QLabel("Период")); top.addWidget(self.finance_range)
        root.addLayout(top)
        grid = QGridLayout()
        self.fin_total = QLabel("—"); self.fin_available = QLabel("—")
        self.fin_hold = QLabel("—"); self.fin_revenue = QLabel("—")
        self.fin_cost = QLabel("—"); self.fin_profit = QLabel("—")
        self.fin_best = QLabel("—"); self.fin_withdrawn = QLabel("Не предоставляется API")
        for idx, (title, label) in enumerate([
            ("Баланс", self.fin_total), ("Доступно к выводу", self.fin_available),
            ("Недоступно / в обработке", self.fin_hold), ("Выручка за период", self.fin_revenue),
            ("Известная себестоимость", self.fin_cost), ("Прибыль по учтённым затратам", self.fin_profit),
            ("Самый продаваемый товар", self.fin_best), ("Выведено за период", self.fin_withdrawn)
        ]):
            box = QGroupBox(title); box_layout = QVBoxLayout(box); label.setStyleSheet("font-size:18px;font-weight:600"); box_layout.addWidget(label)
            grid.addWidget(box, idx // 4, idx % 4)
        root.addLayout(grid)
        self.sales_table = QTableWidget(0, 8)
        self.sales_table.setHorizontalHeaderLabels(["Дата", "Заказ", "Покупатель", "Товар", "Кол-во", "Выручка", "Себестоимость", "Прибыль"])
        self.sales_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.sales_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        root.addWidget(self.sales_table)
        root.addWidget(QLabel("Прибыль рассчитывается только для продаж, которым сопоставлена закупочная цена. Неизвестная себестоимость не считается нулевой."))
        return w

    def _build_automation_tab(self):
        w = QWidget(); root = QVBoxLayout(w)
        form = QFormLayout()
        self.auto_mode = QComboBox()
        self.auto_mode.addItem("Ответы через плагины и команды", "plugins")
        self.auto_mode.addItem("Один заготовленный текст", "fixed")
        self.auto_mode.addItem("Автоматический ИИ", "ai")
        self.auto_text = QTextEdit()
        self.auto_text.setPlaceholderText("Например: Здравствуйте! Напишите, пожалуйста, ваш игровой ID. Переменные: {buyer}, {product}, {order_id}")
        self.auto_text.setMaximumHeight(120)
        self.after_purchase = QCheckBox("Отправлять сообщение после нового заказа")
        form.addRow("Режим общения", self.auto_mode)
        form.addRow("Заготовленный текст / шаблон", self.auto_text)
        form.addRow(self.after_purchase)
        root.addLayout(form)
        buttons = QHBoxLayout()
        self.auto_start = QPushButton("Запустить автоматизацию"); self.auto_start.clicked.connect(self.start_automation)
        self.auto_stop = QPushButton("Остановить"); self.auto_stop.setEnabled(False); self.auto_stop.clicked.connect(self.stop_automation)
        buttons.addWidget(self.auto_start); buttons.addWidget(self.auto_stop)
        root.addLayout(buttons)
        self.auto_status = QLabel("Автоматизация выключена.")
        root.addWidget(self.auto_status)
        root.addWidget(QLabel("Режим плагинов отвечает только при совпадении команды/правила. Режим ИИ требует API-ключ. Автоответы могут отправлять реальные сообщения покупателям — сначала проверяй настройки на тестовом чате."))
        root.addStretch()
        return w

    def _apply_theme(self):
        dark = self.settings.value("theme", "Тёмная") == "Тёмная"
        if dark:
            self.setStyleSheet("""
            QWidget { background:#111827; color:#e5e7eb; font-size:10pt; }
            QLineEdit,QTextEdit,QComboBox,QSpinBox,QDoubleSpinBox,QTableWidget,QListWidget {
                background:#1f2937; color:#f9fafb; border:1px solid #374151; border-radius:5px; padding:6px;
            }
            QPushButton { background:#177e89; color:white; border:0; border-radius:6px; padding:8px 12px; }
            QPushButton:hover { background:#1e9aa4; } QPushButton:disabled { background:#4b5563; }
            QTabWidget::pane { border:1px solid #374151; } QTabBar::tab { background:#1f2937; padding:10px 14px; }
            QTabBar::tab:selected { background:#177e89; } QGroupBox { border:1px solid #374151; margin-top:10px; padding:8px; }
            QHeaderView::section { background:#263244; color:#f9fafb; padding:6px; border:0; }
            """)
        else:
            self.setStyleSheet("")

    def start_api(self, action, payload=None, token_override=None, account_key=None):
        key = account_key if account_key is not None else self.current_account_key
        if action not in ("ai_generate", "connect") and not key:
            QMessageBox.warning(self, "Нет аккаунта", "Сначала подключи и выбери аккаунт FunPay.")
            self.tabs.setCurrentIndex(1)
            return
        request = (action, dict(payload or {}), token_override, key, self.user_agent)
        if self.worker and self.worker.isRunning():
            if action in ("calc", "new_lot_form"):
                self.api_queue = [item for item in self.api_queue if item[0] != action]
            self.api_queue.append(request)
            self.statusBar().showMessage("Запрос добавлен в очередь: " + action)
            return
        self._launch_api(request)

    def _launch_api(self, request):
        action, payload, token_override, key, user_agent = request
        self.worker = ApiWorker(action, key, payload, token_override, user_agent)
        self.worker.done.connect(self.on_api_done)
        self.worker.failed.connect(self.on_api_failed)
        self.worker.finished.connect(self._worker_finished)
        self.worker.start()
        self.statusBar().showMessage("Выполняется запрос: " + action)

    def _worker_finished(self):
        self.worker = None
        if self.api_queue:
            self._launch_api(self.api_queue.pop(0))

    def on_api_done(self, action, data):
        self.statusBar().showMessage("Готово: " + action, 5000)
        if action == "connect":
            key = str(data["id"])
            keyring.set_password(KEYRING_SERVICE, key, data.get("token") or "")
            with db_connect() as con:
                con.execute("INSERT INTO accounts(account_key,username,fp_id,currency) VALUES(?,?,?,?) "
                            "ON CONFLICT(account_key) DO UPDATE SET username=excluded.username,currency=excluded.currency",
                            (key, data["username"], key, data["currency"]))
            self.current_account_key = key
            set_setting("active_account", key)
            self.user_agent = data.get("user_agent") or DEFAULT_UA
            self.settings.setValue("user_agent", self.user_agent)
            self.load_accounts()
            self.publish_tab.set_categories(data.get("categories", []))
            self.category_cache = data.get("categories", [])
            QMessageBox.information(self, "Аккаунт подключён", f"{data['username']} успешно подключён.")
            self.load_lots()
        elif action == "categories":
            self.category_cache = data
            self.publish_tab.set_categories(data)
        elif action == "lots":
            self.lots_data = sorted(data, key=lambda x: (x["category"].lower(), x["subcategory"].lower(), x["title"].lower()))
            self.lots_table.setRowCount(len(self.lots_data))
            for i, lot in enumerate(self.lots_data):
                vals = [lot["id"], lot["category"], lot["subcategory"], lot["title"],
                        money(lot["price"]), lot["amount"] if lot["amount"] is not None else "—",
                        "Активен" if lot["active"] else "Неактивен", "Да" if lot["auto"] else "Нет"]
                for j, value in enumerate(vals):
                    self.lots_table.setItem(i, j, QTableWidgetItem(str(value)))
            self.statusBar().showMessage(f"Загружено лотов: {len(data)}", 5000)
        elif action == "new_lot_form":
            self.publish_tab.set_dynamic_form(data)
        elif action == "calc":
            self.publish_tab.show_calculation(data)
        elif action == "create_lot":
            QMessageBox.information(self, "Отправлено", "FunPay принял ответ на сохранение. Обновляю список лотов.")
            self.load_lots()
        elif action == "chip_data":
            dlg = ChipEditDialog(data)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.start_api("edit_chip", dlg.payload())
        elif action == "edit_chip":
            QMessageBox.information(self, "Готово", f"Валютное предложение {data['lot_id']} обновлено.")
            self.load_lots()
        elif action == "lot_data":
            dlg = LotEditDialog(data)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.start_api("edit_lot", dlg.payload(data["lot_id"]))
        elif action == "edit_lot":
            QMessageBox.information(self, "Готово", f"Лот #{data['lot_id']} обновлён.")
            self.load_lots()
        elif action == "delete_lot":
            message = "Валютное предложение снято с публикации." if data.get("deactivated") else f"Лот #{data['lot_id']} удалён."
            QMessageBox.information(self, "Готово", message)
            self.load_lots()
        elif action == "finances":
            key = self.current_account_key
            with db_connect() as con:
                for sale in data["sales"]:
                    con.execute("INSERT OR REPLACE INTO sales(account_key,order_id,sale_date,buyer,title,subcategory,amount,revenue,status) "
                                "VALUES(?,?,?,?,?,?,?,?,?)",
                                (key, sale["id"], sale["date"], sale["buyer"], sale["title"],
                                 sale["subcategory"], sale["amount"], sale["revenue"], sale["status"]))
            self.finance_balance = data.get("balance", {})
            self.update_finance_view()
            self._show_balance()
        elif action == "ai_generate":
            self.publish_tab.title_ru.setText(data.get("short_ru", ""))
            self.publish_tab.desc_ru.setPlainText(data.get("description_ru", ""))
            self.publish_tab.title_en.setText(data.get("short_en", ""))
            self.publish_tab.desc_en.setPlainText(data.get("description_en", ""))
            QMessageBox.information(self, "ИИ", "Черновики на русском и английском созданы. Проверь факты и отредактируй перед публикацией.")

    def on_api_failed(self, action, error):
        self.statusBar().showMessage("Ошибка: " + action, 5000)
        QMessageBox.critical(self, "Ошибка KEMTIZ / FunPay", error)

    def load_accounts(self):
        rows = account_rows()
        self._loading_accounts = True
        self.account_selector.blockSignals(True)
        try:
            self.account_selector.clear()
            self.accounts_list.clear()
            for row in rows:
                key = str(row["account_key"])
                is_active = key == str(self.current_account_key)
                label = (
                    f"{row['username']}  |  ID: {row['fp_id']}  |  "
                    f"{row['currency']}  |  {'Активен' if is_active else 'Подключён'}"
                )
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, key)
                self.accounts_list.addItem(item)
                self.account_selector.addItem(
                    f"{row['username']} (ID {row['fp_id']})", key
                )
            idx = self.account_selector.findData(self.current_account_key)
            if idx >= 0:
                self.account_selector.setCurrentIndex(idx)
            else:
                self.account_selector.setCurrentIndex(-1)
        finally:
            self.account_selector.blockSignals(False)
            self._loading_accounts = False

    def account_selected(self, index):
        if self._loading_accounts or index < 0:
            return
        key = self.account_selector.currentData()
        if not key or key == self.current_account_key:
            return
        self.current_account_key = key
        set_setting("active_account", key)
        self.start_api("categories", {})
        self.load_lots()

    def selected_account_key(self):
        item = self.accounts_list.currentItem()
        if item is None:
            return self.current_account_key
        key = item.data(Qt.ItemDataRole.UserRole)
        return str(key) if key else self.current_account_key

    def add_account(self):
        dlg = AddAccountDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        token = dlg.token.text().strip()
        if not token:
            QMessageBox.warning(self, "Нет ключа", "Вставь golden_key.")
            return
        self._pending_token = token
        self._pending_ua = dlg.ua.text().strip() or DEFAULT_UA
        self.user_agent = self._pending_ua
        self.start_api("connect", {}, token_override=token, account_key=None)

    def verify_selected_account(self):
        key = self.selected_account_key()
        if not key:
            return
        self.start_api("categories", {}, account_key=key)

    def activate_selected_account(self):
        key = self.selected_account_key()
        if key:
            self.current_account_key = key
            set_setting("active_account", key)
            self.load_accounts()
            self.start_api("categories", {}, account_key=key)
            self.load_lots()

    def remove_selected_account(self):
        key = self.selected_account_key()
        if not key:
            return
        answer = QMessageBox.question(self, "Удалить аккаунт", "Удалить сохранённый ключ и запись аккаунта из KEMTIZ?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            keyring.delete_password(KEYRING_SERVICE, key)
        except Exception:
            pass
        with db_connect() as con:
            con.execute("DELETE FROM accounts WHERE account_key=?", (key,))
        if self.current_account_key == key:
            self.current_account_key = ""
            set_setting("active_account", "")
        self.load_accounts()
        self.lots_table.setRowCount(0)

    def load_lots(self):
        self.start_api("lots", {})

    def selected_lot(self):
        row = self.lots_table.currentRow()
        return self.lots_data[row] if 0 <= row < len(self.lots_data) else None

    def edit_selected_lot(self):
        lot = self.selected_lot()
        if not lot:
            QMessageBox.information(self, "Выбери лот", "Сначала выбери лот.")
            return
        if lot["type"] == "currency":
            self.start_api("chip_data", {"lot_id": lot["id"], "subcategory_id": lot["subcategory_id"]})
        else:
            self.start_api("lot_data", {"lot_id": lot["id"]})

    def delete_selected_lot(self):
        lot = self.selected_lot()
        if not lot:
            QMessageBox.information(self, "Выбери лот", "Сначала выбери лот.")
            return
        action_text = "снять с публикации" if lot["type"] == "currency" else "удалить"
        answer = QMessageBox.question(self, "Удалить лот",
            f"{action_text.capitalize()} лот «{lot['title']}» на FunPay?")
        if answer == QMessageBox.StandardButton.Yes:
            self.start_api("delete_lot", {"lot_id": lot["id"], "type": lot["type"]})

    def open_selected_lot(self, *_):
        lot = self.selected_lot()
        if lot:
            QDesktopServices.openUrl(QUrl(lot["url"]))

    def set_selected_lot_cost(self):
        lot = self.selected_lot()
        if not lot:
            QMessageBox.information(self, "Выбери лот", "Сначала выбери лот.")
            return
        dialog = QDialog(self); dialog.setWindowTitle("Себестоимость"); form = QFormLayout(dialog)
        price = QDoubleSpinBox(); price.setRange(0, 100000000); price.setDecimals(2)
        with db_connect() as con:
            row = con.execute("SELECT cost_per_unit FROM lot_costs WHERE account_key=? AND lot_id=?",
                              (self.current_account_key, lot["id"])).fetchone()
        if row:
            price.setValue(float(row["cost_per_unit"]))
        form.addRow("Закупочная цена за 1 шт.", price)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            with db_connect() as con:
                con.execute("INSERT INTO lot_costs(account_key,lot_id,lot_title,cost_per_unit) VALUES(?,?,?,?) "
                            "ON CONFLICT(account_key,lot_id) DO UPDATE SET lot_title=excluded.lot_title,cost_per_unit=excluded.cost_per_unit,updated_at=CURRENT_TIMESTAMP",
                            (self.current_account_key, lot["id"], lot["title"], price.value()))
            QMessageBox.information(self, "Сохранено", "Себестоимость сохранена. Она будет учтена в статистике при совпадении названия лота с продажей.")

    def refresh_all(self):
        self.load_accounts()
        if self.current_account_key:
            self.start_api("categories", {})
            self.load_lots()
            self.load_finances()

    def load_finances(self):
        self.start_api("finances", {})

    def _show_balance(self):
        b = self.finance_balance or {}
        currency = {"RUB": "₽", "USD": "$", "EUR": "€"}.get(b.get("currency"), b.get("currency") or "")
        self.fin_total.setText(money(b.get("total"), currency))
        self.fin_available.setText(money(b.get("available"), currency))
        if b.get("total") is not None and b.get("available") is not None:
            self.fin_hold.setText(money(float(b["total"]) - float(b["available"]), currency))
        else:
            self.fin_hold.setText("Нет данных")
        self.fin_withdrawn.setText("История выводов не предоставляется адаптером FunPay")

    def update_finance_view(self, *_):
        if not hasattr(self, "sales_table"):
            return
        key = self.current_account_key
        if not key:
            return
        now = datetime.now()
        choice = self.finance_range.currentText()
        starts = {
            "Сегодня": now.replace(hour=0, minute=0, second=0, microsecond=0),
            "7 дней": now - timedelta(days=7),
            "30 дней": now - timedelta(days=30),
            "Год": now - timedelta(days=365),
            "Всё время": datetime.min
        }
        start = starts.get(choice, datetime.min)
        with db_connect() as con:
            rows = con.execute("SELECT * FROM sales WHERE account_key=? ORDER BY sale_date DESC", (key,)).fetchall()
            costs = con.execute("SELECT lot_title,cost_per_unit FROM lot_costs WHERE account_key=?", (key,)).fetchall()
        cost_map = {str(r["lot_title"]).strip().casefold(): float(r["cost_per_unit"]) for r in costs}
        visible = []
        revenue_total = cost_total = profit_total = 0.0
        known_cost_count = 0
        best = {}
        for row in rows:
            try:
                stamp = datetime.fromisoformat(row["sale_date"])
                if stamp.tzinfo is not None:
                    stamp = stamp.astimezone().replace(tzinfo=None)
            except Exception:
                stamp = now
            if stamp < start:
                continue
            amount = int(row["amount"] or 1)
            revenue = float(row["revenue"] or 0)
            key_title = str(row["title"]).strip().casefold()
            cost_unit = cost_map.get(key_title)
            cost_value = cost_unit * amount if cost_unit is not None else None
            profit = revenue - cost_value if cost_value is not None else None
            revenue_total += revenue
            best[row["title"] or row["subcategory"]] = best.get(row["title"] or row["subcategory"], 0) + amount
            if cost_value is not None:
                cost_total += cost_value
                profit_total += profit
                known_cost_count += 1
            visible.append((row, cost_value, profit))
        self.sales_table.setRowCount(len(visible))
        for i, (row, cost_value, profit) in enumerate(visible):
            vals = [row["sale_date"], row["order_id"], row["buyer"], row["title"],
                    row["amount"], money(row["revenue"]), money(cost_value), money(profit)]
            for j, value in enumerate(vals):
                self.sales_table.setItem(i, j, QTableWidgetItem(str(value)))
        self.fin_revenue.setText(money(revenue_total))
        self.fin_cost.setText(money(cost_total) if known_cost_count else "Не задана")
        self.fin_profit.setText(money(profit_total) if known_cost_count else "Нет данных")
        self.fin_best.setText(max(best, key=best.get) if best else "Нет продаж")

    def save_settings(self):
        self.settings.setValue("theme", self.theme.currentText())
        self.settings.setValue("ai_endpoint", self.ai_endpoint.text().strip())
        self.settings.setValue("ai_model", self.ai_model.text().strip())
        self.settings.setValue("ai_system", self.ai_system.toPlainText())
        self.settings.setValue("poll_interval", self.poll_interval.value())
        if self.ai_key.text().strip():
            keyring.set_password(AI_KEYRING_SERVICE, "api_key", self.ai_key.text().strip())
            self.ai_key.clear()
        self._apply_theme()
        QMessageBox.information(self, "Настройки", "Настройки сохранены.")

    def load_plugins(self):
        with db_connect() as con:
            saved = {r["plugin_id"]: dict(r) for r in con.execute("SELECT * FROM plugins").fetchall()}
        self.plugin_cache = []
        for folder in PLUGIN_DIR.iterdir():
            if not folder.is_dir():
                continue
            manifest_path = folder / "plugin.json"
            if manifest_path.exists():
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                pid = safe_plugin_id(manifest.get("id", folder.name))
                item = {
                    "id": pid, "name": manifest.get("name", folder.name),
                    "version": manifest.get("version", "1.0"),
                    "type": "json" if any(manifest.get(key) is not None for key in
                                          ("rules", "order_rules", "listing_template")) else "python",
                    "path": str(folder / manifest.get("entrypoint", "plugin.py")),
                    "manifest_path": str(manifest_path),
                    "rules": manifest.get("rules", []),
                    "order_rules": manifest.get("order_rules", []),
                    "listing_template": manifest.get("listing_template"),
                    "enabled": bool(saved.get(pid, {}).get("enabled", 0))
                }
            else:
                py_file = next(iter(folder.glob("*.py")), None)
                if not py_file:
                    continue
                pid = safe_plugin_id(folder.name)
                item = {"id": pid, "name": folder.name, "version": "1.0",
                        "type": "python", "path": str(py_file),
                        "manifest_path": str(manifest_path), "rules": [],
                        "listing_template": None,
                        "enabled": bool(saved.get(pid, {}).get("enabled", 0))}
            self.plugin_cache.append(item)
        self.plugins_table.setRowCount(len(self.plugin_cache))
        for i, item in enumerate(self.plugin_cache):
            vals = [item["name"], item["id"], item["version"], item["type"],
                    "Включён" if item["enabled"] else "Выключен"]
            for j, value in enumerate(vals):
                self.plugins_table.setItem(i, j, QTableWidgetItem(str(value)))
            self.plugins_table.item(i, 0).setData(Qt.ItemDataRole.UserRole, item["id"])
            with db_connect() as con:
                con.execute("INSERT INTO plugins(plugin_id,name,version,plugin_type,path,enabled) VALUES(?,?,?,?,?,?) "
                            "ON CONFLICT(plugin_id) DO UPDATE SET name=excluded.name,version=excluded.version,plugin_type=excluded.plugin_type,path=excluded.path",
                            (item["id"], item["name"], item["version"], item["type"], item["path"], int(item["enabled"])))

    def install_plugin(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выбрать плагин", "", "Плагины (*.zip *.json *.py)")
        if not path:
            return
        source = Path(path)
        pid = safe_plugin_id(source.stem)
        target = PLUGIN_DIR / pid
        target.mkdir(parents=True, exist_ok=True)
        try:
            if source.suffix.lower() == ".zip":
                with zipfile.ZipFile(source) as archive:
                    for member in archive.infolist():
                        dest = (target / member.filename).resolve()
                        if target.resolve() not in dest.parents and dest != target.resolve():
                            raise ValueError("Архив содержит недопустимый путь.")
                    archive.extractall(target)
                manifests = list(target.rglob("plugin.json"))
                if manifests and manifests[0].parent != target:
                    for item in manifests[0].parent.iterdir():
                        shutil.move(str(item), target / item.name)
                    shutil.rmtree(manifests[0].parent, ignore_errors=True)
            elif source.suffix.lower() == ".json":
                shutil.copy2(source, target / "plugin.json")
            elif source.suffix.lower() == ".py":
                shutil.copy2(source, target / source.name)
                manifest = {"id": pid, "name": source.stem, "version": "1.0",
                            "entrypoint": source.name, "permissions": ["messages:read", "messages:send"]}
                (target / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
                QMessageBox.warning(self, "Python-плагин",
                    "Python-код будет выполняться с правами текущего пользователя Windows. "
                    "KEMTIZ не может изолировать произвольный Python-код. Включай только доверенные плагины.")
            self.load_plugins()
            QMessageBox.information(self, "Плагины", "Плагин установлен. Включи его, чтобы использовать в автоматизации.")
        except Exception as exc:
            QMessageBox.critical(self, "Не удалось установить плагин", str(exc))

    def open_selected_plugin(self):
        item = self.selected_plugin()
        if not item:
            QMessageBox.information(self, "Выбери плагин", "Сначала выбери плагин.")
            return
        target = item.get("manifest_path") if item.get("type") == "json" else item.get("path")
        if not target or not Path(target).exists():
            QMessageBox.warning(self, "Файл не найден", "Файл плагина не найден. Переустанови плагин.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def selected_plugin(self):
        row = self.plugins_table.currentRow()
        if row < 0:
            return None
        pid = self.plugins_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        return next((x for x in self.plugin_cache if x["id"] == pid), None)

    def toggle_plugin(self):
        item = self.selected_plugin()
        if not item:
            return
        enabled = not item["enabled"]
        if enabled and item["type"] == "python":
            answer = QMessageBox.warning(self, "Доверие к Python-плагину",
                "Python-плагин может выполнять произвольный код с правами пользователя Windows. "
                "KEMTIZ не является песочницей. Включать только если полностью доверяешь автору.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        with db_connect() as con:
            con.execute("UPDATE plugins SET enabled=? WHERE plugin_id=?", (int(enabled), item["id"]))
        self.load_plugins()

    def remove_plugin(self):
        item = self.selected_plugin()
        if not item:
            return
        if QMessageBox.question(self, "Удалить плагин", "Удалить файлы выбранного плагина?") != QMessageBox.StandardButton.Yes:
            return
        folder = Path(item["path"]).parent
        shutil.rmtree(folder, ignore_errors=True)
        with db_connect() as con:
            con.execute("DELETE FROM plugins WHERE plugin_id=?", (item["id"],))
        self.load_plugins()

    def start_automation(self):
        if not self.current_account_key:
            QMessageBox.warning(self, "Нет аккаунта", "Сначала подключи FunPay.")
            return
        if self.automation_worker and self.automation_worker.isRunning():
            return
        mode = self.auto_mode.currentData()
        if mode == "fixed" and not self.auto_text.toPlainText().strip():
            QMessageBox.warning(self, "Нет текста", "Заполни заготовленное сообщение.")
            return
        if mode == "plugins" and not any(x["enabled"] for x in self.plugin_cache):
            QMessageBox.warning(self, "Нет плагинов", "Установи и включи хотя бы один плагин.")
            return
        if mode == "ai" and not keyring.get_password(AI_KEYRING_SERVICE, "api_key"):
            QMessageBox.warning(self, "Нет API-ключа", "Добавь API-ключ ИИ в настройках.")
            return
        enabled_plugins = [dict(x) for x in self.plugin_cache if x["enabled"]]
        ai_config = {"endpoint": self.ai_endpoint.text().strip(),
                     "model": self.ai_model.text().strip(),
                     "system": self.ai_system.toPlainText()}
        self.automation_worker = AutomationThread(
            self.current_account_key, mode, self.auto_text.toPlainText(),
            self.poll_interval.value(), self.after_purchase.isChecked(),
            enabled_plugins, ai_config
        )
        self.automation_worker.status.connect(self.auto_status.setText)
        self.automation_worker.error.connect(self.on_automation_error)
        self.automation_worker.message_sent.connect(self.auto_status.setText)
        self.automation_worker.finished.connect(self.automation_finished)
        self.automation_worker.start()
        self.auto_start.setEnabled(False); self.auto_stop.setEnabled(True)

    def on_automation_error(self, error):
        self.statusBar().showMessage(error, 10000)
        self.auto_status.setText("Предупреждение автоматизации: " + error)

    def stop_automation(self):
        if self.automation_worker and self.automation_worker.isRunning():
            self.automation_worker.stop()
            self.auto_status.setText("Остановка…")

    def automation_finished(self):
        self.auto_start.setEnabled(True); self.auto_stop.setEnabled(False)
        self.automation_worker = None

    def closeEvent(self, event):
        if self.automation_worker and self.automation_worker.isRunning():
            self.automation_worker.stop()
            self.automation_worker.wait(5000)
        if self.worker and self.worker.isRunning():
            self.worker.wait(3000)
        event.accept()


def main():
    db_connect().close()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(True)
    app.setApplicationName(APP_NAME)
    base_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    icon_path = base_dir / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
