from django.conf import settings
from django.db import models

from apps.common.models import TimeStampedModel


class AnalyticsEvent(TimeStampedModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="analytics_events",
    )
    event_name = models.CharField(max_length=80, db_index=True)
    properties = models.JSONField(default=dict, blank=True)
    session_id = models.CharField(max_length=64, blank=True)
    platform = models.CharField(max_length=20, blank=True)

    class Meta:
        indexes = [models.Index(fields=["event_name", "created_at"]), models.Index(fields=["user", "event_name"])]
