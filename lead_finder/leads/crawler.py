"""Обхід сайтів компаній: головна, а якщо там немає email — сторінки контактів."""

import asyncio
import os

import httpx
from bs4 import BeautifulSoup

from lead_finder.leads.extract import extract, is_platform, norm_url, strip_tracking


CONCURRENCY = int(os.getenv("CONCURRENCY") or 8)  # скільки сайтів обходимо паралельно
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=20, follow_redirects=True,
                             headers={"User-Agent": UA, "Accept-Language": "uk,en;q=0.8"})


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
        country = lead.get("country", "")
        found = extract(html, final_url, country)
        if not lead.get("name"):
            soup = BeautifulSoup(html, "html.parser")
            lead["name"] = (soup.title.string or "").strip()[:80] if soup.title else ""

        # Якщо на головній немає email — дивимось сторінку контактів
        if not found["emails"]:
            for link in found["contact_links"]:
                _, chtml = await fetch(http, link)
                if chtml:
                    extra = extract(chtml, link, country)
                    for k in ("emails", "phones", "telegram", "instagram", "facebook", "linkedin"):
                        found[k] |= extra[k]
                if found["emails"]:
                    break

    lead["phones"] = set(lead["phones"]) | found["phones"]
    for k in ("emails", "telegram", "instagram", "facebook", "linkedin"):
        lead[k] = found[k]
    lead["status"] = "ok" if (found["emails"] or found["telegram"] or lead["phones"]) else "no contacts"
    return lead
