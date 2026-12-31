"""Request ID middleware for tracing."""
import uuid

import http.cookies
from django.core.cache import cache
from django.middleware.csrf import CsrfViewMiddleware
from django.utils import timezone

# CHIPS (Cookies Having Independent Partitioned State): Python 3.12's
# http.cookies.Morsel predates the Partitioned attribute. Register it once so
# cross-site session/CSRF cookies can be stored by browsers that block
# third-party cookies entirely.
if "partitioned" not in http.cookies.Morsel._reserved:
    http.cookies.Morsel._reserved["partitioned"] = "Partitioned"
    http.cookies.Morsel._flags.add("partitioned")


class RequestIDMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        response = self.get_response(request)
        response["X-Request-ID"] = request.request_id
        return response


class PartitionedCookieMiddleware:
    """Mark cross-site cookies Partitioned so they survive third-party blocking.

    Only applies to cookies already configured SameSite=None + Secure (the
    production cross-origin contract); SameSite=Lax development cookies are
    untouched.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        for morsel in response.cookies.values():
            if (
                morsel["samesite"] == "None"
                and morsel["secure"]
                and morsel.get("partitioned") is not True
            ):
                morsel["partitioned"] = True
        return response


class LastActiveMiddleware:
    """Keep profile.last_active_at fresh for authenticated API activity.

    Throttled to one write per user per ACTIVE_TOUCH_INTERVAL via the cache
    so busy sessions don't turn every request into a DB write.
    """

    ACTIVE_TOUCH_INTERVAL = 300  # seconds

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        try:
            self._touch(request)
        except Exception:
            pass  # activity tracking must never break a request
        return response

    def _touch(self, request):
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return
        if not request.path.startswith("/api/"):
            return
        key = f"last_active_touch:{user.pk}"
        if cache.add(key, 1, timeout=self.ACTIVE_TOUCH_INTERVAL):
            from apps.profiles.models import Profile

            Profile.objects.filter(user_id=user.pk).update(last_active_at=timezone.now())


class NativeClientCsrfMiddleware(CsrfViewMiddleware):
    """CSRF middleware that tolerates native app clients.

    React Native/Expo clients authenticate with the session cookie plus the
    X-CSRFToken double-submit header but cannot send a Referer header, so
    Django's HTTPS referer heuristic rejects every unsafe API call with
    "CSRF Failed: Referer checking failed - no Referer." The double-submit
    token check still runs; we only skip the referer heuristic when the
    request carries no Referer at all. Requests that DO send a Referer are
    validated exactly as before.
    """

    def _check_referer(self, request):
        if not request.META.get("HTTP_REFERER") and request.path.startswith("/api/"):
            return
        return super()._check_referer(request)
