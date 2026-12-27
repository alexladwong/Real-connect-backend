"""Regression tests for the Channels consumer authentication and routing guards."""

import uuid

import pytest
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from channels.db import database_sync_to_async
from django.contrib.auth.models import AnonymousUser

from apps.accounts.models import AccountStatus, User
from config.routing import websocket_urlpatterns


class UserScopeMiddleware:
    """Inject a test user into the ASGI scope without a session backend."""

    def __init__(self, application, user):
        self.application = application
        self.user = user

    async def __call__(self, scope, receive, send):
        scope = dict(scope)
        scope["user"] = self.user
        return await self.application(scope, receive, send)


@pytest.fixture
def in_memory_channel_layer(settings):
    """Keep consumer tests isolated from a developer's Redis process."""
    settings.CHANNEL_LAYERS = {
        "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
    }
    return get_channel_layer()


def communicator_for(path, user):
    application = UserScopeMiddleware(URLRouter(websocket_urlpatterns), user)
    return WebsocketCommunicator(application, path)


@database_sync_to_async
def create_active_user(email="realtime@example.com"):
    return User.objects.create_user(
        email=email,
        password="Test-only-password-123!",
        status=AccountStatus.ACTIVE,
        date_of_birth="1995-01-01",
    )


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_call_lobby_accepts_active_authenticated_user(in_memory_channel_layer):
    user = await create_active_user()
    communicator = communicator_for("/ws/calls/lobby/", user)

    connected, _ = await communicator.connect()
    assert connected is True
    assert await communicator.receive_json_from() == {"type": "call.lobby.ready"}
    await communicator.disconnect()


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_call_lobby_rejects_anonymous_user(in_memory_channel_layer):
    communicator = communicator_for("/ws/calls/lobby/", AnonymousUser())

    connected, _ = await communicator.connect()
    assert connected is False


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_call_socket_rejects_authenticated_non_participant(in_memory_channel_layer):
    user = await create_active_user("not-a-participant@example.com")
    communicator = communicator_for(f"/ws/calls/{uuid.uuid4()}/", user)

    connected, _ = await communicator.connect()
    assert connected is False


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_conversation_socket_rejects_authenticated_non_member(in_memory_channel_layer):
    user = await create_active_user("not-a-member@example.com")
    communicator = communicator_for(f"/ws/conversations/{uuid.uuid4()}/", user)

    connected, _ = await communicator.connect()
    assert connected is False
