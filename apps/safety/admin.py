from django.contrib import admin

from apps.safety.models import Block, ContactFilterConfig, ContactShareAttempt, Report


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Block)
class BlockAdmin(admin.ModelAdmin):
    list_display = ("blocker", "blocked", "created_at")
    search_fields = ("blocker__email", "blocked__email")
    readonly_fields = ("created_at", "updated_at")


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("id", "reporter", "reported_user", "category", "status", "created_at", "resolved_at")
    list_filter = ("status", "category", "target_type")
    search_fields = ("reporter__email", "reported_user__email")
    readonly_fields = ("created_at", "updated_at", "resolved_at")


@admin.register(ContactShareAttempt)
class ContactShareAttemptAdmin(ReadOnlyAdmin):
    list_display = ("user", "categories", "excerpt", "reviewed", "created_at")
    list_filter = ("reviewed",)
    search_fields = ("user__email", "excerpt")


@admin.register(ContactFilterConfig)
class ContactFilterConfigAdmin(admin.ModelAdmin):
    list_display = ("singleton_key", "is_enabled", "block_phone", "block_email", "block_messaging_links", "block_social_handles")
