"""Versioned API URL configuration."""
from django.urls import include, path

urlpatterns: list = [
    path("health/", include("apps.common.urls")),
    # Domain routers are registered here as apps are implemented.
    path("auth/", include("apps.accounts.urls")),
    path("accounts/", include("apps.accounts.account_urls")),
    path("profiles/", include("apps.profiles.urls")),
    path("interests/", include("apps.interests.urls")),
    path("location/", include("apps.location.urls")),
    path("discovery/", include("apps.discovery.urls")),
    path("likes/", include("apps.matchmaking.like_urls")),
    path("passes/", include("apps.matchmaking.pass_urls")),
    path("matches/", include("apps.matchmaking.match_urls")),
    path("conversations/", include("apps.messaging.urls")),
    path("messages/", include("apps.messaging.message_urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("verification/", include("apps.verification.urls")),
    path("safety/", include("apps.safety.urls")),
    path("moderation/", include("apps.moderation.urls")),
    path("subscriptions/", include("apps.subscriptions.urls")),
    path("payments/", include("apps.payments.urls")),
    path("wallet/", include("apps.wallet.urls")),
    path("calls/", include("apps.calls.urls")),
    path("ai/", include("apps.ai.urls")),
    path("admin-api/", include("apps.audit.urls")),
]
