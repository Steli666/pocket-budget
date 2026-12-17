"""Автоматична категоризация, съвет за навиците и предупреждения за бюджета.

Съветът НЕ преразказва покупката, а оценява навиците ти: колко харчиш за
тази група за последните 30 дни, какъв дял от дохода е това и дали е над
здравословната норма (напр. „Харчиш твърде много за ненужна техника“).

1. Ако има AI ключ, питаме AI модела (с картина на навиците).
2. Ако няма ключ, няма интернет или AI-то отговори грешно -> локални правила (работят офлайн).

Ключът се въвежда В ПРИЛОЖЕНИЕТО (бутон 🔑 горе) и се пази само в базата на телефона,
никога в кода. Поддържани ключове:
- Google Gemini ("AIza..." или "AQ....") – безплатен от https://aistudio.google.com/apikey
- Pollinations ("pk_..." / "sk_...") – от https://enter.pollinations.ai
"""

import json
import re
import urllib.request
from datetime import datetime, timedelta

from storage import CATEGORIES, EXPENSE, EXPENSE_CATEGORY_KEYS, INCOME

AI_API_KEY = ""  # попълва се от настройките в приложението; празно = само локални правила

POLLINATIONS_URL = "https://gen.pollinations.ai/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
# Pollinations имена на модели -> Gemini модели (безплатни в Google AI Studio)
# Lite е ~10 пъти по-бърз (бележка за ~6 сек.) и чете бележките също толкова добре.
GEMINI_MODELS = {"openai": "gemini-flash-lite-latest", "openai-fast": "gemini-flash-lite-latest"}

try:  # ключ, вграден при изграждането на APK (от GitHub secret); файлът не е в хранилището
    from ai_key import BUILT_IN_KEY
except ImportError:
    BUILT_IN_KEY = ""

AI_TIMEOUT = 8  # секунди

HABIT_DAYS = 30  # за какъв период гледаме навиците

# ---------------------------------------------------------------------------
# Категоризация
# ---------------------------------------------------------------------------

_TRANSLIT = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s",
    "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sht",
    "ъ": "a", "ь": "y", "ю": "yu", "я": "ya",
})


def _norm(text):
    """Малки букви + кирилицата на латиница, за да хващаме и „суши“, и „sushi“."""
    return (text or "").lower().translate(_TRANSLIT)


# Техника – отделна група за съветите (в базата отива като „Пазаруване“).
# Проверява се ПРЕДИ сметките, за да не стане „нов телефон“ сметка за телефон.
TECH_WORDS = [
    "таблет", "tablet", "ipad", "лаптоп", "laptop", "notebook", "компютър", "computer", "macbook",
    "смартфон", "smartphone", "iphone", "нов телефон", "телефон нов", "samsung galaxy", "xiaomi",
    "слушалки", "headphones", "earbuds", "airpods", "часовник", "smartwatch", "apple watch",
    "монитор", "monitor", "телевизор", "television", "конзола", "playstation", "ps5", "xbox",
    "nintendo", "геймърск", "gaming", "клавиатура", "keyboard", "мишка за", "камера", "camera",
    "дрон", "drone", "колонка", "speaker", "зарядно", "charger", "powerbank", "видеокарта", "gpu",
    "техника", "електроника", "electronics", "джаджа", "gadget", "технополис", "техномаркет",
    "technomarket", "zora", "зора",
]

