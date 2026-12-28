"""AI matchmaker API views."""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db.models import Count
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.ai.models import (
    AIConversation,
    AIMessage,
    AIRecommendation,
)
from apps.ai.serializers import (
    AIConversationSerializer,
    AIMessageSerializer,
    AIPreferenceSerializer,
    AIPreferencesUpdateSerializer,
    AIRecommendationCardSerializer,
    AIRecommendationFeedbackSerializer,
    AISettingsSerializer,
    AssistantMessageRequestSerializer,
    AssistantReplySerializer,
    BioSuggestionRequestSerializer,
    CompatibilityResponseSerializer,
    CompanionRequestSerializer,
    ConversationCoachRequestSerializer,
    DateFeedbackSerializer,
    DatePlanCreateSerializer,
    DateRespondSerializer,
    DateSuggestRequestSerializer,
    MatchDiscoveryRequestSerializer,
    MatchScopedRequestSerializer,
    MessageSuggestionsRequestSerializer,
    TranslateRequestSerializer,
    VenueSearchRequestSerializer,
)
from apps.ai.services import assistant as assistant_service
from apps.ai.services import bio as bio_service
from apps.ai.services import compatibility as compatibility_service
from apps.ai.services import companion as companion_service
from apps.ai.services import conversation_coach as conversation_coach_service
from apps.ai.services import date_planner as date_planner_service
from apps.ai.services import matchmaking as matchmaking_service
from apps.ai.services import memory as memory_service
from apps.common.api_view import ApiView
from apps.common.pagination import api_response
from apps.common.permissions import IsActiveAccount
from apps.ai.permissions import HasPaidAIAccess
from apps.matchmaking import services as matchmaking_services
from apps.profiles.models import Profile
from apps.profiles.serializers import PublicProfileSerializer
from integrations.ai_provider import AIUnavailable, provider_status


def _daily_limit_response(user):
    """Return a 429 Response when the member hit the daily AI cap."""
    day_start = timezone.now() - timedelta(hours=24)
    used = AIMessage.objects.filter(
        conversation__user=user,
        role="assistant",
        created_at__gte=day_start,
    ).count()
    if used >= settings.AI_DAILY_MESSAGE_LIMIT:
        return Response(
            {
                "error": {
                    "code": "ai_daily_limit",
                    "message": "You've reached today's AI assistant limit. It resets over the next 24 hours.",
                }
            },
            status=429,
        )
    return None


class AIStatusView(ApiView):
    """Report the active AI provider and whether it is configured."""

    permission_classes = [IsActiveAccount, HasPaidAIAccess]

    @extend_schema(
        responses=inline_serializer(
            "AIStatusResponse",
            {
                "provider": serializers.CharField(allow_blank=True),
                "model": serializers.CharField(allow_blank=True),
                "ready": serializers.BooleanField(),
                "total_models": serializers.IntegerField(required=False),
                "enabled_models": serializers.ListField(
                    child=serializers.CharField(), required=False
                ),
                "error": serializers.CharField(required=False, allow_blank=True),
            },
        )
    )
    def get(self, request):
        return api_response(provider_status())


class BioSuggestionsView(ApiView):
    """Suggest three profile-bio rewrites using the member's own profile."""

    serializer_class = BioSuggestionRequestSerializer
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    @extend_schema(
        request=BioSuggestionRequestSerializer,
        responses=inline_serializer(
            "BioSuggestionsResponse",
            {
                "suggestions": serializers.ListField(child=serializers.CharField()),
                "provider": serializers.CharField(),
                "model": serializers.CharField(),
            },
        ),
    )
    def post(self, request):
        serializer = BioSuggestionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile, _ = Profile.objects.get_or_create(user=request.user)
        suggestions, provider, model = bio_service.suggest_bios(
            profile, focus=serializer.validated_data.get("focus", "")
        )
        return api_response(
            {
                "suggestions": suggestions,
                "provider": provider,
                "model": model,
            }
        )


class AssistantMessageView(ApiView):
    """POST /api/v1/ai/assistant/ — send a message to the AI Matchmaker."""

    serializer_class = AssistantMessageRequestSerializer
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    @extend_schema(
        request=AssistantMessageRequestSerializer,
        responses=AssistantReplySerializer,
    )
    def post(self, request):
        serializer = AssistantMessageRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        limited = _daily_limit_response(request.user)
        if limited:
            return limited

        conversation = None
        conversation_id = serializer.validated_data.get("conversation_id")
        if conversation_id:
            conversation = AIConversation.objects.filter(
                id=conversation_id, user=request.user
            ).first()
            if conversation is None:
                return api_response({"detail": "Conversation not found."}, status=404)

        result = assistant_service.handle_message(
            request.user, serializer.validated_data["content"], conversation
        )
        return api_response(result)


