"""WebSocket consumers for audio calls.

- ``CallLobbyConsumer`` at ``ws/calls/lobby/`` — per-user channel that receives
  incoming-call invites and call state events.
- ``CallConsumer`` at ``ws/calls/<call_id>/`` — per-call WebRTC signaling
  (offer/answer/ICE) between the two participants.
"""
import logging
import time
from collections import defaultdict

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.db.models import Q

from apps.calls.models import CallSession, CallStatus
from apps.calls.services import TERMINAL_STATUSES

logger = logging.getLogger(__name__)

_RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)
SIGNAL_RATE_LIMIT = 120  # signaling messages per minute per connection


def _rate_limited(key: str) -> bool:
    now = time.time()
    bucket = _RATE_BUCKETS[key]
    bucket[:] = [t for t in bucket if now - t < 60]
    if len(bucket) >= SIGNAL_RATE_LIMIT:
        return True
    bucket.append(now)
    return False


class CallLobbyConsumer(AsyncJsonWebsocketConsumer):
    """Receives call.invite / call.* events for the connected user."""

    async def connect(self):
        user = self.scope.get("user")
        if not user or not user.is_authenticated or not getattr(user, "can_authenticate", False):
            await self.close(code=4001)
            return
        self.user = user
        self.group = f"calls_user_{user.pk}"
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        await self.send_json({"type": "call.lobby.ready"})

    async def disconnect(self, code):
        if hasattr(self, "group"):
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def call_invite(self, event):
        await self.send_json(event)

    async def call_accepted(self, event):
        await self.send_json(event)

    async def call_rejected(self, event):
        await self.send_json(event)

    async def call_ended(self, event):
        await self.send_json(event)

    async def call_missed(self, event):
        await self.send_json(event)


class CallConsumer(AsyncJsonWebsocketConsumer):
    """Signaling channel for one call. Both participants join the same group;
    each relays SDP/ICE to the peer (clients ignore their own messages)."""

    async def connect(self):
        user = self.scope.get("user")
        if not user or not user.is_authenticated or not getattr(user, "can_authenticate", False):
            await self.close(code=4001)
            return
        self.user = user
        self.call_id = str(self.scope["url_route"]["kwargs"]["call_id"])

        is_participant = await self._check_participant()
        if not is_participant:
            await self.close(code=4004)
            return

        self.group = f"call_{self.call_id}"
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        # A dropped signaling socket does not end the call: clients heartbeat
        # every 20s and the sweeper reaps calls whose lease expires, so brief
        # network interruptions and reloads don't destroy healthy calls.
        if hasattr(self, "group"):
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if _rate_limited(f"call:{self.user.pk}"):
            await self.send_json({"type": "error", "code": "rate_limited"})
            return
        if content.get("type") == "call.heartbeat":
            await self._touch_call()
            return
        action = content.get("type")
        allowed = {"call.offer", "call.answer", "call.ice", "call.hangup", "call.reject"}
        if action not in allowed:
            await self.send_json({"type": "error", "code": "unknown_action"})
            return
        if action in {"call.offer", "call.answer", "call.ice"}:
            if not await self._call_accepts_signaling():
                await self.send_json({"type": "error", "code": "call_not_active"})
                return
        await self.channel_layer.group_send(
            self.group,
            {"type": "call.signal", "payload": content | {"from": str(self.user.pk)}},
        )
        if action in ("call.hangup", "call.reject"):
            await self._update_status(action)

    async def call_signal(self, event):
        payload = event["payload"]
        # Don't echo back to the sender.
        if payload.get("from") == str(self.user.pk):
            return
        await self.send_json(payload)

    async def _update_status(self, action):
        @database_sync_to_async
        def _apply():
            from apps.calls import services

            call = CallSession.objects.filter(pk=self.call_id).first()
            if call is None or call.status in TERMINAL_STATUSES:
                return
            if action == "call.hangup":
                services.end_call(self.user, call, reason="hangup")
            else:
                services.reject_call(self.user, call)

        await _apply()

    @database_sync_to_async
    def _touch_call(self):
        from apps.calls.services import bill_call_usage

        call = CallSession.objects.filter(
            Q(pk=self.call_id) & (Q(caller=self.user) | Q(callee=self.user)),
            status__in=["initiated", "ringing", "active"],
        ).first()
        if call:
            bill_call_usage(call)

    @database_sync_to_async
    def _call_accepts_signaling(self) -> bool:
        """Only relay SDP/ICE while the call is ringing or active."""
        return CallSession.objects.filter(
            pk=self.call_id,
            status__in=[CallStatus.RINGING, CallStatus.ACTIVE],
        ).filter(Q(caller=self.user) | Q(callee=self.user)).exists()

    @database_sync_to_async
    def _check_participant(self) -> bool:
        return CallSession.objects.filter(pk=self.call_id).filter(
            Q(caller=self.user) | Q(callee=self.user)
        ).exists()
