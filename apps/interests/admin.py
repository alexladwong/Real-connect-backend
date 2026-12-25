from django.contrib import admin

from apps.interests.models import Interest


@admin.register(Interest)
class InterestAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "category", "is_active")
    list_filter = ("category", "is_active")
    search_fields = ("name", "slug")
    readonly_fields = ("created_at", "updated_at")
