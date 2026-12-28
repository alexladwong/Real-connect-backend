"""Call serializers."""
from rest_framework import serializers

from apps.calls.models import CallSession, CallType


class CallSessionSerializer(serializers.ModelSerializer):
    peer_id = serializers.SerializerMethodField()
    peer_name = serializers.SerializerMethodField()
    direction = serializers.SerializerMethodField()

    class Meta:
        model = CallSession
        fields = (
            "id", "caller_id", "callee_id", "peer_id", "peer_name", "direction",
            "call_type", "status", "started_at", "answered_at", "ended_at",
            "duration_seconds", "end_reason", "created_at",
        )
        read_only_fields = fields

    def _peer(self, obj):
        request = self.context.get("request")
        viewer = getattr(request, "user", None) if request else None
        if viewer and viewer.pk == obj.caller_id:
            return obj.callee
        return obj.caller

    def get_peer_id(self, obj):
        peer = self._peer(obj)
        return str(peer.pk) if peer else None

    def get_peer_name(self, obj):
        peer = self._peer(obj)
        if not peer:
            return ""
        profile = getattr(peer, "profile", None)
        return (profile.headline if profile else "") or peer.email

    def get_direction(self, obj):
        request = self.context.get("request")
        viewer = getattr(request, "user", None) if request else None
        if viewer and viewer.pk == obj.caller_id:
            return "outgoing"
        return "incoming"


class CallStartSerializer(serializers.Serializer):
    """Validate call targets before querying UUID-backed user records."""

    callee_id = serializers.UUIDField(required=False)
    call_type = serializers.ChoiceField(choices=CallType.choices, required=False, default=CallType.AUDIO)

    def to_internal_value(self, data):
        # Preserve the previous API contract: a truthy callee_id takes
        # precedence, otherwise fall back to user_id; call types are
        # case-insensitive. Validate only the selected recipient.
        normalized = data.copy()
        target = normalized.get("callee_id") or normalized.get("user_id")
        if target is None:
            raise serializers.ValidationError({"callee_id": "Required."})
        normalized["callee_id"] = target
        normalized.pop("user_id", None)
        call_type = normalized.get("call_type")
        if call_type is not None:
            normalized["call_type"] = str(call_type).lower()
        return super().to_internal_value(normalized)
