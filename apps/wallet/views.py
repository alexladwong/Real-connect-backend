"""Wallet API views."""

from apps.common.api_view import ApiView
from apps.common.pagination import api_response
from apps.common.permissions import IsActiveAccount
from apps.payments.models import Payment, PaymentStatus
from apps.wallet import services
from apps.wallet.models import ActionCost, PointPackage, WalletConfig
from apps.wallet.serializers import (
    ActionCostSerializer,
    PointPackageSerializer,
    WalletBalanceSerializer,
    WalletTransactionSerializer,
)
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError


class WalletBalanceView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=WalletBalanceSerializer)
    def get(self, request):
        cfg = WalletConfig.get()
        return api_response({
            "balance": services.balance_for(request.user),
            "low_balance_threshold": cfg.low_balance_threshold,
            "welcome_points": cfg.welcome_points,
        })


class WalletTransactionsView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=WalletTransactionSerializer(many=True))
    def get(self, request):
        qs = services.get_or_create_wallet(request.user).transactions.all()
        page = int(request.query_params.get("page", 1))
        page_size = min(int(request.query_params.get("page_size", 25)), 100)
        total = qs.count()
        items = qs[(page - 1) * page_size: page * page_size]
        return api_response({
            "results": WalletTransactionSerializer(items, many=True).data,
            "count": total,
            "page": page,
            "page_size": page_size,
        })


class PointPackagesView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=PointPackageSerializer(many=True))
    def get(self, request):
        qs = PointPackage.objects.filter(is_active=True)
        return api_response({"results": PointPackageSerializer(qs, many=True).data})


class ActionCostsView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ActionCostSerializer(many=True))
    def get(self, request):
        qs = ActionCost.objects.filter(is_active=True)
        return api_response({"results": ActionCostSerializer(qs, many=True).data})


class SpendView(ApiView):
    """Spend points on a configured action (e.g. profile boost)."""

    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=serializers.Serializer,  # type: ignore[arg-type]
        responses=None,
    )
    def post(self, request):
        action = str(request.data.get("action", "")).strip()
        reference = str(request.data.get("reference", ""))[:120]
        client_key = str(
            request.headers.get("Idempotency-Key") or request.data.get("idempotency_key") or ""
        ).strip()
        if not client_key or len(client_key) > 160:
            raise ValidationError({"idempotency_key": "A 1–160 character Idempotency-Key is required."})
        import hashlib
        idempotency_key = (
            f"api_spend:{request.user.pk}:{action}:"
            f"{hashlib.sha256(client_key.encode('utf-8')).hexdigest()}"
        )
        if action in {"message_send", "audio_call_minute", "profile_boost"}:
            raise ValidationError({
                "action": "This action is charged automatically when the underlying action succeeds."
            })
        try:
            tx, cost = services.spend(
                user=request.user,
                action_key=action,
                reference=reference,
                idempotency_key=idempotency_key,
            )
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)})
        except services.InsufficientBalance as exc:
            raise ValidationError({
                "detail": str(exc),
                "balance": exc.balance,
                "required": exc.required,
            })
        return api_response({
            "spent": cost,
            "balance": services.balance_for(request.user),
            "transaction": WalletTransactionSerializer(tx).data if tx else None,
        })


class PurchaseView(ApiView):
    """Start a coin purchase. Returns checkout URL (USD) or pending mobile-money
    deposit (UGX). Coins are credited only after verified payment."""

    permission_classes = [IsActiveAccount]

    def post(self, request):
        package_id = request.data.get("package_id")
        currency = (request.data.get("currency") or "").upper()
        phone = request.data.get("phone", "")
        package = PointPackage.objects.filter(id=package_id, is_active=True).first()
        if package is None:
            raise ValidationError({"package": "Package not found or inactive."})
        payment, checkout_url = services.create_points_checkout(
            request.user, package, currency, phone=phone,
        )
        payload = {
            "payment_id": str(payment.pk),
            "status": payment.status,
            "currency": payment.currency,
            "amount": payment.amount_cents,
        }
        if checkout_url:
            payload["checkout_url"] = checkout_url
        return api_response(payload, status=201)


class PurchaseStatusView(ApiView):
    """Poll a points purchase. For Gosente payments this verifies live status
    and credits the wallet on success (idempotent)."""

    permission_classes = [IsActiveAccount]

    def get(self, request, payment_id):
        payment = Payment.objects.filter(pk=payment_id, user=request.user).first()
        if payment is None:
            raise ValidationError({"payment": "Payment not found."})
        if payment.provider == "gosente" and payment.status == PaymentStatus.PENDING:
            from apps.payments.services import refresh_gosente_payment

            refresh_gosente_payment(payment)
            payment.refresh_from_db()
        services.fulfill_points_payment(payment)
        return api_response({
            "payment_id": str(payment.pk),
            "status": payment.status,
            "balance": services.balance_for(request.user),
        })
