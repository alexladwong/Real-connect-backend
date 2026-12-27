"""Location API views."""
from rest_framework import status
from rest_framework.throttling import ScopedRateThrottle

from apps.common.pagination import api_response
from apps.common.permissions import IsActiveAccount
from apps.location import services
from apps.location.models import UserLocation
from apps.common.api_view import ApiView
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers

from apps.common.schema import created, ok
from apps.location.serializers import (
    DeviceLocationSerializer,
    LocationPreferenceSerializer,
    ManualLocationSerializer,
    TravelModeCreateSerializer,
    TravelModeSerializer,
)


class _LocationBase(ApiView):
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "location"


def _public_location(loc: UserLocation | None) -> dict:
    if not loc:
        return {"resolved": False}
    return {
        "resolved": loc.source != "unresolved",
        "source": loc.source,
        "city": loc.city,
        "region": loc.region,
        "country": loc.country,
        "country_code": loc.country_code,
        "timezone": loc.timezone,
        "detected_at": loc.detected_at,
        "permission_state": services.get_or_create_preference(loc.user).permission_state,
    }


class ResolveLocationView(_LocationBase):
    serializer_class = DeviceLocationSerializer
    """POST device coordinates (requires recorded consent)."""

    @extend_schema(
        request=DeviceLocationSerializer,
        responses=ok(inline_serializer("ResolveLocationData", {"location": inline_serializer(
                "PublicLocationData",
                {
                    "resolved": serializers.BooleanField(),
                    "source": serializers.CharField(required=False),
                    "city": serializers.CharField(required=False),
                    "region": serializers.CharField(required=False),
                    "country": serializers.CharField(required=False),
                    "country_code": serializers.CharField(required=False),
                    "timezone": serializers.CharField(required=False),
                    "detected_at": serializers.DateTimeField(required=False, allow_null=True),
                    "permission_state": serializers.CharField(required=False),
                },
            )}), "ResolveLocationResponse"),
    )
    def post(self, request):
        serializer = DeviceLocationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        loc = services.update_device_location(
            user=request.user,
            latitude=data["latitude"],
            longitude=data["longitude"],
            accuracy_meters=data.get("accuracy_meters"),
            source=data["source"],
            consent_reference=str(data["consent_reference"]),
            request=request,
        )
        pref = services.get_or_create_preference(request.user)
        pref.permission_state = "granted"
        pref.save(update_fields=["permission_state"])
        return api_response({"location": _public_location(loc)})


class CurrentLocationView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(inline_serializer("CurrentLocationData", {"location": inline_serializer(
                "PublicLocationData",
                {
                    "resolved": serializers.BooleanField(),
                    "source": serializers.CharField(required=False),
                    "city": serializers.CharField(required=False),
                    "region": serializers.CharField(required=False),
                    "country": serializers.CharField(required=False),
                    "country_code": serializers.CharField(required=False),
                    "timezone": serializers.CharField(required=False),
                    "detected_at": serializers.DateTimeField(required=False, allow_null=True),
                    "permission_state": serializers.CharField(required=False),
                },
            )}), "CurrentLocationResponse"))
    def get(self, request):
        loc = UserLocation.objects.filter(user=request.user).first()
        return api_response({"location": _public_location(loc)})


class RefreshLocationView(_LocationBase):
    """Refresh via IP geolocation fallback (approximate)."""

    @extend_schema(responses=ok(inline_serializer("RefreshLocationData", {"location": inline_serializer(
                "PublicLocationData",
                {
                    "resolved": serializers.BooleanField(),
                    "source": serializers.CharField(required=False),
                    "city": serializers.CharField(required=False),
                    "region": serializers.CharField(required=False),
                    "country": serializers.CharField(required=False),
                    "country_code": serializers.CharField(required=False),
                    "timezone": serializers.CharField(required=False),
                    "detected_at": serializers.DateTimeField(required=False, allow_null=True),
                    "permission_state": serializers.CharField(required=False),
                },
            )}), "RefreshLocationResponse"))
    def post(self, request):
        loc = services.resolve_from_ip(user=request.user, request=request)
        if not loc:
            return api_response({"location": {"resolved": False, "source": "unresolved"}})
        return api_response({"location": _public_location(loc)})


class ManualLocationView(_LocationBase):
    serializer_class = ManualLocationSerializer
    @extend_schema(
        request=ManualLocationSerializer,
        responses=ok(inline_serializer("ManualLocationData", {"location": inline_serializer(
                "PublicLocationData",
                {
                    "resolved": serializers.BooleanField(),
                    "source": serializers.CharField(required=False),
                    "city": serializers.CharField(required=False),
                    "region": serializers.CharField(required=False),
                    "country": serializers.CharField(required=False),
                    "country_code": serializers.CharField(required=False),
                    "timezone": serializers.CharField(required=False),
                    "detected_at": serializers.DateTimeField(required=False, allow_null=True),
                    "permission_state": serializers.CharField(required=False),
                },
            )}), "ManualLocationResponse"),
    )
    def post(self, request):
        serializer = ManualLocationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        loc = services.set_manual_location(
            user=request.user,
            latitude=data["latitude"],
            longitude=data["longitude"],
            label=data.get("label", ""),
            city=data.get("city", ""),
            country_code=data.get("country_code", ""),
        )
        return api_response({"location": _public_location(loc)})


