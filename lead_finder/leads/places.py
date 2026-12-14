"""Google Places API (New): пошук компаній за текстовим запитом."""

import asyncio
import os
import re
import sys

import httpx

from lead_finder.leads.extract import clean_phone


SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ("places.displayName,places.websiteUri,places.formattedAddress,places.addressComponents,"
              "places.internationalPhoneNumber,places.rating,places.userRatingCount,nextPageToken")


def result_language(query: str) -> str:
    """Мова назв і адрес у результатах: українська для запитів кирилицею, інакше англійська."""
    return "uk" if re.search(r"[а-яіїєґ]", query, re.I) else "en"


def address_part(place: dict, *types: str, short: bool = False) -> str:
    """Частина адреси за типом Google (country, locality…), перша знайдена."""
    for t in types:
        for c in place.get("addressComponents") or []:
            if t in c.get("types", []):
                return c.get("shortText" if short else "longText", "")
    return ""


async def places_search(http: httpx.AsyncClient, query: str, max_results: int, language: str = "") -> list[dict]:
    """Text Search. До 20 результатів на сторінку, до 3 сторінок. Країна будь-яка: вона в тексті запиту."""
    key = os.getenv("GOOGLE_PLACES_KEY", "")
    if not key:
        print("⚠ GOOGLE_PLACES_KEY не задано — пошук через Google пропускаю", file=sys.stderr)
        return []
    out, page_token = [], None
    while len(out) < max_results:
        body = {"textQuery": query, "languageCode": language or result_language(query), "pageSize": 20}
        if page_token:
            body["pageToken"] = page_token
        r = await http.post(SEARCH_URL, json=body,
                            headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELD_MASK})
        if r.status_code != 200:
            print(f"⚠ Places API {r.status_code}: {r.text[:300]}", file=sys.stderr)
            break
        data = r.json()
        for p in data.get("places", []):
            country = address_part(p, "country", short=True).upper()
            out.append({
                "name": (p.get("displayName") or {}).get("text", ""),
                "website": p.get("websiteUri", ""),
                "address": p.get("formattedAddress", ""),
                "city": address_part(p, "locality", "postal_town", "administrative_area_level_2"),
                "country": country,
                "phones": {clean_phone(p.get("internationalPhoneNumber", ""), country)} - {""},
                "rating": p.get("rating", ""),
                "reviews": p.get("userRatingCount", ""),
                "source": f"google: {query}",
            })
        page_token = data.get("nextPageToken")
        if not page_token:
            break
        await asyncio.sleep(2)  # наступна сторінка стає доступною не одразу
    return out[:max_results]
