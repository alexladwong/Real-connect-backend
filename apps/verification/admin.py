from django.contrib import admin

from apps.verification.models import VerificationEvent, VerificationRequest


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(VerificationRequest)
class VerificationRequestAdmin(admin.ModelAdmin):
    list_display = ("user", "type", "status", "provider", "reviewed_by", "created_at", "reviewed_at")
    list_filter = ("status", "type", "provider")
    search_fields = ("user__email", "provider_reference")
    readonly_fields = ("created_at", "updated_at")


@admin.register(VerificationEvent)
class VerificationEventAdmin(ReadOnlyAdmin):
    list_display = ("verification", "from_status", "to_status", "created_at")
    search_fields = ("verification__user__email",)
