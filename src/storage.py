"""Съхранение на данните (SQLite).

- Една обща връзка към базата за цялото приложение.
- Базата стои в постоянната папка на приложението (FLET_APP_STORAGE_DATA),
  така че всичко остава след рестарт и обновяване на APK-то.
- Датите се пазят в ISO формат (2026-12-14T18:43:00).
- Таблици: transactions (приходи/разходи), receipts (сканирани бележки),
  budgets (месечен лимит по категория), goals (цели за спестяване), settings.

Подготовка за бъдещ импорт от банка (CSV/PDF извлечение):
  transactions има колони source ('manual' / 'receipt' / 'bank') и external_id.
  Импортът ще подава редове към add_many(); external_id (напр. номер на
  операцията или хеш от дата+сума+описание) е уникален, затова повторно
  импортиране на същото извлечение не създава дубликати.
"""

import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime

INCOME = "Income"
EXPENSE = "Expense"

# Ключ на категорията -> текст в приложението. В базата пазим ключа.
CATEGORIES = {
    "income": "💼 Заплата и доходи",
    "groceries": "🛒 Храна и супермаркет",
    "dining": "🍔 Заведения и кафе",
    "bills": "🏠 Наем и сметки",
    "transport": "🚌 Транспорт и гориво",
    "fun": "🎮 Забавления",
    "shopping": "🛍️ Пазаруване",
    "health": "💊 Здраве и спорт",
    "household": "🧴 Дом и хигиена",
    "other": "📦 Други",
}
EXPENSE_CATEGORY_KEYS = [k for k in CATEGORIES if k != "income"]

_OLD_CATEGORY_NAMES = {
    "💼 Salary & Income": "income",
    "🛒 Food & Groceries": "groceries",
    "🍔 Dining & Coffee": "dining",
    "🏠 Rent & Bills": "bills",
    "🚌 Transport & Fuel": "transport",
    "🎮 Entertainment": "fun",
    "🛍️ Shopping": "shopping",
    "💊 Health & Fitness": "health",
    "📦 Other": "other",
}

MONTHS_BG_SHORT = ["яну", "фев", "мар", "апр", "май", "юни", "юли", "авг", "сеп", "окт", "ное", "дек"]
MONTHS_BG = ["Януари", "Февруари", "Март", "Април", "Май", "Юни",
             "Юли", "Август", "Септември", "Октомври", "Ноември", "Декември"]


def category_label(key):
    return CATEGORIES.get(key, CATEGORIES["other"])


def format_date_bg(iso_text):
    """'2026-12-14T18:43:00' -> '14 дек 2026, 18:43'."""
    if not iso_text:
        return "без дата"
    try:
        d = datetime.fromisoformat(iso_text)
    except ValueError:
        return iso_text
    return f"{d.day} {MONTHS_BG_SHORT[d.month - 1]} {d.year}, {d:%H:%M}"


def month_key(d=None):
    """'2026-12' – по това филтрираме месечните бюджети и графиката."""
    return (d or datetime.now()).strftime("%Y-%m")


def month_title(key):
    year, month = key.split("-")
    return f"{MONTHS_BG[int(month) - 1]} {year}"


def shift_month(key, delta):
    year, month = map(int, key.split("-"))
    month += delta
    year += (month - 1) // 12
    month = (month - 1) % 12 + 1
    return f"{year:04d}-{month:02d}"


@dataclass
class Transaction:
    id: int
    tx_type: str
    category: str
    amount: float
    note: str
    advice: str
    created_at: str
    source: str = "manual"

    @property
    def is_income(self):
        return self.tx_type == INCOME


@dataclass
class Summary:
    income: float
    spent: float
    in_goals: float = 0.0

    @property
    def balance(self):
        """Свободните пари: внесеното в цели вече не е в баланса."""
        return self.income - self.spent - self.in_goals


def add_months(d, months):
    """date + N месеца (31 яну + 1 месец -> 28/29 фев)."""
    month = d.month - 1 + months
    year = d.year + month // 12
    month = month % 12 + 1
    days_in_month = [31, 29 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 28,
                     31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
    return d.replace(year=year, month=month, day=min(d.day, days_in_month))


@dataclass
class Goal:
    id: int
    name: str
    target: float
    saved: float
    deadline: str = None  # ISO дата '2027-06-14' или None

    @property
    def progress(self):
        return min(self.saved / self.target, 1.0) if self.target > 0 else 0.0

    @property
    def done(self):
        return self.saved >= self.target

    @property
    def left(self):
        return max(self.target - self.saved, 0.0)

    def deadline_date(self):
        try:
            return date.fromisoformat(self.deadline) if self.deadline else None
        except ValueError:
            return None

    def months_left(self, today=None):
        """Месеци до срока (дробно число), None ако няма срок, 0 ако е минал."""
        d = self.deadline_date()
        if not d:
            return None
        today = today or date.today()
        return max((d - today).days / 30.44, 0.0)

    def monthly_needed(self):
        """Колко € на месец трябва да отделяш, за да стигнеш целта навреме (None без срок)."""
        months = self.months_left()
        if months is None or self.done:
            return None
        return self.left / max(months, 1.0)


def default_db_path():
    folder = os.getenv("FLET_APP_STORAGE_DATA") or os.path.dirname(os.path.abspath(__file__))
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "finances.db")


