"""Сканиране на касова бележка: снимка (камера или галерия) -> AI -> проверка -> запис."""

import asyncio

import flet as ft

from advisor import budget_warnings, fmt_eur
from receipt_reader import ReceiptError, read_receipt
from storage import EXPENSE_CATEGORY_KEYS, category_label
from ui_common import ACCENT, card, muted, parse_amount, title


class ReceiptItemRow:
    """Един продукт в екрана за проверка: отметка, име, цена, категория."""

    def __init__(self, name, price, category, on_change):
        self.checkbox = ft.Checkbox(value=True, on_change=on_change)
        self.name = ft.TextField(value=name, dense=True, expand=True, on_change=on_change)
        self.price = ft.TextField(
            value=f"{price:.2f}".replace(".", ","), dense=True, width=96, suffix="€",
            keyboard_type=ft.KeyboardType.NUMBER, on_change=on_change,
        )
        self.category = ft.Dropdown(
            value=category, dense=True, expand=True,
            options=[ft.DropdownOption(key=k, text=category_label(k)) for k in EXPENSE_CATEGORY_KEYS],
        )
        self.view = card(
            ft.Column([ft.Row([self.checkbox, self.name, self.price], spacing=6), ft.Row([self.category])], spacing=6,
                      horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
            padding=8,
        )

    def price_value(self):
        try:
            return parse_amount(self.price.value)
        except ValueError:
            return None


class ReceiptFlow:
    def __init__(self, app):
        self.app = app
        self.page = app.page
        self.file_picker = ft.FilePicker()
        self.camera = None
        self.rows = []
        self.receipt_total = None

        # --- екран „Камера“ ---
        self.camera_box = ft.Container(height=480, border_radius=12, bgcolor=ft.Colors.BLACK)
        self.capture_btn = ft.Button("📸 Снимай", on_click=self.capture, bgcolor=ACCENT, color="#FFFFFF",
                                     height=46, expand=True)
        self.camera_view = ft.Column(
            [
                title("📷 Снимай бележката"),
                muted("Сложи бележката на равна повърхност, да се вижда цялата и да е добре осветена.", 13),
                self.camera_box,
                ft.Row([ft.OutlinedButton("Отказ", on_click=self.cancel, height=46), self.capture_btn]),
            ],
            spacing=12, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, visible=False,
        )

        # --- екран „Проверка на бележката“ ---
        self.status = ft.Row([ft.ProgressRing(width=22, height=22), ft.Text("🤖 Чета бележката...")])
        self.store = ft.TextField(label="🏪 Магазин")
        self.items_list = ft.Column(spacing=8)
        self.total_text = ft.Text(weight=ft.FontWeight.BOLD)
        self.save_btn = ft.Button("💾 Запази продуктите", on_click=self.save, bgcolor=ACCENT, color="#FFFFFF",
                                  height=46, expand=True)
        self.form = ft.Column(
            [
                self.store,
                muted("Провери продуктите и цените. Махни отметката на това, което не искаш да запишеш.", 13),
                self.items_list,
                self.total_text,
                ft.Row([ft.OutlinedButton("Отказ", on_click=self.cancel, height=46), self.save_btn]),
            ],
            spacing=12, horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        self.review_view = ft.Column(
            [title("🧾 Касова бележка"), self.status, self.form],
            spacing=12, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, visible=False,
        )

    # ---------- снимка ----------
    async def open_camera(self, e=None):
        try:
            import flet_camera as fc
        except ImportError:
            self.app.snack("Камерата не е налична тук. Ползвай „От галерията“.")
            return
        if self.camera is None:
            self.camera = fc.Camera(expand=True, preview_enabled=True)
            self.camera_box.content = self.camera
        self.capture_btn.disabled = True
        self.app.show(self.camera_view)
        try:
            cameras = await self.camera.get_available_cameras()
            back = next((c for c in cameras if c.lens_direction == fc.CameraLensDirection.BACK), None)
            if back is None and cameras:
                back = cameras[0]
            if back is None:
                raise RuntimeError("no camera")
            await self.camera.initialize(back, fc.ResolutionPreset.VERY_HIGH, enable_audio=False)
        except Exception:
            self.app.snack("Не успях да пусна камерата. Разреши достъп до камерата или ползвай „От галерията“.")
            self.app.show_tab(0)
            return
        self.capture_btn.disabled = False
        self.page.update()

    async def capture(self, e):
        self.capture_btn.disabled = True
        self.page.update()
        try:
            image = await self.camera.take_picture()
        except Exception:
            self.app.snack("Снимката не стана. Опитай пак.")
            self.capture_btn.disabled = False
            self.page.update()
            return
        await self.process(image)

    async def pick_from_gallery(self, e=None):
        files = await self.file_picker.pick_files(
            dialog_title="Избери снимка на бележка",
            file_type=ft.FilePickerFileType.IMAGE,
            with_data=True,
        )
        if not files:
            return
        f = files[0]
        image = f.bytes
        if image is None and f.path:
            with open(f.path, "rb") as fh:
                image = fh.read()
        if not image:
            self.app.snack("Не успях да отворя снимката.")
            return
        mime = "image/png" if (f.name or "").lower().endswith(".png") else "image/jpeg"
        await self.process(image, mime)

    # ---------- разчитане ----------
    async def process(self, image, mime="image/jpeg"):
        self.status.visible = True
        self.form.visible = False
        self.app.show(self.review_view)
        try:
            store, total, items = await asyncio.to_thread(read_receipt, image, mime)
        except ReceiptError as err:
            self.app.snack(f"⚠️ {err}")
            self.app.show_tab(0)
            return
        self.fill(store, total, items)

    def fill(self, store, total, items):
        """Показва разчетените продукти за проверка (ползва се и в тестовете)."""
        self.store.value = store
        self.receipt_total = total
        self.rows = [ReceiptItemRow(n, p, c, self.update_total) for n, p, c in items]
        self.items_list.controls = [r.view for r in self.rows]
        self.status.visible = False
        self.form.visible = True
        self.update_total()
        self.app.show(self.review_view)

    def update_total(self, e=None):
        chosen = [r.price_value() for r in self.rows if r.checkbox.value]
        total = sum(p for p in chosen if p)
        text = f"Общо избрани: {fmt_eur(total)}"
        if self.receipt_total:
            text += f"  (на бележката: {fmt_eur(self.receipt_total)})"
            if abs(total - self.receipt_total) > 0.05 and len(chosen) == len(self.rows):
                text += "\n⚠️ Сумите не съвпадат – провери цените."
        self.total_text.value = text
        self.save_btn.disabled = not chosen or any(p is None for p in chosen)
        if e is not None:
            self.page.update()

    def save(self, e):
        items = [
            ((r.name.value or "").strip() or "Продукт", r.price_value(), r.category.value)
            for r in self.rows if r.checkbox.value
        ]
        store = (self.store.value or "").strip()
        self.app.db.add_receipt(store, items, self.receipt_total)
        total = sum(p for _, p, _ in items)
        lines = [f"🧾 Записах {len(items)} продукта{' от ' + store if store else ''} за {fmt_eur(total)}."]
        lines += budget_warnings(self.app.db, [c for _, _, c in items])
        self.app.after_save("\n\n".join(lines), warn=len(lines) > 1)

    def release_camera(self):
        """Спира камерата, когато излезем от екрана (пести батерия)."""
        if self.camera is not None:
            self.camera_box.content = None
            self.camera = None

    def cancel(self, e=None):
        self.app.show_tab(0)
