"""Call lifecycle services."""
import logging
from math import ceil

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.calls.models import CallSession, CallStatus, CallType
from apps.matchmaking.models import Match, MatchStatus
from apps.messaging.models import Conversation

logger = logging.getLogger(__name__)

TERMINAL_STATUSES = {CallStatus.ENDED, CallStatus.REJECTED, CallStatus.MISSED, CallStatus.FAILED}


def _can_call(user, other) -> bool:
    """Calls allowed between matched users or active conversation members."""
    if Match.objects.filter(status=MatchStatus.ACTIVE).filter(
        Q(user_a=user, user_b=other) | Q(user_a=other, user_b=user)
    ).exists():
        return True
    conv = Conversation.objects.filter(
        members__user=user, members__is_active=True,
        members__conversation__members__user=other,
        members__conversation__members__is_active=True,
    ).first()
    return conv is not None


def call_min_coins() -> int:
    from apps.wallet.models import ActionCost, WalletConfig

    # Keep the start threshold aligned with the actual first-minute charge.
    configured_rate = ActionCost.objects.filter(
        key="audio_call_minute", is_active=True
    ).values_list("cost_points", flat=True).first()
    return configured_rate if configured_rate is not None else WalletConfig.get().call_min_coins


def has_call_entitlement(user, call_type: str = CallType.AUDIO) -> bool:
    """Premium/Elite members can call; free members can make audio calls
    when they can cover the first started minute. Video is subscription-only."""
    from apps.subscriptions.models import EntitlementKey
    from apps.subscriptions.services import user_has_entitlement
    from apps.wallet.models import ActionCost
    from apps.wallet.services import balance_for

    if call_type == CallType.VIDEO:
        has_video, _value = user_has_entitlement(user, EntitlementKey.VIDEO_CALLS.value)
        if has_video:
            return True
        # Keep the published Premium/Elite video-call policy effective when a
        # database has not yet received the video-entitlement seed migration.
        # user_tier only returns a paid tier for a currently active subscription.
        from apps.subscriptions.services import user_tier

        return user_tier(user) in {"premium", "elite"}
    has, _value = user_has_entitlement(user, EntitlementKey.AUDIO_CALLS.value)
    if has:
        return True
    if not ActionCost.objects.filter(key="audio_call_minute", is_active=True).exists():
        return False
    return balance_for(user) >= call_min_coins()


def ice_servers() -> list[dict]:
    """Public STUN by default; TURN creds via WEBRTC_ICE_SERVERS env (JSON)."""
    import json

    from django.conf import settings

    raw = getattr(settings, "WEBRTC_ICE_SERVERS", "") or ""
    if raw:
        try:
            servers = json.loads(raw)
            if isinstance(servers, list) and servers:
                return servers
        except (ValueError, TypeError):
            logger.warning("WEBRTC_ICE_SERVERS is not valid JSON; using STUN defaults")
    return [{"urls": "stun:stun.l.google.com:19302"}, {"urls": "stun:stun1.l.google.com:19302"}]


