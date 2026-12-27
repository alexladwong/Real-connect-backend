"""Subscription API views."""
from rest_framework import status
from rest_framework.response import Response

from apps.common.pagination import api_response
from apps.common.permissions import IsActiveAccount
from apps.subscriptions import services
from apps.subscriptions.models import MembershipPlan
from apps.subscriptions.serializers import (
    CheckoutSerializer,
    MembershipPlanSerializer,
    SubscriptionSerializer,
)
from apps.payments import services as payment_services
from apps.common.api_view import ApiView
from drf_spectacular.utils import extend_schema, inline_serializer

from apps.common.schema import created, ok
from rest_framework import serializers
from rest_framework.permissions import AllowAny


class PlanListView(ApiView):
    # The plan catalogue is public marketing information: the marketing
    # membership page must render for signed-out visitors too.
    permission_classes = [AllowAny]

    @extend_schema(
        responses=ok(inline_serializer("PlanListData", {"plans": MembershipPlanSerializer(many=True)}), "PlanListResponse")
    )
    def get(self, request):
        plans = MembershipPlan.objects.filter(is_active=True)
        return api_response({"plans": MembershipPlanSerializer(plans, many=True).data})


class CurrentSubscriptionView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer(
                "CurrentSubscriptionData",
                {
                    "subscription": SubscriptionSerializer(allow_null=True, required=False),
                    "tier": serializers.CharField(),
                },
            ),
            "CurrentSubscriptionResponse",
        )
    )
    def get(self, request):
        sub = services.get_active_subscription(request.user)
        return api_response({
            "subscription": SubscriptionSerializer(sub).data if sub else None,
            "tier": services.user_tier(request.user),
        })


class EntitlementsView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer(
                "EntitlementsData",
                {
                    "entitlements": serializers.DictField(
                        child=inline_serializer(
                            "EntitlementValue",
                            {
                                "enabled": serializers.BooleanField(),
                                "label": serializers.CharField(),
                                "value": serializers.JSONField(required=False),
                            },
                        )
                    )
                },
            ),
            "EntitlementsResponse",
        )
    )
    def get(self, request):
        from apps.subscriptions.models import EntitlementKey
        result = {}
        resolved = services.resolve_entitlements(request.user)
        for key in EntitlementKey.values:
            has, value = resolved.get(key, (False, None))
            result[key] = {
                "enabled": has,
                "label": EntitlementKey(key).label,
                "value": value,
            }
        return api_response({"entitlements": result})


class CheckoutView(ApiView):
    serializer_class = CheckoutSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=CheckoutSerializer,
        responses=created(
            inline_serializer(
                "CheckoutData",
                {
                    "provider": serializers.ChoiceField(choices=("stripe", "gosente")),
                    "checkout_url": serializers.URLField(allow_null=True, required=False),
                    "session_id": serializers.CharField(required=False),
                    "payment_id": serializers.CharField(required=False),
                    "ref": serializers.CharField(required=False),
                    "status": serializers.CharField(required=False),
                    "amount_ugx": serializers.IntegerField(required=False),
                    "currency": serializers.CharField(required=False),
                    "message": serializers.CharField(required=False, allow_blank=True),
                },
            ),
            "CheckoutResponse",
        ),
    )
    def post(self, request):
        serializer = CheckoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plan = MembershipPlan.objects.filter(
            id=serializer.validated_data["plan_id"], is_active=True
        ).first()
        if not plan or plan.tier == "free":
            return Response(
                {"error": {"code": "invalid_plan", "message": "Plan not available for purchase."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.validated_data
        if data.get("provider") == "gosente":
            phone = (data.get("phone") or "").strip()
            if not phone:
                return Response(
                    {"error": {"code": "phone_required", "message": "A mobile-money phone number is required."}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            payment = payment_services.create_mobile_money_checkout(request.user, plan, phone)
            return api_response(
                {
                    "provider": "gosente",
                    "status": payment.status,
                    "payment_id": str(payment.id),
                    "ref": payment.provider_checkout_id,
                    "amount_ugx": payment.amount_cents // 100,
                    "currency": payment.currency,
                    "message": (payment.metadata_safe or {}).get("gosente_message")
                    or "Approve the payment prompt on your phone.",
                },
                status=status.HTTP_201_CREATED,
            )

        session = payment_services.create_checkout(request.user, plan)
        return api_response({
            "provider": "stripe",
            "checkout_url": session.url,
            "session_id": session.id,
        }, status=status.HTTP_201_CREATED)


class CancelSubscriptionView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(inline_serializer("SubscriptionData", {"subscription": SubscriptionSerializer()}), "CancelSubscriptionResponse"))
    def post(self, request):
        sub = services.cancel_subscription(request.user)
        if not sub:
            return Response(
                {"error": {"code": "no_subscription", "message": "No active subscription."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return api_response({"subscription": SubscriptionSerializer(sub).data})
