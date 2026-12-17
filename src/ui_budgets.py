"""Раздел „Бюджети“: кръгова графика на разходите за месеца + месечни лимити по категория."""

import flet as ft
import flet_charts as fch

from advisor import fmt_eur
from storage import EXPENSE_CATEGORY_KEYS, category_label, month_key, month_title, shift_month
from ui_common import CATEGORY_COLORS, card, muted, progress_color, prompt_amount, title


class BudgetsTab:
    def __init__(self, app):
        self.app = app
        self.month = month_key()

        self.month_text = ft.Text(size=16, weight=ft.FontWeight.BOLD, text_align=ft.TextAlign.CENTER, expand=True)
        self.next_btn = ft.IconButton(ft.Icons.CHEVRON_RIGHT, on_click=lambda e: self.change_month(1))
        month_row = ft.Row(
            [ft.IconButton(ft.Icons.CHEVRON_LEFT, on_click=lambda e: self.change_month(-1)),
             self.month_text, self.next_btn]
        )
        self.chart = fch.PieChart(sections=[], center_space_radius=48, sections_space=2)
        self.chart_total = ft.Text(size=15, weight=ft.FontWeight.BOLD, text_align=ft.TextAlign.CENTER)
        self.legend = ft.Column(spacing=6)
        self.chart_box = ft.Column(
            [ft.Container(self.chart, height=220), self.chart_total, self.legend],
            spacing=10, horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        self.empty_text = muted("Няма разходи за този месец 🌙", 14)
        self.budget_list = ft.Column(spacing=8)

        self.view = ft.Column(
            [
                month_row,
                title("📊 Разходи по категории"),
                card(ft.Column([self.chart_box, self.empty_text])),
                title("🎯 Месечни бюджети"),
                muted("Натисни категория, за да зададеш месечен лимит. "
                      "Ще те предупредя при 80% и при превишаване.", 13),
                self.budget_list,
            ],
            spacing=12, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, visible=False,
        )

    def change_month(self, delta):
        self.month = shift_month(self.month, delta)
        self.refresh()
        self.app.page.update()

    def refresh(self):
        db = self.app.db
        spent = db.month_spent_by_category(self.month)
        total = sum(spent.values())
        self.month_text.value = month_title(self.month)
        self.next_btn.disabled = self.month >= month_key()

        # --- графика ---
        self.chart_box.visible = total > 0
        self.empty_text.visible = total == 0
        self.chart.sections = [
            fch.PieChartSection(
                value=amount,
                color=CATEGORY_COLORS.get(cat, CATEGORY_COLORS["other"]),
                radius=62,
                title=f"{amount / total * 100:.0f}%" if amount / total >= 0.06 else "",
                title_style=ft.TextStyle(size=12, color="#FFFFFF", weight=ft.FontWeight.BOLD),
            )
            for cat, amount in spent.items()
        ] if total else []
        self.chart_total.value = f"Общо: {fmt_eur(total)}"
        self.legend.controls = [
            ft.Row(
                [
                    ft.Container(width=12, height=12, border_radius=6,
                                 bgcolor=CATEGORY_COLORS.get(cat, CATEGORY_COLORS["other"])),
                    ft.Text(category_label(cat), size=13, expand=True),
                    ft.Text(f"{fmt_eur(amount)}  ·  {amount / total * 100:.0f}%", size=13),
                ]
            )
            for cat, amount in spent.items()
        ] if total else []

        # --- бюджети ---
        limits = db.budgets()
        rows = []
        for cat in EXPENSE_CATEGORY_KEYS:
            used = spent.get(cat, 0.0)
            limit = limits.get(cat)
            if limit:
                fraction = used / limit
                status = f"{fmt_eur(used)} от {fmt_eur(limit)}"
                if fraction >= 1:
                    status += f"  ·  над лимита с {fmt_eur(used - limit)}"
                else:
                    status += f"  ·  остават {fmt_eur(limit - used)}"
                bar = ft.ProgressBar(value=min(fraction, 1), color=progress_color(fraction),
                                     bgcolor=ft.Colors.OUTLINE_VARIANT, bar_height=8, border_radius=4)
                body = [ft.Text(category_label(cat), size=14, weight=ft.FontWeight.BOLD), bar, muted(status)]
            else:
                body = [ft.Row([ft.Text(category_label(cat), size=14, expand=True),
                                muted(f"{fmt_eur(used)}  ·  без лимит")])]
            rows.append(card(ft.Column(body, spacing=6), padding=12,
                             on_click=lambda e, c=cat, l=limit: self.edit_budget(c, l)))
        self.budget_list.controls = rows

    def edit_budget(self, category, current):
        def saved(value):
            self.app.db.set_budget(category, value)
            self.app.data_changed()

        prompt_amount(
            self.app.page,
            category_label(category),
            "Месечен лимит (€)",
            saved,
            initial=f"{current:.2f}".replace(".", ",") if current else "",
            allow_empty=True,
            hint="Остави празно, за да махнеш лимита.",
        )
