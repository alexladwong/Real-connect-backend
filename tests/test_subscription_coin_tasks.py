"""Monthly membership allowance task dispatch and retry safety."""
from datetime import date, timedelta
from unittest.mock import Mock

import pytest
from django.utils import timezone

from apps.accounts.models import AccountStatus, User
from apps.subscriptions.models import MembershipPlan, Subscription, SubscriptionStatus
from apps.subscriptions.tasks import (
    grant_monthly_membership_coin_allowances,
    grant_subscription_monthly_coin_allowance,
)
from apps.wallet.services import balance_for

pytestmark = pytest.mark.django_db


def make_subscription(tier="premium", email="monthly-grant@example.com"):
    user = User.objects.create_user(
        email=email,
        password="Str0ng!Passw0rd",
        status=AccountStatus.ACTIVE,
        date_of_birth="1995-01-01",
    )
    plan = MembershipPlan.objects.get(tier=tier)
    now = timezone.now()
    subscription = Subscription.objects.create(
        user=user,
        plan=plan,
        status=SubscriptionStatus.ACTIVE,
        current_period_start=now,
        current_period_end=now + timedelta(days=365),
        provider="test",
    )
    return user, subscription


def test_per_subscriber_monthly_task_grants_once_and_handles_upgrade():
    user, subscription = make_subscription()
    grant_month = date(2026, 12, 1)

    assert grant_subscription_monthly_coin_allowance.run(
        str(subscription.pk), grant_month.isoformat()
    ) is True
    assert balance_for(user) == 400

    # Duplicate queue delivery for the same calendar month is idempotent.
    assert grant_subscription_monthly_coin_allowance.run(
        str(subscription.pk), grant_month.isoformat()
    ) is True
    assert balance_for(user) == 400

    elite = MembershipPlan.objects.get(tier="elite")
    subscription.plan = elite
    subscription.save(update_fields=["plan", "updated_at"])
    grant_subscription_monthly_coin_allowance.run(
        str(subscription.pk), grant_month.isoformat()
    )
    assert balance_for(user) == 900


def test_monthly_sweep_queues_one_independently_retryable_task(monkeypatch):
    _user, subscription = make_subscription(email="queued-grant@example.com")
    queued = []
    apply_async = Mock(side_effect=lambda *, args: queued.append(args))
    monkeypatch.setattr(
        grant_subscription_monthly_coin_allowance,
        "apply_async",
        apply_async,
    )

    count = grant_monthly_membership_coin_allowances.run()
    assert count == 1
    assert queued == [[str(subscription.pk), timezone.localdate().isoformat()]]


def test_expired_or_canceled_subscription_is_not_granted():
    user, subscription = make_subscription(email="inactive-grant@example.com")
    subscription.status = SubscriptionStatus.CANCELED
    subscription.save(update_fields=["status", "updated_at"])

    result = grant_subscription_monthly_coin_allowance.run(
        str(subscription.pk), date(2026, 12, 1).isoformat()
    )
    assert result is False
    assert balance_for(user) == 0
