"""Verification API views."""
import hashlib
import hmac
import logging

from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response

from apps.common.pagination import api_response
from apps.common.permissions import HasRole, IsActiveAccount
from apps.verification import services
from apps.verification.models import VerificationRequest, VerificationStatus
from apps.verification.serializers import (
    VerificationCreateSerializer,
    VerificationRequestSerializer,
)
from apps.audit.models import StaffRole
from apps.common.api_view import ApiView
from drf_spectacular.utils import extend_schema, inline_serializer

from apps.common.schema import created, ok
from rest_framework import serializers

logger = logging.getLogger(__name__)


class VerificationCreateView(ApiView):
    serializer_class = VerificationCreateSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=VerificationCreateSerializer,
        responses=created(inline_serializer("VerificationData", {"verification": VerificationRequestSerializer()}), "VerificationCreateResponse"),
    )
    def post(self, request):
        serializer = VerificationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        vreq = services.request_identity_verification(
            request.user, serializer.validated_data["type"]
        )
        return api_response(
            {"verification": VerificationRequestSerializer(vreq).data},
            status=status.HTTP_201_CREATED,
        )


class VerificationListView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer("VerificationListData", {"verifications": VerificationRequestSerializer(many=True)}),
            "VerificationListResponse",
        )
    )
    def get(self, request):
        vreqs = request.user.verifications.order_by("-created_at")
        from integrations.identity_verification import is_configured
        return api_response({
            "verifications": VerificationRequestSerializer(vreqs, many=True).data,
            "provider_ready": is_configured(),
        })


class VerificationSyncView(ApiView):
    """Refresh status from the provider for a pending verification."""

    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(inline_serializer("VerificationData", {"verification": VerificationRequestSerializer()}), "VerificationSyncResponse"))
    def post(self, request, verification_id):
        vreq = get_object_or_404(VerificationRequest, id=verification_id, user=request.user)
        if not vreq.provider_reference:
            return Response(
                {"error": {"code": "no_provider_ref", "message": "No provider session for this request."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        updated = services.sync_provider_outcome(vreq.provider_reference)
        if not updated:
            return api_response({"verification": VerificationRequestSerializer(vreq).data})
        return api_response({"verification": VerificationRequestSerializer(updated).data})


class VerificationWebhookView(ApiView):
    """Provider webhook receiver. Signature-verified; idempotent."""

    permission_classes = []  # public, verified by signature
    authentication_classes = []

    @extend_schema(
        responses=ok(
            inline_serializer("VerificationWebhookData", {"processed": serializers.BooleanField()}),
            "VerificationWebhookResponse",
        )
    )
    def post(self, request):
        signature = request.headers.get("X-Signature") or request.headers.get("X-Persona-Signature", "")
        raw_body = request.body
        if not self._verify_signature(raw_body, signature):
            logger.warning("Verification webhook signature mismatch")
            return Response(status=status.HTTP_401_UNAUTHORIZED)

        payload = request.data if isinstance(request.data, dict) else {}
        reference = (
            payload.get("data", {}).get("attributes", {}).get("id")
            or payload.get("data", {}).get("id")
            or ""
        )
        if not reference:
            return Response(status=status.HTTP_400_BAD_REQUEST)

        vreq = services.sync_provider_outcome(reference)
        return api_response({"processed": bool(vreq)})

    def _verify_signature(self, raw_body: bytes, signature: str) -> bool:
        secret = settings.IDENTITY_WEBHOOK_SECRET
        if not secret:
            # In development without a secret, accept but log loudly.
            logger.warning("IDENTITY_WEBHOOK_SECRET unset — webhook unverified")
            return settings.DEBUG
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature.removeprefix("sha256="))


class StaffVerificationQueueView(ApiView):
    permission_classes = [HasRole]
    required_roles = (StaffRole.VERIFICATION_OFFICER, StaffRole.ADMIN, StaffRole.SUPER_ADMIN, StaffRole.MODERATOR)

    @extend_schema(
        responses=ok(
            inline_serializer("VerificationQueueData", {"verifications": VerificationRequestSerializer(many=True)}),
            "VerificationQueueResponse",
        )
    )
    def get(self, request):
        vreqs = VerificationRequest.objects.filter(
            status__in=[VerificationStatus.PENDING, VerificationStatus.IN_REVIEW]
        ).select_related("user").order_by("created_at")[:100]
        return api_response({
            "verifications": VerificationRequestSerializer(vreqs, many=True).data
        })


class StaffVerificationReviewView(ApiView):
    permission_classes = [HasRole]
    required_roles = (StaffRole.VERIFICATION_OFFICER, StaffRole.ADMIN, StaffRole.SUPER_ADMIN)

    @extend_schema(
        request=inline_serializer(
            "VerificationReviewRequest",
            {
                "status": serializers.ChoiceField(choices=["approved", "rejected", "in_review"]),
                "reason": serializers.CharField(required=False, allow_blank=True),
            },
        ),
        responses=ok(inline_serializer("VerificationData", {"verification": VerificationRequestSerializer()}), "VerificationReviewResponse"),
    )
    def post(self, request, verification_id):
        vreq = get_object_or_404(VerificationRequest, id=verification_id)
        new_status = request.data.get("status")
        reason = request.data.get("reason", "")
        if new_status not in (VerificationStatus.APPROVED, VerificationStatus.REJECTED, VerificationStatus.IN_REVIEW):
            return Response(
                {"error": {"code": "invalid_status", "message": "Invalid review status."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        vreq = services.apply_outcome(
            vreq, new_status, reason=reason, actor=request.user,
        )
        return api_response({"verification": VerificationRequestSerializer(vreq).data})
