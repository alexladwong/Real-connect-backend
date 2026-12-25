"""Payment API views: webhook, history, refunds."""
import logging

from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.common.pagination import api_response
from apps.common.permissions import HasRole, IsActiveAccount
from apps.payments import services
from apps.payments.models import Payment
from apps.audit.models import StaffRole
from apps.subscriptions.serializers import PaymentSerializer, RefundSerializer
from apps.common.api_view import ApiView
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers

from apps.common.schema import created, ok
from integrations.gosente import GosenteError

logger = logging.getLogger(__name__)

FINANCE_ROLES = (StaffRole.FINANCE_OFFICER, StaffRole.ADMIN, StaffRole.SUPER_ADMIN)


class StripeWebhookView(ApiView):
    """POST /api/v1/payments/webhook/ — Stripe-signed events, idempotent."""

    permission_classes = []
    authentication_classes = []

    def post(self, request):
        signature = request.headers.get("Stripe-Signature", "")
        try:
            from integrations.payments import construct_webhook_event
            event = construct_webhook_event(request.body, signature)
        except Exception as exc:
            logger.warning("Stripe webhook verification failed: %s", exc)
            return Response(status=status.HTTP_400_BAD_REQUEST)

        services.process_webhook_event(event)
        return Response(status=status.HTTP_200_OK)


class PaymentMethodsView(ApiView):
    """Public list of payment channels the app can offer at checkout."""

    permission_classes = [AllowAny]

    def get(self, request):
        gosente_enabled = bool(settings.GOSENTE_API_KEY and settings.GOSENTE_SECRET_KEY)
        stripe_enabled = bool(settings.STRIPE_SECRET_KEY and settings.STRIPE_WEBHOOK_SECRET)
        return api_response({
            "methods": [
                {
                    "id": "gosente",
                    "label": "Mobile money",
                    "description": "MTN MoMo or Airtel Money — Uganda (UGX)",
                    "currency": "UGX",
                    "enabled": gosente_enabled,
                    "unavailable_reason": None if gosente_enabled else "Mobile money payments are not configured yet.",
                },
                {
                    "id": "stripe",
                    "label": "Card",
                    "description": "Visa, Mastercard and other international cards (USD)",
                    "currency": "USD",
                    "enabled": stripe_enabled,
                    "unavailable_reason": None if stripe_enabled else "Card payments are not configured yet.",
                },
            ]
        })


class GosenteWebhookView(ApiView):
    """POST /api/v1/payments/gosente/webhook/ — GosentePay deposit callback.

    GosentePay callbacks are not signed, so the callback is only a trigger: we
    re-check the transaction through the authenticated transaction-status API
    before granting a membership.
    """

    permission_classes = []
    authentication_classes = []

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        ref = str(data.get("ref") or "")
        if not ref:
            return Response(status=status.HTTP_200_OK)
        payment = Payment.objects.filter(provider="gosente", provider_checkout_id=ref).first()
        if payment is None:
            logger.warning("GosentePay callback for unknown ref %s", ref)
            return Response(status=status.HTTP_200_OK)
        try:
            services.refresh_gosente_payment(payment)
        except Exception:
            logger.exception("GosentePay callback verification failed for ref %s", ref)
            return Response(status=status.HTTP_502_BAD_GATEWAY)
        return Response(status=status.HTTP_200_OK)


class GosenteStatusView(ApiView):
    """GET /api/v1/payments/gosente/status/<ref>/ — own deposit status.

    Polled by the checkout dialog. It re-checks GosentePay and activates the
    subscription when the deposit succeeds, so a missed callback self-heals.
    """

    permission_classes = [IsActiveAccount]

    def get(self, request, ref):
        payment = get_object_or_404(
            Payment, provider="gosente", provider_checkout_id=ref, user=request.user
        )
        try:
            payment = services.refresh_gosente_payment(payment)
        except GosenteError as exc:
            return Response(
                {"error": {"code": "gosente_unavailable", "message": str(exc)}},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return api_response({"payment": PaymentSerializer(payment).data})


class PaymentHistoryView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer("PaymentHistoryData", {"payments": PaymentSerializer(many=True)}),
            "PaymentHistoryResponse",
        )
    )
    def get(self, request):
        payments = request.user.payments.order_by("-created_at")[:100]
        return api_response({"payments": PaymentSerializer(payments, many=True).data})


class AdminPaymentListView(ApiView):
    permission_classes = [HasRole]
    required_roles = FINANCE_ROLES

    @extend_schema(
        responses=ok(
            inline_serializer(
                "AdminPaymentListData",
                {
                    "payments": inline_serializer(
                        "AdminPayment",
                        {
                            "id": serializers.UUIDField(),
                            "user": serializers.UUIDField(),
                            "user_email": serializers.EmailField(),
                            "amount_cents": serializers.IntegerField(),
                            "currency": serializers.CharField(),
                            "status": serializers.CharField(),
                            "provider": serializers.CharField(),
                            "kind": serializers.CharField(),
                            "description": serializers.CharField(),
                            "paid_at": serializers.DateTimeField(allow_null=True, required=False),
                            "created_at": serializers.DateTimeField(),
                        },
                        many=True,
                    )
                },
            ),
            "AdminPaymentListResponse",
        )
    )
    def get(self, request):
        qs = Payment.objects.select_related("user").order_by("-created_at")[:200]
        status_filter = request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        return api_response({
            "payments": [{
                "id": str(p.id),
                "user": str(p.user_id),
                "user_email": p.user.email,
                "amount_cents": p.amount_cents,
                "currency": p.currency,
                "status": p.status,
                "provider": p.provider,
                "kind": "coins" if (p.metadata_safe or {}).get("package_id") else "membership",
                "description": p.description,
                "paid_at": p.paid_at,
                "created_at": p.created_at,
            } for p in qs]
        })


class RefundCreateView(ApiView):
    serializer_class = RefundSerializer
    permission_classes = [HasRole]
    required_roles = FINANCE_ROLES

    @extend_schema(
        request=RefundSerializer,
        responses=created(
            inline_serializer(
                "RefundData",
                {
                    "refund": inline_serializer(
                        "RefundInfo",
                        {
                            "id": serializers.UUIDField(),
                            "amount_cents": serializers.IntegerField(),
                            "status": serializers.CharField(),
                        },
                    )
                },
            ),
            "RefundResponse",
        ),
    )
    def post(self, request):
        serializer = RefundSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        payment = get_object_or_404(Payment, id=data["payment_id"])
        refund = services.request_refund(
            payment=payment,
            amount_cents=data.get("amount_cents"),
            reason=data.get("reason", ""),
            actor=request.user,
        )
        return api_response({
            "refund": {
                "id": str(refund.id),
                "amount_cents": refund.amount_cents,
                "status": refund.status,
            }
        }, status=status.HTTP_201_CREATED)
