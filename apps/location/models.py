from django.contrib.gis.db import models as gis_models
from django.db import models
from django.utils import timezone

from apps.accounts.models import ConsentRecord, User
from apps.common.models import TimeStampedModel


class LocationSource(models.TextChoices):
    DEVICE_GPS = "device_gps", "Device GPS"
    DEVICE_NETWORK = "device_network", "Device network location"
    IP = "ip", "IP geolocation"
    MANUAL = "manual", "User-selected"
    UNRESOLVED = "unresolved", "Unresolved"


class DiscoveryMode(models.TextChoices):
    NEARBY = "nearby", "Nearby"
    GLOBAL = "global", "Global"


class UserLocation(TimeStampedModel):
    """Current approximate location. Exact coordinates are restricted data."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="location")
    point = gis_models.PointField(geography=True, srid=4326, null=True, blank=True)
    source = models.CharField(max_length=20, choices=LocationSource.choices, default=LocationSource.UNRESOLVED)
    accuracy_meters = models.FloatField(null=True, blank=True)
    detected_at = models.DateTimeField(null=True, blank=True)
    city = models.CharField(max_length=120, blank=True)
    region = models.CharField(max_length=120, blank=True)
    country_code = models.CharField(max_length=2, blank=True)
    country = models.CharField(max_length=120, blank=True)
    timezone = models.CharField(max_length=60, blank=True)
    consent = models.ForeignKey(
        ConsentRecord, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="location_records",
    )

    class Meta:
        indexes = [
            gis_models.Index(fields=["point"], name="userlocation_point_gix"),
            models.Index(fields=["source", "detected_at"]),
        ]

    def __str__(self):
        return f"{self.user_id} @ {self.source}"


class LocationPreference(TimeStampedModel):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="location_preference")
    mode = models.CharField(max_length=10, choices=DiscoveryMode.choices, default=DiscoveryMode.GLOBAL)
    discovery_radius_km = models.PositiveIntegerField(default=100)
    # Manual discovery anchor (independent of physical location)
    discovery_point = gis_models.PointField(geography=True, srid=4326, null=True, blank=True)
    discovery_city = models.CharField(max_length=120, blank=True)
    discovery_country_code = models.CharField(max_length=2, blank=True)
    refresh_interval_minutes = models.PositiveIntegerField(default=60)
    ip_geolocation_enabled = models.BooleanField(default=True)
    permission_state = models.CharField(
        max_length=20,
        choices=[("unknown", "Unknown"), ("granted", "Granted"), ("denied", "Denied"), ("unavailable", "Unavailable")],
        default="unknown",
    )


class LocationDetectionEvent(TimeStampedModel):
    """Audit trail of location detections (coordinates rounded for privacy)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="location_events")
    source = models.CharField(max_length=20, choices=LocationSource.choices)
    latitude = models.FloatField(null=True, blank=True)   # rounded to ~1km
    longitude = models.FloatField(null=True, blank=True)
    accuracy_meters = models.FloatField(null=True, blank=True)
    country_code = models.CharField(max_length=2, blank=True)
    ip_hash = models.CharField(max_length=64, blank=True)
    consent_id = models.UUIDField(null=True, blank=True)
    outcome = models.CharField(max_length=20)  # resolved | rejected | fallback_ip

    class Meta:
        indexes = [models.Index(fields=["user", "created_at"])]


class TravelMode(TimeStampedModel):
    """Temporary discovery location while travelling."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="travel_mode")
    point = gis_models.PointField(geography=True, srid=4326)
    label = models.CharField(max_length=120, blank=True)
    city = models.CharField(max_length=120, blank=True)
    country_code = models.CharField(max_length=2, blank=True)
    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
