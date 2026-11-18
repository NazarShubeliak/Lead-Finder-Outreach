"""
Lead Finder: знаходить компанії і збирає їхні контакти з сайтів у CSV (відкривається в Google Sheets / Excel).

Два джерела компаній:
  1) Google Places API (офіційний):  python leads.py -q "маркетингова агенція Львів" -q "digital агенція Київ"
  2) Свій список сайтів (наприклад, з рейтингу агенцій):  python leads.py --urls sites.txt

Можна поєднувати. Результат дописується у leads.csv, дублікати за доменом пропускаються.
"""

import argparse
import asyncio
import csv
import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()

# Windows: консоль/конвеєр у cp1251 не вміє емодзі та деякі символи, тож виводимо в UTF-8
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

GOOGLE_KEY = os.getenv("GOOGLE_PLACES_KEY", "")
CONCURRENCY = int(os.getenv("CONCURRENCY", "8"))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

FIELDS = ["name", "website", "domain", "emails", "phones", "telegram", "instagram",
          "facebook", "linkedin", "address", "rating", "reviews", "source", "status", "notes"]

# Домени платформ: це не власний сайт компанії, тому не обходимо і не дедуплікуємо за ними
PLATFORM_DOMAINS = ("instagram.com", "facebook.com", "prom.ua", "rozetka.com.ua", "olx.ua",
                    "linktr.ee", "taplink", "t.me", "tiktok.com", "youtube.com", "linkedin.com",
                    "google.com", "business.site", "sites.google.com", "wixsite.com", "uaprom.net")

# Скільки посилань на кожну соцмережу залишати
MAX_SOCIAL = 2

# Сторінки, де зазвичай лежать контакти
CONTACT_HINTS = ("contact", "kontakt", "контакт", "about", "pro-nas", "про-нас", "o-nas", "о-нас")

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}")
PHONE_RE = re.compile(r"(?:\+?38)?[\s(-]*0\d{2}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}")
BAD_EMAIL_PARTS = ("example.", "sentry", "wixpress", "domain.", "email.com", "yourmail",
                   "@2x", ".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif", "u003e")

SOCIAL = {
    "telegram": re.compile(r"https?://(?:t\.me|telegram\.me)/[A-Za-z0-9_+/]+", re.I),
    "instagram": re.compile(r"https?://(?:www\.)?instagram\.com/[A-Za-z0-9_.]+", re.I),
    "facebook": re.compile(r"https?://(?:www\.|m\.)?facebook\.com/[A-Za-z0-9_.\-/]+", re.I),
    "linkedin": re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/(?:company|in)/[A-Za-z0-9_\-%]+", re.I),
}
SOCIAL_JUNK = ("sharer", "share?", "/plugins", "/tr?", "/dialog", "intent", "/p/", "/reel/",
               "/reviews", "/posts/", "/business/", "partner-directory", "/explore/", "/stories/")


# ---------- Утиліти ----------

def norm_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


def domain_of(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def is_platform(url: str) -> bool:
    d = domain_of(url)
    return any(d == p or d.endswith("." + p) or p in d for p in PLATFORM_DOMAINS)


def strip_tracking(url: str) -> str:
    """Прибирає ?utm_... та інші параметри з посилання на сайт."""
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}{u.path or '/'}" if u.netloc else url


def brand_key(url: str) -> str:
    """'https://www.shumagency.com/' -> 'shumagency'"""
    d = domain_of(url).split(".")
    return re.sub(r"[^a-z0-9]", "", d[0] if d else "")


def pick_social(links: list[str], brand: str) -> list[str]:
    """Залишає акаунти самої компанії, а не її клієнтів чи працівників.
    Спочатку ті, що схожі на назву домену; якщо таких нема, то перші MAX_SOCIAL."""
    def handle(link: str) -> str:
        path = urlparse(link).path.strip("/").split("/")
        h = path[-1] if path and path[-1] else ""
        return re.sub(r"[^a-z0-9]", "", h.lower())
    company = [l for l in links if "/company/" in l]  # LinkedIn: сторінка компанії важливіша за працівників
    if company:
        links = company
    if brand and len(brand) >= 4:
        b = brand[:6]
        own = [l for l in links if b in handle(l) or (handle(l) and handle(l)[:6] in brand)]
        if own:
            return own[:MAX_SOCIAL]
    return links[:MAX_SOCIAL]


