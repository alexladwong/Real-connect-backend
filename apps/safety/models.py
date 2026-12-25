from django.conf import settings
from django.db import models

from apps.common.models import TimeStampedModel


class Block(TimeStampedModel):
    blocker = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="blocks_made"
    )
    blocked = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="blocks_received"
    )
    reason = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["blocker", "blocked"], name="unique_block_pair"),
            models.CheckConstraint(condition=~models.Q(blocker=models.F("blocked")), name="no_self_block"),
        ]
        indexes = [models.Index(fields=["blocked"]), models.Index(fields=["blocker"])]


class ReportCategory(models.TextChoices):
    HARASSMENT = "harassment", "Harassment"
    IMPERSONATION = "impersonation", "Impersonation"
    SCAM = "scam", "Scam or fraud"
    INAPPROPRIATE_CONTENT = "inappropriate_content", "Inappropriate content"
    FAKE_PROFILE = "fake_profile", "Fake profile"
    SPAM = "spam", "Spam"
    UNDERAGE = "underage", "Suspected underage"
    VIOLENCE = "violence", "Threats or violence"
    OTHER = "other", "Other"


class ReportStatus(models.TextChoices):
    OPEN = "open", "Open"
    IN_REVIEW = "in_review", "In review"
    RESOLVED = "resolved", "Resolved"
    DISMISSED = "dismissed", "Dismissed"


class ReportTargetType(models.TextChoices):
    PROFILE = "profile", "Profile"
    MESSAGE = "message", "Message"
    PHOTO = "photo", "Photo"
    USER = "user", "User"


class Report(TimeStampedModel):
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reports_made"
    )
    target_type = models.CharField(max_length=20, choices=ReportTargetType.choices)
    target_id = models.UUIDField()
    reported_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="reports_received",
    )
    category = models.CharField(max_length=30, choices=ReportCategory.choices)
    details = models.TextField(max_length=2000, blank=True)
    status = models.CharField(max_length=20, choices=ReportStatus.choices, default=ReportStatus.OPEN, db_index=True)
    resolution_note = models.TextField(blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="reports_resolved",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["reported_user", "created_at"]),
        ]


class DetectedCategory(models.TextChoices):
    PHONE = "phone", "Phone number"
    EMAIL = "email", "Email address"
    MESSAGING_LINK = "messaging_link", "External messaging link"
    SOCIAL_HANDLE = "social_handle", "Social media handle/link"


class ContactShareAttempt(TimeStampedModel):
    """Append-only log of blocked contact-exchange attempts for moderation."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="contact_share_attempts"
    )
    conversation = models.ForeignKey(
        "messaging.Conversation", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="contact_share_attempts",
    )
    categories = models.JSONField(default=list)
    # Truncated, normalized excerpt for moderator review — never the full body.
    excerpt = models.CharField(max_length=200, blank=True)
    reviewed = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["user", "-created_at"]), models.Index(fields=["reviewed"])]


class ContactFilterConfig(TimeStampedModel):
    """Singleton policy toggles for contact-exchange detection."""

    singleton_key = models.CharField(max_length=20, unique=True, default="default")
    is_enabled = models.BooleanField(default=True)
    block_phone = models.BooleanField(default=True)
    block_email = models.BooleanField(default=True)
    block_messaging_links = models.BooleanField(default=True)
    block_social_handles = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Contact filter configuration"

    @classmethod
    def get(cls) -> "ContactFilterConfig":
        obj, _ = cls.objects.get_or_create(singleton_key="default")
        return obj
