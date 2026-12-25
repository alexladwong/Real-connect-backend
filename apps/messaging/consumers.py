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
        await self.channel_layer.group_add(self.room_group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if hasattr(self, "room_group"):
            await self.channel_layer.group_discard(self.room_group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if _rate_limited(str(self.user.id)):
            await self.send_json({"type": "error", "code": "rate_limited"})
            return

        action = content.get("type")
        if action == "chat.send":
            await self._handle_send(content)
        elif action == "chat.read":
            await self._handle_read()
        else:
            await self.send_json({"type": "error", "code": "unknown_action"})

    async def chat_message(self, event):
        await self.send_json(event["message"] | {"type": "chat.message"})

    async def _handle_send(self, content):
        body = (content.get("body") or "")[:4000]
        if not body.strip():
            await self.send_json({"type": "error", "code": "empty_message"})
            return

        message = await self._persist_message(body, content.get("idempotency_key"))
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
            await self.send_json({
                "type": "chat.sent",
                "message": message,
                "idempotency_key": content.get("idempotency_key"),
            })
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
