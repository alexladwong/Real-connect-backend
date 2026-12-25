"""Location business logic."""
import hashlib
import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.gis.geos import Point
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts.models import ConsentRecord, ConsentRecord as _CR  # noqa: F401
from apps.location.models import (
    LocationDetectionEvent,
    LocationPreference,
    LocationSource,
    TravelMode,
    UserLocation,
)

logger = logging.getLogger(__name__)

MIN_INTERVAL = timedelta(seconds=settings.LOCATION_UPDATE_MIN_INTERVAL_SECONDS)
MAX_ACCURACY = settings.LOCATION_MAX_ACCURACY_METERS
VALID_SOURCES = {LocationSource.DEVICE_GPS, LocationSource.DEVICE_NETWORK}


def _round_coord(value: float) -> float:
    return round(value, 2)  # ~1km precision for audit events


def _ip_hash(request) -> str:
    from apps.common.utils import get_client_ip
    ip = get_client_ip(request)
    return hashlib.sha256(ip.encode()).hexdigest() if ip else ""


def get_or_create_location(user) -> UserLocation:
    loc, _ = UserLocation.objects.get_or_create(user=user)
    return loc


def get_or_create_preference(user) -> LocationPreference:
    pref, _ = LocationPreference.objects.get_or_create(user=user)
    return pref


def verify_location_consent(user, consent_reference: str) -> ConsentRecord:
    """A consent_reference must point to an active granted location consent."""
    try:
        consent = ConsentRecord.objects.get(
            id=consent_reference,
            user=user,
            purpose=ConsentRecord.Purpose.LOCATION,
            granted=True,
            revoked_at__isnull=True,
        )
    except (ConsentRecord.DoesNotExist, ValueError):
        raise ValidationError({"consent_reference": "Valid location consent is required."})
    return consent


def revoke_location_consent(user) -> int:
    return ConsentRecord.objects.filter(
        user=user, purpose=ConsentRecord.Purpose.LOCATION, granted=True, revoked_at__isnull=True
    ).update(granted=False, revoked_at=timezone.now())


def _validate_coordinates(lat, lng, accuracy_meters, source):
    errors = {}
    if not (-90 <= lat <= 90):
        errors["latitude"] = "Must be between -90 and 90."
    if not (-180 <= lng <= 180):
        errors["longitude"] = "Must be between -180 and 180."
    if accuracy_meters is not None and not (0 <= accuracy_meters <= MAX_ACCURACY):
        errors["accuracy_meters"] = f"Must be between 0 and {MAX_ACCURACY}."
    if source not in VALID_SOURCES:
        errors["source"] = "Invalid location source."
    if errors:
        raise ValidationError(errors)


def update_device_location(*, user, latitude, longitude, accuracy_meters,
                           source, consent_reference, request=None) -> UserLocation:
    _validate_coordinates(latitude, longitude, accuracy_meters, source)
    consent = verify_location_consent(user, consent_reference)

    loc = get_or_create_location(user)
    now = timezone.now()
    if loc.detected_at and loc.source in VALID_SOURCES and now - loc.detected_at < MIN_INTERVAL:
        raise ValidationError(
            {"detail": f"Location updates are limited to once every {int(MIN_INTERVAL.total_seconds())} seconds."}
        )

    from integrations.geocoding import reverse_geocode

    geo = reverse_geocode(latitude, longitude)
    point = Point(longitude, latitude, srid=4326)

    with transaction.atomic():
        loc.point = point
        loc.source = source
        loc.accuracy_meters = accuracy_meters
        loc.detected_at = now
        loc.consent = consent
        if geo:
            loc.city, loc.region = geo.city, geo.region
            loc.country, loc.country_code = geo.country, geo.country_code
            loc.timezone = geo.timezone
        loc.save()

        # Mirror coarse location onto the public profile.
        profile = getattr(user, "profile", None)
        if profile:
            profile.city = loc.city
            profile.region = loc.region
            profile.country = loc.country
            profile.country_code = loc.country_code
            profile.save(update_fields=["city", "region", "country", "country_code", "updated_at"])

    LocationDetectionEvent.objects.create(
        user=user,
        source=source,
        latitude=_round_coord(latitude),
        longitude=_round_coord(longitude),
        accuracy_meters=accuracy_meters,
        country_code=loc.country_code,
        ip_hash=_ip_hash(request) if request else "",
        consent_id=consent.id,
        outcome="resolved",
    )
    return loc