# Ключови думи на български и английски. Търсим ги в началото на дума, така че
# „бургер“ хваща и „бургери“, а „ток“ не хваща „Стокхолм“.
KEYWORDS = {
    "transport": ["такси", "автобус", "метро", "трамвай", "тролей", "бензин", "гориво", "дизел",
                  "паркинг", "влак", "самолет", "полет", "винетка", "карта за градски", "uber", "bolt",
                  "bus", "taxi", "fuel", "gas", "petrol", "parking", "train", "flight", "ticket", "shell",
                  "omv", "лукойл", "петрол", "ryanair", "wizz", "ремонт на кола", "сервиз"],
    "dining": ["кафе", "ресторант", "пица", "pica", "бургер", "дюнер", "doner", "дьонер", "кебап",
               "kebab", "шаурма", "shawarma", "дюнер", "суши", "sushi", "рамен", "ramen", "уок", "wok",
               "нудли", "noodles", "китайск", "chinese", "такос", "tacos", "паста", "pasta", "сандвич",
               "sandwich", "закуска", "баничка", "банич", "banitsa", "banica", "обяд", "вечеря", "бар",
               "кръчма", "механа", "бира", "beer", "коктейл", "cocktail", "сладолед", "десерт", "заведение",
               "доставка", "храна за вкъщи", "храна навън", "takeout", "take away", "takeaway", "delivery",
               "glovo", "foodpanda", "wolt", "takeaway", "coffee", "cafe", "restaurant", "pizza", "burger",
               "lunch", "dinner", "breakfast", "starbucks", "kfc", "mcdonald", "subway", "happy",
               "фаст фуд", "fast food"],
    "groceries": ["лидл", "кауфланд", "билла", "фантастико", "т маркет", "супермаркет", "магазин",
                  "хранителни", "хляб", "мляко", "сирене", "кашкавал", "колбас", "плодове", "зеленчуци",
                  "месо", "пиле", "яйца", "пазар", "храна", "lidl", "kaufland", "billa", "grocer",
                  "supermarket", "milk", "bread", "eggs", "fruit", "vegetables", "food"],
    "bills": ["наем", "ток", "електричество", "парно", "топлофикация", "вода", "интернет",
              "телефон", "сметка", "застраховка", "а1", "йеттел", "виваком", "rent", "electric",
              "water", "internet", "wifi", "phone", "bill", "insurance", "кредит", "вноска", "loan"],
    "fun": ["кино", "нетфликс", "спотифай", "игра", "игри", "концерт", "театър", "парти", "купон",
            "боулинг", "билярд", "дискотека", "клуб", "фестивал", "екскурзия", "почивка", "хотел",
            "netflix", "spotify", "disney", "hbo", "youtube", "twitch", "steam", "game", "movie",
            "cinema", "concert", "party", "bowling", "club", "festival", "trip", "hotel", "vacation",
            "залог", "казино", "лото", "bet365", "efbet", "casino"],
    "health": ["фитнес", "лекар", "аптека", "лекарства", "витамини", "зъболекар", "протеин",
               "болница", "преглед", "масаж", "gym", "fitness", "doctor", "pharmacy", "medicine",
               "vitamins", "dentist", "protein", "massage"],
    "household": ["дм", "препарат", "перилен", "тоалетна хартия", "шампоан", "сапун", "козметика",
                  "лилия", "dm", "ikea", "икеа", "jumbo", "джъмбо", "praktiker", "практикер", "мебел",
                  "furniture", "почистване", "cleaning"],
    "shopping": ["дрехи", "обувки", "маратонки", "тениска", "яке", "рокля", "дънки", "мол", "подарък",
                 "емаг", "парфюм", "бижу", "чанта", "книга", "играчка", "amazon", "temu", "shein", "emag",
                 "zara", "h&m", "nike", "adidas", "decathlon", "shoes", "sneakers", "clothes", "jacket",
                 "jeans", "gift", "perfume", "bag", "book", "toy", "aliexpress"],
}


def _compile(words):
    alts = sorted({_norm(w) for w in words}, key=len, reverse=True)
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(w) for w in alts) + ")")


_TECH_RE = _compile(TECH_WORDS)
_KEYWORD_RES = {key: _compile(words) for key, words in KEYWORDS.items()}


def is_tech(note):
    return bool(_TECH_RE.search(_norm(note)))


def guess_category(tx_type, note):
    if tx_type == INCOME:
        return "income"
    text = _norm(note)
    if _TECH_RE.search(text):
        return "shopping"
    for key, pattern in _KEYWORD_RES.items():
        if pattern.search(text):
            return key
    return "other"


def fix_other_categories(db):
    """Записи, останали в „Други“, получават по-точна категория (ако вече я познаваме)."""
    return db.recategorize_other(lambda note: guess_category(EXPENSE, note))


# ---------------------------------------------------------------------------
# Навици
# ---------------------------------------------------------------------------

def fmt_eur(value):
    """1234.5 -> '1 234,50 €' (български запис)."""
    return f"{value:,.2f}".replace(",", " ").replace(".", ",") + " €"


