from django.contrib import admin

from apps.audit.models import AuditLog, StaffRoleAssignment, SupportCase


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StaffRoleAssignment)
class StaffRoleAssignmentAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "is_active", "granted_by", "created_at")
    list_filter = ("role", "is_active")
    search_fields = ("user__email",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdmin):
    list_display = ("actor", "actor_role", "action", "target_type", "target_id", "created_at")
    list_filter = ("action", "actor_role", "target_type")
    search_fields = ("actor__email", "target_id", "request_id")


@admin.register(SupportCase)
class SupportCaseAdmin(admin.ModelAdmin):
    list_display = ("subject", "user", "status", "assigned_to", "created_at", "resolved_at")
    list_filter = ("status",)
    search_fields = ("user__email", "subject")
    readonly_fields = ("created_at", "updated_at", "resolved_at")
