"""Scheduled and retryable membership coin allowance grants."""
import logging
from datetime import date

from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=5,
)
def grant_subscription_monthly_coin_allowance(
    self, subscription_id: str, grant_month_iso: str | None = None
) -> bool:
    """Grant one subscriber's allowance with bounded automatic retries.

    The ledger key is user + calendar month, so duplicate queue deliveries and
    retries are safe. Subscription status and period are revalidated at run time.
    """
    from apps.subscriptions.models import Subscription, SubscriptionStatus
    from apps.subscriptions.services import _grant_membership_coins

    subscription = (
        Subscription.objects.select_related("user", "plan")
        .filter(pk=subscription_id)
        .first()
    )
    if subscription is None:
        return False
    if subscription.status not in (SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING):
        return False
    if not subscription.current_period_end or subscription.current_period_end <= timezone.now():
        return False
    if subscription.plan.tier not in ("premium", "elite"):
        return False

    grant_month = date.fromisoformat(grant_month_iso) if grant_month_iso else timezone.localdate()
    _grant_membership_coins(subscription, grant_month=grant_month)
    return True


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=5,
)
def grant_monthly_membership_coin_allowances(self) -> int:
    """Queue one retryable grant per currently entitled Premium/Elite member.

    If the sweep is delivered more than once, per-user/month ledger
    idempotency prevents duplicate credits. Each member's temporary failure
    retries independently and cannot block the rest of the subscriber batch.
    """
    from apps.subscriptions.models import Subscription, SubscriptionStatus

    grant_month = timezone.localdate()
    subscriptions = (
        Subscription.objects.filter(
            status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING],
            current_period_end__gt=timezone.now(),
            plan__tier__in=["premium", "elite"],
        )
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    queued = 0
    for subscription_id in subscriptions.iterator():
        grant_subscription_monthly_coin_allowance.apply_async(
            args=[str(subscription_id), grant_month.isoformat()],
        )
        queued += 1
    logger.info(
        "Queued monthly membership coin allowances for %s subscriptions (%s)",
        queued,
        grant_month.isoformat(),
    )
    return queued