def fmt_pct(value):
    return f"{value:.0f}%" if value >= 10 else f"{value:.1f}%".replace(".", ",")


# Група за съветите: категория, или „tech“ за техника.
GROUP_NAMES = {**{k: v.split(" ", 1)[1].lower() for k, v in CATEGORIES.items()}, "tech": "техника"}
GROUP_NAMES.update({"dining": "храна навън и доставки", "fun": "забавления", "shopping": "пазаруване",
                    "other": "неща в „Други“"})

# Нежелани/незадължителни разходи – тук съветът е по-строг.
NON_ESSENTIAL = {"tech", "dining", "fun", "shopping", "other"}

# Здравословна горна граница като дял от месечния доход за 30 дни.
HEALTHY_SHARE = {
    "tech": 0.05, "dining": 0.10, "fun": 0.07, "shopping": 0.10, "other": 0.07,
    "groceries": 0.20, "transport": 0.15, "bills": 0.35, "health": 0.08, "household": 0.06,
}

TIPS = {
    "tech": "Преди следваща джаджа изчакай 48 часа и се запитай какво ще ти даде, което сегашната не може.",
    "dining": "Гответе вкъщи 2–3 пъти седмично и си носи обяд – това обикновено спестява половината.",
    "fun": "Избери 1–2 абонамента/забавления, които наистина ползваш, и спри останалите.",
    "shopping": "Сложи нещата в количката и купи след седмица, ако още ги искаш.",
    "other": "Опитай да записваш по-конкретно за какво са парите, за да видиш къде изтичат.",
    "groceries": "Пазарувай със списък и сит – и гледай промоциите на Lidl/Kaufland.",
    "transport": "Месечна карта за градски транспорт или споделено пътуване често излизат по-евтино.",
    "bills": "Провери за по-евтин тарифен план за телефон/интернет и спирай уредите от контакта.",
    "health": "Здравето си заслужава, но провери дали абонаментът за фитнес се ползва реално.",
    "household": "Купувай препарати в по-големи разфасовки или собствена марка на магазина.",
}


