"""Общи неща за екраните: цветове, карти, диалог за сума."""

import flet as ft

ACCENT = "#2563EB"
GREEN = "#16A34A"
ORANGE = "#F59E0B"
RED = "#DC2626"

# Цвят за всяка категория (за графиката и легендата).
CATEGORY_COLORS = {
    "groceries": "#22C55E",
    "dining": "#F97316",
    "bills": "#3B82F6",
    "transport": "#EAB308",
    "fun": "#A855F7",
    "shopping": "#EC4899",
    "health": "#14B8A6",
    "household": "#06B6D4",
    "other": "#94A3B8",
    "income": GREEN,
}


def card(content, padding=14, on_click=None):
    """Карта, която взима цветовете си от темата (изглежда добре и в светъл, и в тъмен режим)."""
    return ft.Container(
        content=content,
        bgcolor=ft.Colors.SURFACE_CONTAINER,
        padding=padding,
        border_radius=12,
        border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
        on_click=on_click,
        ink=on_click is not None,
    )


def title(text):
    return ft.Text(text, size=18, weight=ft.FontWeight.BOLD)


def muted(text, size=12):
    return ft.Text(text, size=size, color=ft.Colors.ON_SURFACE_VARIANT)


def parse_amount(text, allow_empty=False):
    """'12,50' -> 12.5. Празно -> None (ако е позволено). Иначе ValueError."""
    cleaned = (text or "").replace(" ", "").replace(",", ".").replace("€", "")
    if not cleaned and allow_empty:
        return None
    value = float(cleaned)
    if value <= 0:
        raise ValueError
    return round(value, 2)


def progress_color(fraction):
    return GREEN if fraction < 0.8 else ORANGE if fraction < 1 else RED


def prompt_amount(page, heading, label, on_ok, initial="", allow_empty=False, hint=None):
    """Диалог с едно поле за сума. on_ok(value) се вика с валидна сума (или None, ако е празно и позволено)."""
    field = ft.TextField(label=label, value=initial, keyboard_type=ft.KeyboardType.NUMBER, autofocus=True)

    def ok(e):
        try:
            value = parse_amount(field.value, allow_empty=allow_empty)
        except ValueError:
            field.error = "Въведи валидна положителна сума"
            page.update()
            return
        page.pop_dialog()
        on_ok(value)

    field.on_submit = ok  # Enter на клавиатурата = OK

    content = ft.Column([field] + ([muted(hint)] if hint else []), tight=True)
    page.show_dialog(
        ft.AlertDialog(
            title=ft.Text(heading),
            content=content,
            actions=[ft.TextButton("Отказ", on_click=lambda e: page.pop_dialog()), ft.TextButton("OK", on_click=ok)],
        )
    )


def confirm(page, heading, text, on_yes, yes_text="Изтрий"):
    def yes(e):
        page.pop_dialog()
        on_yes()

    page.show_dialog(
        ft.AlertDialog(
            title=ft.Text(heading),
            content=ft.Text(text),
            actions=[
                ft.TextButton("Отказ", on_click=lambda e: page.pop_dialog()),
                ft.TextButton(yes_text, on_click=yes, style=ft.ButtonStyle(color=RED)),
            ],
        )
    )
