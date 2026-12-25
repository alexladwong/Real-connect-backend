"""Authentication backend that resolves users by email.

Authenticates regardless of account status so views can return a precise
account-state error instead of a generic invalid-credentials response.
Status enforcement happens in the view layer via ``user.can_authenticate``.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

User = get_user_model()


class EmailBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        email = (username or "").lower().strip()
        if not email or password is None:
            return None
        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            # Run the hasher anyway to reduce timing differences.
            User().set_password(password)
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None

    def user_can_authenticate(self, user):
        # Defer status checks to the view so suspended/deactivated accounts
        # receive a precise error rather than a generic auth failure.
        return user.deleted_at is None
