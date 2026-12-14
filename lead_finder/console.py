import sys


def utf8_console() -> None:
    """Windows: консоль чи конвеєр у cp1251 не вміє емодзі та кирилицю в деяких місцях, тож виводимо в UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
