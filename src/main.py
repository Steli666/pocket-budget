"""Джобен бюджет – лични финанси за Android (Samsung Galaxy S25), изцяло на Python + Flet."""

import asyncio

import flet as ft

import advisor
from advisor import budget_warnings, fmt_eur
from storage import EXPENSE, INCOME, Database, category_label, format_date_bg
from ui_budgets import BudgetsTab
from ui_common import ACCENT, GREEN, RED, card, confirm, muted, parse_amount, title
from ui_goals import GoalsTab
from ui_receipt import ReceiptFlow

HISTORY_PAGE = 50  # колко записа зареждаме наведнъж в историята


class TrackerTab:
    """Раздел „Нов запис“: ръчно въвеждане + сканиране на бележка."""

    def __init__(self, app):
        self.app = app
        self.tx_type = ft.SegmentedButton(
            selected=[EXPENSE],
            segments=[
                ft.Segment(value=EXPENSE, label=ft.Text("💸 Разход")),
                ft.Segment(value=INCOME, label=ft.Text("💰 Приход")),
            ],
        )
        self.amount = ft.TextField(label="💵 Сума (€)", keyboard_type=ft.KeyboardType.NUMBER)
        self.note = ft.TextField(label="📝 За какво? (напр. Такси, Пица, Заплата)")
        self.advice = ft.Text(
            app.db.latest_advice()
            or "👋 Въведи сума и за какво е – ще я категоризирам автоматично и ще ти дам съвет!",
            size=14,
        )
        self.save_btn = ft.Button("➕ Запази", on_click=self.save, bgcolor=ACCENT, color="#FFFFFF", height=46)
        receipt = app.receipt
        self.view = ft.Column(
            [
                self.tx_type,
                self.amount,
                self.note,
                self.save_btn,
                ft.Row(
                    [
                        ft.OutlinedButton("📷 Снимай бележка", on_click=receipt.open_camera, expand=True, height=44),
                        ft.OutlinedButton("🖼️ От галерията", on_click=receipt.pick_from_gallery, expand=True,
                                          height=44),
                    ]
                ),
                title("🧠 Съвет за последния запис"),
                card(self.advice),
            ],
            spacing=12,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )

    def message(self, text):
        self.advice.value = text
        self.app.page.update()

    async def save(self, e):
        try:
            amount = parse_amount(self.amount.value)
        except ValueError:
            return self.message("⚠️ Въведи валидна положителна сума.")
        note = (self.note.value or "").strip()
        if not note:
            return self.message("⚠️ Напиши за какво са парите, за да ги категоризирам.")

        kind = next(iter(self.tx_type.selected))
        self.save_btn.disabled = True
        self.save_btn.content = "🤖 Анализирам..."
        self.message(f"🤖 Анализирам „{note}“ ({fmt_eur(amount)})...")

        # Интернет заявката върви във фонова нишка, затова екранът не замръзва.
        category, text = await asyncio.to_thread(advisor.analyze, self.app.db, kind, amount, note)
        self.app.db.add(kind, category, amount, note, text)

        self.amount.value = ""
        self.note.value = ""
        self.save_btn.disabled = False
        self.save_btn.content = "➕ Запази"
        warnings = budget_warnings(self.app.db, [category]) if kind == EXPENSE else []
        full = "\n\n".join([f"🏷️ Категория: {category_label(category)}", text] + warnings)
        self.app.after_save(full, warn=bool(warnings))

    def refresh(self):
        pass


