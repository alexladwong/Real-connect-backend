"""ASGI entrypoint — serves HTTP and WebSocket (Channels) traffic."""
import os

# Production ASGI servers must not silently load development DB/cache defaults.
# Local development can explicitly override DJANGO_SETTINGS_MODULE.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

import django  # noqa: E402

django.setup()

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import OriginValidator  # noqa: E402
from django.conf import settings  # noqa: E402
from django.core.asgi import get_asgi_application  # noqa: E402

from apps.common.ws_auth import WsTokenAuthMiddleware  # noqa: E402
from config import routing  # noqa: E402

http_application = get_asgi_application()


class _NativeTolerantOriginValidator(OriginValidator):
    """Allow WS handshakes with no Origin header.

    Browsers always send Origin on WebSocket upgrades, so a missing Origin
    can only come from a non-browser client (React Native/Expo). Those
    clients still must authenticate via session cookie or signed token.
    """

    def valid_origin(self, parsed_origin):
        if parsed_origin is None:
            return True
        return super().valid_origin(parsed_origin)


def _allowed_ws_origins():
    """Explicit https origins allowed to open WebSockets.

    ALLOWED_HOSTS entries are bare hosts (the request Host), while browsers
    send a full ``Origin`` URL on the handshake — so each allowed host is
    expanded to its scheme://host form. CORS_ALLOWED_ORIGINS already
    contains the deployed frontend origin(s).
    """
    origins = {origin for origin in getattr(settings, "CORS_ALLOWED_ORIGINS", []) if origin}
    scheme = "https" if not settings.DEBUG else "http"
    for host in getattr(settings, "ALLOWED_HOSTS", []):
        if host and host != "*":
            origins.add(f"{scheme}://{host}")
    return sorted(origins)


application = ProtocolTypeRouter(
    {
        "http": http_application,
        "websocket": _NativeTolerantOriginValidator(
            AuthMiddlewareStack(
                WsTokenAuthMiddleware(URLRouter(routing.websocket_urlpatterns))
            ),
            _allowed_ws_origins(),
        )
    }
)
