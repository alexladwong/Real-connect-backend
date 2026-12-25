"""Notification business logic."""
import logging

from apps.notifications.models import (
    Notification,
    NotificationChannel,
    NotificationDelivery,
    NotificationPreference,
    NotificationStatus,
    NotificationType,
)

logger = logging.getLogger(__name__)


def get_or_create_preferences(user) -> NotificationPreference:
    pref, _ = NotificationPreference.objects.get_or_create(user=user)
    return pref


def create_notification(*, user, type: str, title: str, body: str = "",
                        data: dict | None = None, actor=None) -> Notification | None:
    """Create an in-app notification and queue channel deliveries."""
    pref = get_or_create_preferences(user)
    if pref.muted_types and type in pref.muted_types:
        return None

    notification = Notification.objects.create(
        user=user, type=type, title=title, body=body,
        data=data or {}, actor=actor,
        status=NotificationStatus.DELIVERED if pref.in_app_enabled else NotificationStatus.PENDING,
    )
    if pref.in_app_enabled:
        notification.read_at = None

    channels = []
    if pref.email_enabled:
        channels.append(NotificationChannel.EMAIL)
    if pref.push_enabled:
        channels.append(NotificationChannel.PUSH)

    for channel in channels:
        NotificationDelivery.objects.create(notification=notification, channel=channel)

    from apps.notifications.tasks import deliver_notification
    deliver_notification.delay(str(notification.id))
    return notification


def notify_match(match) -> None:
    from apps.matchmaking.services import other_user
    for user in (match.user_a, match.user_b):
        other = other_user(match, user)
        create_notification(
            user=user,
            type=NotificationType.MATCH,
            title="It's a match!",
            body=f"You and {other.display_name or other.email} liked each other.",
            data={"match_id": str(match.id)},
            actor=other,
        )


def notify_like(user, actor) -> None:
    create_notification(
        user=user,
        type=NotificationType.LIKE,
        title="New like",
        body=f"{actor.display_name or actor.email} liked your profile.",
        data={"actor_id": str(actor.id)},
        actor=actor,
    )


def notify_message(recipient, sender, conversation_id, preview="") -> None:
    create_notification(
        user=recipient,
        type=NotificationType.MESSAGE,
        title="New message",
        body=preview[:140],
        data={"conversation_id": str(conversation_id), "sender_id": str(sender.id)},
        actor=sender,
    )