class AIConversationListView(ApiView):
    """GET /api/v1/ai/conversations/ — the member's AI threads."""

    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=inline_serializer(
            "AIConversationListResponse",
            {"results": AIConversationSerializer(many=True)},
        )
    )
    def get(self, request):
        qs = (
            AIConversation.objects.filter(user=request.user)
            .annotate(message_count=Count("messages"))
            .order_by("-updated_at")[:50]
        )
        return api_response({"results": AIConversationSerializer(qs, many=True).data})


class AIConversationDetailView(ApiView):
    """GET /api/v1/ai/conversations/{id}/ — full message history."""

    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=inline_serializer(
            "AIConversationDetailResponse",
            {
                "conversation": AIConversationSerializer(),
                "messages": AIMessageSerializer(many=True),
            },
        )
    )
    def get(self, request, conversation_id):
        conversation = AIConversation.objects.filter(
            id=conversation_id, user=request.user
        ).prefetch_related("messages").first()
        if conversation is None:
            return api_response({"detail": "Conversation not found."}, status=404)
        return api_response({
            "conversation": AIConversationSerializer(conversation).data,
            "messages": AIMessageSerializer(conversation.messages.all(), many=True).data,
        })


class AIConversationDeleteView(ApiView):
    """DELETE /api/v1/ai/conversations/{id}/ — delete a thread and its history."""

    permission_classes = [IsActiveAccount]

    def delete(self, request, conversation_id):
        deleted, _ = AIConversation.objects.filter(
            id=conversation_id, user=request.user
        ).delete()
        if not deleted:
            return api_response({"detail": "Conversation not found."}, status=404)
        return api_response({"deleted": True})


class MatchDiscoveryView(ApiView):
    """POST /api/v1/ai/match-discovery/ — describe who you want to meet."""

    serializer_class = MatchDiscoveryRequestSerializer
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    @extend_schema(
        request=MatchDiscoveryRequestSerializer,
        responses=inline_serializer(
            "MatchDiscoveryResponse",
            {
                "results": serializers.ListField(),
                "count": serializers.IntegerField(),
                "mode": serializers.CharField(),
                "applied_defaults": serializers.DictField(),
                "unmatched_interests": serializers.ListField(child=serializers.CharField()),
                "query_notes": serializers.CharField(allow_null=True),
            },
        ),
    )
    def post(self, request):
        serializer = MatchDiscoveryRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        limited = _daily_limit_response(request.user)
        if limited:
            return limited
        try:
            outcome = matchmaking_service.discover(
                request.user,
                query_text=serializer.validated_data["query"],
                mode=serializer.validated_data.get("mode"),
                limit=serializer.validated_data.get("limit"),
            )
        except AIUnavailable:
            return api_response(
                {"detail": "The AI service is not available right now."}, status=503
            )
        return api_response(outcome)


class CompatibilityView(ApiView):
    """POST /api/v1/ai/compatibility/{user_id}/ — explain a pairing."""

    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    @extend_schema(responses=CompatibilityResponseSerializer)
    def post(self, request, user_id):
        from apps.subscriptions.models import EntitlementKey
        from apps.subscriptions.services import user_has_entitlement

        has_access, _ = user_has_entitlement(
            request.user, EntitlementKey.COMPATIBILITY_INSIGHTS.value,
        )
        if not has_access:
            return api_response(
                {"detail": "Compatibility insights require an active Premium or Elite subscription."},
                status=403,
            )

        limited = _daily_limit_response(request.user)
        if limited:
            return limited
        candidate = matchmaking_service.compatible_candidate_for(request.user, user_id)
        if candidate is None:
            return api_response({"detail": "This profile is not available."}, status=404)
        result = compatibility_service.explain_pair(
            request.user, candidate, feature="compatibility", user=request.user
        )
        profile = getattr(candidate, "profile", None)
        return api_response({
            "user_id": str(candidate.id),
            "score": result["score"],
            "factors": result["factors"],
            "explanation": result["explanation"],
            "explanation_kind": result["explanation_kind"],
            "profile": PublicProfileSerializer(
                profile,
                context={
                    "request": request,
                    "matched_ids": matchmaking_services.matched_user_ids_for(request.user),
                    "liked_ids": set(),
                },
            ).data if profile else None,
        })


