"""Like/Pass/Match API views."""
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response

from apps.common.pagination import api_response
from apps.common.permissions import IsActiveAccount
from apps.matchmaking import services
from apps.matchmaking.models import Match, MatchFeedback, MatchStatus, Swipe, SwipeAction
from apps.profiles.serializers import PublicProfileSerializer
from apps.common.api_view import ApiView
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers

from apps.common.schema import created, ok
from apps.matchmaking.serializers import (
    MatchFeedbackSerializer,
    MatchSerializer,
    SwipeCreateSerializer,
)


class _SwipeBase(ApiView):
    serializer_class = SwipeCreateSerializer
    permission_classes = [IsActiveAccount]
    action_value = None

    @extend_schema(
        request=SwipeCreateSerializer,
        responses=created(
            inline_serializer(
                "SwipeResultData",
                {
                    "duplicate": serializers.BooleanField(),
                    "match": MatchSerializer(required=False),
                },
            ),
            "SwipeResponse",
        ),
    )
    def post(self, request):
        serializer = SwipeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.swipe(
            request.user,
            str(serializer.validated_data["user_id"]),
            self.action_value,
        )
        payload = {"duplicate": result.get("duplicate", False)}
        if self.action_value == "like" and not payload["duplicate"]:
            from apps.notifications.services import notify_like
            notify_like(result["swipe"].to_user, request.user)
        match = result.get("match")
        if match:
            payload["match"] = MatchSerializer(match, context={"request": request}).data
            # Notify both parties (queued)
            from apps.notifications.services import notify_match
            notify_match(match)
        return api_response(payload, status=status.HTTP_201_CREATED)


class LikeView(_SwipeBase):
    action_value = "like"

    @extend_schema(
        responses=ok(
            inline_serializer(
                "LikeListData",
                {
                    "likes": inline_serializer(
                        "SentLike",
                        {
                            "user_id": serializers.UUIDField(),
                            "liked_at": serializers.DateTimeField(),
                            "matched": serializers.BooleanField(),
                            "profile": PublicProfileSerializer(),
                        },
                        many=True,
                    )
                },
            ),
            "LikeListResponse",
        )
    )
    def get(self, request):
        swipes = (
            Swipe.objects.filter(from_user=request.user, action=SwipeAction.LIKE)
            .select_related("to_user__profile")
            .prefetch_related(
                "to_user__profile__photos",
                "to_user__profile__interests",
                "to_user__profile__languages",
            )
            .order_by("-created_at")
        )
        matches = Match.objects.filter(status=MatchStatus.ACTIVE).filter(
            services.models_q(request.user)
        )
        matched_ids = {
            m.user_b_id if m.user_a_id == request.user.id else m.user_a_id
            for m in matches
        }
        likes = []
        for swipe_ in swipes:
            profile = getattr(swipe_.to_user, "profile", None)
            if profile is None:
                continue
            likes.append(
                {
                    "user_id": swipe_.to_user_id,
                    "liked_at": swipe_.created_at,
                    "matched": swipe_.to_user_id in matched_ids,
                    "profile": PublicProfileSerializer(
                        profile,
                        context={
                            "request": request,
                            "matched_ids": matched_ids,
                            "liked_ids": {s.to_user_id for s in swipes},
                        },
                    ).data,
                }
            )
        return api_response({"likes": likes})


class PassView(_SwipeBase):
    action_value = "pass"


class MatchListView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer("MatchListData", {"matches": MatchSerializer(many=True)}),
            "MatchListResponse",
        )
    )
    def get(self, request):
        matches = services.get_matches(request.user)
        return api_response({
            "matches": MatchSerializer(matches, many=True, context={"request": request}).data
        })


class MatchDetailView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(inline_serializer("MatchData", {"match": MatchSerializer()}), "MatchResponse"))
    def get(self, request, match_id):
        match = get_object_or_404(
            Match.objects.filter(status=MatchStatus.ACTIVE),
            id=match_id,
        )
        if request.user.id not in (match.user_a_id, match.user_b_id):
            return Response(
                {"error": {"code": "not_found", "message": "Match not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        return api_response({"match": MatchSerializer(match, context={"request": request}).data})


class UnmatchView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(inline_serializer("MatchData", {"match": MatchSerializer()}), "UnmatchResponse"))
    def post(self, request, match_id):
        match = services.unmatch(request.user, match_id)
        return api_response({"match": MatchSerializer(match, context={"request": request}).data})


class MatchFeedbackView(ApiView):
    serializer_class = MatchFeedbackSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=MatchFeedbackSerializer,
        responses=created(
            inline_serializer("FeedbackData", {"feedback": inline_serializer("Feedback", {"signal": serializers.CharField()})}),
            "MatchFeedbackResponse",
        ),
    )
    def post(self, request, match_id):
        match = get_object_or_404(Match, id=match_id, status=MatchStatus.ACTIVE)
        if request.user.id not in (match.user_a_id, match.user_b_id):
            return Response(
                {"error": {"code": "not_found", "message": "Match not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = MatchFeedbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fb, _ = MatchFeedback.objects.update_or_create(
            match=match,
            user=request.user,
            defaults={
                "signal": serializer.validated_data["signal"],
                "reason": serializer.validated_data.get("reason", ""),
            },
        )
        return api_response({"feedback": {"signal": fb.signal}}, status=status.HTTP_201_CREATED)
