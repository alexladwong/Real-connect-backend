"""Client IP resolution honouring configured trusted proxies."""
from django.conf import settings


def get_client_ip(request) -> str | None:
    """Return the client IP, only trusting X-Forwarded-For from trusted proxies."""
    remote_addr = request.META.get("REMOTE_ADDR")
    trusted = settings.TRUSTED_PROXY_COUNT

    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff and trusted > 0:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        # The rightmost untrusted hop is the client; with N trusted proxies
        # the client IP sits N positions from the right.
        idx = max(len(parts) - trusted - 1, 0)
        return parts[idx]

    return remote_addr
