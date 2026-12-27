"""Subscription and entitlement services."""
import logging
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.subscriptions.models import (
    EntitlementKey,
    MembershipPlan,
    PlanEntitlement,
    Subscription,
    SubscriptionStatus,
)

logger = logging.getLogger(__name__)


def seed_default_plans() -> None:
    """Idempotent default plan catalogue."""
    plans = {
        "free": dict(name="Free", price_cents=0, sort_order=0, description="Basic discovery"),
        "premium": dict(name="Premium", price_cents=999, sort_order=1, description="Advanced discovery and more likes"),
        "elite": dict(name="Elite", price_cents=1999, sort_order=2, description="All features including travel mode"),
    }
    entitlements = {
        "free": [],
        "premium": [
            (EntitlementKey.ADVANCED_DISCOVERY, {"max_distance_km": 500}),
            (EntitlementKey.EXTRA_LIKES, {"daily_likes": 50}),
            (EntitlementKey.COMPATIBILITY_INSIGHTS, {}),
            (EntitlementKey.READ_RECEIPTS, {}),
            (EntitlementKey.INCOGNITO, {}),
            (EntitlementKey.AUDIO_CALLS, {}),
            (EntitlementKey.VIDEO_CALLS, {}),
        ],
        "elite": [
            (EntitlementKey.ADVANCED_DISCOVERY, {"max_distance_km": None}),
            (EntitlementKey.EXTRA_LIKES, {"daily_likes": 200}),
            (EntitlementKey.COMPATIBILITY_INSIGHTS, {}),
            (EntitlementKey.TRAVEL_DISCOVERY, {}),
            (EntitlementKey.PROFILE_BOOST, {}),
            (EntitlementKey.READ_RECEIPTS, {}),
            (EntitlementKey.INCOGNITO, {}),
            (EntitlementKey.PRIORITY_SUPPORT, {}),
            (EntitlementKey.AUDIO_CALLS, {}),
            (EntitlementKey.VIDEO_CALLS, {}),
        ],
    }
    for tier, data in plans.items():
        plan, _ = MembershipPlan.objects.get_or_create(
            tier=tier, defaults=data,
        )
        for key, value in entitlements[tier]:
            PlanEntitlement.objects.get_or_create(plan=plan, key=key, defaults={"value": value})


def plan_price_ugx(plan) -> int:
    """Local mobile-money price in whole UGX.

    GosentePay only collects UGX. The USD plan price is converted with the
    configurable GOSENTE_UGX_PER_USD rate and rounded to the nearest UGX 500.
    Free plans stay at zero; paid plans never go below GosentePay's UGX 500
    minimum.
    """
    if plan.price_cents <= 0:
        return 0
    rate = Decimal(str(getattr(settings, "GOSENTE_UGX_PER_USD", 3800) or 0))
    if rate <= 0:
        return 0
    raw = (Decimal(plan.price_cents) / Decimal(100)) * rate
    rounded = (raw / Decimal(500)).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * Decimal(500)
    return max(500, int(rounded))


def get_active_subscription(user) -> Subscription | None:
    return (
        Subscription.objects.filter(user=user)
        .filter(status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING])
        .filter(current_period_end__gt=timezone.now())
        .select_related("plan")
        .order_by("-current_period_end")
        .first()
    )


def user_tier(user) -> str:
    sub = get_active_subscription(user)
    return sub.plan.tier if sub else "free"


def resolve_entitlements(user) -> dict[str, tuple[bool, object]]:
    """Resolve every feature entitlement from one authoritative plan snapshot.

    Active subscriptions take precedence; users without one receive only the
    explicitly configured Free-plan entitlements. Missing plan rows or missing
    entitlement rows fail closed rather than granting access implicitly.
    """
    sub = get_active_subscription(user)
    plan = sub.plan if sub else MembershipPlan.objects.filter(
        tier="free", is_active=True,
    ).first()
    if not plan:
        return {key: (False, None) for key in EntitlementKey.values}

    configured = {
        key: value
        for key, value in PlanEntitlement.objects.filter(plan=plan).values_list("key", "value")
    }
    return {
        key: (key in configured, configured.get(key))
        for key in EntitlementKey.values
    }


