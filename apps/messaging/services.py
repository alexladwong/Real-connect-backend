"""Messaging business logic."""
import logging
import uuid

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import AccountStatus, User
from apps.matchmaking.models import Match, MatchStatus, Swipe, SwipeAction
from apps.messaging.models import (
    Conversation,
    ConversationMember,
    ConversationType,
    Message,
    MessageReceipt,
    MessageStatus,
)
from apps.safety.models import Block

logger = logging.getLogger(__name__)


def _direct_conversation_between(user: User, other: User):
    """Existing direct conversation shared by exactly these two users."""
    return (
        Conversation.objects.filter(type=ConversationType.DIRECT)
        .filter(members__user=user, members__is_active=True)
        .filter(members__user=other, members__is_active=True)
        .distinct()
        .first()
    )


def _can_message(user: User, other: User, match) -> bool:
    """Matched users can always message; otherwise a like in either
    direction is required (keeps cold-DM spam out)."""
    if match:
        return True
    return Swipe.objects.filter(action=SwipeAction.LIKE).filter(
        Q(from_user=user, to_user=other) | Q(from_user=other, to_user=user)
    ).exists()


def get_or_create_direct_conversation(user: User, other_id) -> tuple[Conversation, bool]:
    """Direct conversations require a match or a like in either direction."""
    try:
        other = User.objects.get(id=other_id)
    except User.DoesNotExist:
        raise ValidationError({"user_id": "User not found."})
    if other.id == user.id:
        raise ValidationError({"user_id": "Cannot message yourself."})
    if other.status != AccountStatus.ACTIVE:
        raise ValidationError({"user_id": "This user is not available."})
    if Block.objects.filter(Q(blocker=user, blocked=other) | Q(blocker=other, blocked=user)).exists():
        raise PermissionDenied("Messaging is unavailable between these users.")

    existing = _direct_conversation_between(user, other)
    if existing:
        return existing, False

    match = Match.objects.filter(status=MatchStatus.ACTIVE).filter(
        Q(user_a=user, user_b=other) | Q(user_a=other, user_b=user)
    ).first()
    if not _can_message(user, other, match):
        raise PermissionDenied("You can only message users you have matched with or liked.")

    with transaction.atomic():
        conv = Conversation.objects.create(
            type=ConversationType.DIRECT, match=match, created_by=user
        )
        ConversationMember.objects.create(conversation=conv, user=user)
        ConversationMember.objects.create(conversation=conv, user=other)
    return conv, True


def is_member(user, conversation) -> bool:
    return conversation.members.filter(user=user, is_active=True).exists()