def decode_cfemail(hex_str: str) -> str:
    """Розшифровує email, захищений Cloudflare (data-cfemail)."""
    try:
        key = int(hex_str[:2], 16)
        return "".join(chr(int(hex_str[i:i + 2], 16) ^ key) for i in range(2, len(hex_str), 2))
    except ValueError:
        return ""


def clean_phone(p: str) -> str:
    digits = re.sub(r"\D", "", p)
    if digits.startswith("380"):
        digits = digits[2:]
    elif digits.startswith("80"):
        digits = digits[1:]
    if len(digits) != 10 or not digits.startswith("0"):
        return ""
    return f"+38{digits}"


def extract(html: str, base_url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    hrefs = [a.get("href", "") for a in soup.find_all("a")]

    emails = set(EMAIL_RE.findall(text))
    for h in hrefs:
        if h.lower().startswith("mailto:"):
            emails.update(EMAIL_RE.findall(unquote(h[7:].split("?")[0])))
    for tag in soup.select("[data-cfemail]"):
        emails.add(decode_cfemail(tag["data-cfemail"]))
    emails = {e.strip().lower().rstrip(".") for e in emails if e}
    emails = {e for e in emails
              if EMAIL_RE.fullmatch(e) and not any(b in e for b in BAD_EMAIL_PARTS)}

    phones = {clean_phone(h[4:]) for h in hrefs if h.lower().startswith("tel:")}
    phones |= {clean_phone(m) for m in PHONE_RE.findall(text)}
    phones.discard("")

    social = {}
    blob = " ".join(hrefs)
    brand = brand_key(base_url)
    for name, rx in SOCIAL.items():
        found = list(dict.fromkeys(m.rstrip("/") for m in rx.findall(blob)
                                   if not any(j in m.lower() for j in SOCIAL_JUNK)))
        social[name] = set(pick_social(found, brand))

    contact_links = []
    for h in hrefs:
        if any(k in h.lower() for k in CONTACT_HINTS):
            full = urljoin(base_url, h)
            if domain_of(full) == domain_of(base_url):
                contact_links.append(full.split("#")[0])

    return {"emails": emails, "phones": phones, **social,
            "contact_links": list(dict.fromkeys(contact_links))[:2]}


# ---------- Google Places ----------

async def places_search(http: httpx.AsyncClient, query: str, max_results: int) -> list[dict]:
    """Google Places API (New) Text Search. До 20 результатів на сторінку."""
    if not GOOGLE_KEY:
        print("⚠ GOOGLE_PLACES_KEY не задано — пошук через Google пропускаю", file=sys.stderr)
        return []
    out, page_token = [], None
    while len(out) < max_results:
        body = {"textQuery": query, "languageCode": "uk", "pageSize": 20}
        if page_token:
            body["pageToken"] = page_token
        r = await http.post(
            "https://places.googleapis.com/v1/places:searchText",
            json=body,
            headers={
                "X-Goog-Api-Key": GOOGLE_KEY,
                "X-Goog-FieldMask": ("places.displayName,places.websiteUri,places.formattedAddress,"
                                     "places.nationalPhoneNumber,places.rating,places.userRatingCount,"
                                     "nextPageToken"),
            },
        )
        if r.status_code != 200:
            print(f"⚠ Places API {r.status_code}: {r.text[:300]}", file=sys.stderr)
            break
        data = r.json()
        for p in data.get("places", []):
            out.append({
                "name": (p.get("displayName") or {}).get("text", ""),
                "website": p.get("websiteUri", ""),
                "address": p.get("formattedAddress", ""),
                "phones": {clean_phone(p.get("nationalPhoneNumber", ""))} - {""},
                "rating": p.get("rating", ""),
                "reviews": p.get("userRatingCount", ""),
                "source": f"google: {query}",
            })
        page_token = data.get("nextPageToken")
        if not page_token:
            break
        await asyncio.sleep(2)  # наступна сторінка стає доступною не одразу
    return out[:max_results]


# ---------- Обхід сайтів ----------

async def fetch(http: httpx.AsyncClient, url: str) -> tuple[str, str]:
    try:
        r = await http.get(url)
        ctype = r.headers.get("content-type", "")
        if r.status_code == 200 and "html" in ctype:
            return str(r.url), r.text
        return str(r.url), ""
    except Exception:
        return url, ""


async def enrich(http: httpx.AsyncClient, sem: asyncio.Semaphore, lead: dict) -> dict:
    lead.setdefault("phones", set())
    url = norm_url(lead.get("website", ""))
    if not url:
        lead["status"] = "no website"
        return lead
    if is_platform(url):
        lead["status"] = "no own website"
        lead["notes"] = (lead.get("notes") or "") + f"сторінка: {url}"
        lead["website"] = ""
        return lead
    url = strip_tracking(url)

    async with sem:
        final_url, html = await fetch(http, url)
        if not html:
            lead["status"] = "site unreachable"
            return lead
        lead["website"] = strip_tracking(final_url)
        found = extract(html, final_url)
        if not lead.get("name"):
            soup = BeautifulSoup(html, "html.parser")
            lead["name"] = (soup.title.string or "").strip()[:80] if soup.title else ""

        # Якщо на головній немає email — дивимось сторінку контактів
        if not found["emails"]:
            for link in found["contact_links"]:
                _, chtml = await fetch(http, link)
                if chtml:
                    extra = extract(chtml, link)
                    for k in ("emails", "phones", "telegram", "instagram", "facebook", "linkedin"):
                        found[k] |= extra[k]
                if found["emails"]:
                    break

    lead["phones"] = set(lead["phones"]) | found["phones"]
    for k in ("emails", "telegram", "instagram", "facebook", "linkedin"):
        lead[k] = found[k]
    lead["status"] = "ok" if (found["emails"] or found["telegram"] or lead["phones"]) else "no contacts"
    return lead


# ---------- CSV ----------

def existing_domains(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {row.get("domain", "") for row in csv.DictReader(f)} - {""}


def existing_names(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {(row.get("name") or "").lower() for row in csv.DictReader(f)} - {""}


def write_rows(path: Path, leads: list[dict]) -> None:
    new_file = not path.exists()
    with path.open("a", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        if new_file:
            w.writeheader()
        for lead in leads:
            row = dict(lead)
            for k in ("emails", "phones", "telegram", "instagram", "facebook", "linkedin"):
                row[k] = ", ".join(sorted(lead.get(k) or []))
            row["domain"] = domain_of(norm_url(lead.get("website", "")))
            w.writerow(row)


# ---------- Запуск ----------

async def main() -> None:
    ap = argparse.ArgumentParser(description="Збір контактів компаній у CSV")
    ap.add_argument("-q", "--query", action="append", default=[],
                    help='Пошук у Google Places, напр. "маркетингова агенція Львів" (можна кілька)')
    ap.add_argument("--max", type=int, default=60, help="Максимум компаній на один запит (до 60)")
    ap.add_argument("--urls", help="Файл зі списком сайтів, по одному на рядок")
    ap.add_argument("-o", "--out", default="leads.csv", help="Файл результату")
    args = ap.parse_args()

    if not args.query and not args.urls:
        ap.error("вкажи --query або --urls")

    out = Path(args.out)
    seen = existing_domains(out)
    leads: list[dict] = []

    async with httpx.AsyncClient(timeout=20, follow_redirects=True,
                                 headers={"User-Agent": UA, "Accept-Language": "uk,en;q=0.8"}) as http:
        for q in args.query:
            found = await places_search(http, q, args.max)
            print(f"🔎 {q}: {len(found)} компаній")
            leads += found

        if args.urls:
            for line in Path(args.urls).read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    leads.append({"website": line, "source": f"list: {args.urls}"})

        # Дедуплікація: за доменом (і проти вже збережених у CSV)
        unique, no_site = {}, []
        names_seen = existing_names(out)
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


if __name__ == "__main__":
    asyncio.run(main())
