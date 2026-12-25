"""Shared permission classes."""
from rest_framework.permissions import BasePermission, IsAuthenticated


class IsActiveAccount(IsAuthenticated):
    """Authenticated AND account status permits API access."""

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        user = request.user
        return bool(getattr(user, "can_authenticate", True))


class IsOwnerOrReadOnly(BasePermission):
    """Object-level authorization: owner required for unsafe methods."""

    owner_field = "user"

    def has_object_permission(self, request, view, obj):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return True
        owner = getattr(obj, self.owner_field, None)
        return owner == request.user


class IsStaffUser(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_staff_user)


class HasRole(BasePermission):
    """Requires the user to hold at least one of the roles declared on the view."""

    required_roles: tuple[str, ...] = ()

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        roles = getattr(view, "required_roles", self.required_roles)
        return user.staff_roles.filter(role__in=roles, is_active=True).exists()
