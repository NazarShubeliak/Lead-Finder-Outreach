"""Черга листів бази (data/bases/<база>/queue.csv): читання, атомарний запис, пріоритет компаній."""

import csv
from pathlib import Path
from urllib.parse import urlparse

from lead_finder import paths


FIELDS = ["send", "priority", "name", "short_name", "city", "country", "lang", "services", "email", "telegram",
          "website", "rating", "reviews", "subject", "body", "tg_text", "status", "sent_at",
          "message_id", "followup_at", "fu_body", "replied_at", "tg_status", "notes"]

# Загальні поштові сервіси: адреса на них не прив'язана до домену компанії
FREE_MAIL = ("gmail.com", "ukr.net", "i.ua", "outlook.com", "yahoo.com", "meta.ua", "hotmail.com",
             "live.com", "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com", "mail.com",
             "gmx.com", "gmx.de", "gmx.net", "web.de", "t-online.de", "wp.pl", "onet.pl", "o2.pl",
             "interia.pl", "seznam.cz", "yahoo.co.uk", "hotmail.co.uk", "btinternet.com", "orange.fr",
             "libero.it", "googlemail.com")


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_queue(base: str) -> list[dict]:
    return read_csv(paths.queue_file(base))


def write_queue(rows: list[dict], base: str) -> None:
    path = paths.queue_file(base)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)  # атомарно: якщо скрипт впаде, черга не зіпсується


def all_queues() -> dict[str, list[dict]]:
    """Черги всіх баз: {база: рядки}."""
    return {base: read_queue(base) for base in paths.list_bases()}


def known_contacts() -> set[str]:
    """Email-и й назви компаній з черг усіх баз: щоб одна компанія не отримала листа двічі з різних баз."""
    known = set()
    for rows in all_queues().values():
        known |= {r["email"].lower() for r in rows if r.get("email")} | {(r.get("name") or "").lower() for r in rows}
    return known - {""}


def sent_today(day: str) -> int:
    """Скільки нових листів надіслано за день з усіх баз (денний ліміт спільний: скринька одна)."""
    return sum(1 for rows in all_queues().values() for r in rows if (r.get("sent_at") or "").startswith(day))


def priority(row: dict) -> int:
    """Чим вище, тим раніше пишемо. Від 0 до ~10."""
    score = 0
    em = row.get("email", "")
    site_domain = urlparse(row.get("website", "")).netloc.removeprefix("www.")
    if em:
        dom = em.split("@")[-1]
        score += 3 if (dom not in FREE_MAIL and site_domain and dom in site_domain) else 2
    if row.get("telegram"):
        score += 2
    if row.get("services"):
        score += 2  # бачимо, що вони ведуть рекламу, отже звіти їм точно актуальні
    try:
        if float(row.get("rating") or 0) >= 4.5 and int(float(row.get("reviews") or 0)) >= 10:
            score += 2  # жива агенція з клієнтами
        elif int(float(row.get("reviews") or 0)) >= 3:
            score += 1
    except ValueError:
        pass
    return score


def ensure_priority(rows: list[dict]) -> None:
    for r in rows:
        if not r.get("priority"):
            r["priority"] = str(priority(r))


def by_priority(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: int(r.get("priority") or 0), reverse=True)