class AIPreferencesView(ApiView):
    """GET/PATCH/DELETE /api/v1/ai/preferences/ — AI memory & privacy controls."""

    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=inline_serializer(
            "AIPreferencesResponse",
            {
                "settings": AISettingsSerializer(),
                "preferences": AIPreferenceSerializer(many=True),
            },
        )
    )
    def get(self, request):
        settings_obj = memory_service.get_settings(request.user)
        return api_response({
            "settings": AISettingsSerializer(settings_obj).data,
            "preferences": AIPreferenceSerializer(
                memory_service.list_preferences(request.user, include_disabled=True),
                many=True,
            ).data,
        })

    @extend_schema(
        request=AIPreferencesUpdateSerializer,
        responses=AIPreferencesUpdateSerializer,
    )
    def patch(self, request):
        serializer = AIPreferencesUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        settings_fields = {
            k: data[k] for k in ("personalization_enabled", "memory_enabled") if k in data
        }
        if settings_fields:
            settings_obj = memory_service.get_settings(request.user)
            for key, value in settings_fields.items():
                setattr(settings_obj, key, value)
            settings_obj.save(update_fields=[*settings_fields.keys(), "updated_at"])

        if "delete_key" in data:
            memory_service.delete_preference(request.user, data["delete_key"] or None)
        elif "key" in data and "value" in data:
            if memory_service.count_preferences(request.user) >= memory_service.MAX_PREFERENCES:
                existing = memory_service.get_preference(request.user, data["key"])
                if existing is None:
                    return api_response(
                        {"detail": "Preference limit reached."}, status=400
                    )
            try:
                memory_service.upsert_preference(
                    request.user, data["key"], data["value"], source="user"
                )
            except ValueError as exc:
                return api_response({"detail": str(exc)}, status=400)

        settings_obj = memory_service.get_settings(request.user)
        return api_response({
            "settings": AISettingsSerializer(settings_obj).data,
            "preferences": AIPreferenceSerializer(
                memory_service.list_preferences(request.user, include_disabled=True),
                many=True,
            ).data,
        })

    def delete(self, request):
        key = request.query_params.get("key") or request.data.get("key")
        memory_service.delete_preference(request.user, key or None)
        return api_response({"deleted": True})


class AIRecommendationsView(ApiView):
    """GET /api/v1/ai/recommendations/ — past AI recommendations."""

    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=inline_serializer(
            "AIRecommendationsResponse",
            {"results": AIRecommendationCardSerializer(many=True)},
        )
    )
    def get(self, request):
        qs = (
            AIRecommendation.objects.filter(user=request.user)
            .select_related("candidate__profile", "candidate__profile__user")
            .prefetch_related("candidate__profile__interests", "candidate__profile__languages")
            .order_by("-created_at")[:100]
        )
        matched_ids = matchmaking_services.matched_user_ids_for(request.user)
        return api_response({
            "results": AIRecommendationCardSerializer(
                qs, many=True,
                context={"request": request, "matched_ids": matched_ids},
            ).data
        })


class AIRecommendationFeedbackView(ApiView):
    """POST /api/v1/ai/recommendations/feedback/ — record interest/dismissal."""

    serializer_class = AIRecommendationFeedbackSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=AIRecommendationFeedbackSerializer,
        responses=inline_serializer("AIRecommendationFeedbackResponse", {"status": serializers.CharField()}),
    )
    def post(self, request):
        serializer = AIRecommendationFeedbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        rec = AIRecommendation.objects.filter(
            id=data["recommendation_id"], user=request.user
        ).first()
        if rec is None:
            return api_response({"detail": "Recommendation not found."}, status=404)

        rec.status = data["status"]
        rec.feedback_reason = data.get("reason", "")
        rec.save(update_fields=["status", "feedback_reason", "updated_at"])
        return api_response({"status": rec.status})


# ---------------------------------------------------------------------------
# Phase 6 — conversation intelligence
# ---------------------------------------------------------------------------

class ConversationStartersView(ApiView):
    """POST /api/v1/ai/conversation-coach/starters/"""

    serializer_class = MatchScopedRequestSerializer
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    def post(self, request):
        serializer = MatchScopedRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        limited = _daily_limit_response(request.user)
        if limited:
            return limited
        try:
            result = conversation_coach_service.starters(
                request.user, serializer.validated_data["match_id"]
            )
        except AIUnavailable:
            return api_response({"detail": "The AI service is not available right now."}, status=503)
        return api_response(result)


class MessageSuggestionsView(ApiView):
    """POST /api/v1/ai/conversation-coach/suggest/"""

    serializer_class = MessageSuggestionsRequestSerializer
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    def post(self, request):
        serializer = MessageSuggestionsRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        limited = _daily_limit_response(request.user)
        if limited:
            return limited
        try:
            result = conversation_coach_service.suggest_messages(
                request.user,
                serializer.validated_data["match_id"],
                context=serializer.validated_data.get("context", ""),
            )
        except AIUnavailable:
            return api_response({"detail": "The AI service is not available right now."}, status=503)
        return api_response(result)