class HistoryTab:
    def __init__(self, app):
        self.app = app
        self.items = ft.Column(spacing=8)
        self.more_btn = ft.TextButton("Покажи още", visible=False, on_click=self.load_more)
        self.loaded = 0
        self.view = ft.Column(
            [title("📜 История"), self.items, self.more_btn],
            spacing=10, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, visible=False,
        )

    def item(self, tx):
        sign, color = ("+", GREEN) if tx.is_income else ("-", RED)
        source = "🧾 " if tx.source == "receipt" else "🏦 " if tx.source == "bank" else ""
        return card(
            ft.Column(
                [
                    ft.Row([
                        ft.Text(source + (tx.note or "Без име"), size=15, weight=ft.FontWeight.BOLD, expand=True),
                        ft.Text(f"{sign}{fmt_eur(tx.amount)}", size=15, weight=ft.FontWeight.BOLD, color=color),
                    ]),
                    ft.Row([
                        muted(f"{category_label(tx.category)}  •  {format_date_bg(tx.created_at)}"),
                        ft.Container(expand=True),
                        ft.IconButton(ft.Icons.DELETE_OUTLINE, tooltip="Изтрий",
                                      on_click=lambda e, t=tx: self.delete(t)),
                    ]),
                ],
                spacing=2,
            ),
            padding=12,
        )

    def load_more(self, e=None):
        db = self.app.db
        rows = db.history(limit=HISTORY_PAGE, offset=self.loaded)
        if self.loaded == 0 and not rows:
            self.items.controls.append(muted("Още няма записи. Добави първия! 📭", 14))
        self.items.controls.extend(self.item(t) for t in rows)
        self.loaded += len(rows)
        self.more_btn.visible = self.loaded < db.count()
        if e is not None:
            self.app.page.update()

    def refresh(self):
        self.items.controls.clear()
        self.loaded = 0
        self.load_more()

    def delete(self, tx):
        def yes():
            self.app.db.delete(tx.id)
            self.app.data_changed()

        confirm(self.app.page, "Изтриване", f"Да изтрия ли „{tx.note}“ ({fmt_eur(tx.amount)})?", yes)


