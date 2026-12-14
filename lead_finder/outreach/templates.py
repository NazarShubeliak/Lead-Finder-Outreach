"""Тексти листів і Telegram-повідомлень, окремо для кожної мови.

Українським компаніям пишемо українською, решті англійською (колонка lang у черзі).
Тексти нижче стандартні. Свої версії (з розділу «Шаблони» в GUI) лежать у templates.json
і завантажуються поверх стандартних. Порожнє поле у файлі = стандартний текст.
Поточні шаблони — templates.get(ключ, мова); читай їх у момент виклику.
"""

import json
import sys

from lead_finder import paths
from lead_finder.outreach import config
from lead_finder.outreach.services import services_phrase


LANGS = {"uk": "Українська", "en": "English"}
TEMPLATE_KEYS = ("SUBJECT", "BODY", "FOLLOWUP", "TG_TEXT")

DEFAULT_TEMPLATES = {
    "uk": {
        "SUBJECT": "Автоматичні звіти з реклами для {short_name}",
        "BODY": """Добрий день!

Мене звати {sender}, я Python-розробник і автоматизую рутину маркетингових агенцій.

Бачу, що в {short_name} ви {services_phrase}. Скільки часу у вас іде на щотижневі звіти?

Я роблю так, щоб дані з Google Ads, Meta, TikTok та інших платформ самі збирались у Google Sheets або в готовий звіт для клієнта за розкладом, без ручного копіювання. Схоже рішення вже працює в компанії, де я працюю: тижневі та місячні звіти з 6+ рекламних платформ.

Якщо цікаво, можу за 15 хвилин показати, як це виглядає.

Портфоліо: {portfolio}

--
{sender}
Telegram: {tg}

Якщо тема не актуальна, просто відпишіть, і я більше не писатиму.""",
        "FOLLOWUP": """Добрий день!

Підкажіть, будь ласка, чи актуальна для вас тема автоматизації звітів? Якщо ні, нічого страшного, більше не турбуватиму.

--
{sender}
Telegram: {tg}""",
        "TG_TEXT": """Добрий день! Мене звати {sender}, я Python-розробник і автоматизую рутину маркетингових агенцій.

Бачу, що в {short_name} ви {services_phrase}. Скільки часу у вас іде на щотижневі звіти?

Роблю так, щоб дані з Google Ads, Meta, TikTok та ін. самі збирались у Google Sheets або готовий звіт за розкладом. Схоже рішення вже працює: звіти з 6+ платформ.

Якщо цікаво, покажу за 15 хвилин. Портфоліо: {portfolio}""",
    },
    "en": {
        "SUBJECT": "Automated ad reports for {short_name}",
        "BODY": """Hi,

My name is {sender}. I'm a Python developer, and I automate routine work for marketing agencies.

I see that at {short_name} you {services_phrase}. How much time does your team spend on weekly reports?

I set things up so that data from Google Ads, Meta, TikTok and other platforms lands in Google Sheets or in a client-ready report on a schedule, with no manual copy-pasting. A similar setup already runs at the company I work for: weekly and monthly reports from 6+ ad platforms.

If that sounds useful, I can show you how it works in 15 minutes.

Portfolio: {portfolio}

--
{sender}
Telegram: {tg}

If this isn't relevant, just reply and I won't write again.""",
        "FOLLOWUP": """Hi,

Just checking whether automating your reports is relevant for you. If not, no worries, I won't bother you again.

--
{sender}
Telegram: {tg}""",
        "TG_TEXT": """Hi! My name is {sender}. I'm a Python developer, and I automate routine work for marketing agencies.

I see that at {short_name} you {services_phrase}. How much time does your team spend on weekly reports?

I make data from Google Ads, Meta, TikTok and more land in Google Sheets or a ready report on a schedule. A similar setup already runs with reports from 6+ platforms.

If you're interested, I can show you in 15 minutes. Portfolio: {portfolio}""",
    },
}

