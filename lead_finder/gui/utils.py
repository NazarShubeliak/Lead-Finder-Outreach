"""Допоміжне для інтерфейсу: .env, зрозумілі помилки, числа й відмінки, відкриття файлів."""

import imaplib
import os
import smtplib
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

from lead_finder import paths


REQUIRED = {"GOOGLE_PLACES_KEY": "Google Places API key", "EMAIL_USER": "Gmail-адреса",
            "EMAIL_PASS": "пароль застосунку Gmail"}


def save_env(values: dict) -> None:
    """Оновлює .env, зберігаючи ключі, яких немає у формі."""
    current = dotenv_values(paths.ENV_FILE) if paths.ENV_FILE.exists() else {}
    current.update(values)
    for k, v in values.items():
        if v is None:
            os.environ.pop(k, None)  # load_dotenv не прибирає видалені ключі
    lines = [f"{k}={v}" for k, v in current.items() if v is not None]
    paths.ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def explain_error(e: Exception) -> str:
    """Перекладає типові помилки пошти на зрозумілу мову."""
    text = str(e)
    auth_failed = (isinstance(e, smtplib.SMTPAuthenticationError)
                   or (isinstance(e, imaplib.IMAP4.error) and "AUTHENTICATIONFAILED" in text)
                   # Gmail просто обриває з'єднання на логіні, якщо пароль не підходить
                   or (isinstance(e, smtplib.SMTPServerDisconnected) and "unexpectedly closed" in text))
    if auth_failed:
        return ("Схоже, Gmail не прийняв адресу або пароль. Потрібен пароль застосунку (16 літер), "
                "а не звичайний пароль від пошти: myaccount.google.com → Безпека → Двоетапна перевірка → "
                "Паролі застосунків. Створи новий і встав його в «Налаштуваннях».")
    if isinstance(e, (OSError, TimeoutError)) and not isinstance(e, smtplib.SMTPException):
        return f"Немає з'єднання з сервером пошти. Перевір інтернет і адреси серверів. ({type(e).__name__}: {e})"
    return f"{type(e).__name__}: {e}"


def missing_settings() -> list[str]:
    return [label for key, label in REQUIRED.items() if not os.getenv(key)]


def int_of(entry, default: int) -> int:
    try:
        return max(0, int(entry.get()))
    except ValueError:
        return default


def plural(n: int, one: str, few: str, many: str) -> str:
    """plural(3, 'лист', 'листи', 'листів') -> '3 листи'"""
    if n % 10 == 1 and n % 100 != 11:
        w = one
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        w = few
    else:
        w = many
    return f"{n} {w}"


def open_file(path: Path) -> None:
    if not path.exists():
        return
    if os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])
