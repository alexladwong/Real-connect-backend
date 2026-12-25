"""Health and readiness endpoints."""
from django.db import connection
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.urls import path
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie


@ensure_csrf_cookie
def health(request):
    # Cross-origin frontends cannot read the API-domain csrftoken cookie from
    # document.cookie. Echo the same token so our client can set X-CSRFToken.
    return JsonResponse({
        "status": "ok",
        "timestamp": timezone.now().isoformat(),
        "csrf_token": get_token(request),
    })


def readiness(_request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return JsonResponse({"status": "not_ready", "database": "unavailable"}, status=503)
    return JsonResponse({"status": "ready", "database": "ok"})


urlpatterns = [
    path("health/", health, name="health"),
    path("ready/", readiness, name="readiness"),
]