TEMPLATE_VARS = {
    "short_name": "назва компанії (коротка)",
    "city": "місто",
    "services_phrase": "що вони роблять, напр. «ведете SMM та SEO для клієнтів»",
    "sender": "твоє ім'я",
    "tg": "твій Telegram",
    "portfolio": "посилання на портфоліо",
}

CURRENT = {lang: dict(texts) for lang, texts in DEFAULT_TEMPLATES.items()}  # з урахуванням templates.json


def lang_of(row: dict) -> str:
    """Мова листа для рядка черги. Старі рядки без колонки lang — українською."""
    lang = (row.get("lang") or "uk").strip().lower()
    return lang if lang in LANGS else "uk"


def lang_for_country(country: str) -> str:
    """Україна (або невідома країна) — українською, решта — англійською."""
    return "uk" if (country or "UA").upper() == "UA" else "en"


def get(key: str, lang: str = "uk") -> str:
    return CURRENT[lang if lang in LANGS else "uk"][key]


def load_templates() -> None:
    data = {}
    if paths.TEMPLATES_FILE.exists():
        try:
            data = json.loads(paths.TEMPLATES_FILE.read_text(encoding="utf-8"))
        except (ValueError, OSError) as e:
            print(f"⚠ Не вдалося прочитати {paths.TEMPLATES_FILE}, беру стандартні шаблони: {e}", file=sys.stderr)
    if not isinstance(data, dict):
        data = {}
    if any(k in data for k in TEMPLATE_KEYS):  # старий формат: {"BODY": ...} без мов — це українські
        data = {"uk": data}
    for lang, defaults in DEFAULT_TEMPLATES.items():
        saved = data.get(lang) if isinstance(data.get(lang), dict) else {}
        for k in TEMPLATE_KEYS:
            v = saved.get(k)
            CURRENT[lang][k] = v if isinstance(v, str) and v.strip() else defaults[k]


def save_templates(values: dict) -> None:
    """values: {мова: {ключ: текст}}. Зберігає лише ті шаблони, що відрізняються від стандартних."""
    data = {}
    for lang, texts in values.items():
        changed = {k: texts[k] for k in TEMPLATE_KEYS
                   if texts.get(k, "").strip() and texts[k] != DEFAULT_TEMPLATES[lang][k]}
        if changed:
            data[lang] = changed
    tmp = paths.TEMPLATES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(paths.TEMPLATES_FILE)
    load_templates()


def check_template(tpl: str) -> str:
    """Повертає опис помилки в шаблоні або порожній рядок."""
    try:
        tpl.format(**{k: "" for k in TEMPLATE_VARS})
    except KeyError as e:
        return f"Невідома змінна {{{e.args[0]}}}. Доступні: " + ", ".join(f"{{{k}}}" for k in TEMPLATE_VARS)
    except (ValueError, IndexError):
        return "Зайва або незакрита фігурна дужка. Щоб написати саму дужку, подвій її: {{ або }}"
    return ""


QUEUE_FIELDS = {"SUBJECT": "subject", "BODY": "body", "TG_TEXT": "tg_text"}  # шаблон -> колонка черги


def signature(lang: str = "uk") -> dict:
    """Твої дані, що підставляються в листи цією мовою (з поточних налаштувань)."""
    return {"sender": config.sender_name(lang), "tg": config.SENDER_TG, "portfolio": config.portfolio(lang)}


def render(tpl: str, row: dict, sign: dict | None = None) -> str:
    lang = lang_of(row)
    return tpl.format(
        **(sign or signature(lang)),
        short_name=row["short_name"], city=row["city"],
        services_phrase=services_phrase([s for s in row["services"].split(", ") if s], lang),
    )


def render_key(key: str, row: dict) -> str:
    """Поточний шаблон key мовою рядка, з підставленими даними."""
    return render(get(key, lang_of(row)), row)


load_templates()
