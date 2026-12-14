"""Складання черги листів з бази компаній: коротка назва, місто, послуги, тексти."""

import asyncio
import re
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from lead_finder import paths
from lead_finder.outreach import store, templates
from lead_finder.outreach.services import find_services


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
    return find_services(text)


def country_of(lead: dict) -> str:
    """Код країни (UA, PL, US…): з Google Places, а для старих записів і списку сайтів — здогадка."""
    if lead.get("country"):
        return lead["country"].upper()
    if "Україна" in (lead.get("address") or "") or "+380" in (lead.get("phones") or ""):
        return "UA"
    if urlparse(lead.get("website") or "").netloc.endswith(".ua"):
        return "UA"
    return ""


def render_row(row: dict) -> None:
    """Заповнює subject / body / tg_text рядка за поточними шаблонами його мови."""
    row["subject"] = templates.render_key("SUBJECT", row)
    row["body"] = templates.render_key("BODY", row)
    row["tg_text"] = templates.render_key("TG_TEXT", row)


async def prepare_queue(base: str) -> None:
    """Додає в чергу бази компанії з неї, яким ще не писали (з жодної бази) і в яких є email або Telegram."""
    leads = store.read_csv(paths.leads_file(base))
    queue = store.read_queue(base)
    known = store.known_contacts()

    new = []
    for l in leads:
        em = pick_email(l.get("emails", ""))
        tgs = [t.strip() for t in (l.get("telegram") or "").split(",") if t.strip()]
        tgs = [t for t in tgs if not t.rstrip("/").lower().endswith("bot")]  # боти не відповідають
        tg = tgs[0] if tgs else ""
        if l.get("status") != "ok" or not (em or tg):
            continue
        if (em and em.lower() in known) or l["name"].lower() in known:
            continue
        known |= {em.lower(), l["name"].lower()}
        country = country_of(l)
        new.append({"name": l["name"], "website": l.get("website", ""), "email": em,
                    "telegram": tg, "address": l.get("address", ""), "city": l.get("city", ""),
                    "country": country, "lang": templates.lang_for_country(country),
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
                   city=n["city"] or city_of(n["address"]), country=n["country"], lang=n["lang"],
                   services=", ".join(svc),
                   email=n["email"], telegram=n["telegram"], status="pending",
                   website=n["website"], rating=n["rating"], reviews=n["reviews"])
        row["priority"] = str(store.priority(row))
        render_row(row)
        queue.append(row)

    store.write_queue(queue, base)
    print(f"✅ Черга бази «{base}»: {paths.queue_file(base)} ({len(queue)} всього).")
    print("   Відкрий її, перевір short_name і текст. Щоб пропустити компанію, у колонці send напиши no.")
    print(f"   Якщо виправив short_name чи services, запусти:  python -m lead_finder.outreach rerender --base {base}")


def update_signature(old: dict[str, dict]) -> tuple[int, int]:
    """Переписує складені (ще не надіслані) листи всіх баз під новий підпис (ім'я, Telegram, портфоліо).

    old — {мова: templates.signature(мова)} до зміни налаштувань. Лист оновлюється, лише якщо
    збігається з тим, що дав би шаблон зі старим підписом, тобто ти його не редагував вручну.
    Повертає (оновлено листів, лишено як були).
    """
    new = {lang: templates.signature(lang) for lang in templates.LANGS}
    if new == old:
        return 0, 0
    updated = kept = 0
    for base, queue in store.all_queues().items():
        changed = False
        for r in queue:
            lang = templates.lang_of(r)
            if r.get("status") != "pending" or old[lang] == new[lang]:
                continue
            fields = {}
            for key, f in templates.QUEUE_FIELDS.items():
                tpl = templates.get(key, lang)
                try:
                    if r.get(f, "") == templates.render(tpl, r, old[lang]):
                        fields[f] = templates.render(tpl, r, new[lang])
                except (KeyError, ValueError, IndexError):
                    pass
            if fields and fields != {f: r.get(f, "") for f in fields}:
                r.update(fields)
                updated += 1
                changed = True
            elif not fields:
                kept += 1
        if changed:
            store.write_queue(queue, base)
    return updated, kept


def rerender(base: str) -> int:
    """Перегенеровує subject/body/tg_text листів бази, які ще не надіслано. Повертає їх кількість."""
    queue = store.read_queue(base)
    n = 0
    for row in queue:
        if row["status"] == "pending":
            render_row(row)
            n += 1
    store.write_queue(queue, base)
    return n
