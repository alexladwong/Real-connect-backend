"""Conversation API views."""
import logging
import uuid

from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from apps.common.pagination import api_response
from apps.common.permissions import IsActiveAccount
from apps.messaging import services
from apps.messaging.models import Conversation, Message, MessageReaction
from apps.common.api_view import ApiView
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers

from apps.common.schema import created, ok
from apps.messaging.serializers import (
    ConversationCreateSerializer,
    ConversationSerializer,
    MessageCreateSerializer,
    MessageSerializer,
    ReactionSerializer,
)

logger = logging.getLogger(__name__)

ALLOWED_ATTACHMENT_TYPES = {
    "image/jpeg", "image/png", "image/webp", "image/gif",
    "application/pdf", "text/plain",
}
MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024


def _get_conversation(request, conversation_id) -> Conversation:
    conv = get_object_or_404(Conversation, id=conversation_id)
    if not services.is_member(request.user, conv):
        # 404 rather than 403 to avoid leaking conversation existence
        from django.http import Http404
        raise Http404
    return conv


class ConversationListView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer("ConversationListData", {"conversations": ConversationSerializer(many=True)}),
            "ConversationListResponse",
        )
    )
    def get(self, request):
        memberships = services.conversation_list(request.user)
        conversations = [m.conversation for m in memberships]
        return api_response({
            "conversations": ConversationSerializer(
                conversations, many=True, context={"request": request}
            ).data
        })


class ConversationCreateView(ApiView):
    serializer_class = ConversationCreateSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=ConversationCreateSerializer,
        responses=created(inline_serializer("ConversationData", {"conversation": ConversationSerializer()}), "ConversationCreateResponse"),
    )
    def post(self, request):
        serializer = ConversationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        conv, created = services.get_or_create_direct_conversation(
            request.user, serializer.validated_data["user_id"]
        )
        return api_response(
            {"conversation": ConversationSerializer(conv, context={"request": request}).data},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ConversationDetailView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(inline_serializer("ConversationData", {"conversation": ConversationSerializer()}), "ConversationResponse"))
    def get(self, request, conversation_id):
        conv = _get_conversation(request, conversation_id)
        return api_response({"conversation": ConversationSerializer(conv, context={"request": request}).data})


class MessageListView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer("MessageListData", {"messages": MessageSerializer(many=True)}),
            "MessageListResponse",
        )
    )
    def get(self, request, conversation_id):
        conv = _get_conversation(request, conversation_id)
        messages = (
            conv.messages.filter(deleted_at__isnull=True)
            .select_related("sender__profile")
            .prefetch_related("attachments", "reactions")
            .order_by("-created_at")[:100]
        )
        return api_response({
            "messages": MessageSerializer(list(reversed(messages)), many=True, context={"request": request}).data
        })


class MessageCreateView(ApiView):
    serializer_class = MessageCreateSerializer
    permission_classes = [IsActiveAccount]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    @extend_schema(
        request=MessageCreateSerializer,
        responses=created(inline_serializer("MessageData", {"message": MessageSerializer()}), "MessageCreateResponse"),
    )
    def post(self, request, conversation_id):
        conv = _get_conversation(request, conversation_id)
        serializer = MessageCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        attachment_kwargs = None
        upload = data.get("attachment")
        if upload:
            ctype = getattr(upload, "content_type", "")
            if ctype not in ALLOWED_ATTACHMENT_TYPES:
                return Response(
                    {"error": {"code": "invalid_attachment", "message": "File type not allowed."}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if upload.size > MAX_ATTACHMENT_SIZE:
                return Response(
                    {"error": {"code": "attachment_too_large", "message": "File exceeds 10 MB limit."}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            attachment_kwargs = {
                "file": upload,
                "filename": upload.name[:255],
                "content_type": ctype,
                "size_bytes": upload.size,
            }

        idempotency_key = str(
            request.headers.get("Idempotency-Key") or data.get("idempotency_key") or ""
        ).strip()
        if not idempotency_key or len(idempotency_key) > 100:
            raise ValidationError({
                "idempotency_key": "A stable 1–100 character idempotency key is required."
            })
        message = services.send_message(
            conversation=conv, sender=request.user,
            body=data.get("body", ""), attachment=attachment_kwargs,
            idempotency_key=idempotency_key,
        )
        services.broadcast_message(message)

        # Notifications are secondary to message persistence. Queue failures
        # must not make a committed, billable message look unsent to the client.
        try:
            from apps.notifications.services import notify_message
            for member in conv.members.filter(is_active=True).exclude(user=request.user):
                notify_message(member.user, request.user, conv.id, data.get("body", ""))
        except Exception:
            logger.exception(
                "Message %s was saved, but notification delivery could not be queued",
                message.pk,
            )

        from apps.wallet import services as wallet_services
        return api_response(
            {
                "message": MessageSerializer(message, context={"request": request}).data,
                "wallet_balance": wallet_services.balance_for(request.user),
            },
            status=status.HTTP_201_CREATED,
        )


class MessageDetailView(ApiView):
    permission_classes = [IsActiveAccount]

    def get_object(self, request, message_id):
        message = get_object_or_404(Message.objects.select_related("conversation", "sender__profile"), id=message_id)
        if not services.is_member(request.user, message.conversation):
            from django.http import Http404
            raise Http404
        return message

    @extend_schema(responses=ok(name="MessageDeleteResponse"))
    def delete(self, request, message_id):
        message = self.get_object(request, message_id)
        if message.sender_id != request.user.id:
            return Response(
                {"error": {"code": "forbidden", "message": "You can only delete your own messages."}},
                status=status.HTTP_403_FORBIDDEN,
            )
        from django.utils import timezone
        message.deleted_at = timezone.now()
        message.status = "deleted"
        message.save(update_fields=["deleted_at", "status"])
        return api_response(message="Message deleted.")


class MarkReadView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer("MarkReadData", {"marked_read": serializers.IntegerField()}),
            "MarkReadResponse",
        )
    )
    def post(self, request, conversation_id):
        conv = _get_conversation(request, conversation_id)
        count = services.mark_read(request.user, conv)
        return api_response({"marked_read": count})


class ReactionView(ApiView):
    serializer_class = ReactionSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=ReactionSerializer,
        responses=ok(
            inline_serializer("ReactionData", {"reacted": serializers.BooleanField()}),
            "ReactionResponse",
        ),
    )
    def post(self, request, message_id):
        message = MessageDetailView().get_object(request, message_id)
        serializer = ReactionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        emoji = serializer.validated_data["emoji"]
        reaction, created = MessageReaction.objects.get_or_create(
            message=message, user=request.user, emoji=emoji
        )
        if not created:
            reaction.delete()
            return api_response({"reacted": False})
        return api_response({"reacted": True}, status=status.HTTP_201_CREATED)