class Database:
    def __init__(self, path=None):
        self.path = path or default_db_path()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._lock = threading.Lock()
        self._setup()

    # ---------- създаване и миграция ----------
    def _setup(self):
        with self._lock, self._conn:
            c = self._conn
            c.execute("PRAGMA journal_mode=WAL")
            c.execute(
                """CREATE TABLE IF NOT EXISTS transactions (
                       id INTEGER PRIMARY KEY AUTOINCREMENT,
                       tx_type TEXT NOT NULL,
                       category TEXT NOT NULL,
                       amount REAL NOT NULL,
                       note TEXT,
                       advice TEXT,
                       created_at TEXT
                   )"""
            )
            # Добавяме липсващи колони към стари бази (без да губим данни).
            for col in ("advice TEXT", "created_at TEXT", "source TEXT DEFAULT 'manual'",
                        "external_id TEXT", "receipt_id INTEGER"):
                try:
                    c.execute(f"ALTER TABLE transactions ADD COLUMN {col}")
                except sqlite3.OperationalError:
                    pass
            c.execute("CREATE INDEX IF NOT EXISTS idx_tx_type_date ON transactions(tx_type, created_at)")
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_tx_external ON transactions(external_id)"
                      " WHERE external_id IS NOT NULL")
            c.execute(
                """CREATE TABLE IF NOT EXISTS receipts (
                       id INTEGER PRIMARY KEY AUTOINCREMENT,
                       store TEXT,
                       total REAL,
                       created_at TEXT
                   )"""
            )
            c.execute("CREATE TABLE IF NOT EXISTS budgets (category TEXT PRIMARY KEY, monthly_limit REAL NOT NULL)")
            c.execute(
                """CREATE TABLE IF NOT EXISTS goals (
                       id INTEGER PRIMARY KEY AUTOINCREMENT,
                       name TEXT NOT NULL,
                       target REAL NOT NULL,
                       saved REAL NOT NULL DEFAULT 0,
                       created_at TEXT
                   )"""
            )
            try:
                c.execute("ALTER TABLE goals ADD COLUMN deadline TEXT")
            except sqlite3.OperationalError:
                pass
            c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
            c.executemany(
                "UPDATE transactions SET category = ? WHERE category = ?",
                [(new, old) for old, new in _OLD_CATEGORY_NAMES.items()],
            )

    @staticmethod
    def _now():
        return datetime.now().isoformat(timespec="seconds")

    # ---------- транзакции ----------
    def add(self, tx_type, category, amount, note, advice, source="manual"):
        self.add_many([(tx_type, category, amount, note, advice)], source=source)

    def add_many(self, rows, source="manual", receipt_id=None, created_at=None):
        """rows: (tx_type, category, amount, note, advice[, external_id[, created_at]]).
        Редове с вече съществуващ external_id се пропускат. Връща колко са добавени."""
        now = created_at or self._now()
        data = []
        for r in rows:
            tx_type, category, amount, note, advice = r[:5]
            external_id = r[5] if len(r) > 5 else None
            when = r[6] if len(r) > 6 else now
            data.append((tx_type, category, amount, note, advice, when, source, external_id, receipt_id))
        with self._lock, self._conn:
            before = self._conn.total_changes
            self._conn.executemany(
                "INSERT OR IGNORE INTO transactions"
                " (tx_type, category, amount, note, advice, created_at, source, external_id, receipt_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                data,
            )
            return self._conn.total_changes - before

    def add_receipt(self, store, items, total=None):
        """items: [(име, цена, категория)]. Записва бележката и всеки продукт като разход."""
        now = self._now()
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO receipts (store, total, created_at) VALUES (?, ?, ?)",
                (store, total if total is not None else sum(p for _, p, _ in items), now),
            )
            receipt_id = cur.lastrowid
        label = f"🧾 {store}" if store else "🧾 Касова бележка"
        self.add_many(
            [(EXPENSE, cat, price, name, label) for name, price, cat in items],
            source="receipt", receipt_id=receipt_id, created_at=now,
        )
        return receipt_id

    def delete(self, tx_id):
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))

    def summary(self):
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(CASE WHEN tx_type = ? THEN amount END), 0),"
                "       COALESCE(SUM(CASE WHEN tx_type = ? THEN amount END), 0)"
                " FROM transactions",
                (INCOME, EXPENSE),
            ).fetchone()
            in_goals = self._conn.execute("SELECT COALESCE(SUM(saved), 0) FROM goals").fetchone()[0]
        return Summary(income=row[0], spent=row[1], in_goals=in_goals)

    def expenses_since(self, since_iso):
        """[(категория, сума, бележка)] за разходите от дадена дата насам (за съветите за навици)."""
        with self._lock:
            return self._conn.execute(
                "SELECT category, amount, COALESCE(note, '') FROM transactions"
                " WHERE tx_type = ? AND created_at >= ?",
                (EXPENSE, since_iso),
            ).fetchall()

    def income_since(self, since_iso):
        with self._lock:
            return self._conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE tx_type = ? AND created_at >= ?",
                (INCOME, since_iso),
            ).fetchone()[0]

    def recategorize_other(self, guess):
        """Минава през разходите в „other“ и им слага guess(бележка), ако не е „other“."""
        with self._lock, self._conn:
            rows = self._conn.execute(
                "SELECT id, COALESCE(note, '') FROM transactions WHERE tx_type = ? AND category = 'other'",
                (EXPENSE,),
            ).fetchall()
            updates = [(cat, tx_id) for tx_id, note in rows if (cat := guess(note)) != "other"]
            self._conn.executemany("UPDATE transactions SET category = ? WHERE id = ?", updates)
        return len(updates)

    def month_spent_by_category(self, month=None):
        """{категория: сума} за месеца (по подразбиране текущия)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT category, SUM(amount) FROM transactions"
                " WHERE tx_type = ? AND substr(created_at, 1, 7) = ?"
                " GROUP BY category ORDER BY SUM(amount) DESC",
                (EXPENSE, month or month_key()),
            ).fetchall()
        return dict(rows)

    def history(self, limit=50, offset=0):
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, tx_type, category, amount, note, advice, created_at, COALESCE(source, 'manual')"
                " FROM transactions ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [Transaction(*r) for r in rows]

    def count(self):
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]

    def latest_advice(self):
        with self._lock:
            row = self._conn.execute(
                "SELECT advice FROM transactions WHERE advice IS NOT NULL AND source = 'manual'"
                " ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return row[0] if row else None

    # ---------- месечни бюджети ----------
    def budgets(self):
        with self._lock:
            return dict(self._conn.execute("SELECT category, monthly_limit FROM budgets").fetchall())

    def set_budget(self, category, limit):
        """limit = None или 0 -> махаме лимита."""
        with self._lock, self._conn:
            if not limit:
                self._conn.execute("DELETE FROM budgets WHERE category = ?", (category,))
            else:
                self._conn.execute(
                    "INSERT INTO budgets (category, monthly_limit) VALUES (?, ?)"
                    " ON CONFLICT(category) DO UPDATE SET monthly_limit = excluded.monthly_limit",
                    (category, limit),
                )

    # ---------- цели за спестяване ----------
    def goals(self):
        with self._lock:
            rows = self._conn.execute("SELECT id, name, target, saved, deadline FROM goals ORDER BY id").fetchall()
        return [Goal(*r) for r in rows]

    def add_goal(self, name, target, deadline=None):
        """deadline: date или None."""
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO goals (name, target, saved, created_at, deadline) VALUES (?, ?, 0, ?, ?)",
                (name, target, self._now(), deadline.isoformat() if deadline else None),
            )

    def set_goal_deadline(self, goal_id, deadline):
        with self._lock, self._conn:
            self._conn.execute("UPDATE goals SET deadline = ? WHERE id = ?",
                               (deadline.isoformat() if deadline else None, goal_id))

    # ---------- месечен доход (заплата) ----------
    def monthly_income(self):
        try:
            return float(self.get_setting("monthly_income") or 0)
        except ValueError:
            return 0.0

    def set_monthly_income(self, value):
        self.set_setting("monthly_income", value or 0)

    def change_goal(self, goal_id, delta):
        """Внасяне (+) или теглене (-). Спестеното не пада под 0."""
        with self._lock, self._conn:
            self._conn.execute("UPDATE goals SET saved = MAX(saved + ?, 0) WHERE id = ?", (delta, goal_id))

    def delete_goal(self, goal_id):
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM goals WHERE id = ?", (goal_id,))

    # ---------- настройки ----------
    def get_setting(self, key, default=None):
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key, value):
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def close(self):
        self._conn.close()
