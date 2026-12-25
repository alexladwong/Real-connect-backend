from django.contrib import admin

from apps.matchmaking.models import (
    Match,
    MatchFeedback,
    RecommendationEvent,
    ScoringWeight,
    Swipe,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Swipe)
class SwipeAdmin(ReadOnlyAdmin):
    list_display = ("from_user", "to_user", "action", "created_at")
    list_filter = ("action",)
    search_fields = ("from_user__email", "to_user__email")


@admin.register(Match)
class MatchAdmin(admin.ModelAdmin):
    list_display = ("id", "user_a", "user_b", "status", "matched_at", "unmatched_at")
    list_filter = ("status",)
    search_fields = ("user_a__email", "user_b__email")
    readonly_fields = ("created_at", "updated_at", "matched_at", "unmatched_at")


@admin.register(MatchFeedback)
class MatchFeedbackAdmin(ReadOnlyAdmin):
    list_display = ("match", "user", "signal", "created_at")
    list_filter = ("signal",)


@admin.register(ScoringWeight)
class ScoringWeightAdmin(admin.ModelAdmin):
    list_display = ("factor", "weight", "is_active")
    list_filter = ("is_active",)


@admin.register(RecommendationEvent)
class RecommendationEventAdmin(ReadOnlyAdmin):
    list_display = ("user", "candidate", "score", "created_at")
    search_fields = ("user__email", "candidate__email")
