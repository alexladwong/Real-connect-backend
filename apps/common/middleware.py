"""Request ID middleware for tracing."""
import uuid

import http.cookies
from django.middleware.csrf import CsrfViewMiddleware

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
