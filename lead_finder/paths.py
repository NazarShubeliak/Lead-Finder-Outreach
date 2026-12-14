"""Де лежать файли проєкту.

Шляхи абсолютні, тож команди працюють з будь-якої теки. Модуль також завантажує .env,
щоб DATA_DIR / TEMPLATES_FILE могли перевизначити шляхи.

Компанії й листи зберігаються базами: data/bases/<назва>/leads.csv (знайдені компанії)
і data/bases/<назва>/queue.csv (листи до них). Кожну базу можна розсилати окремо.
"""

import os
import re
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

TEMPLATES_FILE = _resolve(os.getenv("TEMPLATES_FILE") or DATA_DIR / "templates.json")  # свої шаблони, спільні
BASES_DIR = DATA_DIR / "bases"
DEFAULT_BASE = "ukraine"  # сюди переносяться дані зі старої версії (data/leads.csv, data/outreach_queue.csv)


def clean_base_name(name: str) -> str:
    """'leads from Poland' -> 'leads_from_Poland'. Порожній рядок, якщо з назви нічого не лишилось."""
    return re.sub(r"[^\w\-]+", "_", (name or "").strip()).strip("_.")[:60]


def base_dir(base: str) -> Path:
    return BASES_DIR / base


def leads_file(base: str) -> Path:
    return base_dir(base) / "leads.csv"


def queue_file(base: str) -> Path:
    return base_dir(base) / "queue.csv"


def list_bases() -> list[str]:
    if not BASES_DIR.exists():
        return []
    return sorted((p.name for p in BASES_DIR.iterdir() if p.is_dir()), key=str.lower)


def resolve_base(name: str | None) -> str:
    """База для команди: вказана; або єдина наявна; або стандартна, якщо баз ще немає."""
    if name:
        clean = clean_base_name(name)
        if not clean:
            raise SystemExit(f"❌ Неправильна назва бази: {name!r}")
        return clean
    bases = list_bases()
    if len(bases) == 1:
        return bases[0]
    if not bases:
        return DEFAULT_BASE
    raise SystemExit("❌ Вкажи базу: --base " + " | ".join(bases))


def _migrate_legacy() -> None:
    """Стара версія тримала одну базу в data/leads.csv і data/outreach_queue.csv: переносимо в data/bases/."""
    old = {DATA_DIR / "leads.csv": "leads.csv", DATA_DIR / "outreach_queue.csv": "queue.csv"}
    if not any(p.exists() for p in old) or base_dir(DEFAULT_BASE).exists():
        return
    base_dir(DEFAULT_BASE).mkdir(parents=True)
    for src, name in old.items():
        if src.exists():
            src.replace(base_dir(DEFAULT_BASE) / name)


_migrate_legacy()
