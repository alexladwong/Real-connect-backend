from django.contrib import admin

from apps.profiles.models import (
    Profile,
    ProfileInterest,
    ProfileLanguage,
    ProfilePhoto,
    ProfilePreference,
)


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "city", "country", "is_discoverable", "is_incognito", "completion_percent", "last_active_at")
    list_filter = ("is_discoverable", "is_incognito", "visibility")
    search_fields = ("user__email", "headline", "city", "country")
    readonly_fields = ("created_at", "updated_at")


@admin.register(ProfilePhoto)
class ProfilePhotoAdmin(admin.ModelAdmin):
    list_display = ("profile", "is_primary", "moderation_status", "created_at")
    list_filter = ("moderation_status", "is_primary")
    search_fields = ("profile__user__email",)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ProfileInterest)
class ProfileInterestAdmin(ReadOnlyAdmin):
    list_display = ("profile", "interest")
    search_fields = ("profile__user__email", "interest__name")


@admin.register(ProfileLanguage)
class ProfileLanguageAdmin(admin.ModelAdmin):
    list_display = ("code", "name")
    search_fields = ("code", "name")


@admin.register(ProfilePreference)
class ProfilePreferenceAdmin(admin.ModelAdmin):
    list_display = ("profile", "created_at")
    search_fields = ("profile__user__email",)
