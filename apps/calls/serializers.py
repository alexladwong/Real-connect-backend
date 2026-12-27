"""Call serializers."""
from rest_framework import serializers

from apps.calls.models import CallSession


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
