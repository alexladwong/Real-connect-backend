"""Wallet, points ledger, packages and economy configuration."""
from django.conf import settings
from django.db import models

from apps.common.models import TimeStampedModel


class Wallet(TimeStampedModel):
    """Per-user spendable point balance. Balance is mutated only inside
    ``transaction.atomic`` blocks in ``apps.wallet.services``."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wallet"
    )
    balance = models.PositiveIntegerField(default=0)

    class Meta:
        indexes = [models.Index(fields=["balance"])]


class TransactionType(models.TextChoices):
    WELCOME_GRANT = "welcome_grant", "Welcome grant"
    PURCHASE = "purchase", "Coin purchase"
    SPEND = "spend", "Points spent"
    REVERSAL = "reversal", "Reversal / refund"
    CLAWBACK = "clawback", "Purchase clawback"
    ADMIN_ADJUSTMENT = "admin_adjustment", "Admin adjustment"
    PROMOTIONAL = "promotional", "Promotional grant"


class TransactionStatus(models.TextChoices):
    COMPLETED = "completed", "Completed"
    PENDING = "pending", "Pending"
    FAILED = "failed", "Failed"
    REVERSED = "reversed", "Reversed"


class WalletTransaction(TimeStampedModel):
    """Immutable ledger entry. ``idempotency_key`` is unique — retries and
    webhook replays cannot double-credit or double-spend."""

    wallet = models.ForeignKey(Wallet, on_delete=models.PROTECT, related_name="transactions")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wallet_transactions"
    )
    tx_type = models.CharField(max_length=30, choices=TransactionType.choices)
    # Signed delta: positive = credit, negative = debit.
    amount = models.IntegerField()
    balance_after = models.PositiveIntegerField()
    reference = models.CharField(max_length=120, blank=True, db_index=True)
    description = models.CharField(max_length=240, blank=True)
    status = models.CharField(
        max_length=20, choices=TransactionStatus.choices, default=TransactionStatus.COMPLETED
    )
    idempotency_key = models.CharField(max_length=160, unique=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="wallet_actions",
    )
    metadata_safe = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["tx_type", "status"]),
        ]


class PointPackage(TimeStampedModel):
    """Purchasable coin package. Prices are admin-configurable per currency."""

    name = models.CharField(max_length=80)
    description = models.TextField(blank=True)
    coins = models.PositiveIntegerField()
    price_ugx = models.PositiveIntegerField(null=True, blank=True)
    price_usd_cents = models.PositiveIntegerField(null=True, blank=True)
    bonus_coins = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "coins"]

    @property
    def total_coins(self) -> int:
        return self.coins + self.bonus_coins


class ActionCost(TimeStampedModel):
    """Configurable point cost for a chargeable action."""

    key = models.CharField(max_length=60, unique=True)
    label = models.CharField(max_length=120)
    cost_points = models.PositiveIntegerField()
    is_active = models.BooleanField(default=True)
    description = models.CharField(max_length=240, blank=True)

    class Meta:
        ordering = ["key"]


class WalletConfig(TimeStampedModel):
    """Singleton economy configuration."""

    singleton_key = models.CharField(max_length=20, unique=True, default="default")
    welcome_points = models.PositiveIntegerField(
        default=50,
        help_text="Coins granted once a member's profile reaches the completion threshold.",
    )
    low_balance_threshold = models.PositiveIntegerField(default=50)
    profile_reward_min_completion = models.PositiveIntegerField(
        default=80,
        help_text="Profile completion percent required to earn the coin reward.",
    )
    call_min_coins = models.PositiveIntegerField(
        default=50,
        help_text="Minimum coin balance that unlocks audio calls without a paid membership.",
    )

    class Meta:
        verbose_name = "Wallet configuration"

    @classmethod
    def get(cls) -> "WalletConfig":
        obj, _ = cls.objects.get_or_create(singleton_key="default")
        return obj
