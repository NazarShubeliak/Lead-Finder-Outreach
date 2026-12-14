"""Пошук компаній і збір контактів з термінала.

Два джерела компаній:
  1) Google Places API, будь-яка країна:
       python -m lead_finder.leads -q "маркетингова агенція Львів" -q "marketing agency Kraków, Poland"
  2) Свій список сайтів (наприклад, з рейтингу агенцій):  python -m lead_finder.leads --urls data/sites.txt

Можна поєднувати. Результат дописується в базу (--base, тека data/bases/<назва>).
Компанії, які вже є в будь-якій базі, пропускаються (за доменом або назвою).
"""

import argparse
import asyncio
from pathlib import Path

from lead_finder import paths
from lead_finder.console import utf8_console
from lead_finder.leads.crawler import CONCURRENCY, client, enrich
from lead_finder.leads.extract import domain_of, is_platform, norm_url
from lead_finder.leads.places import places_search
from lead_finder.leads.storage import existing_domains, existing_names, write_rows


async def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m lead_finder.leads", description="Збір контактів компаній у CSV")
    ap.add_argument("-q", "--query", action="append", default=[],
                    help='Пошук у Google Places, напр. "маркетингова агенція Львів" (можна кілька)')
    ap.add_argument("--max", type=int, default=60, help="Максимум компаній на один запит (до 60)")
    ap.add_argument("--urls", help="Файл зі списком сайтів, по одному на рядок")
    ap.add_argument("--base", help="Назва бази, напр. leads_from_poland. Нова створюється сама. "
                                   "Можна не вказувати, якщо база одна")
    ap.add_argument("-o", "--out", help="Інший файл результату замість бази")
    ap.add_argument("--lang", default="", help="Мова результатів Google (uk, en, pl…); "
                                               "за замовчуванням uk для запитів кирилицею, інакше en")
    args = ap.parse_args()

    if not args.query and not args.urls:
        ap.error("вкажи --query або --urls")

    out = Path(args.out) if args.out else paths.leads_file(paths.resolve_base(args.base))
    files = {out} | {paths.leads_file(b) for b in paths.list_bases()}  # дублікати шукаємо в усіх базах
    seen = set().union(*(existing_domains(f) for f in files))
    leads: list[dict] = []

    async with client() as http:
        for q in args.query:
            found = await places_search(http, q, args.max, args.lang)
            print(f"🔎 {q}: {len(found)} компаній")
            leads += found

        if args.urls:
            for line in Path(args.urls).read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    country = "UA" if domain_of(norm_url(line)).endswith(".ua") else ""
                    leads.append({"website": line, "country": country, "source": f"list: {args.urls}"})

        # Дедуплікація: за доменом (і проти вже збережених у CSV)
        unique, no_site = {}, []
        names_seen = set().union(*(existing_names(f) for f in files))
        for lead in leads:
            url = norm_url(lead.get("website", ""))
            d = domain_of(url)
            if not d or is_platform(url):
                key = (lead.get("name") or "").lower()
                if key not in names_seen:
                    names_seen.add(key)
                    no_site.append(lead)
            elif d not in seen and d not in unique:
                unique[d] = lead
        todo = list(unique.values())
        print(f"🌐 Обходжу сайти: {len(todo)} нових (пропущено дублікатів: {len(leads) - len(todo) - len(no_site)})")

        sem = asyncio.Semaphore(CONCURRENCY)
        results = []
        tasks = [enrich(http, sem, lead) for lead in todo]
        for i, coro in enumerate(asyncio.as_completed(tasks), 1):
            results.append(await coro)
            if i % 10 == 0 or i == len(tasks):
                print(f"   {i}/{len(tasks)}")

    for lead in no_site:
        url = norm_url(lead.get("website", ""))
        if url and is_platform(url):
            lead["status"] = "no own website"
            lead["notes"] = f"сторінка: {url}"
            lead["website"] = ""
        else:
            lead["status"] = "no website"
        lead.setdefault("phones", set())
    results += no_site

    write_rows(out, results)
    ok = sum(1 for r in results if r.get("status") == "ok")
    with_email = sum(1 for r in results if r.get("emails"))
    print(f"✅ Збережено {len(results)} у {out}: з контактами {ok}, з email {with_email}")


def run() -> None:
    utf8_console()
    asyncio.run(main())
