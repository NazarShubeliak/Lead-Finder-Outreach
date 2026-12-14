"""Тексти листів і Telegram-повідомлень.

Тексти нижче — стандартні. Свої версії (з розділу «Шаблони» в GUI) лежать у templates.json
і завантажуються поверх стандартних. Порожнє поле у файлі = стандартний текст.
Поточні шаблони — атрибути модуля (templates.BODY тощо), читай їх у момент виклику.
"""

import json
import sys

from lead_finder import paths
from lead_finder.outreach import config


SUBJECT = "Автоматичні звіти з реклами для {short_name}"

BODY = """Добрий день!

Мене звати {sender}, я Python-розробник і автоматизую рутину маркетингових агенцій.

Бачу, що в {short_name} ви {services_phrase}. Скільки часу у вас іде на щотижневі звіти?

Я роблю так, щоб дані з Google Ads, Meta, TikTok та інших платформ самі збирались у Google Sheets або в готовий звіт для клієнта за розкладом, без ручного копіювання. Схоже рішення вже працює в компанії, де я працюю: тижневі та місячні звіти з 6+ рекламних платформ.

Якщо цікаво, можу за 15 хвилин показати, як це виглядає.

Портфоліо: {portfolio}

--
{sender}
Telegram: {tg}

Якщо тема не актуальна, просто відпишіть, і я більше не писатиму."""

FOLLOWUP = """Добрий день!

Підкажіть, будь ласка, чи актуальна для вас тема автоматизації звітів? Якщо ні, нічого страшного, більше не турбуватиму.

--
{sender}
Telegram: {tg}"""

TG_TEXT = """Добрий день! Мене звати {sender}, я Python-розробник і автоматизую рутину маркетингових агенцій.

Бачу, що в {short_name} ви {services_phrase}. Скільки часу у вас іде на щотижневі звіти?

Роблю так, щоб дані з Google Ads, Meta, TikTok та ін. самі збирались у Google Sheets або готовий звіт за розкладом. Схоже рішення вже працює: звіти з 6+ платформ.

Якщо цікаво, покажу за 15 хвилин. Портфоліо: {portfolio}"""

TEMPLATE_KEYS = ("SUBJECT", "BODY", "FOLLOWUP", "TG_TEXT")
DEFAULT_TEMPLATES = {k: globals()[k] for k in TEMPLATE_KEYS}
TEMPLATE_VARS = {
    "short_name": "назва компанії (коротка)",
    "city": "місто",
    "services_phrase": "що вони роблять, напр. «ведете SMM та SEO для клієнтів»",
    "sender": "твоє ім'я",
    "tg": "твій Telegram",
    "portfolio": "посилання на портфоліо",
}


def load_templates() -> None:
    data = {}
    if paths.TEMPLATES_FILE.exists():
        try:
            data = json.loads(paths.TEMPLATES_FILE.read_text(encoding="utf-8"))
        except (ValueError, OSError) as e:
            print(f"⚠ Не вдалося прочитати {paths.TEMPLATES_FILE}, беру стандартні шаблони: {e}", file=sys.stderr)
    for k in TEMPLATE_KEYS:
        v = data.get(k) if isinstance(data, dict) else None
        globals()[k] = v if isinstance(v, str) and v.strip() else DEFAULT_TEMPLATES[k]


def save_templates(values: dict) -> None:
    """Зберігає лише ті шаблони, що відрізняються від стандартних."""
    data = {k: values[k] for k in TEMPLATE_KEYS if values.get(k, "").strip() and values[k] != DEFAULT_TEMPLATES[k]}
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


def services_phrase(found: list[str]) -> str:
    if not found:
        return "працюєте з рекламою для клієнтів"
    if len(found) == 1:
        return f"ведете {found[0]} для клієнтів"
    return f"ведете {', '.join(found[:-1])} та {found[-1]} для клієнтів"


def render(tpl: str, row: dict) -> str:
    return tpl.format(
        sender=config.SENDER_NAME, tg=config.SENDER_TG, portfolio=config.PORTFOLIO,
        short_name=row["short_name"], city=row["city"],
        services_phrase=services_phrase([s for s in row["services"].split(", ") if s]),
    )


load_templates()
