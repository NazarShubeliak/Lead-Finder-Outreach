"""Налаштування пошти, підпису й розсилки з .env.

Значення — атрибути модуля, і GUI оновлює їх через reload(). Тому інші модулі читають
їх як `config.EMAIL_USER` у момент виклику, а не `from ...config import EMAIL_USER`.
Порожнє поле в .env означає значення за замовчуванням.
"""

import os

from dotenv import load_dotenv

from lead_finder.paths import ENV_FILE


FOLLOWUP_DAYS = 4  # через скільки днів тиші надсилати нагадування

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465
SMTP_SSL = True
IMAP_HOST = "imap.gmail.com"
EMAIL_USER = ""
EMAIL_PASS = ""  # для Gmail: пароль застосунку, не звичайний пароль

SENDER_NAME = "Назар Шубеляк"
SENDER_TG = "@nazarshb"
PORTFOLIO = "https://nazarshubeliak.github.io/uk/"
SENDER_NAME_EN = ""  # ім'я латиницею для англійських листів; порожнє = SENDER_NAME
PORTFOLIO_EN = ""    # портфоліо для англійських листів; порожнє = PORTFOLIO

TG_BOT_TOKEN = ""
TG_CHAT_ID = ""

DELAY_MIN, DELAY_MAX = 60, 180  # пауза між листами, секунд

_DEFAULTS = {k: v for k, v in globals().items() if k.isupper()}


def _apply() -> None:
    def g(key: str) -> str:
        return os.getenv(key) or str(_DEFAULTS[key])

    global SMTP_HOST, SMTP_PORT, SMTP_SSL, IMAP_HOST, EMAIL_USER, EMAIL_PASS
    global SENDER_NAME, SENDER_TG, PORTFOLIO, SENDER_NAME_EN, PORTFOLIO_EN
    global TG_BOT_TOKEN, TG_CHAT_ID, DELAY_MIN, DELAY_MAX
    SMTP_HOST, SMTP_PORT = g("SMTP_HOST"), int(g("SMTP_PORT"))
    SMTP_SSL = (os.getenv("SMTP_SSL") or "1") == "1"
    IMAP_HOST = g("IMAP_HOST")
    EMAIL_USER, EMAIL_PASS = g("EMAIL_USER"), g("EMAIL_PASS")
    SENDER_NAME, SENDER_TG, PORTFOLIO = g("SENDER_NAME"), g("SENDER_TG"), g("PORTFOLIO")
    SENDER_NAME_EN, PORTFOLIO_EN = g("SENDER_NAME_EN"), g("PORTFOLIO_EN")
    TG_BOT_TOKEN, TG_CHAT_ID = g("TG_BOT_TOKEN"), g("TG_CHAT_ID")
    DELAY_MIN, DELAY_MAX = int(g("DELAY_MIN")), int(g("DELAY_MAX"))


# Офіційна транслітерація (постанова КМУ № 55, 2010): «Назар Шубеляк» -> «Nazar Shubeliak».
# Друге значення — для початку слова (Яна -> Yana, але Шубеляк -> Shubeliak).
_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e", "є": ("ie", "ye"), "ж": "zh",
    "з": "z", "и": "y", "і": "i", "ї": ("i", "yi"), "й": ("i", "y"), "к": "k", "л": "l", "м": "m", "н": "n",
    "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch",
    "ш": "sh", "щ": "shch", "ь": "", "ю": ("iu", "yu"), "я": ("ia", "ya"), "'": "", "’": "", "ʼ": "",
    "ы": "y", "э": "e", "ё": "io", "ъ": "",
}


def transliterate(text: str) -> str:
    out = []
    for i, ch in enumerate(text):
        low = ch.lower()
        if low not in _TRANSLIT:
            out.append(ch)
            continue
        at_start = i == 0 or not text[i - 1].isalpha()
        if low == "г" and i > 0 and text[i - 1].lower() == "з":
            lat = "gh"  # «зг» -> «zgh», щоб не плутати з «ж»
        else:
            lat = _TRANSLIT[low]
            if isinstance(lat, tuple):
                lat = lat[1] if at_start else lat[0]
        out.append(lat.capitalize() if ch.isupper() else lat)
    return "".join(out)


def sender_name(lang: str = "uk") -> str:
    """Ім'я в підписі. Для англійських листів — SENDER_NAME_EN, а якщо його немає, транслітерація SENDER_NAME."""
    if lang == "en":
        return SENDER_NAME_EN or transliterate(SENDER_NAME)
    return SENDER_NAME


def portfolio(lang: str = "uk") -> str:
    return (PORTFOLIO_EN if lang == "en" else "") or PORTFOLIO


def reload() -> None:
    """Перечитує .env (значення з файлу важливіші за вже завантажені) і оновлює налаштування."""
    load_dotenv(ENV_FILE, override=True)
    _apply()


_apply()
