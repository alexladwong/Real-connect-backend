from django.contrib import admin

from apps.analytics.models import AnalyticsEvent


@admin.register(AnalyticsEvent)
class AnalyticsEventAdmin(admin.ModelAdmin):
    list_display = ("user", "event_name", "platform", "session_id", "created_at")
    list_filter = ("event_name", "platform")
    search_fields = ("user__email", "event_name", "session_id")
    readonly_fields = ("created_at", "updated_at")
