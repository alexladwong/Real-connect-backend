"""WebSocket URL routing."""
from django.urls import path

from apps.calls import consumers as call_consumers
from apps.messaging import consumers

websocket_urlpatterns = [
    path("ws/conversations/<uuid:conversation_id>/", consumers.ConversationConsumer.as_asgi()),
    path("ws/calls/lobby/", call_consumers.CallLobbyConsumer.as_asgi()),
    path("ws/calls/<uuid:call_id>/", call_consumers.CallConsumer.as_asgi()),
]
