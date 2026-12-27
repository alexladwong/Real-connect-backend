"""WebSocket consumer for real-time conversation messaging."""
import logging
import time
from collections import defaultdict

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.messaging import services
from apps.messaging.models import Message

logger = logging.getLogger(__name__)

# Simple per-user rate limiting for WS messages (in-memory; per-process)
_RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)
MESSAGE_RATE_LIMIT = 30  # messages per minute per connection


def _rate_limited(key: str) -> bool:
    now = time.time()
    bucket = _RATE_BUCKETS[key]
    bucket[:] = [t for t in bucket if now - t < 60]
    if len(bucket) >= MESSAGE_RATE_LIMIT:
        return True
    bucket.append(now)
    return False


class ConversationConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            await self.close(code=4001)
            return
        if not getattr(user, "can_authenticate", False):
            await self.close(code=4003)
            return

        self.conversation_id = self.scope["url_route"]["kwargs"]["conversation_id"]
        self.user = user

        is_member = await self._check_membership()
        if not is_member:
            await self.close(code=4004)
            return

        self.room_group = f"conversation_{self.conversation_id}"
        self._typing_active = False
        self._typing_sent_at = 0.0
        await self.channel_layer.group_add(self.room_group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if hasattr(self, "room_group"):
            # Best-effort typing-stop so peers clear the indicator promptly;
            # clients also expire typing state on a short timeout.
            if self._typing_active and time.monotonic() - self._typing_sent_at < 15:
                try:
                    await self.channel_layer.group_send(
                        self.room_group,
                        {
                            "type": "chat.typing",
                            "user_id": str(self.user.id),
                            "conversation_id": str(self.conversation_id),
                            "is_typing": False,
                        },
                    )
                except Exception:
                    logger.warning("Typing stop broadcast failed on disconnect", exc_info=True)
            await self.channel_layer.group_discard(self.room_group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        action = content.get("type")
        if action == "chat.typing":
            # Typing is ephemeral: it never touches the DB, so it gets its own
            # bucket and is silently dropped when throttled.
            if _rate_limited(f"{self.user.id}:typing"):
                return
            await self._handle_typing(content.get("is_typing", True) is not False)
            return
        if _rate_limited(str(self.user.id)):
            await self.send_json({"type": "error", "code": "rate_limited"})
            return

        if action == "chat.send":
            await self._handle_send(content)
        elif action == "chat.read":
            await self._handle_read()
        else:
            await self.send_json({"type": "error", "code": "unknown_action"})

    async def chat_message(self, event):
        await self._safe_send(event["message"] | {"type": "chat.message"})

    async def chat_read(self, event):
        reader_id = str(event.get("user_id") or "")
        # The reader does not need a receipt of their own event. Only expose
        # another member's read activity when this viewer has the entitlement.
        if reader_id and reader_id != str(self.user.pk):
            from channels.db import database_sync_to_async
            from apps.messaging.services import can_view_read_receipts

            allowed = await database_sync_to_async(can_view_read_receipts)(self.user)
            if not allowed:
                return
        await self._safe_send({
            "type": "chat.read",
            "user_id": reader_id,
        })

    async def chat_typing(self, event):
        await self._safe_send({
            "type": "chat.typing",
            "user_id": event["user_id"],
            "conversation_id": event.get("conversation_id"),
            "is_typing": event.get("is_typing", True),
        })

    async def _safe_send(self, payload):
        """Group events can arrive while the peer socket is closing; a failed
        send must not take down the consumer (and the connection) with it."""
        try:
            await self.send_json(payload)
        except Exception:
            logger.debug("Dropping group event for closing socket", exc_info=True)

    async def _handle_typing(self, is_typing: bool):
        self._typing_active = is_typing
        self._typing_sent_at = time.monotonic()
        try:
            await self.channel_layer.group_send(
                self.room_group,
                {
                    "type": "chat.typing",
                    "user_id": str(self.user.id),
                    "conversation_id": str(self.conversation_id),
                    "is_typing": is_typing,
                },
            )
        except Exception:
            # Typing is best-effort; a channel-layer outage must not break chat.
            logger.warning("Typing broadcast failed", exc_info=True)

    async def _handle_send(self, content):
        body = (content.get("body") or "")[:4000]
        if not body.strip():
            await self.send_json({"type": "error", "code": "empty_message"})
            return
        idempotency_key = str(content.get("idempotency_key") or "").strip()
        if not idempotency_key or len(idempotency_key) > 100:
            await self.send_json({
                "type": "error",
                "code": "missing_idempotency_key",
                "message": "A stable idempotency key is required to send a message.",
            })
            return

        message = await self._persist_message(body, idempotency_key)
        if message is None:
            await self.send_json({"type": "error", "code": "send_failed"})
            return
        if isinstance(message, dict) and "error" in message:
            await self.send_json({"type": "error", "code": message.get("code", "message_blocked"), "message": message["error"]})
            return
        try:
            await self.channel_layer.group_send(
                self.room_group,
                {"type": "chat.message", "message": message},
            )
        except Exception:
            logger.exception("Message %s persisted but WebSocket broadcast failed", message.get("id"))
        try:
            await self.send_json({
                "type": "chat.sent",
                "message": message,
                "idempotency_key": content.get("idempotency_key"),
            })
        except Exception:
            # Persistence succeeded; a disconnected sender can safely retry
            # with the same key and receive this original message.
            logger.debug("Sender disconnected before message acknowledgement", exc_info=True)
        try:
            await self._notify_others(message)
        except Exception:
            logger.exception("Message %s persisted but notification enqueue failed", message.get("id"))

    @database_sync_to_async
    def _persist_message(self, body: str, idempotency_key: str | None = None):
        import json

        from rest_framework.utils.encoders import JSONEncoder

        from apps.messaging.models import Conversation
        from apps.messaging.serializers import MessageSerializer
        try:
            conv = Conversation.objects.get(id=self.conversation_id)
            message = services.send_message(
                conversation=conv, sender=self.user, body=body,
                idempotency_key=idempotency_key,
            )
            return json.loads(json.dumps(MessageSerializer(message).data, cls=JSONEncoder))
        except Exception as exc:
            logger.warning("WS message persist failed", exc_info=True)
            detail = getattr(exc, "detail", None)
            message = str(detail) if detail else "send_failed"
            code = "insufficient_points" if "run out of points" in message.lower() else "message_blocked"
            return {"error": message, "code": code}

    async def _notify_others(self, message_data):
        message_id = message_data.get("id")
        if not message_id:
            return

        @database_sync_to_async
        def _notify():
            msg = Message.objects.filter(id=message_id).first()
            if not msg:
                return
            from apps.notifications.services import notify_message
            for member in msg.conversation.members.filter(is_active=True).exclude(user=self.user):
                notify_message(member.user, self.user, msg.conversation_id, msg.body)

        await _notify()

    async def _handle_read(self):
        await self._mark_read()
        await self.channel_layer.group_send(
            self.room_group,
            {"type": "chat.read", "user_id": str(self.user.id)},
        )

    @database_sync_to_async
    def _mark_read(self):
        conv = services.Conversation.objects.filter(id=self.conversation_id).first()
        if conv:
            services.mark_read(self.user, conv)

    @database_sync_to_async
    def _check_membership(self) -> bool:
        return services.ConversationMember.objects.filter(
            conversation_id=self.conversation_id,
            user=self.user,
            is_active=True,
        ).exists()
