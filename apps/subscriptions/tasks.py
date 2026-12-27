"""Scheduled membership coin allowance grants."""
import logging

from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)


@shared_task
def grant_monthly_membership_coin_allowances() -> int:
    """Grant Premium/Elite coins to all currently entitled subscribers.

    Runs monthly, while activation and payment webhooks also grant the current
    month. A shared ledger idempotency key makes the overlap safe.
    """
    from apps.subscriptions.models import Subscription, SubscriptionStatus
    from apps.subscriptions.services import _grant_membership_coins

    now = timezone.now()
    month = timezone.localdate()
    subscriptions = (
        Subscription.objects.filter(
            status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING],
            current_period_end__gt=now,
            plan__tier__in=["premium", "elite"],
        )
        .select_related("user", "plan")
        .order_by("pk")
    )
    processed = 0
    for subscription in subscriptions.iterator():
        try:
            _grant_membership_coins(subscription, grant_month=month)
            processed += 1
        except Exception:
            logger.exception(
                "Monthly coin allowance failed for subscription %s",
                subscription.pk,
            )
    return processed