def user_has_entitlement(user, key: str):
    """Return (has_access, value) for an entitlement key."""
    return resolve_entitlements(user).get(key, (False, None))


def entitlement_value(user, key: str, default=None):
    has, value = user_has_entitlement(user, key)
    return value if has else default


def discovery_distance_limit_km(user, *, free_default: int = 100) -> int | None:
    """Return the maximum nearby-discovery radius allowed by the user's plan.

    Free members retain the existing 100 km default. Paid plans can override
    that cap through the ADVANCED_DISCOVERY entitlement value; None means
    the plan has no distance ceiling (Elite).
    """
    value = entitlement_value(user, EntitlementKey.ADVANCED_DISCOVERY.value)
    if value is None:
        return free_default
    if not isinstance(value, dict) or "max_distance_km" not in value:
        return free_default
    maximum = value["max_distance_km"]
    if maximum is None:
        return None
    try:
        maximum = int(maximum)
    except (TypeError, ValueError):
        return free_default
    return max(1, maximum)


@transaction.atomic
def _grant_membership_coins(subscription: Subscription, grant_month=None) -> None:
    """Grant one monthly allowance per user, not per subscription record.

    Activation and the monthly task share the same user/month ledger key.
    If a member upgrades from Premium to Elite during the same month, only
    the difference is credited once; subscription replacements cannot issue
    a second full allowance.
    """
    if not subscription.current_period_end or subscription.current_period_end <= timezone.now():
        return
    allowance = {"premium": 400, "elite": 900}.get(subscription.plan.tier, 0)
    if allowance <= 0:
        return

    # Serialize grants for this member even when an old subscription is
    # replaced by a new provider subscription during the same calendar month.
    subscription.user.__class__.objects.select_for_update().only("pk").get(
        pk=subscription.user_id,
    )

    from apps.wallet.models import TransactionType, WalletTransaction
    from apps.wallet.services import credit

    grant_month = grant_month or timezone.localdate()
    month_key = grant_month.strftime("%Y-%m")
    base_key = f"membership_allowance:{subscription.user_id}:{month_key}"
    existing_grant = WalletTransaction.objects.filter(
        user_id=subscription.user_id,
        idempotency_key=base_key,
        status="completed",
    ).first()

    if existing_grant is None:
        credit(
            user=subscription.user,
            amount=allowance,
            tx_type=TransactionType.PROMOTIONAL,
            idempotency_key=base_key,
            reference=str(subscription.pk),
            description=f"{subscription.plan.name} monthly coin allowance",
            metadata_safe={
                "subscription_id": str(subscription.pk),
                "plan_tier": subscription.plan.tier,
                "grant_month": month_key,
                "coins": allowance,
            },
        )
        return

    # A mid-month Premium -> Elite upgrade receives only the remaining
    # allowance, and only once for that user/month.
    already_granted = max(0, existing_grant.amount)
    upgrade_delta = allowance - already_granted
    if upgrade_delta <= 0:
        return
    credit(
        user=subscription.user,
        amount=upgrade_delta,
        tx_type=TransactionType.PROMOTIONAL,
        idempotency_key=f"membership_allowance_upgrade:{subscription.user_id}:{month_key}",
        reference=str(subscription.pk),
        description=f"{subscription.plan.name} monthly coin allowance upgrade",
        metadata_safe={
            "subscription_id": str(subscription.pk),
            "plan_tier": subscription.plan.tier,
            "grant_month": month_key,
            "coins": upgrade_delta,
            "upgrade_from_coins": already_granted,
        },
    )