def _since(days=HABIT_DAYS):
    return (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")


def habit_profile(db, extra=None):
    """Картина на последните 30 дни. extra = (група, сума) за записа, който още не е в базата."""
    since = _since()
    groups = {}
    for category, amount, note in db.expenses_since(since):
        g = "tech" if category == "shopping" and is_tech(note) else category
        total, count = groups.get(g, (0.0, 0))
        groups[g] = (total + amount, count + 1)
    if extra:
        g, amount = extra
        total, count = groups.get(g, (0.0, 0))
        groups[g] = (total + amount, count + 1)

    salary = db.monthly_income()
    recent_income = db.income_since(since)
    month_income = salary or recent_income or db.summary().income
    return {
        "groups": groups,
        "spent": sum(t for t, _ in groups.values()),
        "income": month_income,
        "balance": db.summary().balance,
        "goals": db.goals(),
    }


def _goal_hint(goals, amount):
    """Колко от целта можеше да покрие тази сума."""
    open_goals = [g for g in goals if not g.done]
    if not open_goals:
        return ""
    g = min(open_goals, key=lambda x: x.target - x.saved)
    monthly = g.monthly_needed()
    if monthly:
        days = amount / monthly * 30
        when = f"{days:.0f} дни" if days >= 1 else "част от ден"
        return f"💡 С тези {fmt_eur(amount)} покриваш {when} спестяване за целта „{g.name}“."
    pct = amount / max(g.target - g.saved, 0.01) * 100
    if pct < 1:
        return ""
    return f"💡 Тези {fmt_eur(amount)} са {fmt_pct(pct)} от оставащото за целта „{g.name}“."


def local_advice(tx_type, category, amount, note, profile):
    income = profile["income"]

    if tx_type == INCOME:
        parts = [f"🎉 +{fmt_eur(amount)}."]
        needs = [(g, g.monthly_needed()) for g in profile["goals"] if not g.done and g.monthly_needed()]
        if needs:
            total = sum(m for _, m in needs)
            names = ", ".join(f"„{g.name}“" for g, _ in needs)
            if total <= amount * 0.5:
                parts.append(f"Прехвърли още днес {fmt_eur(total)} към {names} – така си в график за срока.")
            else:
                parts.append(f"Целите ти ({names}) искат {fmt_eur(total)} на месец – твърде много спрямо "
                             f"дохода. Удължи срока им и отделяй реално 20% ({fmt_eur(amount * 0.2)}).")
        else:
            parts.append(f"Правилото 50/30/20: отдели поне {fmt_eur(amount * 0.2)} (20%) за спестявания, "
                         "преди да започнеш да харчиш.")
        top = _worst_group(profile)
        if top:
            parts.append(f"Внимавай с {GROUP_NAMES[top[0]]} – там отиват {fmt_pct(top[1] * 100)} от дохода ти.")
        return " ".join(parts)

    group = "tech" if category == "shopping" and is_tech(note) else category
    total, count = profile["groups"].get(group, (amount, 1))
    name = GROUP_NAMES.get(group, group)
    limit = HEALTHY_SHARE.get(group, 0.07)
    parts = []

    if income > 0:
        share = total / income
        over = share > limit
        if over and group in NON_ESSENTIAL:
            parts.append(f"🚨 Харчиш твърде много за {'ненужна ' if group == 'tech' else ''}{name}: "
                         f"{fmt_eur(total)} за {HABIT_DAYS} дни ({fmt_pct(share * 100)} от дохода, "
                         f"норма до {limit * 100:.0f}%).")
        elif over:
            parts.append(f"⚠️ {name.capitalize()} ти струва {fmt_pct(share * 100)} от дохода "
                         f"(обичайно до {limit * 100:.0f}%). Това е нужен разход, но има къде да се свие.")
        elif group in NON_ESSENTIAL and count >= 4:
            parts.append(f"🔁 Това е {count}-ият път за {name} за {HABIT_DAYS} дни ({fmt_eur(total)}). "
                         f"Още си в нормата, но навикът се трупа.")
        elif group in NON_ESSENTIAL and share > limit * 0.7:
            left = income * limit - total
            parts.append(f"🟡 Наближаваш разумната граница за {name}: остават ти ~{fmt_eur(left)} "
                         f"до {limit * 100:.0f}% от дохода за този месец.")
        else:
            parts.append(f"👍 Разходите ти за {name} са в норма ({fmt_pct(share * 100)} от дохода за "
                         f"{HABIT_DAYS} дни).")

        if amount >= income * 0.15 and group in NON_ESSENTIAL:
            parts.append(f"Това е голяма покупка – {fmt_pct(amount / income * 100)} от месечния ти доход.")
        if profile["spent"] > income:
            parts.append(f"‼️ За {HABIT_DAYS} дни харчиш повече, отколкото печелиш "
                         f"({fmt_eur(profile['spent'])} срещу {fmt_eur(income)}).")
        if over or (group in NON_ESSENTIAL and count >= 4):
            parts.append(TIPS.get(group, ""))
    else:
        parts.append(f"Още нямаш записан доход, затова не мога да кажа дали {name} ти е много. "
                     "Добави заплатата си (в „Цели“ или като приход).")

    if profile["balance"] < 0:
        parts.append("Вече си на минус – спри незадължителните разходи до следващия доход.")
    elif group in NON_ESSENTIAL:
        hint = _goal_hint(profile["goals"], amount)
        if hint:
            parts.append(hint)
    return " ".join(p for p in parts if p)


def _worst_group(profile):
    """Незадължителната група с най-голям дял от дохода, ако е над нормата."""
    income = profile["income"]
    if income <= 0:
        return None
    worst = None
    for g, (total, _) in profile["groups"].items():
        if g not in NON_ESSENTIAL:
            continue
        share = total / income
        if share > HEALTHY_SHARE.get(g, 0.07) and (not worst or share > worst[1]):
            worst = (g, share)
    return worst


# ---------------------------------------------------------------------------
# AI
# ---------------------------------------------------------------------------

def is_gemini_key(key):
    """Pollinations ключовете започват с pk_/sk_; всичко друго (AIza..., AQ....) е Google Gemini."""
    return bool(key) and not key.startswith(("pk_", "sk_"))


def set_api_key(key):
    """Ключът от настройките има предимство; ако е празен, ползваме вградения."""
    global AI_API_KEY
    AI_API_KEY = (key or "").strip() or BUILT_IN_KEY


def ai_chat(messages, model="openai-fast", timeout=AI_TIMEOUT):
    """Праща съобщения към AI и връща речника от JSON отговора, или None при проблем."""
    if not AI_API_KEY:
        return None
    if is_gemini_key(AI_API_KEY):
        url, model = GEMINI_URL, GEMINI_MODELS.get(model, "gemini-flash-latest")
    else:
        url = POLLINATIONS_URL
    body = {"model": model, "response_format": {"type": "json_object"}, "messages": messages}
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {AI_API_KEY}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content = json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]["content"]
        return json.loads(content[content.find("{"): content.rfind("}") + 1])
    except Exception:
        return None


