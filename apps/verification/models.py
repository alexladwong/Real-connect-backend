from django.conf import settings
from django.db import models

from apps.common.models import TimeStampedModel


class VerificationType(models.TextChoices):
    EMAIL = "email", "Email"
    PHONE = "phone", "Phone"
    IDENTITY = "identity", "Identity document"
    LIVENESS = "liveness", "Liveness"
    MANUAL = "manual", "Manual review"


class VerificationStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    IN_REVIEW = "in_review", "In review"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    EXPIRED = "expired", "Expired"


class VerificationRequest(TimeStampedModel):
    """Provider-independent verification request.

    Raw documents/biometrics are never stored — only provider references and
    outcomes.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="verifications"
    )
    type = models.CharField(max_length=20, choices=VerificationType.choices)
    status = models.CharField(
        max_length=20, choices=VerificationStatus.choices, default=VerificationStatus.PENDING, db_index=True
    )
    provider = models.CharField(max_length=40, blank=True)
    provider_reference = models.CharField(max_length=255, blank=True, db_index=True)
    provider_session_url = models.URLField(max_length=500, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="verifications_reviewed",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    metadata_safe = models.JSONField(default=dict, blank=True,
        help_text="Non-sensitive provider outcome data only.")

    class Meta:
        indexes = [models.Index(fields=["user", "type", "status"]), models.Index(fields=["status", "created_at"])]


class VerificationEvent(TimeStampedModel):
    """Append-only audit of verification state transitions."""

    verification = models.ForeignKey(
        VerificationRequest, on_delete=models.CASCADE, related_name="events"
    )
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="verification_events",
    )
    note = models.TextField(blank=True)
    provider_payload_ref = models.CharField(max_length=255, blank=True)
