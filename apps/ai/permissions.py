"""Access controls for paid AI features."""
from rest_framework.permissions import BasePermission

from apps.subscriptions.services import user_tier


class HasPaidAIAccess(BasePermission):
    """Allow AI endpoints only to members with an active Premium or Elite plan.

    Free members can continue using ordinary dating features, but cannot call
    AI endpoints directly or through the application UI.
    """

    message = "AI features require an active Premium or Elite subscription."

    def has_permission(self, request, view):
        return (
            bool(request.user and request.user.is_authenticated)
            and user_tier(request.user) in {"premium", "elite"}
        )
