"""Serializers for the AI matchmaker API."""
from __future__ import annotations

from rest_framework import serializers

from apps.ai.models import (
    AIConversation,
    AIMessage,
    AIPreference,
    AIRecommendation,
    AIUserSettings,
)


class AIConversationSerializer(serializers.ModelSerializer):
    message_count = serializers.SerializerMethodField()

    class Meta:
        model = AIConversation
        fields = ("id", "feature", "title", "message_count", "created_at", "updated_at")
        read_only_fields = fields

    def get_message_count(self, obj):
        annotated = getattr(obj, "message_count", None)
        if annotated is not None:
            return annotated
        return obj.messages.count()


class AIMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = AIMessage
        fields = (
            "id", "role", "content", "payload", "provider", "model",
            "created_at",
        )
        read_only_fields = fields


class AssistantMessageRequestSerializer(serializers.Serializer):
    content = serializers.CharField(max_length=2000)
    conversation_id = serializers.UUIDField(required=False, allow_null=True)


class BioSuggestionRequestSerializer(serializers.Serializer):
    focus = serializers.CharField(max_length=200, required=False, allow_blank=True)


class AssistantReplySerializer(serializers.Serializer):
    conversation_id = serializers.UUIDField()
    reply = serializers.CharField()
    payload = serializers.DictField()
    meta = serializers.DictField()


class MatchDiscoveryRequestSerializer(serializers.Serializer):
    query = serializers.CharField(max_length=1000)
    mode = serializers.ChoiceField(choices=["nearby", "global"], required=False)
    limit = serializers.IntegerField(min_value=1, max_value=10, required=False, default=5)


class AIRecommendationCardSerializer(serializers.ModelSerializer):
    profile = serializers.SerializerMethodField()

    class Meta:
        model = AIRecommendation
        fields = (
            "id", "candidate", "profile", "rank", "score", "factors",
            "explanation", "explanation_kind", "status", "feedback_reason",
            "created_at",
        )
        read_only_fields = fields

    def get_profile(self, obj):
        from apps.profiles.serializers import PublicProfileSerializer

        profile = getattr(obj.candidate, "profile", None)
        if not profile:
            return None
        return PublicProfileSerializer(
            profile,
            context={"request": self.context.get("request"), "matched_ids": self.context.get("matched_ids"), "liked_ids": set()},
        ).data


class CompatibilityResponseSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    score = serializers.FloatField()
    factors = serializers.DictField()
    explanation = serializers.CharField()
    explanation_kind = serializers.CharField()
    profile = serializers.DictField()


class AIPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = AIPreference
        fields = ("id", "key", "value", "source", "enabled", "created_at", "updated_at")
        read_only_fields = ("id", "source", "created_at", "updated_at")


class AISettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = AIUserSettings
        fields = ("personalization_enabled", "memory_enabled")


class AIPreferencesUpdateSerializer(serializers.Serializer):
    personalization_enabled = serializers.BooleanField(required=False)
    memory_enabled = serializers.BooleanField(required=False)
    key = serializers.SlugField(max_length=60, required=False)
    value = serializers.JSONField(required=False)
    delete_key = serializers.SlugField(max_length=60, required=False)


class AIRecommendationFeedbackSerializer(serializers.Serializer):
    recommendation_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=["liked", "passed", "dismissed"])
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)


class MatchScopedRequestSerializer(serializers.Serializer):
    match_id = serializers.UUIDField()


class MessageSuggestionsRequestSerializer(serializers.Serializer):
    match_id = serializers.UUIDField()
    context = serializers.CharField(max_length=4000, required=False, allow_blank=True)


class ConversationCoachRequestSerializer(serializers.Serializer):
    match_id = serializers.UUIDField()
    situation = serializers.CharField(max_length=2000)


class TranslateRequestSerializer(serializers.Serializer):
    match_id = serializers.UUIDField()
    text = serializers.CharField(max_length=2000)
    target_language = serializers.CharField(max_length=10)


class CompanionRequestSerializer(serializers.Serializer):
    question = serializers.CharField(max_length=2000)
    context = serializers.CharField(max_length=2000, required=False, allow_blank=True)


class DateSuggestRequestSerializer(serializers.Serializer):
    match_id = serializers.UUIDField()


class VenueSearchRequestSerializer(serializers.Serializer):
    match_id = serializers.UUIDField()
    query = serializers.CharField(max_length=120)


class DatePlanCreateSerializer(serializers.Serializer):
    match_id = serializers.UUIDField()
    title = serializers.CharField(max_length=160, required=False, allow_blank=True)
    description = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    suggestion_id = serializers.UUIDField(required=False, allow_null=True)
    venue = serializers.DictField(required=False, allow_null=True)
    location_label = serializers.CharField(max_length=160, required=False, allow_blank=True)
    scheduled_for = serializers.DateTimeField(required=False, allow_null=True)


class DateRespondSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["accept", "decline"])


class DateFeedbackSerializer(serializers.Serializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)
