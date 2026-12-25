"""Staff-facing AI administration: usage analytics, provider health, config.

Aggregate metrics only — private AI conversations and message content are
never exposed here. Config mutations are restricted to admin roles and audited.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers

from apps.ai.models import (
    AIConfig,
    AIRecommendation,
    AIUsageEvent,
    AIUsageStatus,
    DateFeedback,
    DatePlan,
)
from apps.audit.models import StaffRole
from apps.audit.views import ADMIN_ROLES, _audit
from apps.common.api_view import ApiView
from apps.common.pagination import api_response
from apps.common.permissions import HasRole
from integrations import places
from integrations.ai_provider import provider_status

logger = logging.getLogger(__name__)

AI_READ_ROLES = ADMIN_ROLES + (StaffRole.ANALYTICS_VIEWER,)


def _window_days(request, default=30, maximum=365):
    try:
        days = int(request.query_params.get("days", default))
    except (TypeError, ValueError):
        days = default
    return max(1, min(days, maximum))


class AdminAIStatsView(ApiView):
    """GET /api/v1/admin-api/ai/stats/ — aggregate AI usage & feedback metrics."""

    permission_classes = [HasRole]
    required_roles = AI_READ_ROLES

    @extend_schema(
        responses=inline_serializer(
            "AdminAIStatsResponse",
            {
                "window_days": serializers.IntegerField(),
                "usage": serializers.DictField(),
                "by_feature": serializers.ListField(),
                "by_provider": serializers.ListField(),
                "recommendations": serializers.DictField(),
                "dates": serializers.DictField(),
            },
        )
    )
    def get(self, request):
        days = _window_days(request)
        since = timezone.now() - timedelta(days=days)
        events = AIUsageEvent.objects.filter(created_at__gte=since)

        totals = events.aggregate(
            requests=Count("id"),
            errors=Count("id", filter=Q(status=AIUsageStatus.ERROR)),
            prompt_tokens=Sum("prompt_tokens"),
            completion_tokens=Sum("completion_tokens"),
            cost_usd=Sum("estimated_cost_usd"),
            avg_latency_ms=Avg("latency_ms"),
        )
        requests = totals["requests"] or 0
        errors = totals["errors"] or 0

        by_feature = list(
            events.values("feature")
            .annotate(requests=Count("id"), errors=Count("id", filter=Q(status=AIUsageStatus.ERROR)),
                       tokens=Sum("prompt_tokens") + Sum("completion_tokens"),
                       cost_usd=Sum("estimated_cost_usd"))
            .order_by("-requests")
        )
        by_provider = list(
            events.values("provider", "model")
            .annotate(requests=Count("id"), errors=Count("id", filter=Q(status=AIUsageStatus.ERROR)))
            .order_by("-requests")
        )

        rec_stats = dict(
            AIRecommendation.objects.filter(created_at__gte=since)
            .values_list("status")
            .annotate(n=Count("id"))
        )
        rec_total = sum(rec_stats.values()) or 0

        plans = DatePlan.objects.filter(created_at__gte=since)
        date_stats = dict(plans.values_list("status").annotate(n=Count("id")))
        avg_rating = DateFeedback.objects.filter(created_at__gte=since).aggregate(
            avg=Avg("rating")
        )["avg"]

        return api_response({
            "window_days": days,
            "usage": {
                "requests": requests,
                "errors": errors,
                "success_rate": round((requests - errors) / requests, 4) if requests else None,
                "prompt_tokens": totals["prompt_tokens"] or 0,
                "completion_tokens": totals["completion_tokens"] or 0,
                "estimated_cost_usd": round(totals["cost_usd"] or 0.0, 6),
                "avg_latency_ms": round(totals["avg_latency_ms"] or 0.0, 1),
            },
            "by_feature": by_feature,
            "by_provider": by_provider,
            "recommendations": {
                "total": rec_total,
                **{k: rec_stats.get(k, 0) for k in ("shown", "liked", "passed", "dismissed")},
                "positive_rate": round(
                    (rec_stats.get("liked", 0)) / rec_total, 4
                ) if rec_total else None,
            },
            "dates": {
                **{k: date_stats.get(k, 0) for k in ("proposed", "accepted", "declined", "cancelled", "confirmed")},
                "feedback_count": DateFeedback.objects.filter(created_at__gte=since).count(),
                "avg_feedback_rating": round(avg_rating, 2) if avg_rating else None,
            },
        })


class AdminAIHealthView(ApiView):
    """GET /api/v1/admin-api/ai/health/ — provider + places availability."""

    permission_classes = [HasRole]
    required_roles = AI_READ_ROLES

    def get(self, request):
        since = timezone.now() - timedelta(hours=24)
        recent = AIUsageEvent.objects.filter(created_at__gte=since)
        totals = recent.aggregate(
            requests=Count("id"),
            errors=Count("id", filter=Q(status=AIUsageStatus.ERROR)),
        )
        return api_response({
            "provider": provider_status(),
            "places": {
                "provider": places.provider_name(),
                "configured": places.is_configured(),
            },
            "last_24h": {
                "requests": totals["requests"],
                "errors": totals["errors"],
                "error_rate": round(totals["errors"] / totals["requests"], 4) if totals["requests"] else None,
            },
            "limits": {
                "ai_rate_limit_per_minute": settings.AI_RATE_LIMIT_PER_MINUTE,
                "ai_daily_message_limit": settings.AI_DAILY_MESSAGE_LIMIT,
                "ai_provider_timeout": settings.AI_PROVIDER_TIMEOUT,
            },
        })


class AdminAIConfigSerializer(serializers.Serializer):
    assistant_enabled = serializers.BooleanField(required=False)
    match_discovery_enabled = serializers.BooleanField(required=False)
    conversation_coach_enabled = serializers.BooleanField(required=False)
    companion_enabled = serializers.BooleanField(required=False)
    date_planning_enabled = serializers.BooleanField(required=False)
    daily_message_limit = serializers.IntegerField(min_value=1, max_value=10000, required=False, allow_null=True)
    max_recommendations = serializers.IntegerField(min_value=1, max_value=50, required=False, allow_null=True)


class AdminAIConfigView(ApiView):
    """GET/PATCH /api/v1/admin-api/ai/config/ — feature flags & limits."""

    permission_classes = [HasRole]
    required_roles = AI_READ_ROLES

    def get(self, request):
        config = AIConfig.get()
        return api_response({
            "config": AdminAIConfigSerializer(config).data,
            "defaults": {
                "ai_rate_limit_per_minute": settings.AI_RATE_LIMIT_PER_MINUTE,
                "ai_daily_message_limit": settings.AI_DAILY_MESSAGE_LIMIT,
            },
        })


class AdminAIConfigUpdateView(ApiView):
    permission_classes = [HasRole]
    required_roles = ADMIN_ROLES

    @extend_schema(request=AdminAIConfigSerializer)
    def patch(self, request):
        serializer = AdminAIConfigSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        config = AIConfig.get()
        changed = {}
        for key, value in serializer.validated_data.items():
            if getattr(config, key) != value:
                setattr(config, key, value)
                changed[key] = value
        if changed:
            config.save()
            _audit(request, "admin.ai_config", "ai_config", config.id, {"changed": changed})
        return api_response({"config": AdminAIConfigSerializer(config).data})
