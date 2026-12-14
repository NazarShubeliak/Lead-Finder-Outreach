"""Розбір сторінок: email, телефони, соцмережі компанії, посилання на сторінку контактів."""

import re
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup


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

# ---------- посилання ----------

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

# ---------- контакти ----------

def decode_cfemail(hex_str: str) -> str:
    """Розшифровує email, захищений Cloudflare (data-cfemail)."""
    try:
        key = int(hex_str[:2], 16)
        return "".join(chr(int(hex_str[i:i + 2], 16) ^ key) for i in range(2, len(hex_str), 2))
    except ValueError:
        return ""


def clean_phone(p: str, country: str = "") -> str:
    """Український номер -> +380XXXXXXXXX. Міжнародний (+48 …, 0044 …) -> +цифри.
    Місцевий номер іншої країни лишаємо цифрами: без коду країни його не перевести."""
    raw = (p or "").strip()
    digits = re.sub(r"\D", "", raw)
    intl = raw.startswith(("+", "00"))
    if raw.startswith("00"):
        digits = digits[2:]
    if country in ("", "UA") or digits.startswith("380"):
        ua = digits[2:] if digits.startswith("380") else digits[1:] if digits.startswith("80") else digits
        if len(ua) == 10 and ua.startswith("0"):
            return f"+38{ua}"
    if intl and 8 <= len(digits) <= 15 and not digits.startswith("380"):
        return f"+{digits}"
    if country not in ("", "UA") and not intl and 6 <= len(digits) <= 15:
        return digits
    return ""


def extract(html: str, base_url: str, country: str = "") -> dict:
    """country — код країни компанії (UA, PL…); порожній = як для України."""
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

    phones = {clean_phone(unquote(h[4:]), country) for h in hrefs if h.lower().startswith("tel:")}
    if country in ("", "UA"):  # у тексті сторінки шукаємо лише українські номери: інші формати надто різні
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