@transaction.atomic
def start_call(user, callee_id: str, call_type: str = CallType.AUDIO) -> CallSession:
    from apps.accounts.models import User

    if call_type not in CallType.values:
        raise ValidationError({"call_type": "Choose audio or video."})
    if not has_call_entitlement(user, call_type):
        detail = (
            "Video calls require an active Premium or Elite membership."
            if call_type == CallType.VIDEO
            else f"Audio calls require an active paid entitlement or at least {call_min_coins()} points."
        )
        raise PermissionDenied({"detail": detail})
    callee = User.objects.filter(pk=callee_id, deleted_at__isnull=True).first()
    if callee is None or callee.pk == user.pk:
        raise ValidationError({"callee": "User not found."})
    if not getattr(callee, "can_authenticate", False):
        raise ValidationError({"callee": "This member is not available."})
    if not _can_call(user, callee):
        raise PermissionDenied({"detail": "You can only call matched members."})

    # Serialize call creation per participant pair. When no call row exists
    # yet there is nothing for the live-call check below to lock, so two
    # concurrent requests could both insert. Locking both user rows makes the
    # stale-check + create sequence atomic for the pair.
    list(User.objects.select_for_update().filter(pk__in=[user.pk, callee.pk]).order_by("pk"))

    # Recover abandoned ringing calls and active calls whose signaling
    # connection stopped sending heartbeats. Live clients heartbeat every
    # 20 seconds; a 90-second lease tolerates short network interruptions.
    from datetime import timedelta

    now = timezone.now()
    ringing_cutoff = now - timedelta(seconds=60)
    active_cutoff = now - timedelta(seconds=180)
    pair_calls = CallSession.objects.select_for_update().filter(
        Q(caller=user, callee=callee) | Q(caller=callee, callee=user)
    )
    stale_calls = list(pair_calls.filter(
        Q(status__in=[CallStatus.INITIATED, CallStatus.RINGING], started_at__lt=ringing_cutoff)
        | Q(status=CallStatus.ACTIVE, updated_at__lt=active_cutoff)
    ))
    for stale_call in stale_calls:
        was_active = stale_call.status == CallStatus.ACTIVE
        if was_active:
            bill_call_usage(stale_call, now=now)
            stale_call.refresh_from_db()
            if stale_call.status in TERMINAL_STATUSES:
                continue
        stale_call.status = CallStatus.ENDED if was_active else CallStatus.MISSED
        stale_call.ended_at = now
        stale_call.end_reason = "signaling_timeout" if was_active else "no_answer"
        stale_call.save(update_fields=["status", "ended_at", "end_reason", "updated_at"])
        if was_active:
            notify_call(stale_call, "ended", actor=stale_call.caller)
            notify_call(stale_call, "ended", actor=stale_call.callee)
        else:
            # actor=caller routes the event to the callee — they are the one
            # who missed the incoming call.
            notify_call(stale_call, "missed", actor=stale_call.caller)

    # One live call per pair at a time.
    live = CallSession.objects.select_for_update().filter(
        status__in=[CallStatus.INITIATED, CallStatus.RINGING, CallStatus.ACTIVE]
    ).filter(Q(caller=user, callee=callee) | Q(caller=callee, callee=user)).first()
    if live:
        # Retrying the same outgoing request should resume the existing
        # ringing session, not create a duplicate or strand the caller.
        if (
            live.status == CallStatus.RINGING
            and live.caller_id == user.pk
            and live.call_type == call_type
        ):
            _notify_user(callee, {"type": "call.invite", "call": _serialize(live)})
            return live
        raise ValidationError({"detail": "A call with this member is already in progress."})

    call = CallSession.objects.create(
        caller=user, callee=callee, call_type=call_type,
        status=CallStatus.RINGING, started_at=timezone.now(),
    )
    notify_call(call, "invite", actor=user)
    return call


def _display_name(user) -> str:
    profile = getattr(user, "profile", None)
    return (profile.headline if profile else "") or user.email


def _serialize(call: CallSession) -> dict:
    return {
        "id": str(call.pk),
        "call_type": call.call_type,
        "caller_id": str(call.caller_id),
        "caller_name": _display_name(call.caller),
        "callee_id": str(call.callee_id),
        "status": call.status,
        "started_at": call.started_at.isoformat() if call.started_at else None,
    }


def _notify_user(user, payload: dict):
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer

    try:
        layer = get_channel_layer()
        if layer is None:
            return
        async_to_sync(layer.group_send)(f"calls_user_{user.pk}", payload)
    except Exception:
        logger.warning("Call notify failed for user %s", user.pk, exc_info=True)


