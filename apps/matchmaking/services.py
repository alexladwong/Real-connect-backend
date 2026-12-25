"""Matchmaking business logic: likes, passes, matches."""
import logging

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts.models import AccountStatus, User
from apps.matchmaking.models import Match, MatchStatus, Swipe, SwipeAction
from apps.safety.models import Block

logger = logging.getLogger(__name__)


class MatchmakingError(ValidationError):
    pass


def _validate_target(user, target_id) -> User:
    try:
        target = User.objects.select_related("profile").get(id=target_id)
    except User.DoesNotExist:
        raise MatchmakingError({"user_id": "User not found."})
    if target.id == user.id:
        raise MatchmakingError({"user_id": "Cannot swipe on yourself."})
    if target.status != AccountStatus.ACTIVE or target.deleted_at is not None:
        raise MatchmakingError({"user_id": "This user is not available."})
    if Block.objects.filter(blocker=user, blocked=target).exists() or Block.objects.filter(
        blocker=target, blocked=user
    ).exists():
        raise MatchmakingError({"user_id": "This action is not available."})
    return target


@transaction.atomic
def swipe(user, target_id: str, action: str) -> dict:
    """Record a like or pass. Returns {"match": Match|None, "swipe": Swipe}."""
    if action not in SwipeAction.values:
        raise MatchmakingError({"action": "Invalid action."})
    target = _validate_target(user, target_id)

    existing = Swipe.objects.filter(from_user=user, to_user=target).first()
    if existing:
        if existing.action == action:
            return {"match": None, "swipe": existing, "duplicate": True}
        # Switching pass→like is allowed; like→pass removes interest
        existing.action = action
        existing.save(update_fields=["action", "updated_at"])
    else:
        existing = Swipe.objects.create(from_user=user, to_user=target, action=action)

    match = None
    if action == SwipeAction.LIKE:
        reciprocal = Swipe.objects.filter(
            from_user=target, to_user=user, action=SwipeAction.LIKE
        ).first()
        if reciprocal:
            match = _create_match(user, target)

    return {"match": match, "swipe": existing}


def _create_match(user_a, user_b) -> Match:
    a_id, b_id = Match.pair_for(user_a, user_b)
    match, created = Match.objects.get_or_create(
        user_a_id=a_id,
        user_b_id=b_id,
        defaults={"status": MatchStatus.ACTIVE, "matched_at": timezone.now()},
    )
    if not created and match.status == MatchStatus.UNMATCHED:
        # Re-match after unmatch: reactivate
        match.status = MatchStatus.ACTIVE
        match.matched_at = timezone.now()
        match.unmatched_at = None
        match.unmatched_by = None
        match.save(update_fields=["status", "matched_at", "unmatched_at", "unmatched_by"])
    return match


@transaction.atomic
def unmatch(user, match_id) -> Match:
    match = Match.objects.filter(id=match_id, status=MatchStatus.ACTIVE).filter(
        models_q(user)
    ).first()
    if not match:
        raise MatchmakingError({"detail": "Match not found."})
    match.status = MatchStatus.UNMATCHED
    match.unmatched_at = timezone.now()
    match.unmatched_by = user
    match.save(update_fields=["status", "unmatched_at", "unmatched_by"])
    # Remove the initiating user's like so re-swipe is possible
    Swipe.objects.filter(
        from_user=user, to_user=match.user_b if match.user_a_id == user.id else match.user_a,
        action=SwipeAction.LIKE,
    ).delete()
    return match


def models_q(user):
    from django.db.models import Q
    return Q(user_a=user) | Q(user_b=user)


def matched_user_ids_for(user) -> set:
    """IDs of users with an active match against ``user``."""
    return {
        m.user_b_id if m.user_a_id == user.id else m.user_a_id
        for m in Match.objects.filter(status=MatchStatus.ACTIVE).filter(models_q(user))
    }


def get_matches(user):
    return (
        Match.objects.filter(status=MatchStatus.ACTIVE)
        .filter(models_q(user))
        .select_related("user_a__profile", "user_b__profile")
        .order_by("-matched_at")
    )


def other_user(match, user):
    return match.user_b if match.user_a_id == user.id else match.user_a
