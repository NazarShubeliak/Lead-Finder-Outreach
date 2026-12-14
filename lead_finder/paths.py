"""Де лежать файли проєкту.

Шляхи абсолютні, тож команди працюють з будь-якої теки. Модуль також завантажує .env,
щоб змінні LEADS_FILE / QUEUE_FILE / TEMPLATES_FILE / DATA_DIR могли перевизначити шляхи.
"""

import os
from pathlib import Path

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"

load_dotenv(ENV_FILE)


def _resolve(value: str | Path) -> Path:
    p = Path(value)
    return p if p.is_absolute() else ROOT / p


DATA_DIR = _resolve(os.getenv("DATA_DIR") or "data")
DATA_DIR.mkdir(parents=True, exist_ok=True)

LEADS = _resolve(os.getenv("LEADS_FILE") or DATA_DIR / "leads.csv")             # база компаній
QUEUE = _resolve(os.getenv("QUEUE_FILE") or DATA_DIR / "outreach_queue.csv")    # черга листів і статуси
TEMPLATES_FILE = _resolve(os.getenv("TEMPLATES_FILE") or DATA_DIR / "templates.json")  # свої шаблони
