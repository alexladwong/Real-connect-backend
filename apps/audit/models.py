from django.conf import settings
from django.db import models

from apps.common.models import TimeStampedModel


class StaffRole(models.TextChoices):
    SUPER_ADMIN = "super_admin", "Super administrator"
    ADMIN = "admin", "Administrator"
    MODERATOR = "moderator", "Moderator"
    VERIFICATION_OFFICER = "verification_officer", "Verification officer"
    SUPPORT_AGENT = "support_agent", "Support agent"
    FINANCE_OFFICER = "finance_officer", "Finance officer"
    ANALYTICS_VIEWER = "analytics_viewer", "Analytics viewer"


class StaffRoleAssignment(TimeStampedModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="staff_roles"
    )
    role = models.CharField(max_length=30, choices=StaffRole.choices)
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="staff_grants",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "role"], name="unique_staff_role")
        ]


class AuditLog(TimeStampedModel):
    """Structured audit trail for sensitive operations."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="audit_entries",
    )
    actor_role = models.CharField(max_length=30, blank=True)
    action = models.CharField(max_length=80, db_index=True)
    target_type = models.CharField(max_length=60, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    details = models.JSONField(default=dict, blank=True)
    ip_hash = models.CharField(max_length=64, blank=True)
    request_id = models.CharField(max_length=64, blank=True)

    class Meta:
        indexes = [models.Index(fields=["target_type", "target_id"]), models.Index(fields=["actor", "created_at"])]


class SupportCaseStatus(models.TextChoices):
    OPEN = "open", "Open"
    IN_PROGRESS = "in_progress", "In progress"
    RESOLVED = "resolved", "Resolved"
    CLOSED = "closed", "Closed"


class SupportCase(TimeStampedModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="support_cases"
    )
    subject = models.CharField(max_length=200)
    body = models.TextField(max_length=5000)
    status = models.CharField(max_length=20, choices=SupportCaseStatus.choices, default=SupportCaseStatus.OPEN)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="support_cases_assigned",
    )
    resolution = models.TextField(blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    internal_notes = models.JSONField(
        default=list, blank=True,
        help_text="Staff-only notes: [{author, body, created_at}]. Never exposed to the case owner.",
    )
