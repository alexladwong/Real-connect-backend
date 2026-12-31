"""Request ID middleware for tracing."""
import uuid

import http.cookies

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
