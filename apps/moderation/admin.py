from django.contrib import admin

from apps.moderation.models import ModerationAction, ModerationAppeal


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ModerationAction)
class ModerationActionAdmin(ReadOnlyAdmin):
    list_display = ("action", "actor", "target_user", "report", "created_at")
    list_filter = ("action",)
    search_fields = ("actor__email", "target_user__email")


@admin.register(ModerationAppeal)
class ModerationAppealAdmin(admin.ModelAdmin):
    list_display = ("user", "status", "reviewed_by", "created_at", "reviewed_at")
    list_filter = ("status",)
    search_fields = ("user__email",)
    readonly_fields = ("created_at", "updated_at")
