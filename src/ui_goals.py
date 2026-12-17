"""Раздел „Цели“: цели за спестяване със срок, месечна вноска в € и % от заплатата.

Внесеното в цел излиза от баланса (парите са „заделени“), а изтегленото се връща в него.
"""

from datetime import date

import flet as ft

from advisor import fmt_eur, fmt_pct
from storage import MONTHS_BG_SHORT, add_months
from ui_common import ACCENT, GREEN, ORANGE, RED, card, confirm, muted, parse_amount, prompt_amount, title

RECOMMENDED_SHARE = 0.20  # правилото 50/30/20: 20% от заплатата за спестявания


def fmt_date(d):
    return f"{d.day} {MONTHS_BG_SHORT[d.month - 1]} {d.year}"


def fmt_duration(months):
    months = round(months)
    if months < 12:
        return f"{months} мес."
    years, rest = divmod(months, 12)
    return f"{years} г." + (f" и {rest} мес." if rest else "")


def plan_lines(target_left, months, salary):
    """Текст за плана: колко €/месец и какъв % от заплатата."""
    monthly = target_left / max(months, 1.0)
    line = f"💶 Отделяй {fmt_eur(monthly)} на месец"
    color = None
    if salary:
        pct = monthly / salary * 100
        line += f" = {fmt_pct(pct)} от заплатата"
        if pct > 50:
            line += "\n⚠️ Това е над половината заплата – помисли за по-дълъг срок."
            color = RED
        elif pct > 30:
            line += "\n🟠 Амбициозно – ще трябва да режеш от другите разходи."
            color = ORANGE
        else:
            line += " ✅"
            color = GREEN
    return line, color


def parse_months(text):
    """'12' -> 12 (месеца). Празно -> None. Иначе ValueError."""
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    value = int(cleaned)
    if value <= 0 or value > 600:
        raise ValueError
    return value


