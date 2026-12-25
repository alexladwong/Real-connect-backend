"""Verification serializers."""
from rest_framework import serializers

from apps.verification.models import VerificationRequest, VerificationType


class VerificationRequestSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = VerificationRequest
        fields = (
            "id", "user_email", "type", "status", "provider", "provider_session_url",
            "rejection_reason", "reviewed_at", "created_at",
        )
        read_only_fields = fields


class VerificationCreateSerializer(serializers.Serializer):
    type = serializers.ChoiceField(
        choices=[VerificationType.IDENTITY, VerificationType.LIVENESS, VerificationType.MANUAL]
    )


class WebhookSerializer(serializers.Serializer):
    provider = serializers.CharField(max_length=40)
    event_id = serializers.CharField(max_length=120)
    event_type = serializers.CharField(max_length=80)
    payload = serializers.DictField()