def _persist_call_notification(user, call: CallSession, event: str) -> None:
    """Create a durable in-app call alert without making call setup depend on notifications."""
    from apps.notifications.services import create_notification

    caller_name = _display_name(call.caller)
    call_label = "video" if call.call_type == CallType.VIDEO else "audio"
    if event == "invite":
        title = f"Incoming {call_label} call"
        body = f"{caller_name} is calling you."
    elif event == "missed":
        title = "Missed call"
        body = f"You missed a {call_label} call from {caller_name}."
    elif event == "accepted":
        title = "Call answered"
        body = f"{caller_name} answered your {call_label} call."
    elif event == "rejected":
        title = "Call declined"
        body = f"{caller_name} declined your {call_label} call."
    else:
        title = "Call ended"
        body = f"Your {call_label} call with {caller_name} has ended."

    create_notification(
        user=user,
        type="system",
        title=title,
        body=body,
        data={
            "kind": "call",
            "event": event,
            "call_id": str(call.pk),
            "call_type": call.call_type,
            "peer_id": str(call.caller_id if user.pk == call.callee_id else call.callee_id),
        },
        actor=call.caller,
    )


def notify_call(call: CallSession, event: str, actor=None):
    """Send a realtime event and persist a durable in-app notification."""
    peer = call.callee if actor == call.caller else call.caller

    def deliver():
        try:
            _notify_user(peer, {"type": f"call.{event}", "call": _serialize(call)})
        except Exception:
            logger.warning("Call realtime notify failed for user %s", peer.pk, exc_info=True)
        try:
            _persist_call_notification(peer, call, event)
        except Exception:
            logger.warning("Could not persist call notification for user %s", peer.pk, exc_info=True)

    transaction.on_commit(deliver)


@transaction.atomic
def answer_call(user, call: CallSession) -> CallSession:
    call = CallSession.objects.select_for_update().get(pk=call.pk)
    if call.callee_id != user.pk:
        raise PermissionDenied("Only the callee can answer.")
    if call.status != CallStatus.RINGING:
        raise ValidationError({"detail": "This call is no longer ringing."})
    call.status = CallStatus.ACTIVE
    call.answered_at = timezone.now()
    call.save(update_fields=["status", "answered_at", "updated_at"])
    bill_call_usage(call)
    call.refresh_from_db()
    if call.status == CallStatus.ACTIVE:
        notify_call(call, "accepted", actor=user)
    return call


@transaction.atomic
def reject_call(user, call: CallSession) -> CallSession:
    call = CallSession.objects.select_for_update().get(pk=call.pk)
    if user.pk not in (call.caller_id, call.callee_id):
        raise PermissionDenied("Not a participant.")
    if call.status in TERMINAL_STATUSES:
        return call
    if call.status == CallStatus.ACTIVE:
        bill_call_usage(call)
        call.refresh_from_db()
        if call.status in TERMINAL_STATUSES:
            return call
    call.status = CallStatus.REJECTED if user.pk == call.callee_id else CallStatus.ENDED
    call.ended_at = timezone.now()
    call.end_reason = "rejected" if user.pk == call.callee_id else "caller_cancelled"
    call.save(update_fields=["status", "ended_at", "end_reason", "updated_at"])
    notify_call(call, "rejected" if user.pk == call.callee_id else "ended", actor=user)
    return call


@transaction.atomic
def end_call(user, call: CallSession, reason: str = "hangup") -> CallSession:
    call = CallSession.objects.select_for_update().get(pk=call.pk)
    if user.pk not in (call.caller_id, call.callee_id):
        raise PermissionDenied("Not a participant.")
    if call.status in TERMINAL_STATUSES:
        return call
    now = timezone.now()
    if call.status == CallStatus.ACTIVE:
        bill_call_usage(call, now=now)
        call.refresh_from_db()
        if call.status in TERMINAL_STATUSES:
            return call
    call.status = CallStatus.ENDED
    call.ended_at = now
    call.end_reason = reason[:40]
    if call.answered_at:
        call.duration_seconds = max(0, int((now - call.answered_at).total_seconds()))
    call.save(update_fields=["status", "ended_at", "end_reason", "duration_seconds", "updated_at"])
    notify_call(call, "ended", actor=user)
    return call



