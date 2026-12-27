from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.common.models import TimeStampedModel


class MembershipTier(models.TextChoices):
    FREE = "free", "Free"
    PREMIUM = "premium", "Premium"
    ELITE = "elite", "Elite"


class BillingCycle(models.TextChoices):
    MONTHLY = "monthly", "Monthly"
    YEARLY = "yearly", "Yearly"


class MembershipPlan(TimeStampedModel):
    tier = models.CharField(max_length=20, choices=MembershipTier.choices, unique=True)
    name = models.CharField(max_length=80)
    description = models.TextField(blank=True)
    price_cents = models.PositiveIntegerField(default=0)
    currency = models.CharField(max_length=3, default="USD")
    billing_cycle = models.CharField(max_length=10, choices=BillingCycle.choices, default=BillingCycle.MONTHLY)
    is_active = models.BooleanField(default=True)
    stripe_price_id = models.CharField(max_length=120, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "price_cents"]


class EntitlementKey(models.TextChoices):
    ADVANCED_DISCOVERY = "advanced_discovery", "Advanced discovery filters"
    EXTRA_LIKES = "extra_likes", "Additional daily likes"
    COMPATIBILITY_INSIGHTS = "compatibility_insights", "Compatibility insights"
    TRAVEL_DISCOVERY = "travel_discovery", "Travel mode discovery"
    PROFILE_BOOST = "profile_boost", "Profile boost"
    READ_RECEIPTS = "read_receipts", "Read receipts"
    INCOGNITO = "incognito", "Incognito browsing"
    PRIORITY_SUPPORT = "priority_support", "Priority support"
    AUDIO_CALLS = "audio_calls", "Audio calling"
    VIDEO_CALLS = "video_calls", "Video calling"


class PlanEntitlement(TimeStampedModel):
    plan = models.ForeignKey(MembershipPlan, on_delete=models.CASCADE, related_name="entitlements")
    key = models.CharField(max_length=40, choices=EntitlementKey.choices)
    value = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["plan", "key"], name="unique_plan_entitlement")
        ]


class SubscriptionStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    PAST_DUE = "past_due", "Past due"
    CANCELED = "canceled", "Canceled"
    EXPIRED = "expired", "Expired"
    TRIALING = "trialing", "Trialing"


class Subscription(TimeStampedModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="subscriptions"
    )
    plan = models.ForeignKey(MembershipPlan, on_delete=models.PROTECT)
    status = models.CharField(max_length=20, choices=SubscriptionStatus.choices, default=SubscriptionStatus.ACTIVE)
    current_period_start = models.DateTimeField()
    current_period_end = models.DateTimeField()
    cancel_at_period_end = models.BooleanField(default=False)
    provider = models.CharField(max_length=40, blank=True)
    provider_subscription_id = models.CharField(max_length=120, blank=True, db_index=True)
    provider_customer_id = models.CharField(max_length=120, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "status"])]

    @property
    def is_current(self) -> bool:
        return (
            self.status in (SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING)
            and self.current_period_end > timezone.now()
        )