class App:
    def __init__(self, page: ft.Page):
        self.page = page
        self.db = Database()
        advisor.fix_other_categories(self.db)  # стари записи в „Други“ (напр. суши, таблет)
        advisor.set_api_key(self.db.get_setting("ai_key"))  # AI ключът се пази само на телефона

        # ---------- тема (светла/тъмна), запазва се в базата ----------
        page.title = "Джобен бюджет"
        page.theme = ft.Theme(color_scheme_seed=ACCENT)
        page.dark_theme = ft.Theme(color_scheme_seed=ACCENT, scaffold_bgcolor="#000000")  # AMOLED черно
        page.theme_mode = ft.ThemeMode.LIGHT if self.db.get_setting("theme") == "light" else ft.ThemeMode.DARK
        page.padding = 16
        page.scroll = ft.ScrollMode.AUTO
        page.window.width = 384  # само за преглед на компютъра
        page.window.height = 832
        self.theme_btn = ft.IconButton(icon=self.theme_icon(), tooltip="Светла / тъмна тема",
                                       on_click=self.toggle_theme)
        self.key_btn = ft.IconButton(icon=ft.Icons.KEY, tooltip="AI ключ (за бележки и съвети)",
                                     on_click=self.edit_api_key)

        # ---------- обобщение ----------
        self.balance = ft.Text(size=22, weight=ft.FontWeight.BOLD)
        self.income = ft.Text(size=14, color=GREEN, weight=ft.FontWeight.BOLD)
        self.spent = ft.Text(size=14, color=RED, weight=ft.FontWeight.BOLD)
        self.in_goals = muted("", 13)
        self.summary_card = card(
            ft.Column([self.balance, self.in_goals,
                       ft.Row([self.income, self.spent], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)],
                      spacing=8),
            padding=16,
        )

        # ---------- раздели ----------
        self.receipt = ReceiptFlow(self)
        self.tracker = TrackerTab(self)
        self.tabs = [self.tracker, HistoryTab(self), BudgetsTab(self), GoalsTab(self)]
        self.views = [t.view for t in self.tabs] + [self.receipt.camera_view, self.receipt.review_view]

        page.navigation_bar = ft.NavigationBar(
            selected_index=0,
            on_change=lambda e: self.show_tab(e.control.selected_index),
            destinations=[
                ft.NavigationBarDestination(icon=ft.Icons.ADD_CIRCLE_OUTLINE, label="Запис"),
                ft.NavigationBarDestination(icon=ft.Icons.HISTORY, label="История"),
                ft.NavigationBarDestination(icon=ft.Icons.PIE_CHART_OUTLINE, label="Бюджети"),
                ft.NavigationBarDestination(icon=ft.Icons.SAVINGS_OUTLINED, label="Цели"),
            ],
        )

        self.refresh_all()
        page.add(
            ft.SafeArea(
                ft.Column(
                    [
                        ft.Row([ft.Text("🌙 Джобен бюджет", size=24, weight=ft.FontWeight.BOLD, expand=True),
                                self.key_btn, self.theme_btn]),
                        self.summary_card,
                        *self.views,
                    ],
                    spacing=14,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                )
            )
        )

    # ---------- тема ----------
    def theme_icon(self):
        return ft.Icons.LIGHT_MODE if self.page.theme_mode == ft.ThemeMode.DARK else ft.Icons.DARK_MODE

    def toggle_theme(self, e):
        dark = self.page.theme_mode != ft.ThemeMode.DARK
        self.page.theme_mode = ft.ThemeMode.DARK if dark else ft.ThemeMode.LIGHT
        self.db.set_setting("theme", "dark" if dark else "light")
        self.theme_btn.icon = self.theme_icon()
        self.page.update()

    # ---------- AI ключ ----------
    def edit_api_key(self, e=None):
        field = ft.TextField(label="AI ключ", value=self.db.get_setting("ai_key") or "", password=True,
                             can_reveal_password=True, autofocus=True)

        def save(e):
            key = (field.value or "").strip()
            self.db.set_setting("ai_key", key)
            advisor.set_api_key(key)
            self.page.pop_dialog()
            self.snack("✅ Ключът е запазен." if key else
                       ("Ползвам вградения ключ." if advisor.AI_API_KEY else "Ключът е изтрит. Ползвам само офлайн съвети."))

        field.on_submit = save
        self.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text("🔑 Безплатен AI ключ"),
                content=ft.Column(
                    [
                        ft.Text("Приложението вече има вграден ключ. Тук можеш да сложиш свой, "
                                "ако вграденият спре да работи." if advisor.BUILT_IN_KEY else
                                "Нужен е за сканиране на бележки и за по-умни съвети."),
                        ft.Text("1. Отвори Google AI Studio и влез с Google акаунта си.\n"
                                "2. Натисни „Create API key“ и го копирай.\n"
                                "3. Постави го тук и натисни „Запази“."),
                        ft.TextButton("Отвори Google AI Studio", icon=ft.Icons.OPEN_IN_NEW,
                                      url="https://aistudio.google.com/apikey"),
                        field,
                        muted("Безплатно е, без карта. Ключът се пази само на този телефон."),
                    ],
                    tight=True,
                    spacing=10,
                ),
                actions=[ft.TextButton("Отказ", on_click=lambda e: self.page.pop_dialog()),
                         ft.TextButton("Запази", on_click=save)],
            )
        )

    # ---------- навигация ----------
    def show(self, view):
        for v in self.views:
            v.visible = v is view
        if view is not self.receipt.camera_view:
            self.receipt.release_camera()
        in_tabs = view in [t.view for t in self.tabs]
        self.page.navigation_bar.visible = in_tabs
        if in_tabs:
            self.page.navigation_bar.selected_index = [t.view for t in self.tabs].index(view)
        self.page.update()

    def show_tab(self, index):
        self.show(self.tabs[index].view)

    # ---------- обновяване ----------
    def refresh_all(self):
        s = self.db.summary()
        self.balance.value = f"🏦 Баланс: {fmt_eur(s.balance)}"
        self.in_goals.value = f"🐷 {fmt_eur(s.in_goals)} са отделени в цели" if s.in_goals > 0 else ""
        self.in_goals.visible = s.in_goals > 0
        self.income.value = f"💰 Приходи: {fmt_eur(s.income)}"
        self.spent.value = f"💸 Разходи: {fmt_eur(s.spent)}"
        for t in self.tabs:
            t.refresh()

    def data_changed(self):
        self.refresh_all()
        self.page.update()

    def after_save(self, text, warn=False):
        """След запис: обновява всичко, връща на „Запис“ и показва съвета/предупреждението."""
        self.refresh_all()
        self.tracker.advice.value = text
        self.show_tab(0)
        if warn:
            self.snack(text.split("\n\n")[-1])

    def snack(self, text):
        self.page.show_dialog(ft.SnackBar(ft.Text(text), show_close_icon=True))


def main(page: ft.Page):
    App(page)


if __name__ == "__main__":
    ft.run(main)
