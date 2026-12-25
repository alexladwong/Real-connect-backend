from django.contrib import admin

from apps.calls.models import CallSession


@admin.register(CallSession)
class CallSessionAdmin(admin.ModelAdmin):
    list_display = ("caller", "callee", "status", "duration_seconds", "end_reason", "created_at")
    list_filter = ("status", "end_reason")
    search_fields = ("caller__email", "callee__email")
    readonly_fields = (
        "caller", "callee", "conversation", "status", "started_at", "answered_at",
        "ended_at", "duration_seconds", "end_reason", "created_at", "updated_at",
    )

    def has_add_permission(self, request):
        return False
