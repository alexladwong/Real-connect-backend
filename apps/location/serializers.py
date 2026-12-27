"""Location serializers."""
from rest_framework import serializers

from apps.location.models import (
    DiscoveryMode,
    LocationPreference,
    LocationSource,
    TravelMode,
)


class DeviceLocationSerializer(serializers.Serializer):
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)
    accuracy_meters = serializers.FloatField(min_value=0, required=False, allow_null=True)
    source = serializers.ChoiceField(choices=[LocationSource.DEVICE_GPS, LocationSource.DEVICE_NETWORK])
    consent_reference = serializers.UUIDField()


class ManualLocationSerializer(serializers.Serializer):
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)
    label = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    city = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    country_code = serializers.CharField(max_length=2, required=False, allow_blank=True, default="")


class LocationPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = LocationPreference
        fields = (
            "mode", "discovery_radius_km", "refresh_interval_minutes",
            "ip_geolocation_enabled", "permission_state",
        )

    def validate_mode(self, value):
        if value not in DiscoveryMode.values:
            raise serializers.ValidationError("Invalid discovery mode.")
        return value

    def validate(self, attrs):
        radius = attrs.get("discovery_radius_km")
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if radius is not None and user and getattr(user, "is_authenticated", False):
            from apps.subscriptions.services import discovery_distance_limit_km

            maximum = discovery_distance_limit_km(user)
            if maximum is not None and radius > maximum:
                raise serializers.ValidationError({
                    "discovery_radius_km": f"Your current plan allows a maximum nearby radius of {maximum} km."
                })
        return attrs


class TravelModeSerializer(serializers.ModelSerializer):
    class Meta:
        model = TravelMode
        fields = ("id", "label", "city", "country_code", "starts_at", "ends_at", "is_active")
        read_only_fields = fields


class TravelModeCreateSerializer(serializers.Serializer):
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)
    label = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    ends_at = serializers.DateTimeField(required=False, allow_null=True)
