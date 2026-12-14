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


def sender_name(lang: str = "uk") -> str:
    return (SENDER_NAME_EN if lang == "en" else "") or SENDER_NAME


def portfolio(lang: str = "uk") -> str:
    return (PORTFOLIO_EN if lang == "en" else "") or PORTFOLIO


def reload() -> None:
    """Перечитує .env (значення з файлу важливіші за вже завантажені) і оновлює налаштування."""
    load_dotenv(ENV_FILE, override=True)
    _apply()


_apply()
