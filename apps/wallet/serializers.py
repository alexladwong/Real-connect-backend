"""Wallet serializers."""
from rest_framework import serializers

from apps.wallet.models import ActionCost, PointPackage, WalletTransaction


class WalletTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = WalletTransaction
        fields = (
            "id", "tx_type", "amount", "balance_after", "reference",
            "description", "status", "created_at",
        )
        read_only_fields = fields


class PointPackageSerializer(serializers.ModelSerializer):
    total_coins = serializers.IntegerField(read_only=True)

    class Meta:
        model = PointPackage
        fields = (
            "id", "name", "description", "coins", "bonus_coins", "total_coins",
            "price_ugx", "price_usd_cents", "is_active",
        )
        read_only_fields = fields


class ActionCostSerializer(serializers.ModelSerializer):
    class Meta:
        model = ActionCost
        fields = ("key", "label", "cost_points", "description")
        read_only_fields = fields


class WalletBalanceSerializer(serializers.Serializer):
    balance = serializers.IntegerField()
    low_balance_threshold = serializers.IntegerField()
    welcome_points = serializers.IntegerField()
