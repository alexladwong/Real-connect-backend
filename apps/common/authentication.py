"""DRF authentication classes."""
from django.middleware.csrf import CsrfViewMiddleware
from rest_framework import exceptions
from rest_framework.authentication import SessionAuthentication


class _CSRFCheck(CsrfViewMiddleware):
    """CSRF check that returns the failure reason (DRF convention)."""

    def _reject(self, request, reason):
        return reason

    def _check_referer(self, request):
        # Native app clients (React Native/Expo) authenticate with the session
        # cookie plus the X-CSRFToken double-submit header but cannot send a
        # Referer header, so Django's HTTPS referer heuristic rejects every
        # unsafe request with "Referer checking failed - no Referer." Skip the
        # heuristic only when no Referer is present at all; the double-submit
        # token comparison still runs, and requests that DO send a Referer are
        # validated exactly as before.
        if not request.META.get("HTTP_REFERER"):
            return
        return super()._check_referer(request)


class NativeClientSessionAuthentication(SessionAuthentication):
    """Session authentication tolerant of native clients without Referer."""

    def enforce_csrf(self, request):
        def dummy_get_response(request):  # pragma: no cover
            return None

        check = _CSRFCheck(dummy_get_response)
        check.process_request(request)
        reason = check.process_view(request, None, (), {})
        if reason:
            raise exceptions.PermissionDenied("CSRF Failed: %s" % reason)
