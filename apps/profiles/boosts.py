"""Profile boost lifecycle and eligibility services."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.profiles.models import Profile, ProfileBoost, ProfileVisibility


def _boost_cost_points() -> int:
    from apps.wallet.models import ActionCost

    cost = ActionCost.objects.filter(key="profile_boost", is_active=True).values_list(
        "cost_points", flat=True,
    ).first()
    if cost is None or cost <= 0:
        raise ValidationError({"detail": "Profile Boost coin pricing is temporarily unavailable."})
    return cost


def _boost_policy(user):
    from apps.subscriptions.models import EntitlementKey
    from apps.subscriptions.services import user_has_entitlement

    has_access, policy = user_has_entitlement(user, EntitlementKey.PROFILE_BOOST.value)
    if not has_access:
        raise ValidationError({"detail": "Profile Boost is available with the Elite membership."})
    if not isinstance(policy, dict):
        policy = {}
    try:
        duration_minutes = max(5, min(120, int(policy.get("duration_minutes", 30))))
        cooldown_hours = max(1, min(168, int(policy.get("cooldown_hours", 24))))
    except (TypeError, ValueError):
        raise ValidationError({"detail": "Profile Boost configuration is invalid."})
    return duration_minutes, cooldown_hours


def profile_boost_status(user):
    now = timezone.now()
    try:
        cost_points = _boost_cost_points()
    except ValidationError:
        cost_points = None
    from apps.wallet.services import balance_for
    wallet_balance = balance_for(user)
    can_afford = cost_points is not None and wallet_balance >= cost_points
    active = ProfileBoost.objects.filter(user=user, expires_at__gt=now).order_by('-expires_at').first()
    latest = ProfileBoost.objects.filter(user=user).order_by('-started_at').first()
    try:
        _duration, cooldown_hours = _boost_policy(user)
        profile = Profile.objects.select_related('user').filter(user=user).first()
        eligible = bool(
            profile
            and profile.is_discoverable
            and profile.visibility == ProfileVisibility.PUBLIC
        )
        if eligible:
            from apps.discovery.selectors import profile_is_verified
            eligible = profile_is_verified(profile)
    except ValidationError:
        cooldown_hours = 24
        eligible = False
    cooldown_until = latest.started_at + timedelta(hours=cooldown_hours) if latest else None
    can_activate = eligible and active is None and (cooldown_until is None or cooldown_until <= now)
    return {
        "is_active": active is not None,
        "is_eligible": eligible,
        "started_at": active.started_at if active else None,
        "expires_at": active.expires_at if active else None,
        "cooldown_until": cooldown_until,
        "can_activate": can_activate and can_afford,
        "cost_points": cost_points,
        "wallet_balance": wallet_balance,
        "can_afford": can_afford,
    }


@transaction.atomic
def activate_profile_boost(user):
    user.__class__.objects.select_for_update().only('pk').get(pk=user.pk)
    now = timezone.now()
    duration_minutes, cooldown_hours = _boost_policy(user)
    profile = Profile.objects.select_related('user').filter(user=user).first()
    if not profile or not profile.is_discoverable or profile.visibility != ProfileVisibility.PUBLIC:
        raise ValidationError({"detail": "Make your profile public and discoverable before boosting it."})
    from apps.discovery.selectors import profile_is_verified
    if not profile_is_verified(profile):
        raise ValidationError({"detail": "Verify your account before activating Profile Boost."})

    active = ProfileBoost.objects.filter(user=user, expires_at__gt=now).order_by('-expires_at').first()
    if active:
        return active
    latest = ProfileBoost.objects.filter(user=user).order_by('-started_at').first()
    if latest:
        cooldown_until = latest.started_at + timedelta(hours=cooldown_hours)
        if cooldown_until > now:
            raise ValidationError({"detail": "Your next Profile Boost is not available yet.", "available_at": cooldown_until.isoformat()})
    boost = ProfileBoost.objects.create(
        user=user,
        started_at=now,
        expires_at=now + timedelta(minutes=duration_minutes),
    )
    from apps.wallet import services as wallet_services

    try:
        charge, _cost = wallet_services.spend(
            user=user,
            action_key="profile_boost",
            reference=str(boost.pk),
            idempotency_key=f"profile_boost:{boost.pk}",
            description="Activate Profile Boost",
            metadata_safe={
                "boost_id": str(boost.pk),
                "duration_minutes": duration_minutes,
            },
        )
    except wallet_services.InsufficientBalance as exc:
        raise ValidationError({
            "code": "insufficient_points",
            "detail": "You need more coins to activate Profile Boost.",
            "balance": exc.balance,
            "required": exc.required,
        }) from exc
    except ValueError as exc:
        raise ValidationError({"detail": "Profile Boost coin pricing is temporarily unavailable."}) from exc

    if charge is None:
        raise ValidationError({"detail": "Profile Boost charge could not be confirmed. Please retry."})
    return boost