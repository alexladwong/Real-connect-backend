from django.contrib import admin

from apps.location.models import (
    LocationDetectionEvent,
    LocationPreference,
    TravelMode,
    UserLocation,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(UserLocation)
class UserLocationAdmin(admin.ModelAdmin):
    list_display = ("user", "source", "city", "country", "detected_at")
    list_filter = ("source",)
    search_fields = ("user__email", "city", "country")
    readonly_fields = ("created_at", "updated_at", "detected_at")


@admin.register(LocationPreference)
class LocationPreferenceAdmin(admin.ModelAdmin):
    list_display = ("user", "mode", "discovery_radius_km", "permission_state")
    list_filter = ("mode", "permission_state")
    search_fields = ("user__email",)


@admin.register(LocationDetectionEvent)
class LocationDetectionEventAdmin(ReadOnlyAdmin):
    list_display = ("user", "source", "outcome", "country_code", "created_at")
    list_filter = ("source", "outcome")
    search_fields = ("user__email",)


@admin.register(TravelMode)
class TravelModeAdmin(admin.ModelAdmin):
    list_display = ("user", "label", "city", "country_code", "is_active", "starts_at", "ends_at")
    list_filter = ("is_active",)
    search_fields = ("user__email", "city")
