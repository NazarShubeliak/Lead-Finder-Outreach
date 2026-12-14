"""Google Places API (New): пошук компаній за текстовим запитом."""

import asyncio
import os
import sys

import httpx

from lead_finder.leads.extract import clean_phone


SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ("places.displayName,places.websiteUri,places.formattedAddress,"
              "places.nationalPhoneNumber,places.rating,places.userRatingCount,nextPageToken")


async def places_search(http: httpx.AsyncClient, query: str, max_results: int) -> list[dict]:
    """Text Search. До 20 результатів на сторінку, до 3 сторінок."""
    key = os.getenv("GOOGLE_PLACES_KEY", "")
    if not key:
        print("⚠ GOOGLE_PLACES_KEY не задано — пошук через Google пропускаю", file=sys.stderr)
        return []
    out, page_token = [], None
    while len(out) < max_results:
        body = {"textQuery": query, "languageCode": "uk", "pageSize": 20}
        if page_token:
            body["pageToken"] = page_token
        r = await http.post(SEARCH_URL, json=body,
                            headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELD_MASK})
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
