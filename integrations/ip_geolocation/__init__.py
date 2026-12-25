"""IP geolocation provider adapters (approximate location only).

Selected via IP_GEOLOCATION_PROVIDER (maxmind | ipinfo).
Never returns GPS-precision data; results are city-level at best.
"""
import ipaddress
import logging
from dataclasses import dataclass

import httpx
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


class IPGeolocationError(Exception):
    pass


@dataclass
class IPLocationResult:
    country: str
    country_code: str
    region: str
    city: str
    latitude: float | None
    longitude: float | None
    timezone: str


def is_public_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return addr.is_global


def lookup(ip: str) -> IPLocationResult | None:
    """Look up approximate location for a public IP; None on failure/disabled."""
    if not settings.IP_GEOLOCATION_ENABLED or not is_public_ip(ip):
        return None
    key = f"ipgeo:{ip}"
    cached = cache.get(key)
    if cached is not None:
        return IPLocationResult(**cached) if isinstance(cached, dict) else cached

    provider = settings.IP_GEOLOCATION_PROVIDER
    try:
        if provider == "ipinfo":
            result = _ipinfo(ip)
        else:
            result = _maxmind(ip)
    except Exception:
        logger.warning("IP geolocation provider %s failed", provider, exc_info=True)
        return None
    if result:
        cache.set(key, result.__dict__, 60 * 60 * 24)
    return result


def _maxmind(ip: str) -> IPLocationResult | None:
    if not (settings.MAXMIND_ACCOUNT_ID and settings.MAXMIND_LICENSE_KEY):
        return None
    resp = httpx.get(
        f"https://geoip.maxmind.com/geoip/v2.1/city/{ip}",
        auth=(settings.MAXMIND_ACCOUNT_ID, settings.MAXMIND_LICENSE_KEY),
        timeout=10,
    )
    if resp.status_code != 200:
        return None
    data = resp.json()
    loc = data.get("location", {})
    sub = data.get("subdivisions", [{}])
    return IPLocationResult(
        country=data.get("country", {}).get("names", {}).get("en", ""),
        country_code=data.get("country", {}).get("iso_code", ""),
        region=sub[0].get("names", {}).get("en", "") if sub else "",
        city=data.get("city", {}).get("names", {}).get("en", ""),
        latitude=loc.get("latitude"),
        longitude=loc.get("longitude"),
        timezone=data.get("location", {}).get("time_zone", ""),
    )


def _ipinfo(ip: str) -> IPLocationResult | None:
    if not settings.IPINFO_TOKEN:
        return None
    resp = httpx.get(
        f"https://ipinfo.io/{ip}/json",
        params={"token": settings.IPINFO_TOKEN},
        timeout=10,
    )
    if resp.status_code != 200:
        return None
    data = resp.json()
    loc = data.get("loc", "").split(",")
    return IPLocationResult(
        country=data.get("country", ""),
        country_code=data.get("country", ""),
        region=data.get("region", ""),
        city=data.get("city", ""),
        latitude=float(loc[0]) if len(loc) == 2 else None,
        longitude=float(loc[1]) if len(loc) == 2 else None,
        timezone=data.get("timezone", ""),
    )
