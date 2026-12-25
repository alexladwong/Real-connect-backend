"""Matchmaking serializers."""
from rest_framework import serializers

from apps.matchmaking.models import Match, Swipe
from apps.profiles.serializers import PublicProfileSerializer


class SwipeCreateSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()


class SwipeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Swipe
        fields = ("id", "to_user", "action", "created_at")
        read_only_fields = fields


class MatchSerializer(serializers.ModelSerializer):
    other_user = serializers.SerializerMethodField()
    matched_at = serializers.DateTimeField()

    class Meta:
        model = Match
        fields = ("id", "other_user", "matched_at", "status")
        read_only_fields = fields

    def get_other_user(self, obj):
        request = self.context.get("request")
        other = obj.user_b if obj.user_a_id == request.user.id else obj.user_a
        profile = getattr(other, "profile", None)
        if not profile:
            return {"id": str(other.id)}
        return PublicProfileSerializer(profile, context=self.context).data


class MatchFeedbackSerializer(serializers.Serializer):
    signal = serializers.ChoiceField(choices=["interested", "not_interested"])
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