def resolve_from_ip(*, user, request) -> UserLocation | None:
    """Approximate IP-based location fallback. Never labelled as GPS."""
    pref = get_or_create_preference(user)
    if not pref.ip_geolocation_enabled:
        return None

    from apps.common.utils import get_client_ip
    from integrations.ip_geolocation import lookup

    ip = get_client_ip(request)
    if not ip:
        return None
    result = lookup(ip)
    if not result:
        return None

    loc = get_or_create_location(user)
    now = timezone.now()
    if loc.detected_at and loc.source == LocationSource.IP and now - loc.detected_at < MIN_INTERVAL:
        return loc

    loc.point = None  # IP geo is city-level; do not fabricate a point
    loc.source = LocationSource.IP
    loc.accuracy_meters = None
    loc.detected_at = now
    loc.city, loc.region = result.city, result.region
    loc.country, loc.country_code = result.country, result.country_code
    loc.timezone = result.timezone
    loc.consent = None
    loc.save()

    LocationDetectionEvent.objects.create(
        user=user,
        source=LocationSource.IP,
        latitude=_round_coord(result.latitude) if result.latitude else None,
        longitude=_round_coord(result.longitude) if result.longitude else None,
        country_code=result.country_code,
        ip_hash=_ip_hash(request),
        outcome="fallback_ip",
    )
    return loc


def set_manual_location(*, user, latitude, longitude, label="", city="", country_code="") -> UserLocation:
    from integrations.geocoding import reverse_geocode

    if not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180):
        raise ValidationError({"detail": "Invalid coordinates."})

    loc = get_or_create_location(user)
    geo = reverse_geocode(latitude, longitude)
    loc.point = Point(longitude, latitude, srid=4326)
    loc.source = LocationSource.MANUAL
    loc.accuracy_meters = None
    loc.detected_at = timezone.now()
    loc.city = city or (geo.city if geo else "")
    loc.region = geo.region if geo else ""
    loc.country = geo.country if geo else ""
    loc.country_code = country_code or (geo.country_code if geo else "")
    loc.timezone = geo.timezone if geo else ""
    loc.consent = None  # user-initiated manual selection is itself the consent action
    loc.save()
    return loc


def get_effective_discovery_point(user) -> tuple[Point | None, str]:
    """Returns (point, mode_label) used for discovery.

    Priority: active travel mode → manual discovery anchor → physical location.
    """
    travel = TravelMode.objects.filter(user=user, is_active=True).first()
    if travel and (not travel.ends_at or travel.ends_at > timezone.now()):
        return travel.point, "travel"

    pref = LocationPreference.objects.filter(user=user).first()
    if pref and pref.discovery_point:
        return pref.discovery_point, pref.mode

    loc = UserLocation.objects.filter(user=user).first()
    if loc and loc.point:
        return loc.point, "physical"
    return None, "none"


def set_travel_mode(*, user, latitude, longitude, label="", ends_at=None) -> TravelMode:
    if not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180):
        raise ValidationError({"detail": "Invalid coordinates."})
    from integrations.geocoding import reverse_geocode
    geo = reverse_geocode(latitude, longitude)
    travel, _ = TravelMode.objects.update_or_create(
        user=user,
        defaults={
            "point": Point(longitude, latitude, srid=4326),
            "label": label,
            "city": geo.city if geo else "",
            "country_code": geo.country_code if geo else "",
            "starts_at": timezone.now(),
            "ends_at": ends_at,
            "is_active": True,
        },
    )
    return travel


def clear_travel_mode(user) -> None:
    TravelMode.objects.filter(user=user).update(is_active=False)
