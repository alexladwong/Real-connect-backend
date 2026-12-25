from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.common.models import TimeStampedModel


class SwipeAction(models.TextChoices):
    LIKE = "like", "Like"
    PASS = "pass", "Pass"


class Swipe(TimeStampedModel):
    """Unified like/pass record. A like may create a Match; a pass does not."""

    from_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="swipes_made"
    )
    to_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="swipes_received"
    )
    action = models.CharField(max_length=10, choices=SwipeAction.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["from_user", "to_user"], name="unique_swipe_pair"),
            models.CheckConstraint(condition=~models.Q(from_user=models.F("to_user")), name="no_self_swipe"),
        ]
        indexes = [models.Index(fields=["to_user", "action"])]


class MatchStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    UNMATCHED = "unmatched", "Unmatched"


class Match(TimeStampedModel):
    """Mutual match between two users. Pair stored canonically (lower id first)
    so uniqueness is enforced regardless of who liked first."""

    user_a = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="matches_as_a"
    )
    user_b = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="matches_as_b"
    )
    status = models.CharField(max_length=20, choices=MatchStatus.choices, default=MatchStatus.ACTIVE)
    matched_at = models.DateTimeField(default=timezone.now)
    unmatched_at = models.DateTimeField(null=True, blank=True)
    unmatched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="matches_unmatched",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user_a", "user_b"], name="unique_match_pair"),
            models.CheckConstraint(condition=models.Q(user_a__lt=models.F("user_b")), name="match_pair_ordered"),
        ]
        indexes = [models.Index(fields=["user_a", "status"]), models.Index(fields=["user_b", "status"])]

    @classmethod
    def pair_for(cls, user1, user2):
        a, b = sorted([user1.id, user2.id])
        return a, b


class MatchFeedback(TimeStampedModel):
    class Signal(models.TextChoices):
        INTERESTED = "interested", "Interested"
        NOT_INTERESTED = "not_interested", "Not interested"

    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="feedback")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    signal = models.CharField(max_length=20, choices=Signal.choices)
    reason = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["match", "user"], name="unique_match_feedback")
        ]


class ScoringWeight(TimeStampedModel):
    """Configurable compatibility factor weights (DB-driven, not hardcoded)."""

    factor = models.CharField(max_length=40, unique=True)
    weight = models.FloatField(default=0.0)
    is_active = models.BooleanField(default=True)
    description = models.CharField(max_length=200, blank=True)


class RecommendationEvent(TimeStampedModel):
    """Record of candidates shown to a user, for feedback loops."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recommendations"
    )
    candidate = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recommended_to"
    )
    score = models.FloatField(default=0.0)
    factors = models.JSONField(default=dict, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "-created_at"])]
