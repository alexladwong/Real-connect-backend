"""Discovery API views."""
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.common.pagination import api_response
from apps.common.permissions import IsActiveAccount
from apps.discovery import selectors, scoring
from apps.matchmaking import services as matchmaking_services
from apps.matchmaking.models import RecommendationEvent
from apps.profiles.models import ProfileBoost
from apps.profiles.serializers import PublicProfileSerializer
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from apps.common.schema import ok
from apps.common.api_view import ApiView

User = get_user_model()

# Candidates below this compatibility score are hidden from the feed.
# NOTE: scores are weighted fractions — real profiles with partial overlap
# typically land around 0.15-0.40, so the threshold must stay low.
MIN_VISIBLE_SCORE = 0.10


def _paid_member_ids(user_ids) -> set:
    """User IDs with a currently-active paid subscription."""
    from apps.subscriptions.models import Subscription, SubscriptionStatus

    now = timezone.now()
    return set(
        Subscription.objects.filter(
            user_id__in=user_ids,
            status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING],
            current_period_end__gt=now,
        ).values_list("user_id", flat=True)
    )


class DiscoveryFeedView(ApiView):
    """GET /api/v1/discovery/feed/?mode=nearby|global&radius_km=&age_min=..."""

    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer(
                "DiscoveryFeedData",
                {
                    "results": inline_serializer(
                        "DiscoveryResult",
                        {
                            "user_id": serializers.UUIDField(),
                            "is_paid_member": serializers.BooleanField(),
                            "is_boosted": serializers.BooleanField(),
                            "profile": PublicProfileSerializer(allow_null=True),
                            "compatibility": inline_serializer(
                                "Compatibility",
                                {
                                    "score": serializers.FloatField(),
                                    "factors": serializers.DictField(child=serializers.FloatField()),
                                },
                            ),
                        },
                        many=True,
                    ),
                    "count": serializers.IntegerField(),
                    "mode": serializers.CharField(),
                },
            ),
            "DiscoveryFeedResponse",
        )
    )
    def get(self, request):
        mode = request.query_params.get("mode", "nearby")
        radius = request.query_params.get("radius_km")

        if mode == "nearby":
            from apps.location.models import LocationPreference
            from apps.subscriptions.services import discovery_distance_limit_km

            if radius:
                try:
                    radius_km = int(radius)
                except (TypeError, ValueError):
                    raise ValidationError({"radius_km": "Enter a whole number of kilometres."})
                if radius_km < 1:
                    raise ValidationError({"radius_km": "Radius must be at least 1 km."})
            else:
                preference = LocationPreference.objects.filter(user=request.user).first()
                radius_km = preference.discovery_radius_km if preference else 100

            maximum_radius = discovery_distance_limit_km(request.user)
            if maximum_radius is not None:
                radius_km = min(radius_km, maximum_radius)

            ordered_users = selectors.nearby_candidates(request.user, radius_km)
            if ordered_users is None:
                mode = "global"
                candidates = selectors.apply_filters(
                    selectors.base_candidate_queryset(request.user),
                    request.user, request.query_params,
                )[:100]
                ordered_users = list(candidates)
            else:
                # Preserve distance ordering while applying query filters.
                order = {u.id: i for i, u in enumerate(ordered_users)}
                qs = selectors.apply_filters(
                    User.objects.filter(id__in=order.keys()).select_related("profile").prefetch_related(
                        "profile__interests", "profile__languages"
                    ),
                    request.user, request.query_params,
                )
                ordered_users = sorted(qs, key=lambda u: order[u.id])[:100]
        else:
            candidates = selectors.apply_filters(
                selectors.base_candidate_queryset(request.user),
                request.user, request.query_params,
            )[:100]
            ordered_users = list(candidates)

        matched_ids = matchmaking_services.matched_user_ids_for(request.user)
        paid_ids = _paid_member_ids([u.id for u in ordered_users])
        boosted_ids = set(
            ProfileBoost.objects.filter(
                user_id__in=[u.id for u in ordered_users], expires_at__gt=timezone.now()
            ).values_list("user_id", flat=True)
        )
        # Let active boosts enter the scoring window without bypassing filters.
        ordered_users = sorted(ordered_users, key=lambda user: user.id not in boosted_ids)
        scored = []
        for user in ordered_users[:50]:
            score, factors = scoring.score_pair(request.user, user)
            if score < MIN_VISIBLE_SCORE:
                continue
            RecommendationEvent.objects.create(
                user=request.user, candidate=user, score=score, factors=factors,
            )
            profile = getattr(user, "profile", None)
            scored.append({
                "user_id": str(user.id),
                "is_paid_member": user.id in paid_ids,
                "is_boosted": user.id in boosted_ids,
                "profile": PublicProfileSerializer(
                    profile,
                    # Discovery excludes already-swiped users, so liked_by_viewer
                    # is always False here — pass an empty set to skip per-item queries.
                    context={"request": request, "matched_ids": matched_ids, "liked_ids": set()},
                ).data if profile else None,
                "compatibility": {"score": score, "factors": factors},
            })
        # Active boosts surface first, then paid membership; compatibility remains the final rank.
        scored.sort(key=lambda r: (not r["is_boosted"], not r["is_paid_member"], -r["compatibility"]["score"]))
        return api_response({"results": scored, "count": len(scored), "mode": mode})
