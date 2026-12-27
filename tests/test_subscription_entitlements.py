"""Regression coverage for authoritative subscription entitlement resolution.

These tests are added with the implementation but are intentionally not run
until the planned APK integration/backend deployment verification stage.
"""
from datetime import timedelta

from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.accounts.models import AccountStatus, User
from apps.profiles.models import Profile, ProfilePreference
from apps.profiles.serializers import ProfilePreferenceSerializer
from apps.messaging.models import MessageStatus
from apps.messaging.serializers import MessageSerializer
from apps.location.models import LocationPreference
from apps.location.serializers import LocationPreferenceSerializer
from apps.subscriptions import services
from apps.subscriptions.models import (
    EntitlementKey,
    MembershipPlan,
    PlanEntitlement,
)

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def make_user(email):
    return User.objects.create_user(
        email=email,
        password=PASSWORD,
        status=AccountStatus.ACTIVE,
        date_of_birth="1995-01-01",
    )


def test_default_plan_seeding_grants_audio_calls_to_paid_tiers():
    PlanEntitlement.objects.filter(
        plan__tier__in=("premium", "elite"),
        key=EntitlementKey.AUDIO_CALLS,
    ).delete()

    services.seed_default_plans()

    granted_tiers = set(
        PlanEntitlement.objects.filter(
            plan__tier__in=("premium", "elite"),
            key=EntitlementKey.AUDIO_CALLS,
        ).values_list("plan__tier", flat=True)
    )
    assert granted_tiers == {"premium", "elite"}


def test_resolver_uses_active_paid_plan_and_fails_closed_for_missing_keys():
    user = make_user("entitlements-premium@example.com")
    premium = MembershipPlan.objects.get(tier="premium")
    PlanEntitlement.objects.update_or_create(
        plan=premium,
        key=EntitlementKey.AUDIO_CALLS,
        defaults={"value": {}},
    )
    services.activate_subscription(user=user, plan=premium, provider="test")

    resolved = services.resolve_entitlements(user)

    assert resolved[EntitlementKey.AUDIO_CALLS] == (True, {})
    # A feature absent from the selected plan must not be implicitly granted.
    assert resolved[EntitlementKey.TRAVEL_DISCOVERY] == (False, None)


def test_expired_subscription_falls_back_to_free_plan_entitlements():
    user = make_user("entitlements-expired@example.com")
    premium = MembershipPlan.objects.get(tier="premium")
    PlanEntitlement.objects.update_or_create(
        plan=premium,
        key=EntitlementKey.AUDIO_CALLS,
        defaults={"value": {}},
    )
    now = timezone.now()
    services.activate_subscription(
        user=user,
        plan=premium,
        provider="test",
        period_start=now - timedelta(days=60),
        period_end=now - timedelta(days=30),
    )

    resolved = services.resolve_entitlements(user)

    assert resolved[EntitlementKey.AUDIO_CALLS] == (False, None)
    assert services.user_tier(user) == "free"


def test_free_user_cannot_enable_travel_mode_through_profile_preferences():
    user = make_user("entitlements-travel-free@example.com")
    profile = Profile.objects.create(user=user)
    preference = ProfilePreference.objects.create(profile=profile)

    serializer = ProfilePreferenceSerializer(
        preference,
        data={"travel_mode_enabled": True},
        partial=True,
        context={"request": SimpleNamespace(user=user)},
    )

    assert not serializer.is_valid()
    assert "travel_mode_enabled" in serializer.errors


def test_provider_subscription_activation_is_idempotent():
    user = make_user("entitlements-webhook-idempotency@example.com")
    premium = MembershipPlan.objects.get(tier="premium")

    first = services.activate_subscription(
        user=user,
        plan=premium,
        provider="stripe",
        provider_subscription_id="sub_realconnect_idempotency",
    )
    second = services.activate_subscription(
        user=user,
        plan=premium,
        provider="stripe",
        provider_subscription_id="sub_realconnect_idempotency",
    )

    assert first.pk == second.pk
    assert user.subscriptions.filter(
        provider="stripe",
        provider_subscription_id="sub_realconnect_idempotency",
    ).count() == 1


def test_video_call_access_uses_explicit_plan_entitlement():
    from apps.calls.models import CallType
    from apps.calls.services import has_call_entitlement

    services.seed_default_plans()
    premium_user = make_user("entitlements-video-premium@example.com")
    free_user = make_user("entitlements-video-free@example.com")
    premium = MembershipPlan.objects.get(tier="premium")
    services.activate_subscription(
        user=premium_user,
        plan=premium,
        provider="test",
    )

    assert has_call_entitlement(premium_user, CallType.VIDEO)
    assert not has_call_entitlement(free_user, CallType.VIDEO)


def test_read_receipt_visibility_follows_viewer_entitlement():
    services.seed_default_plans()
    free_user = make_user("entitlements-read-free@example.com")
    premium_user = make_user("entitlements-read-premium@example.com")
    premium = MembershipPlan.objects.get(tier="premium")
    services.activate_subscription(
        user=premium_user,
        plan=premium,
        provider="test",
    )
    message = SimpleNamespace(status=MessageStatus.READ, sender_id=free_user.pk)

    free_status = MessageSerializer(
        context={"request": SimpleNamespace(user=free_user)},
    ).get_status(message)
    premium_status = MessageSerializer(
        context={"request": SimpleNamespace(user=premium_user)},
    ).get_status(SimpleNamespace(status=MessageStatus.READ, sender_id=premium_user.pk))

    assert free_status == MessageStatus.DELIVERED
    assert premium_status == MessageStatus.READ


def test_advanced_discovery_distance_caps_follow_plan_values():
    services.seed_default_plans()
    free_user = make_user("entitlements-distance-free@example.com")
    premium_user = make_user("entitlements-distance-premium@example.com")
    elite_user = make_user("entitlements-distance-elite@example.com")
    premium = MembershipPlan.objects.get(tier="premium")
    elite = MembershipPlan.objects.get(tier="elite")
    services.activate_subscription(user=premium_user, plan=premium, provider="test")
    services.activate_subscription(user=elite_user, plan=elite, provider="test")

    assert services.discovery_distance_limit_km(free_user) == 100
    assert services.discovery_distance_limit_km(premium_user) == 500
    assert services.discovery_distance_limit_km(elite_user) is None


def test_free_user_cannot_raise_nearby_radius_above_default_cap():
    user = make_user("entitlements-radius-free@example.com")
    preference = LocationPreference.objects.create(user=user)
    serializer = LocationPreferenceSerializer(
        preference,
        data={"discovery_radius_km": 250},
        partial=True,
        context={"request": SimpleNamespace(user=user)},
    )

    assert not serializer.is_valid()
    assert "discovery_radius_km" in serializer.errors