def _profile_text(profile):
    lines = [f"Месечен доход: {profile['income']:.2f} €. Баланс сега: {profile['balance']:.2f} €.",
             f"Разходи за последните {HABIT_DAYS} дни по групи:"]
    for g, (total, count) in sorted(profile["groups"].items(), key=lambda x: -x[1][0]):
        lines.append(f"- {GROUP_NAMES.get(g, g)}: {total:.2f} € ({count} пъти), "
                     f"норма до {HEALTHY_SHARE.get(g, 0.07) * 100:.0f}% от дохода")
    for goal in profile["goals"]:
        m = goal.monthly_needed()
        lines.append(f"Цел „{goal.name}“: {goal.saved:.0f}/{goal.target:.0f} €"
                     + (f", нужни {m:.0f} €/месец до срока" if m else ""))
    return "\n".join(lines)


def _ask_ai(tx_type, amount, note, profile, local_category):
    if tx_type == INCOME:
        task = f"Потребителят получи {amount:.2f} € („{note}“). Категорията е 'income'."
    else:
        task = (f"Потребителят току-що похарчи {amount:.2f} € за „{note}“. "
                f"Избери категория от: {EXPENSE_CATEGORY_KEYS}.")
    data = ai_chat([
        {"role": "system", "content":
            "Ти си честен, директен финансов съветник. Отговаряй САМО с JSON с ключове 'category' "
            "(един от дадените ключове) и 'advice' (2-3 изречения на български, с емоджи). "
            "НЕ преразказвай покупката и не повтаряй сумата и баланса. Оцени НАВИЦИТЕ от историята: "
            "кажи прямо, ако харчи твърде много за нещо ненужно (напр. „Харчиш твърде много за "
            "ненужна техника“), сравни с нормата и дай един конкретен съвет как да подобри навика."},
        {"role": "user", "content": task + "\n\n" + _profile_text(profile)},
    ])
    if not data:
        return None
    advice = str(data.get("advice") or "").strip()
    category = data.get("category")
    if tx_type == INCOME:
        category = "income"
    elif category not in EXPENSE_CATEGORY_KEYS or (category == "other" and local_category != "other"):
        category = local_category
    return (category, advice) if advice else None


# ---------------------------------------------------------------------------
# Бюджети и вход
# ---------------------------------------------------------------------------

def budget_warnings(db, categories):
    """Предупреждения за категориите, които са близо до или над месечния си лимит."""
    limits = db.budgets()
    spent = db.month_spent_by_category()
    messages = []
    for cat in dict.fromkeys(categories):  # без повторения, запазва реда
        limit = limits.get(cat)
        if not limit:
            continue
        used = spent.get(cat, 0.0)
        pct = used / limit * 100
        if pct >= 100:
            messages.append(f"🚨 Надхвърли бюджета за {CATEGORIES[cat]}: {fmt_eur(used)} от {fmt_eur(limit)}!")
        elif pct >= 80:
            messages.append(f"⚠️ Използва {pct:.0f}% от бюджета за {CATEGORIES[cat]} "
                            f"(остават {fmt_eur(limit - used)}).")
    return messages


def analyze(db, tx_type, amount, note):
    """Бавна операция (интернет): викай я извън UI нишката. Записът още не е в базата."""
    category = guess_category(tx_type, note)
    group = "tech" if category == "shopping" and is_tech(note) else category
    profile = habit_profile(db, extra=(group, amount) if tx_type == EXPENSE else None)
    profile["balance"] += amount if tx_type == INCOME else -amount
    result = _ask_ai(tx_type, amount, note, profile, category)
    if result:
        return result
    return category, local_advice(tx_type, category, amount, note, profile)
