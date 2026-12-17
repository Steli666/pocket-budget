"""Разчитане на касова бележка от снимка с AI (vision модел).

Снимката се праща към AI, който връща магазина, продуктите с цените и общата сума.
След това потребителят проверява резултата в приложението, преди да се запише.

Изисква AI ключ (бутон 🔑 в приложението). Без ключ (или без интернет) сканирането не работи,
но ръчното въвеждане продължава да работи нормално.
"""

import base64

import advisor
from advisor import guess_category
from storage import EXPENSE, EXPENSE_CATEGORY_KEYS

VISION_MODEL = "openai"  # модел, който разбира снимки
VISION_TIMEOUT = 60  # секунди: снимките се обработват по-бавно от текст

PROMPT = (
    "Това е снимка на касова бележка (най-често от България, на български). "
    "Извади всички купени продукти. Отговори САМО с JSON във формат: "
    '{"store": "име на магазина", "total": обща сума като число, '
    '"items": [{"name": "продукт", "price": крайна цена на реда като число, "category": "ключ"}]}. '
    "Правила: price е крайната сума за реда (количество × единична цена). "
    "Ако има отстъпка за продукт, извади я от неговата цена. "
    "Не включвай ДДС, рестото, платеното в брой/с карта и междинни суми като продукти. "
    "Имената на продуктите пиши четимо, с главна буква. "
    f"category е един от: {EXPENSE_CATEGORY_KEYS}. "
    "Ако бележката не се чете, върни {\"items\": []}."
)


class ReceiptError(Exception):
    pass


def _to_float(value):
    try:
        return round(float(str(value).replace(" ", "").replace(",", ".").replace("€", "")), 2)
    except (TypeError, ValueError):
        return None


def parse_receipt_json(data):
    """Проверява и почиства отговора на AI. Връща (магазин, обща сума, [(име, цена, категория)])."""
    if not isinstance(data, dict):
        raise ReceiptError("AI върна неочакван отговор.")
    items = []
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        price = _to_float(item.get("price"))
        if not name or price is None or price <= 0:
            continue
        cat = item.get("category")
        if cat not in EXPENSE_CATEGORY_KEYS:
            cat = guess_category(EXPENSE, name)
        items.append((name, price, cat))
    if not items:
        raise ReceiptError("Не открих продукти на снимката. Опитай с по-ясна и права снимка.")
    store = str(data.get("store") or "").strip()
    return store, _to_float(data.get("total")), items


def read_receipt(image_bytes, mime="image/jpeg"):
    """Бавна операция (интернет): викай я извън UI нишката."""
    if not advisor.AI_API_KEY:
        raise ReceiptError("За сканиране на бележки трябва безплатен AI ключ. Натисни 🔑 горе вдясно.")
    image_url = f"data:{mime};base64," + base64.b64encode(image_bytes).decode("ascii")
    data = advisor.ai_chat(
        [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": image_url}},
        ]}],
        model=VISION_MODEL,
        timeout=VISION_TIMEOUT,
    )
    if data is None:
        raise ReceiptError("AI не отговори. Провери интернета и ключа (🔑) и опитай пак след минута.")
    return parse_receipt_json(data)
