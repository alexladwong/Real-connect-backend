"""Discovery query services (selectors)."""
import logging
from datetime import timedelta

from django.contrib.gis.db.models.functions import Distance
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import AccountStatus, User
from apps.location.models import LocationPreference, UserLocation
from apps.matchmaking.models import Match, Swipe
from apps.profiles.models import Profile, ProfileVisibility
from apps.safety.models import Block

logger = logging.getLogger(__name__)

RECENT_ACTIVITY_WINDOW = timedelta(days=30)

# Verification levels that count as a "verified member" for public discovery.
VERIFIED_DISCOVERY_LEVELS = ("email", "phone", "identity", "liveness")


def profile_is_verified(profile) -> bool:
    """True when the profile owner completed email or stronger verification."""
    user = profile.user
    return bool(user.email_verified_at) or profile.verification_level in VERIFIED_DISCOVERY_LEVELS


def _blocked_user_ids(user) -> set:
    return set(
        Block.objects.filter(blocker=user).values_list("blocked_id", flat=True)
    ) | set(
        Block.objects.filter(blocked=user).values_list("blocker_id", flat=True)
    )


def _swiped_user_ids(user) -> set:
    return set(
        Swipe.objects.filter(from_user=user).values_list("to_user_id", flat=True)
    )


def _matched_user_ids(user) -> set:
    matches = Match.objects.filter(status="active").filter(
        Q(user_a=user) | Q(user_b=user)
    )
    ids = set()
    for m in matches:
        ids.add(m.user_a_id if m.user_b_id == user.id else m.user_b_id)
    return ids


def _backfill_eligible_profiles() -> None:
    """Create default profile rows for legacy active, email-verified accounts.

    Registration now provisions profiles. This one-time, conflict-safe backfill
    keeps older eligible accounts discoverable without exposing pending or
    suspended accounts.
    """
    missing_ids = User.objects.filter(
        status=AccountStatus.ACTIVE,
        email_verified_at__isnull=False,
        deleted_at__isnull=True,
        profile__isnull=True,
    ).values_list("id", flat=True)
    Profile.objects.bulk_create(
        (Profile(user_id=user_id) for user_id in missing_ids),
        ignore_conflicts=True,
        batch_size=500,
    )


def base_candidate_queryset(user):
    """All users eligible to appear in discovery for `user`."""
    _backfill_eligible_profiles()
    blocked = _blocked_user_ids(user)
    swiped = _swiped_user_ids(user)
    matched = _matched_user_ids(user)
    exclude_ids = blocked | swiped | matched | {user.id}

    return (
        User.objects.filter(
            status=AccountStatus.ACTIVE,
            deleted_at__isnull=True,
            profile__is_discoverable=True,
            profile__is_incognito=False,
            profile__visibility=ProfileVisibility.PUBLIC,
        )
        .filter(
            Q(profile__verification_level__in=VERIFIED_DISCOVERY_LEVELS)
            | Q(email_verified_at__isnull=False)
        )
        .exclude(id__in=exclude_ids)
        .select_related("profile")
        .prefetch_related("profile__interests", "profile__languages")
    )


def apply_filters(qs, user, params):
    """Apply discovery filters from query params."""
    profile = getattr(user, "profile", None)
    pref = getattr(profile, "preference", None) if profile else None

    # Age bounds: caller params override stored preference. The default
    # 18–99 range is "no preference" — applying it would exclude every
    # member who hasn't set a date of birth (NULL never matches).
    age_min = params.get("age_min") or (pref.age_min if pref else None)
    age_max = params.get("age_max") or (pref.age_max if pref else None)
    if (age_min or age_max) and not (int(age_min or 18) <= 18 and int(age_max or 99) >= 99):
        today = timezone.now().date()
        # Approximate: users born before (today - age_min years) are at least age_min
        from dateutil.relativedelta import relativedelta
        if age_max:
            qs = qs.filter(date_of_birth__gt=today - relativedelta(years=int(age_max) + 1))
        if age_min:
            qs = qs.filter(date_of_birth__lte=today - relativedelta(years=int(age_min)))

    intentions = params.getlist("intentions") if hasattr(params, "getlist") else params.get("intentions")
    if intentions:
        # JSONField ``overlap`` is unreliable on this backend; ``contains`` per
        # value OR'd together gives the intended "any of these intentions" match.
        intention_q = Q()
        for intention in intentions:
            intention_q |= Q(profile__relationship_intentions__contains=[intention])
        qs = qs.filter(intention_q)

    interest_ids = params.getlist("interests") if hasattr(params, "getlist") else []
    if interest_ids:
        qs = qs.filter(profile__interests__id__in=interest_ids).distinct()

    language_codes = params.getlist("languages") if hasattr(params, "getlist") else []
    if language_codes:
        qs = qs.filter(profile__languages__code__in=language_codes).distinct()

    if params.get("verified_only") or (pref and pref.verified_only):
        qs = qs.filter(profile__verification_level__in=["email", "phone", "identity", "liveness"])

    if params.get("recently_active"):
        cutoff = timezone.now() - RECENT_ACTIVITY_WINDOW
        qs = qs.filter(profile__last_active_at__gte=cutoff)

    # Country filter
    country = params.get("country")
    if country:
        qs = qs.filter(profile__country_code=country.upper())

    return qs


def nearby_candidates(user, radius_km: int | None = None):
    """Candidates within radius of the user's effective discovery point."""
    from apps.location.services import get_effective_discovery_point

    point, _mode = get_effective_discovery_point(user)
    if point is None:
        return None

    radius = radius_km
    if radius is None:
        pref = LocationPreference.objects.filter(user=user).first()
        radius = pref.discovery_radius_km if pref else 100

    # Distance in km via PostGIS; return a User queryset ordered by distance.
    nearby_user_ids = (
        UserLocation.objects.filter(user__in=base_candidate_queryset(user))
        .annotate(distance=Distance("point", point))
        .filter(distance__lte=radius * 1000)
        .order_by("distance")
        .values_list("user_id", flat=True)
    )
    ordered = {uid: i for i, uid in enumerate(nearby_user_ids)}
    qs = User.objects.filter(id__in=ordered.keys()).select_related("profile").prefetch_related(
        "profile__interests", "profile__languages"
    )
    return sorted(qs, key=lambda u: ordered[u.id])


def global_candidates(user):
    return list(base_candidate_queryset(user).order_by("-profile__last_active_at")[:100])