@transaction.atomic
def bill_call_usage(call: CallSession, *, now=None) -> bool:
    """Bill free audio calls by started minute. Locking the call row and a
    unique ledger key make simultaneous participant heartbeats safe."""
    call = CallSession.objects.select_for_update().select_related("caller").get(pk=call.pk)
    if call.status != CallStatus.ACTIVE:
        return True

    now = now or timezone.now()
    if not call.answered_at or call.call_type != CallType.AUDIO:
        call.updated_at = now
        call.save(update_fields=["updated_at"])
        return True

    from apps.subscriptions.services import user_has_entitlement
    from apps.wallet import services as wallet_services

    paid_audio, _value = user_has_entitlement(call.caller, "audio_calls")
    if paid_audio:
        call.updated_at = now
        call.save(update_fields=["updated_at"])
        return True
    elapsed = max(0, (now - call.answered_at).total_seconds())
    required_minutes = max(1, ceil(elapsed / 60))
    while call.billed_minutes < required_minutes:
        minute_number = call.billed_minutes + 1
        try:
            wallet_services.spend(
                user=call.caller,
                action_key="audio_call_minute",
                reference=str(call.pk),
                idempotency_key=f"call:{call.pk}:minute:{minute_number}",
                description=f"Audio call minute {minute_number}",
            )
        except (wallet_services.InsufficientBalance, ValueError) as exc:
            call.status = CallStatus.ENDED
            call.ended_at = now
            call.duration_seconds = max(0, int(elapsed))
            call.end_reason = "insufficient_points" if isinstance(exc, wallet_services.InsufficientBalance) else "billing_unavailable"
            call.save(update_fields=[
                "status", "ended_at", "duration_seconds", "end_reason", "updated_at",
            ])
            _notify_user(call.caller, {"type": "call.ended", "call": _serialize(call)})
            _notify_user(call.callee, {"type": "call.ended", "call": _serialize(call)})
            return False
        call.billed_minutes = minute_number

    call.updated_at = now
    call.save(update_fields=["billed_minutes", "updated_at"])
    return True


def sweep_stale_calls() -> int:
    """Finalize abandoned calls. Ringing past the ring timeout becomes missed;
    active calls whose signaling heartbeat lease expired are billed through
    ``bill_call_usage`` (idempotent per minute) and then ended. Run periodically
    via ``apps.calls.tasks.sweep_stale_calls``."""
    from datetime import timedelta

    now = timezone.now()
    ringing_cutoff = now - timedelta(seconds=60)
    active_cutoff = now - timedelta(seconds=180)
    count = 0

    stale_ringing = CallSession.objects.filter(
        status__in=[CallStatus.INITIATED, CallStatus.RINGING], started_at__lt=ringing_cutoff,
    )
    for call in stale_ringing:
        call.status = CallStatus.MISSED
        call.ended_at = now
        call.end_reason = "no_answer"
        call.save(update_fields=["status", "ended_at", "end_reason", "updated_at"])
        notify_call(call, "missed", actor=call.caller)
        count += 1

    stale_active = CallSession.objects.filter(
        status=CallStatus.ACTIVE, updated_at__lt=active_cutoff,
    )
    for call in stale_active:
        bill_call_usage(call, now=now)
        call.refresh_from_db()
        if call.status != CallStatus.ACTIVE:
            count += 1
            continue
        call.status = CallStatus.ENDED
        call.ended_at = now
        call.end_reason = "signaling_timeout"
        if call.answered_at:
            call.duration_seconds = max(0, int((now - call.answered_at).total_seconds()))
        call.save(update_fields=[
            "status", "ended_at", "end_reason", "duration_seconds", "updated_at",
        ])
        notify_call(call, "ended", actor=call.caller)
        notify_call(call, "ended", actor=call.callee)
        count += 1
    return count


# Backwards-compatible alias for the previous name.
expire_stale_calls = sweep_stale_calls


def call_history(user, limit: int = 50):
    return CallSession.objects.filter(Q(caller=user) | Q(callee=user)).select_related(
        "caller__profile", "callee__profile",
    )[:limit]