def send_message(*, conversation, sender, idempotency_key: str, body: str = "", attachment=None) -> Message:
    if not body and not attachment:
        raise ValidationError({"detail": "Message body or attachment required."})

    if body:
        from apps.safety.contact_filter import detect_contact_info, policy_message
        from apps.safety.models import ContactShareAttempt

        categories = detect_contact_info(body)
        if categories:
            ContactShareAttempt.objects.create(
                user=sender,
                conversation=conversation,
                categories=categories,
                excerpt=body[:200],
            )
            raise ValidationError({"detail": policy_message(categories)})

    if Block.objects.filter(
        Q(blocker=sender, blocked__conversation_memberships__conversation=conversation, blocked__conversation_memberships__is_active=True)
        | Q(blocked=sender, blocker__conversation_memberships__conversation=conversation, blocker__conversation_memberships__is_active=True)
    ).exists():
        raise PermissionDenied("Messaging is unavailable.")

    with transaction.atomic():
        from apps.subscriptions.services import user_tier
        from apps.wallet import services as wallet_services
        from apps.wallet.models import Wallet

        client_key = str(idempotency_key or "").strip()
        if not client_key or len(client_key) > 100:
            raise ValidationError({"idempotency_key": "A stable 1–100 character idempotency key is required."})
        # Serialize requests per sender so duplicate REST/WS retries return the
        # original message for every membership tier, not just Free billing.
        User.objects.select_for_update().only("pk").get(pk=sender.pk)
        existing_message = Message.objects.filter(
            conversation=conversation, sender=sender, idempotency_key=client_key,
        ).first()
        if existing_message:
            return existing_message

        import hashlib
        key_digest = hashlib.sha256(client_key.encode("utf-8")).hexdigest()
        ledger_key = f"message:{sender.pk}:{conversation.pk}:{key_digest}"
        is_free_member = user_tier(sender) == "free"

        if is_free_member:
            wallet = wallet_services.get_or_create_wallet(sender)
            Wallet.objects.select_for_update().get(pk=wallet.pk)

        message = Message.objects.create(
            conversation=conversation, sender=sender, body=body,
            idempotency_key=client_key,
        )
        if is_free_member:
            try:
                charge, _cost = wallet_services.spend(
                    user=sender,
                    action_key="message_send",
                    reference=str(message.pk),
                    idempotency_key=ledger_key,
                    description="Free member message",
                    metadata_safe={"message_id": str(message.pk), "conversation_id": str(conversation.pk)},
                )
            except wallet_services.InsufficientBalance as exc:
                raise ValidationError({
                    "detail": "You have run out of points. Buy more points or upgrade your membership.",
                    "balance": exc.balance,
                    "required": exc.required,
                }) from exc
            except ValueError as exc:
                raise ValidationError({"detail": "Messaging billing is temporarily unavailable. Please try again."}) from exc
            if charge:
                charge.metadata_safe = {
                    **(charge.metadata_safe or {}),
                    "message_id": str(message.pk),
                    "conversation_id": str(conversation.pk),
                }
                charge.save(update_fields=["metadata_safe", "updated_at"])

        if attachment:
            message.attachments.create(**attachment)
        conversation.last_message_at = timezone.now()
        conversation.save(update_fields=["last_message_at"])
        # Delivery receipts for other members
        for member in conversation.members.filter(is_active=True).exclude(user=sender):
            MessageReceipt.objects.get_or_create(
                message=message, user=member.user,
                defaults={"delivered_at": timezone.now()},
            )
    return message


def broadcast_message(message: Message) -> None:
    """Push a new-message event to the conversation group."""
    import json

    from rest_framework.utils.encoders import JSONEncoder

    try:
        channel_layer = get_channel_layer()
        if channel_layer is None:
            logger.warning("Message %s persisted but no channel layer is configured", message.pk)
            return
        from apps.messaging.serializers import MessageSerializer
        payload = {
            "type": "chat.message",
            "message": json.loads(json.dumps(MessageSerializer(message).data, cls=JSONEncoder)),
        }
        async_to_sync(channel_layer.group_send)(
            f"conversation_{message.conversation_id}", payload
        )
    except Exception:
        # Message persistence and billing have already committed. A transient
        # Redis/channel-layer failure must not turn a successful send into an
        # apparent API failure that encourages a duplicate client retry.
        logger.exception("Message %s persisted but realtime broadcast failed", message.pk)


def mark_read(user, conversation) -> int:
    now = timezone.now()
    unread_messages = Message.objects.filter(
        conversation=conversation,
    ).exclude(sender=user).exclude(
        receipts__user=user, receipts__read_at__isnull=False
    )
    count = unread_messages.count()
    for message in unread_messages:
        MessageReceipt.objects.update_or_create(
            message=message, user=user,
            defaults={"read_at": now, "delivered_at": now},
        )
    member = conversation.members.filter(user=user).first()
    if member:
        member.last_read_at = now
        member.save(update_fields=["last_read_at"])
    # Update message status
    Message.objects.filter(
        conversation=conversation, receipts__user=user, receipts__read_at=now
    ).exclude(sender=user).update(status=MessageStatus.READ)
    return count


def unread_count(user, conversation) -> int:
    return Message.objects.filter(
        conversation=conversation,
    ).exclude(sender=user).exclude(
        receipts__user=user, receipts__read_at__isnull=False
    ).count()


def conversation_list(user):
    memberships = (
        ConversationMember.objects.filter(user=user, is_active=True)
        .select_related("conversation")
        .prefetch_related("conversation__members__user__profile")
        .order_by("-conversation__last_message_at")
    )
    return memberships


def can_view_read_receipts(user) -> bool:
    """Whether this viewer's plan includes message read receipts."""
    from apps.subscriptions.models import EntitlementKey
    from apps.subscriptions.services import user_has_entitlement

    has_access, _ = user_has_entitlement(user, EntitlementKey.READ_RECEIPTS.value)
    return has_access
