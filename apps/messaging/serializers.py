"""Messaging serializers."""
from rest_framework import serializers

from apps.messaging.models import (
    Conversation,
    Message,
    MessageAttachment,
    MessageStatus,
)
from apps.profiles.serializers import PublicProfileSerializer


def _other_member_data(conversation, user):
    other = (
        conversation.members.filter(is_active=True)
        .exclude(user=user)
        .select_related("user__profile")
        .first()
    )
    if not other:
        return None
    profile = getattr(other.user, "profile", None)
    data = PublicProfileSerializer(profile, context={}).data if profile else {"id": str(other.user_id)}
    data["user_id"] = str(other.user_id)
    return data


class ConversationSerializer(serializers.ModelSerializer):
    other_user = serializers.SerializerMethodField()
    unread_count = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = ("id", "type", "title", "other_user", "unread_count", "last_message_at", "created_at", "match_id")
        read_only_fields = fields

    def get_match_id(self, obj):
        return str(obj.match_id) if obj.match_id else None

    def get_other_user(self, obj):
        request = self.context.get("request")
        return _other_member_data(obj, request.user) if request else None

    def get_unread_count(self, obj):
        from apps.messaging.services import unread_count
        request = self.context.get("request")
        if not request:
            return 0
        return unread_count(request.user, obj)


class MessageAttachmentSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = MessageAttachment
        fields = ("id", "url", "filename", "content_type", "size_bytes")
        read_only_fields = fields

    def get_url(self, obj):
        request = self.context.get("request")
        if request and obj.file:
            return request.build_absolute_uri(obj.file.url)
        return None


class MessageSerializer(serializers.ModelSerializer):
    sender = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    attachments = MessageAttachmentSerializer(many=True, read_only=True)
    reactions = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = ("id", "conversation", "sender", "body", "status", "attachments", "reactions", "edited_at", "created_at")
        read_only_fields = fields

    def get_status(self, obj):
        # Read receipts are a paid feature for the message sender. Keep the
        # underlying receipt state for billing/audit, but do not expose READ
        # to a sender whose plan does not include read receipts.
        request = self.context.get("request")
        viewer = getattr(request, "user", None)
        if obj.status == MessageStatus.READ:
            # Fail closed for internal serialization without a request context,
            # and for recipients viewing someone else's sent message. A read
            # receipt is visible only to its sender when that sender is entitled.
            if (
                not viewer
                or not getattr(viewer, "is_authenticated", False)
                or viewer.pk != obj.sender_id
            ):
                return MessageStatus.DELIVERED
            from apps.messaging.services import can_view_read_receipts

            if not can_view_read_receipts(viewer):
                return MessageStatus.DELIVERED
        return obj.status

    def get_sender(self, obj):
        data = PublicProfileSerializer(
            getattr(obj.sender, "profile", None), context=self.context
        ).data if getattr(obj.sender, "profile", None) else {"id": ""}
        data["user_id"] = str(obj.sender_id)
        return data

    def get_reactions(self, obj):
        return list(obj.reactions.values_list("emoji", flat=True).distinct())


class MessageCreateSerializer(serializers.Serializer):
    body = serializers.CharField(max_length=4000, required=False, allow_blank=True, default="")
    idempotency_key = serializers.CharField(max_length=100, required=False, allow_blank=False)
    attachment = serializers.FileField(required=False)


class ConversationCreateSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()


class ReactionSerializer(serializers.Serializer):
    emoji = serializers.CharField(min_length=1, max_length=16)


class MarkReadSerializer(serializers.Serializer):
    pass
