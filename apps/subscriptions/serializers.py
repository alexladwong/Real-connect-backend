"""Subscription and payment serializers."""
from rest_framework import serializers

from apps.subscriptions.models import MembershipPlan, PlanEntitlement, Subscription
from apps.subscriptions.services import plan_price_ugx


class PlanEntitlementSerializer(serializers.ModelSerializer):
    label = serializers.CharField(source="get_key_display", read_only=True)

    class Meta:
        model = PlanEntitlement
        fields = ("key", "label", "value")
        read_only_fields = fields


class MembershipPlanSerializer(serializers.ModelSerializer):
    entitlements = PlanEntitlementSerializer(many=True, read_only=True)
    price_ugx = serializers.SerializerMethodField()
    coin_allowance = serializers.SerializerMethodField()
    coin_grant_cycle = serializers.SerializerMethodField()

    class Meta:
        model = MembershipPlan
        fields = ("id", "tier", "name", "description", "price_cents", "currency",
                  "price_ugx", "billing_cycle", "coin_allowance", "coin_grant_cycle",
                  "entitlements", "sort_order")
        read_only_fields = fields

    def get_price_ugx(self, obj) -> int:
        return plan_price_ugx(obj)

    def get_coin_allowance(self, obj) -> int:
        return {"free": 100, "premium": 400, "elite": 900}.get(obj.tier, 0)

    def get_coin_grant_cycle(self, obj) -> str:
        return "registration" if obj.tier == "free" else "monthly"


class SubscriptionSerializer(serializers.ModelSerializer):
    plan = MembershipPlanSerializer(read_only=True)

    class Meta:
        model = Subscription
        fields = ("id", "plan", "status", "provider", "current_period_start",
                  "current_period_end", "cancel_at_period_end", "created_at")
        read_only_fields = fields


class CheckoutSerializer(serializers.Serializer):
    plan_id = serializers.UUIDField()
    provider = serializers.ChoiceField(choices=("stripe", "gosente"), required=False, default="stripe")
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32)


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = __import__("apps.payments.models", fromlist=["Payment"]).Payment
        fields = ("id", "amount_cents", "currency", "status", "description", "paid_at", "created_at")
        read_only_fields = fields


class RefundSerializer(serializers.Serializer):
    payment_id = serializers.UUIDField()
    amount_cents = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
