"""Audio call sessions."""
from django.conf import settings
from django.db import models

from apps.common.models import TimeStampedModel


class CallType(models.TextChoices):
    AUDIO = "audio", "Audio"
    VIDEO = "video", "Video"


class CallStatus(models.TextChoices):
    INITIATED = "initiated", "Initiated"
    RINGING = "ringing", "Ringing"
    ACTIVE = "active", "Active"
    ENDED = "ended", "Ended"
    REJECTED = "rejected", "Rejected"
    MISSED = "missed", "Missed"
    FAILED = "failed", "Failed"


class CallSession(TimeStampedModel):
    caller = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="calls_made"
    )
    callee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="calls_received"
    )
    conversation = models.ForeignKey(
        "messaging.Conversation", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="calls",
    )
    call_type = models.CharField(max_length=10, choices=CallType.choices, default=CallType.AUDIO)
    status = models.CharField(max_length=20, choices=CallStatus.choices, default=CallStatus.INITIATED)
    started_at = models.DateTimeField(null=True, blank=True)   # when ringing began
    answered_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    duration_seconds = models.PositiveIntegerField(default=0)
    billed_minutes = models.PositiveIntegerField(default=0, help_text="Free-member audio minutes already charged.")
    end_reason = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["caller", "-created_at"]),
            models.Index(fields=["callee", "status"]),
            models.Index(fields=["status"]),
        ]
