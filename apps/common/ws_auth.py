"""WebSocket authentication via short-lived signed token.

The web frontend talks to the API through a same-origin proxy, so its
session cookie is scoped to the frontend domain and is never sent to the
WebSocket origin (e.g. netlify.app -> *.run.app). The frontend fetches a
signed token from ``GET /api/v1/auth/ws-token/`` and passes it as the
``token`` query parameter on the WebSocket handshake.

This middleware runs *inside* ``AuthMiddlewareStack``: session auth gets
first chance, and the token only fills in ``scope["user"]`` when the
session did not authenticate.
"""
import logging
from urllib.parse import parse_qs

from channels.db import database_sync_to_async

from apps.accounts import services

logger = logging.getLogger(__name__)


class WsTokenAuthMiddleware:
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            query = parse_qs(scope.get("query_string", b"").decode("latin1"))
            token = (query.get("token") or [None])[0]
            if token:
                user = await database_sync_to_async(services.verify_ws_token)(token)
                current = scope.get("user")
                already_authed = bool(
                    current is not None and getattr(current, "is_authenticated", False)
                )
                if user is not None and not already_authed:
                    scope["user"] = user
        return await self.inner(scope, receive, send)
