"""Places provider adapter for AI date planning.

Configurable via ``PLACES_PROVIDER`` (``google`` or empty/``none``) and
``GOOGLE_PLACES_API_KEY``. All venue facts come from the provider response —
this module never invents names, addresses, ratings, hours or prices. When no
provider is configured, callers get ``PlacesUnavailable`` and must degrade to
non-venue date ideas.
"""
from __future__ import annotations

import logging

import httpx
from django.conf import settings
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)

GOOGLE_PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ",".join([
    "places.id",
    "places.displayName",
    "places.formattedAddress",
    "places.location",
    "places.rating",
    "places.userRatingCount",
    "places.priceLevel",
    "places.types",
    "places.websiteUri",
])


class PlacesUnavailable(APIException):
    status_code = 503
    default_code = "places_unavailable"
    default_detail = "Venue search is not available right now."


def provider_name() -> str:
    return (settings.PLACES_PROVIDER or "").strip().lower()


def is_configured() -> bool:
    return provider_name() == "google" and bool(settings.GOOGLE_PLACES_API_KEY)


def _normalize(place: dict) -> dict:
    location = place.get("location") or {}
    display = place.get("displayName") or {}
    return {
        "place_id": place.get("id", ""),
        "name": display.get("text", "") if isinstance(display, dict) else str(display),
        "address": place.get("formattedAddress", ""),
        "latitude": location.get("latitude"),
        "longitude": location.get("longitude"),
        "rating": place.get("rating"),
        "user_rating_count": place.get("userRatingCount"),
        "price_level": place.get("priceLevel"),
        "types": place.get("types") or [],
        "website": place.get("websiteUri", ""),
    }


def search_places(
    query: str,
    *,
    max_results: int = 6,
    language_code: str = "en",
) -> list[dict]:
    """Text-search places. Returns normalized venue dicts from the provider."""
    if not is_configured():
        raise PlacesUnavailable("No places provider is configured.")

    payload = {
        "textQuery": query[:200],
        "pageSize": min(max(max_results, 1), 20),
        "languageCode": language_code or "en",
    }
    try:
        response = httpx.post(
            GOOGLE_PLACES_URL,
            headers={
                "X-Goog-Api-Key": settings.GOOGLE_PLACES_API_KEY,
                "X-Goog-FieldMask": FIELD_MASK,
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=settings.AI_PROVIDER_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        raise PlacesUnavailable("Could not reach the places provider.") from exc

    if response.status_code >= 400:
        logger.warning("Places provider error %s: %s", response.status_code, response.text[:300])
        raise PlacesUnavailable(f"Places provider request failed ({response.status_code}).")

    try:
        data = response.json()
    except ValueError as exc:
        raise PlacesUnavailable("Places provider returned an unreadable response.") from exc

    places = data.get("places") if isinstance(data, dict) else None
    if not isinstance(places, list):
        return []
    return [_normalize(p) for p in places if isinstance(p, dict) and p.get("id")]