class ConversationCoachView(ApiView):
    """POST /api/v1/ai/conversation-coach/coach/"""

    serializer_class = ConversationCoachRequestSerializer
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    def post(self, request):
        serializer = ConversationCoachRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        limited = _daily_limit_response(request.user)
        if limited:
            return limited
        try:
            result = conversation_coach_service.coach(
                request.user,
                serializer.validated_data["match_id"],
                situation=serializer.validated_data["situation"],
            )
        except AIUnavailable:
            return api_response({"detail": "The AI service is not available right now."}, status=503)
        return api_response(result)


class TranslateMessageView(ApiView):
    """POST /api/v1/ai/conversation-coach/translate/"""

    serializer_class = TranslateRequestSerializer
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    def post(self, request):
        serializer = TranslateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        limited = _daily_limit_response(request.user)
        if limited:
            return limited
        try:
            result = conversation_coach_service.translate(
                request.user,
                serializer.validated_data["match_id"],
                text=serializer.validated_data["text"],
                target_language=serializer.validated_data["target_language"],
            )
        except AIUnavailable:
            return api_response({"detail": "The AI service is not available right now."}, status=503)
        return api_response(result)


# ---------------------------------------------------------------------------
# Phase 7 — relationship companion
# ---------------------------------------------------------------------------

class CompanionView(ApiView):
    """POST /api/v1/ai/companion/ — private relationship guidance."""

    serializer_class = CompanionRequestSerializer
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    def post(self, request):
        serializer = CompanionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        limited = _daily_limit_response(request.user)
        if limited:
            return limited
        try:
            result = companion_service.ask(
                request.user,
                question=serializer.validated_data["question"],
                context=serializer.validated_data.get("context", ""),
            )
        except AIUnavailable:
            return api_response({"detail": "The AI service is not available right now."}, status=503)
        return api_response(result)


# ---------------------------------------------------------------------------
# Phase 5 — date planning
# ---------------------------------------------------------------------------

class DateSuggestView(ApiView):
    """POST /api/v1/ai/dates/suggest/ — AI date ideas + venue search."""

    serializer_class = DateSuggestRequestSerializer
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    def post(self, request):
        serializer = DateSuggestRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        limited = _daily_limit_response(request.user)
        if limited:
            return limited
        try:
            result = date_planner_service.suggest(
                request.user, serializer.validated_data["match_id"]
            )
        except AIUnavailable:
            return api_response({"detail": "The AI service is not available right now."}, status=503)
        return api_response(result)


class DateVenueSearchView(ApiView):
    """POST /api/v1/ai/dates/venues/ — Places text search in the shared area."""

    serializer_class = VenueSearchRequestSerializer
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    def post(self, request):
        serializer = VenueSearchRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        limited = _daily_limit_response(request.user)
        if limited:
            return limited
        return api_response(
            date_planner_service.search_venues(
                request.user,
                serializer.validated_data["match_id"],
                query=serializer.validated_data["query"],
            )
        )


class DatePlanListCreateView(ApiView):
    """GET/POST /api/v1/ai/dates/ — list or propose a date."""

    permission_classes = [IsActiveAccount]

    def get(self, request):
        return api_response(
            date_planner_service.list_plans(
                request.user, match_id=request.query_params.get("match_id")
            )
        )

    def post(self, request):
        serializer = DatePlanCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        data["venue"] = data.get("venue")
        result = date_planner_service.create_plan(request.user, data.pop("match_id"), data)
        return api_response(result, status=201)


class DatePlanRespondView(ApiView):
    """POST /api/v1/ai/dates/{plan_id}/respond/ — accept or decline."""

    serializer_class = DateRespondSerializer
    permission_classes = [IsActiveAccount]

    def post(self, request, plan_id):
        serializer = DateRespondSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = date_planner_service.respond(
            request.user, plan_id, serializer.validated_data["action"]
        )
        return api_response(result)


class DatePlanConfirmView(ApiView):
    """POST /api/v1/ai/dates/{plan_id}/confirm/ — mutual confirmation."""

    permission_classes = [IsActiveAccount]

    def post(self, request, plan_id):
        result = date_planner_service.confirm(request.user, plan_id)
        return api_response(result)


class DatePlanCancelView(ApiView):
    """POST /api/v1/ai/dates/{plan_id}/cancel/"""

    permission_classes = [IsActiveAccount]

    def post(self, request, plan_id):
        result = date_planner_service.cancel(request.user, plan_id)
        return api_response(result)


class DatePlanFeedbackView(ApiView):
    """POST /api/v1/ai/dates/{plan_id}/feedback/"""

    serializer_class = DateFeedbackSerializer
    permission_classes = [IsActiveAccount]

    def post(self, request, plan_id):
        serializer = DateFeedbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = date_planner_service.add_feedback(
            request.user, plan_id,
            rating=serializer.validated_data["rating"],
            note=serializer.validated_data.get("note", ""),
        )
        return api_response(result)