class GoalsTab:
    def __init__(self, app):
        self.app = app
        self.totals = ft.Text(size=14)
        self.salary_btn = ft.TextButton(on_click=self.edit_salary)
        self.goal_list = ft.Column(spacing=10)
        self.view = ft.Column(
            [
                ft.Row([title("🐷 Цели за спестяване"),
                        ft.IconButton(ft.Icons.ADD_CIRCLE, icon_color=ACCENT, tooltip="Нова цел",
                                      on_click=self.new_goal)],
                       alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                card(ft.Column([self.totals, self.salary_btn], spacing=4)),
                self.goal_list,
            ],
            spacing=12, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, visible=False,
        )

    # ---------- общо ----------
    def refresh(self):
        db = self.app.db
        goals = db.goals()
        s = db.summary()
        salary = db.monthly_income()
        lines = [f"Отделени в цели: {fmt_eur(s.in_goals)}", f"Свободен баланс: {fmt_eur(s.balance)}"]
        monthly = sum(m for g in goals if (m := g.monthly_needed()))
        if monthly:
            line = f"За всички цели: {fmt_eur(monthly)} на месец"
            if salary:
                line += f" ({fmt_pct(monthly / salary * 100)} от заплатата)"
            lines.append(line)
        self.totals.value = "\n".join(lines)
        self.salary_btn.content = (f"💼 Заплата: {fmt_eur(salary)} / месец ✏️" if salary
                                   else "💼 Въведи месечната си заплата ✏️")
        if not goals:
            self.goal_list.controls = [muted("Още нямаш цели. Натисни ➕, за да добавиш "
                                             "(напр. „Телефон“, 800 €, за 6 месеца).", 14)]
            return
        self.goal_list.controls = [self.goal_card(g, salary) for g in goals]

    def edit_salary(self, e):
        db = self.app.db
        current = db.monthly_income()

        def done(value):
            db.set_monthly_income(value)
            self.app.data_changed()

        prompt_amount(self.app.page, "Месечна заплата", "Нетна заплата (€)", done,
                      initial=f"{current:g}" if current else "", allow_empty=True,
                      hint="По нея смятам какъв % да отделяш за целите и дали харчиш много.")

    # ---------- карта на цел ----------
    def goal_card(self, g, salary):
        status = "🎉 Целта е постигната!" if g.done else f"Остават {fmt_eur(g.left)}"
        rows = [
            ft.Row([ft.Text(g.name, size=16, weight=ft.FontWeight.BOLD, expand=True),
                    ft.Text(f"{g.progress * 100:.0f}%", weight=ft.FontWeight.BOLD,
                            color=GREEN if g.done else None)]),
            ft.ProgressBar(value=g.progress, color=GREEN if g.done else ACCENT,
                           bgcolor=ft.Colors.OUTLINE_VARIANT, bar_height=10, border_radius=5),
            muted(f"{fmt_eur(g.saved)} от {fmt_eur(g.target)}  ·  {status}", 13),
        ]
        if not g.done:
            rows += self.plan_controls(g, salary)
        rows.append(
            ft.Row(
                [
                    ft.TextButton("➕ Внеси", on_click=lambda e: self.move(g, +1)),
                    ft.TextButton("➖ Изтегли", on_click=lambda e: self.move(g, -1)),
                    ft.Container(expand=True),
                    ft.IconButton(ft.Icons.EVENT, tooltip="Срок", on_click=lambda e: self.edit_deadline(g)),
                    ft.IconButton(ft.Icons.DELETE_OUTLINE, tooltip="Изтрий",
                                  on_click=lambda e: self.delete(g)),
                ],
                spacing=0,
            )
        )
        return card(ft.Column(rows, spacing=8))

    def plan_controls(self, g, salary):
        out = []
        d = g.deadline_date()
        if d:
            months = g.months_left()
            if months <= 0:
                out.append(ft.Text(f"⌛ Срокът ({fmt_date(d)}) изтече – натисни 📅 за нов.", size=13, color=RED))
            else:
                out.append(muted(f"📅 Срок: {fmt_date(d)} (след {fmt_duration(months)})", 13))
                line, color = plan_lines(g.left, months, salary)
                out.append(ft.Text(line, size=13, color=color, weight=ft.FontWeight.W_500))
        else:
            out.append(muted("📅 Няма срок – натисни 📅, за да видиш колко да отделяш на месец.", 13))
        if salary:
            per_month = salary * RECOMMENDED_SHARE
            out.append(muted(f"При 20% от заплатата ({fmt_eur(per_month)}/мес.) я постигаш за "
                             f"{fmt_duration(max(g.left / per_month, 1))}", 12))
        return out

    # ---------- действия ----------
    def move(self, goal, sign):
        app = self.app

        def done(value):
            if sign > 0:
                free = app.db.summary().balance
                if value > free:
                    app.snack(f"⚠️ Нямаш толкова свободни пари – балансът ти е {fmt_eur(free)}.")
                    return
            else:
                value = min(value, goal.saved)
            was_done = goal.done
            app.db.change_goal(goal.id, sign * value)
            app.data_changed()
            if sign > 0 and not was_done and goal.saved + value >= goal.target:
                app.snack(f"🎉 Поздравления! Постигна целта „{goal.name}“!")
            else:
                verb = "отделени от баланса" if sign > 0 else "върнати в баланса"
                app.snack(f"🐷 {fmt_eur(value)} {verb}.")

        if sign > 0:
            heading = f"Внеси в „{goal.name}“"
            hint = f"Сумата излиза от баланса (свободни: {fmt_eur(app.db.summary().balance)})."
            monthly = goal.monthly_needed()
            initial = f"{monthly:.2f}" if monthly else ""
        else:
            heading, hint, initial = f"Изтегли от „{goal.name}“", "Сумата се връща в баланса.", ""
        prompt_amount(app.page, heading, "Сума (€)", done, initial=initial, hint=hint)

    def edit_deadline(self, goal):
        page = self.app.page
        current = goal.months_left()
        months = ft.TextField(label="За колко месеца искаш да я постигнеш?", autofocus=True,
                              value=str(max(round(current), 1)) if current else "",
                              keyboard_type=ft.KeyboardType.NUMBER)
        preview = ft.Text(size=13)

        def update_preview(e=None):
            try:
                n = parse_months(months.value)
            except ValueError:
                n = None
            if n:
                line, color = plan_lines(goal.left, n, self.app.db.monthly_income())
                preview.value = f"До {fmt_date(add_months(date.today(), n))}\n{line}"
                preview.color = color
            else:
                preview.value = "Празно = без срок."
                preview.color = None
            if e is not None:
                page.update()

        def ok(e):
            try:
                n = parse_months(months.value)
            except ValueError:
                months.error = "Въведи цяло число месеци (1–600)"
                page.update()
                return
            page.pop_dialog()
            self.app.db.set_goal_deadline(goal.id, add_months(date.today(), n) if n else None)
            self.app.data_changed()

        months.on_change = update_preview
        months.on_submit = ok
        update_preview()
        page.show_dialog(ft.AlertDialog(
            title=ft.Text(f"Срок за „{goal.name}“"),
            content=ft.Column([months, preview], tight=True),
            actions=[ft.TextButton("Отказ", on_click=lambda e: page.pop_dialog()),
                     ft.TextButton("Запази", on_click=ok)],
        ))

    def delete(self, goal):
        def yes():
            self.app.db.delete_goal(goal.id)  # отделените пари се връщат в баланса
            self.app.data_changed()

        text = f"Да изтрия ли целта „{goal.name}“?"
        if goal.saved:
            text += f"\n{fmt_eur(goal.saved)} ще се върнат в баланса."
        confirm(self.app.page, "Изтриване", text, yes)

    def new_goal(self, e):
        page = self.app.page
        db = self.app.db
        salary0 = db.monthly_income()
        name = ft.TextField(label="Име на целта (напр. Телефон, Почивка)", autofocus=True)
        target = ft.TextField(label="Нужна сума (€)", keyboard_type=ft.KeyboardType.NUMBER)
        months = ft.TextField(label="За колко месеца? (напр. 12)", keyboard_type=ft.KeyboardType.NUMBER)
        salary = ft.TextField(label="Месечна заплата (€)", value=f"{salary0:g}" if salary0 else "",
                              keyboard_type=ft.KeyboardType.NUMBER)
        preview = ft.Text(size=13)

        def read(field, parser):
            try:
                return parser(field.value)
            except ValueError:
                return None

        def update_preview(e=None):
            t = read(target, parse_amount)
            n = read(months, parse_months)
            s = read(salary, lambda v: parse_amount(v, allow_empty=True))
            if t and n:
                line, color = plan_lines(t, n, s)
                preview.value = f"До {fmt_date(add_months(date.today(), n))}\n{line}"
                preview.color = color
            else:
                preview.value = "Въведи сума и срок, за да видиш колко да отделяш на месец."
                preview.color = None
            if e is not None:
                page.update()

        def ok(e):
            name.error = None if (name.value or "").strip() else "Напиши име"
            value = read(target, parse_amount)
            target.error = None if value else "Въведи валидна сума"
            try:
                n = parse_months(months.value)
                months.error = None
            except ValueError:
                n = None
                months.error = "Цяло число месеци (1–600)"
            try:
                s = parse_amount(salary.value, allow_empty=True)
                salary.error = None
            except ValueError:
                s = None
                salary.error = "Въведи валидна сума"
            if name.error or target.error or months.error or salary.error:
                page.update()
                return
            page.pop_dialog()
            if s:
                db.set_monthly_income(s)
            db.add_goal(name.value.strip(), value, add_months(date.today(), n) if n else None)
            self.app.data_changed()

        for f in (target, months, salary):
            f.on_change = update_preview
        salary.on_submit = ok
        update_preview()
        page.show_dialog(
            ft.AlertDialog(
                title=ft.Text("Нова цел"),
                content=ft.Column([name, target, months, salary, preview], tight=True),
                actions=[ft.TextButton("Отказ", on_click=lambda e: page.pop_dialog()),
                         ft.TextButton("Добави", on_click=ok)],
            )
        )
