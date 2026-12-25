from django.conf import settings
from django.db import models

from apps.common.models import TimeStampedModel
from apps.safety.models import Report


class ModerationActionType(models.TextChoices):
    WARN = "warn", "Warning"
    REMOVE_CONTENT = "remove_content", "Remove content"
    RESTRICT = "restrict", "Restrict account"
    SUSPEND = "suspend", "Suspend account"
    UNSUSPEND = "unsuspend", "Unsuspend account"
    BAN = "ban", "Ban account"
    DISMISS = "dismiss", "Dismiss report"


class ModerationAction(TimeStampedModel):
    """Every moderation decision is recorded with actor, target, reason and
    previous/resulting state — no silent alterations."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="moderation_actions"
    )
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="moderation_received",
    )
    report = models.ForeignKey(
        Report, null=True, blank=True, on_delete=models.SET_NULL, related_name="actions"
    )
    action = models.CharField(max_length=20, choices=ModerationActionType.choices)
    reason = models.TextField()
    evidence_reference = models.CharField(max_length=255, blank=True)
    previous_status = models.CharField(max_length=32, blank=True)
    resulting_status = models.CharField(max_length=32, blank=True)

    class Meta:
        indexes = [models.Index(fields=["target_user", "created_at"]), models.Index(fields=["action", "created_at"])]


class AppealStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    ACCEPTED = "accepted", "Accepted"
    REJECTED = "rejected", "Rejected"


class ModerationAppeal(TimeStampedModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="appeals"
    )
    moderation_action = models.ForeignKey(
        ModerationAction, on_delete=models.CASCADE, related_name="appeals"
    )
    statement = models.TextField(max_length=2000)
    status = models.CharField(max_length=20, choices=AppealStatus.choices, default=AppealStatus.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="appeals_reviewed",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)

    class Meta:
        indexes = [models.Index(fields=["status", "created_at"])]
