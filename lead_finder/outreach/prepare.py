"""Складання черги листів з бази компаній: коротка назва, місто, послуги, тексти."""

import asyncio
import re
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from lead_finder import paths
from lead_finder.outreach import store, templates


SERVICES = {
    "таргетовану рекламу": ["таргет", "target", "meta ads", "facebook ads", "instagram ads"],
    "контекстну рекламу": ["контекст", "google ads", "ppc", "пошукова реклама"],
    "SMM": ["smm", "соцмереж", "соц. мереж"],
    "SEO": ["seo", "просування сайт"],
    "TikTok-рекламу": ["tiktok ads", "реклама в tiktok", "реклама tiktok"],
}


def short_name(name: str, website: str) -> str:
    """'Просування сайтів Львів — COMPAS Agency' -> 'COMPAS Agency'"""
    parts = [p.strip(" «»\"'") for p in re.split(r"\s+[—–|:-]\s+|\s*\|\s*", name or "") if p.strip()]
    generic = re.compile(r"просування|розробка|створення|маркетинг\b|агентство інтернет|сайт", re.I)
    good = [p for p in parts if not generic.search(p)] or parts
    latin = [p for p in good if re.search(r"[A-Za-z]{3,}", p)]
    best = (latin or good or [""])[0]
    best = re.sub(r"^(маркетингов\w+|рекламн\w+|digital|діджитал)?\s*(агенці\w+|агентств\w+|компані\w+)\s+",
                  "", best, flags=re.I).strip(" «»\"'")
    if not best or len(best) > 40:
        best = urlparse(website).netloc.removeprefix("www.").split(".")[0].capitalize()
    return best


def city_of(address: str) -> str:
    parts = [p.strip() for p in (address or "").split(",")]
    for p in parts:
        if p and not re.search(r"\d|вулиця|вул\.|проспект|площа|область|Україна|офіс", p, re.I):
            return p
    return ""


def pick_email(emails: str) -> str:
    lst = [e.strip() for e in (emails or "").split(",") if e.strip()]
    for prefix in ("hello@", "info@", "office@", "contact@", "project@", "sales@"):
        for e in lst:
            if e.startswith(prefix):
                return e
    return lst[0] if lst else ""


async def detect_services(http: httpx.AsyncClient, sem: asyncio.Semaphore, url: str) -> list[str]:
    if not url:
        return []
    async with sem:
        try:
            r = await http.get(url)
            text = BeautifulSoup(r.text, "html.parser").get_text(" ").lower()
        except Exception:
            return []
    return [name for name, kws in SERVICES.items() if any(k in text for k in kws)]


def render_row(row: dict) -> None:
    """Заповнює subject / body / tg_text рядка за поточними шаблонами."""
    row["subject"] = templates.render(templates.SUBJECT, row)
    row["body"] = templates.render(templates.BODY, row)
    row["tg_text"] = templates.render(templates.TG_TEXT, row)


async def prepare_queue() -> None:
    """Додає в чергу компанії з бази, яким ще не писали і в яких є email або Telegram."""
    leads = store.read_csv(paths.LEADS)
    queue = store.read_csv(paths.QUEUE)
    known = {r["email"].lower() for r in queue if r.get("email")} | \
            {r["name"].lower() for r in queue}

    new = []
    for l in leads:
        em = pick_email(l.get("emails", ""))
        tgs = [t.strip() for t in (l.get("telegram") or "").split(",") if t.strip()]
        tgs = [t for t in tgs if not t.rstrip("/").lower().endswith("bot")]  # боти не відповідають
        tg = tgs[0] if tgs else ""
        if l.get("status") != "ok" or not (em or tg):
            continue
        if em.lower() in known or l["name"].lower() in known:
            continue
        known |= {em.lower(), l["name"].lower()}
        new.append({"name": l["name"], "website": l.get("website", ""), "email": em,
                    "telegram": tg, "address": l.get("address", ""),
                    "rating": l.get("rating", ""), "reviews": l.get("reviews", "")})

    print(f"Нових компаній для черги: {len(new)}")
    print("   Визначаю послуги на сайтах (може зайняти кілька хвилин)...")
    sem = asyncio.Semaphore(8)
    async with httpx.AsyncClient(timeout=20, follow_redirects=True,
                                 headers={"User-Agent": "Mozilla/5.0"}) as http:
        services = await asyncio.gather(*(detect_services(http, sem, n["website"]) for n in new))

    for n, svc in zip(new, services):
        row = {k: "" for k in store.FIELDS}
        row.update(send="yes", name=n["name"], short_name=short_name(n["name"], n["website"]),
                   city=city_of(n["address"]), services=", ".join(svc),
                   email=n["email"], telegram=n["telegram"], status="pending",
                   website=n["website"], rating=n["rating"], reviews=n["reviews"])
        row["priority"] = str(store.priority(row))
        render_row(row)
        queue.append(row)

    store.write_queue(queue)
    print(f"✅ Черга: {paths.QUEUE} ({len(queue)} всього).")
    print("   Відкрий її, перевір short_name і текст. Щоб пропустити компанію, у колонці send напиши no.")
    print("   Якщо виправив short_name чи services, запусти:  python -m lead_finder.outreach rerender")


def rerender() -> int:
    """Перегенеровує subject/body/tg_text листів, які ще не надіслано. Повертає їх кількість."""
    queue = store.read_csv(paths.QUEUE)
    n = 0
    for row in queue:
        if row["status"] == "pending":
            render_row(row)
            n += 1
    store.write_queue(queue)
    return n