@transaction.atomic
def activate_subscription(*, user, plan: MembershipPlan, provider: str,
                          provider_subscription_id: str = "",
                          provider_customer_id: str = "",
                          period_start=None, period_end=None) -> Subscription:
    """Create or renew a subscription and grant its period coin allowance.

    Duplicate provider events without period data retain the existing period,
    preventing retries from creating another allowance.
    """
    user.__class__.objects.select_for_update().only("pk").get(pk=user.pk)

    now = timezone.now()
    existing = None
    if provider_subscription_id:
        existing = Subscription.objects.select_for_update().filter(
            provider=provider,
            provider_subscription_id=provider_subscription_id,
        ).order_by("-created_at").first()

    if existing and existing.user_id != user.pk:
        logger.error(
            "Provider subscription %s is already linked to a different user",
            provider_subscription_id,
        )
        from rest_framework.exceptions import ValidationError

        raise ValidationError({"detail": "This payment subscription is already linked to another account."})

    if existing:
        period_start = period_start or existing.current_period_start
        period_end = period_end or existing.current_period_end
    else:
        period_start = period_start or now

    if period_end is None:
        from dateutil.relativedelta import relativedelta
        period_end = period_start + relativedelta(months=1)

    active_subscriptions = Subscription.objects.filter(
        user=user,
        status__in=[
            SubscriptionStatus.ACTIVE,
            SubscriptionStatus.TRIALING,
            SubscriptionStatus.PAST_DUE,
        ],
    )
    if existing:
        active_subscriptions = active_subscriptions.exclude(pk=existing.pk)
    active_subscriptions.update(
        status=SubscriptionStatus.CANCELED, cancel_at_period_end=False,
    )

    if existing:
        existing.plan = plan
        existing.status = SubscriptionStatus.ACTIVE
        existing.current_period_start = period_start
        existing.current_period_end = period_end
        existing.cancel_at_period_end = False
        if provider_customer_id:
            existing.provider_customer_id = provider_customer_id
        existing.save(update_fields=[
            "plan", "status", "current_period_start", "current_period_end",
            "cancel_at_period_end", "provider_customer_id", "updated_at",
        ])
        subscription = existing
    else:
        subscription = Subscription.objects.create(
            user=user,
            plan=plan,
            status=SubscriptionStatus.ACTIVE,
            current_period_start=period_start,
            current_period_end=period_end,
            provider=provider,
            provider_subscription_id=provider_subscription_id,
            provider_customer_id=provider_customer_id,
        )

    _grant_membership_coins(subscription)
    return subscription

@transaction.atomic
def cancel_subscription(user) -> Subscription | None:
    sub = get_active_subscription(user)
    if not sub:
        return None
    # Propagate to the provider first so billing actually stops; the local
    # flag alone would leave Stripe charging the customer.
    if sub.provider == "stripe" and sub.provider_subscription_id:
        from integrations.payments import PaymentNotConfigured, cancel_subscription_at_period_end
        try:
            cancel_subscription_at_period_end(sub.provider_subscription_id)
        except PaymentNotConfigured:
            pass  # locally-managed subscription (tests/dev without keys)
        except Exception:
            logger.exception("Provider cancel failed for subscription %s", sub.id)
            from rest_framework.exceptions import ValidationError
            raise ValidationError({"detail": "Could not cancel with the payment provider. Please try again."})
    sub.cancel_at_period_end = True
    sub.save(update_fields=["cancel_at_period_end"])
    return sub


def sync_subscription_from_provider(provider_subscription_id: str, *, status=None,
                                    period_end=None, cancel_at_period_end=None) -> Subscription | None:
    sub = Subscription.objects.filter(provider_subscription_id=provider_subscription_id).first()
    if not sub:
        return None
    if status:
        sub.status = status
    if period_end:
        sub.current_period_end = period_end
    if cancel_at_period_end is not None:
        sub.cancel_at_period_end = cancel_at_period_end
    sub.save()
    return sub
