"""Geocoding provider adapters.

Selected via GEOCODING_PROVIDER (nominatim | google | mapbox).
All adapters return a normalized dict or raise GeocodingError.
"""
import logging
from dataclasses import dataclass

import httpx
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


class GeocodingError(Exception):
    pass


@dataclass
class GeocodingResult:
    country: str
    country_code: str
    region: str
    city: str
    district: str
    timezone: str
    display_name: str


def _cache_key(lat: float, lng: float) -> str:
    return f"geocode:{round(lat, 3)}:{round(lng, 3)}"


def reverse_geocode(lat: float, lng: float) -> GeocodingResult | None:
    """Reverse geocode coordinates; returns None on provider failure."""
    key = _cache_key(lat, lng)
    cached = cache.get(key)
    if cached is not None:
        return GeocodingResult(**cached) if isinstance(cached, dict) else cached

    provider = settings.GEOCODING_PROVIDER
    try:
        if provider == "google":
            result = _google(lat, lng)
        elif provider == "mapbox":
            result = _mapbox(lat, lng)
        else:
            result = _nominatim(lat, lng)
    except Exception:
        logger.warning("Geocoding provider %s failed", provider, exc_info=True)
        return None

    if result:
        cache.set(key, result.__dict__, settings.GEOCODING_CACHE_TTL)
    return result


def _nominatim(lat: float, lng: float) -> GeocodingResult | None:
    url = "https://nominatim.openstreetmap.org/reverse"
    params = {
        "lat": lat,
        "lon": lng,
        "format": "jsonv2",
        "zoom": 10,
        "addressdetails": 1,
    }
    resp = httpx.get(url, params=params, headers={"User-Agent": settings.GEOCODING_USER_AGENT}, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    addr = data.get("address", {})
    if not addr:
        return None
    return GeocodingResult(
        country=addr.get("country", ""),
        country_code=addr.get("country_code", "").upper(),
        region=addr.get("state", "") or addr.get("region", ""),
        city=addr.get("city", "") or addr.get("town", "") or addr.get("village", ""),
        district=addr.get("suburb", "") or addr.get("county", ""),
        timezone=data.get("timezone", ""),
        display_name=data.get("display_name", ""),
    )


def _google(lat: float, lng: float) -> GeocodingResult | None:
    if not settings.GEOCODING_API_KEY:
        raise GeocodingError("Google geocoding not configured")
    resp = httpx.get(
        "https://maps.googleapis.com/maps/api/geocode/json",
        params={"latlng": f"{lat},{lng}", "key": settings.GEOCODING_API_KEY},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") != "OK" or not data.get("results"):
        return None
    top = data["results"][0]
    comps = {c["types"][0]: c["long_name"] for c in top.get("address_components", [])}
    codes = {c["types"][0]: c["short_name"] for c in top.get("address_components", [])}
    tz = ""
    return GeocodingResult(
        country=comps.get("country", ""),
        country_code=codes.get("country", ""),
        region=comps.get("administrative_area_level_1", ""),
        city=comps.get("locality", "") or comps.get("postal_town", ""),
        district=comps.get("sublocality_level_1", ""),
        timezone=tz,
        display_name=top.get("formatted_address", ""),
    )


def _mapbox(lat: float, lng: float) -> GeocodingResult | None:
    if not settings.GEOCODING_API_KEY:
        raise GeocodingError("Mapbox geocoding not configured")
    resp = httpx.get(
        "https://api.mapbox.com/search/geocode/v6/reverse",
        params={"longitude": lng, "latitude": lat, "access_token": settings.GEOCODING_API_KEY},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()
    features = data.get("features", [])
    if not features:
        return None
    props = features[0].get("properties", {})
    ctx = features[0].get("context", {})
    def _ctx(*names):
        for item in ctx:
            for n in names:
                if n in item:
                    return item.get("name", "") or item.get("text", "")
        return ""
    return GeocodingResult(
        country=_ctx("country"),
        country_code=_ctx("country_code") or _ctx("country_code_iso_3166_1_alpha_2"),
        region=_ctx("region"),
        city=_ctx("place", "locality", "district"),
        district=_ctx("district", "neighborhood"),
        timezone=props.get("timezone", "") if isinstance(props, dict) else "",
        display_name=props.get("full_address", props.get("name", "")) if isinstance(props, dict) else "",
    )
