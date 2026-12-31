"""Notification delivery tasks (email + push)."""
import logging

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from apps.notifications.models import Notification, NotificationDelivery, NotificationStatus

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def deliver_notification(self, notification_id: str):
    notification = Notification.objects.filter(id=notification_id).first()
    if not notification:
        return

    deliveries = NotificationDelivery.objects.filter(
        notification=notification, status=NotificationStatus.PENDING
    )
    for delivery in deliveries:
        try:
            if delivery.channel == "email":
                _send_email(notification)
            elif delivery.channel == "push":
                _send_push(notification)
            else:
                continue
            delivery.status = NotificationStatus.SENT
            delivery.sent_at = timezone.now()
            delivery.save(update_fields=["status", "sent_at", "updated_at"])
        except Exception as exc:
            delivery.attempts += 1
            delivery.last_error = str(exc)[:500]
            delivery.status = NotificationStatus.FAILED if delivery.attempts >= MAX_ATTEMPTS else NotificationStatus.PENDING
            delivery.save(update_fields=["attempts", "last_error", "status", "updated_at"])
            logger.warning("Notification delivery failed: %s", exc)


def _notification_cta(notification: Notification) -> str | None:
    data = notification.data or {}
    frontend = settings.FRONTEND_URL.rstrip("/")
    conv_id = data.get("conversation_id")
    if conv_id:
        return f"{frontend}/app/messages/{conv_id}"
    if data.get("match_id"):
        return f"{frontend}/app/matches"
    return f"{frontend}/app/notifications"


def _send_email(notification: Notification):
    pref = getattr(notification.user, "notification_preferences", None)
    if pref and not pref.email_enabled:
        raise RuntimeError("Email notifications disabled")
    from apps.common.emailing import send_branded_email

    send_branded_email(
        to=notification.user.email,
        subject=notification.title,
        title=notification.title,
        eyebrow="Real Connect",
        paragraphs=[notification.body] if notification.body else ["You have a new update on Real Connect."],
        cta_url=_notification_cta(notification),
        footer_note="You're receiving this because email notifications are on for your account. Manage them in the app under More → Notifications.",
    )


def _send_push(notification: Notification):
    from integrations.push_notifications import send_push
    send_push(notification.user, notification.title, notification.body, notification.data)