class LocationPreferenceView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(inline_serializer("LocationPrefsData", {"preferences": LocationPreferenceSerializer()}), "LocationPrefsResponse"))
    def get(self, request):
        pref = services.get_or_create_preference(request.user)
        return api_response({"preferences": LocationPreferenceSerializer(pref).data})

    @extend_schema(
        request=LocationPreferenceSerializer,
        responses=ok(inline_serializer("LocationPrefsData", {"preferences": LocationPreferenceSerializer()}), "LocationPrefsPatchResponse"),
    )
    def patch(self, request):
        pref = services.get_or_create_preference(request.user)
        serializer = LocationPreferenceSerializer(
            pref, data=request.data, partial=True, context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return api_response({"preferences": LocationPreferenceSerializer(pref).data})


class DiscoveryAnchorView(_LocationBase):
    serializer_class = ManualLocationSerializer
    """Set a manual discovery anchor (city-level, no precise tracking)."""

    @extend_schema(request=ManualLocationSerializer, responses=ok(name="DiscoveryAnchorResponse"))
    def post(self, request):
        serializer = ManualLocationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        from django.contrib.gis.geos import Point
        pref = services.get_or_create_preference(request.user)
        pref.discovery_point = Point(data["longitude"], data["latitude"], srid=4326)
        pref.discovery_city = data.get("city", "")
        pref.discovery_country_code = data.get("country_code", "")
        pref.mode = "nearby"
        pref.save()
        return api_response(message="Discovery location updated.")

    @extend_schema(responses=ok(name="DiscoveryAnchorDeleteResponse"))
    def delete(self, request):
        pref = services.get_or_create_preference(request.user)
        pref.discovery_point = None
        pref.discovery_city = ""
        pref.discovery_country_code = ""
        pref.save()
        return api_response(message="Discovery location cleared.")


class TravelModeView(_LocationBase):
    serializer_class = TravelModeCreateSerializer
    @extend_schema(
        request=TravelModeCreateSerializer,
        responses=created(inline_serializer("TravelModeData", {"travel_mode": TravelModeSerializer()}), "TravelModeResponse"),
    )
    def post(self, request):
        from apps.subscriptions.models import EntitlementKey
        from apps.subscriptions.services import user_has_entitlement
        has, _ = user_has_entitlement(request.user, EntitlementKey.TRAVEL_DISCOVERY.value)
        if not has:
            return api_response(
                {"detail": "Travel mode requires an Elite subscription."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = TravelModeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        travel = services.set_travel_mode(
            user=request.user,
            latitude=data["latitude"],
            longitude=data["longitude"],
            label=data.get("label", ""),
            ends_at=data.get("ends_at"),
        )
        return api_response({"travel_mode": TravelModeSerializer(travel).data}, status=status.HTTP_201_CREATED)

    @extend_schema(responses=ok(name="TravelModeDeleteResponse"))
    def delete(self, request):
        services.clear_travel_mode(request.user)
        return api_response(message="Travel mode disabled.")


class LocationConsentView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=inline_serializer(
            "LocationConsentRequest",
            {"policy_version": serializers.CharField(required=False, max_length=40)},
        ),
        responses=created(
            inline_serializer("LocationConsentData", {"consent_reference": serializers.UUIDField()}),
            "LocationConsentResponse",
        )
    )
    def post(self, request):
        """Record location consent; returns the consent_reference for /resolve/."""
        from apps.accounts.models import ConsentRecord
        from apps.common.utils import get_client_ip
        import hashlib

        policy_version = request.data.get("policy_version", "1.0")
        consent, _ = ConsentRecord.objects.get_or_create(
            user=request.user,
            purpose=ConsentRecord.Purpose.LOCATION,
            policy_version=policy_version,
            granted=True,
            revoked_at__isnull=True,
            defaults={
                "source": "api",
                "ip_hash": hashlib.sha256(get_client_ip(request).encode()).hexdigest() if get_client_ip(request) else "",
                "user_agent": request.META.get("HTTP_USER_AGENT", "")[:300],
            },
        )
        return api_response({"consent_reference": str(consent.id)}, status=status.HTTP_201_CREATED)

    @extend_schema(
        responses=ok(
            inline_serializer("LocationConsentRevokeData", {"revoked": serializers.IntegerField()}),
            "LocationConsentRevokeResponse",
        )
    )
    def delete(self, request):
        count = services.revoke_location_consent(request.user)
        loc = UserLocation.objects.filter(user=request.user).first()
        if loc:
            loc.point = None
            loc.source = "unresolved"
            loc.detected_at = None
            loc.save()
        return api_response({"revoked": count}, message="Location consent revoked.")
