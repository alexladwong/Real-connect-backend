"""Messaging REST + WebSocket tests."""
import pytest
from channels.testing import WebsocketCommunicator
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User
from apps.matchmaking.services import _create_match
from apps.messaging.models import Conversation, ConversationMember, Message, MessageReceipt

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def make_user(email):
    return User.objects.create_user(
        email=email, password=PASSWORD, status=AccountStatus.ACTIVE,
        date_of_birth="1995-01-01",
    )


def authed(email):
    if not User.objects.filter(email=email).exists():
        make_user(email)
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json")
    assert resp.status_code == 200, resp.content
    return client


def matched_pair():
    a = make_user("ma@example.com")
    b = make_user("mb@example.com")
    _create_match(a, b)
    from apps.wallet import services as wallet_services
    for user in (a, b):
        wallet_services.credit(
            user=user, amount=500, tx_type="promotional",
            idempotency_key=f"test-welcome:{user.pk}", description="test wallet balance",
        )
    return a, b


def test_conversation_requires_match():
    make_user("na@example.com")
    b = make_user("nb@example.com")
    client = authed("na@example.com")
    resp = client.post("/api/v1/conversations/create/", {"user_id": str(b.id)}, format="json")
    assert resp.status_code == 403


def test_conversation_allowed_after_like_without_match():
    from apps.matchmaking.models import Swipe, SwipeAction

    a = make_user("la@example.com")
    b = make_user("lb@example.com")
    Swipe.objects.create(from_user=a, to_user=b, action=SwipeAction.LIKE)

    client_a = authed("la@example.com")
    resp = client_a.post("/api/v1/conversations/create/", {"user_id": str(b.id)}, format="json")
    assert resp.status_code == 201, resp.content
    conv_id = resp.json()["data"]["conversation"]["id"]
    assert Conversation.objects.get(id=conv_id).match_id is None

    # Reverse direction shares the same conversation
    client_b = authed("lb@example.com")
    resp2 = client_b.post("/api/v1/conversations/create/", {"user_id": str(a.id)}, format="json")
    assert resp2.json()["data"]["conversation"]["id"] == conv_id
    assert Conversation.objects.count() == 1


def test_conversation_allowed_when_other_user_liked_you():
    from apps.matchmaking.models import Swipe, SwipeAction

    a = make_user("ra@example.com")
    b = make_user("rb@example.com")
    Swipe.objects.create(from_user=b, to_user=a, action=SwipeAction.LIKE)

    client_a = authed("ra@example.com")
    resp = client_a.post("/api/v1/conversations/create/", {"user_id": str(b.id)}, format="json")
    assert resp.status_code == 201, resp.content


def test_conversation_create_and_message():
    a, b = matched_pair()
    client_a = authed("ma@example.com")
    client_b = authed("mb@example.com")

    resp = client_a.post("/api/v1/conversations/create/", {"user_id": str(b.id)}, format="json")
    assert resp.status_code == 201, resp.content
    conv_id = resp.json()["data"]["conversation"]["id"]

    # idempotent
    resp2 = client_b.post("/api/v1/conversations/create/", {"user_id": str(a.id)}, format="json")
    assert resp2.json()["data"]["conversation"]["id"] == conv_id

    headers = {"HTTP_IDEMPOTENCY_KEY": "message-test-hello-001"}
    resp = client_a.post(f"/api/v1/conversations/{conv_id}/messages/send/", {
        "body": "Hello!",
    }, format="json", **headers)
    assert resp.status_code == 201, resp.content
    message_id = resp.json()["data"]["message"]["id"]
    assert Message.objects.filter(body="Hello!").count() == 1

    # A network retry with the same idempotency key returns the original message
    # and does not charge a second point.
    balance_after_first_send = __import__("apps.wallet.services", fromlist=["balance_for"]).balance_for(a)
    retry = client_a.post(f"/api/v1/conversations/{conv_id}/messages/send/", {
        "body": "Hello!",
    }, format="json", **headers)
    assert retry.status_code == 201, retry.content
    assert retry.json()["data"]["message"]["id"] == message_id
    assert Message.objects.filter(body="Hello!").count() == 1
    assert __import__("apps.wallet.services", fromlist=["balance_for"]).balance_for(a) == balance_after_first_send
    assert MessageReceipt.objects.filter(user=b).exists()

    # list messages as b
    resp = client_b.get(f"/api/v1/conversations/{conv_id}/messages/")
    assert resp.status_code == 200
    msgs = resp.json()["data"]["messages"]
    assert msgs[0]["body"] == "Hello!"



def test_broadcast_failure_does_not_turn_saved_message_into_send_failure():
    from unittest.mock import patch

    from apps.messaging.services import broadcast_message

    a, b = matched_pair()
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)
    message = Message.objects.create(conversation=conv, sender=a, body="Persisted first")

    with patch("apps.messaging.services.get_channel_layer", side_effect=RuntimeError("Redis unavailable")):
        # The message is already persisted; a transient channel-layer failure
        # must be logged rather than propagated as a failed send.
        broadcast_message(message)

    assert Message.objects.filter(pk=message.pk, body="Persisted first").exists()


def test_non_member_cannot_read_messages():
    a, b = matched_pair()
    make_user("mc@example.com")
    authed("ma@example.com")
    client_c = authed("mc@example.com")
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)
    Message.objects.create(conversation=conv, sender=a, body="secret")

    resp = client_c.get(f"/api/v1/conversations/{conv.id}/messages/")
    assert resp.status_code == 404


def test_mark_read_and_unread_count():
    a, b = matched_pair()
    authed("ma@example.com")
    client_b = authed("mb@example.com")
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)
    Message.objects.create(conversation=conv, sender=a, body="hi")

    resp = client_b.post(f"/api/v1/conversations/{conv.id}/read/")
    assert resp.status_code == 200
    assert MessageReceipt.objects.get(user=b).read_at is not None


def test_delete_own_message_only():
    a, b = matched_pair()
    client_a = authed("ma@example.com")
    client_b = authed("mb@example.com")
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)
    msg = Message.objects.create(conversation=conv, sender=a, body="mine")

    resp = client_b.delete(f"/api/v1/messages/{msg.id}/")
    assert resp.status_code == 403
    resp = client_a.delete(f"/api/v1/messages/{msg.id}/")
    assert resp.status_code == 200


def test_reaction_toggle():
    a, b = matched_pair()
    client_a = authed("ma@example.com")
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)
    msg = Message.objects.create(conversation=conv, sender=b, body="yo")

    resp = client_a.post(f"/api/v1/messages/{msg.id}/reactions/", {"emoji": "👍"}, format="json")
    assert resp.status_code == 201
    resp = client_a.post(f"/api/v1/messages/{msg.id}/reactions/", {"emoji": "👍"}, format="json")
    assert resp.status_code == 200  # toggled off


@override_settings(CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}})
@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_websocket_send_and_receive():
    from asgiref.sync import sync_to_async
    from config.asgi import application
    from django.test import Client

    a, b = await sync_to_async(matched_pair)()

    @sync_to_async
    def _setup():
        conv = Conversation.objects.create(type="direct")
        ConversationMember.objects.create(conversation=conv, user=a)
        ConversationMember.objects.create(conversation=conv, user=b)
        return conv.id

    conv_id = await _setup()

    @sync_to_async
    def _session():
        client = Client()
        client.force_login(a)
        session = client.session
        session.save()
        return session.session_key

    session_key = await _session()

    communicator = WebsocketCommunicator(
        application, f"/ws/conversations/{conv_id}/",
        headers=[(b"cookie", f"sessionid={session_key}".encode()), (b"origin", b"http://localhost:3000")],
    )
    connected, _ = await communicator.connect()
    assert connected

    await communicator.send_json_to({"type": "chat.send", "body": "ws hello", "idempotency_key": "ws-hello-message-001"})
    response = await communicator.receive_json_from(timeout=30)
    assert response.get("body") == "ws hello" or "ws hello" in str(response)
    await communicator.disconnect()


@override_settings(CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}})
@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_websocket_rejects_non_member():
    from asgiref.sync import sync_to_async
    from config.asgi import application
    from django.test import Client

    a, b = await sync_to_async(matched_pair)()
    outsider = await sync_to_async(make_user)("out@example.com")

    @sync_to_async
    def _setup():
        conv = Conversation.objects.create(type="direct")
        ConversationMember.objects.create(conversation=conv, user=a)
        ConversationMember.objects.create(conversation=conv, user=b)
        return conv.id

    conv_id = await _setup()

    @sync_to_async
    def _session():
        client = Client()
        client.force_login(outsider)
        session = client.session
        session.save()
        return session.session_key

    session_key = await _session()

    communicator = WebsocketCommunicator(
        application, f"/ws/conversations/{conv_id}/",
        headers=[(b"cookie", f"sessionid={session_key}".encode()), (b"origin", b"http://localhost:3000")],
    )
    connected, code = await communicator.connect()
    assert not connected


async def _ws_connect(user, conv_id):
    """Open an authenticated conversation socket for ``user``."""
    from asgiref.sync import sync_to_async
    from config.asgi import application
    from django.test import Client

    @sync_to_async
    def _session():
        client = Client()
        client.force_login(user)
        session = client.session
        session.save()
        return session.session_key

    session_key = await _session()
    communicator = WebsocketCommunicator(
        application, f"/ws/conversations/{conv_id}/",
        headers=[(b"cookie", f"sessionid={session_key}".encode()), (b"origin", b"http://localhost:3000")],
    )
    connected, _ = await communicator.connect()
    assert connected
    return communicator


@override_settings(CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}})
@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_websocket_typing_broadcasts_to_peer_without_persistence():
    from asgiref.sync import sync_to_async
    from apps.wallet.models import WalletTransaction

    a, b = await sync_to_async(matched_pair)()

    @sync_to_async
    def _setup():
        conv = Conversation.objects.create(type="direct")
        ConversationMember.objects.create(conversation=conv, user=a)
        ConversationMember.objects.create(conversation=conv, user=b)
        return conv.id, WalletTransaction.objects.count()

    conv_id, txn_count = await _setup()

    ca = await _ws_connect(a, conv_id)
    cb = await _ws_connect(b, conv_id)

    await ca.send_json_to({"type": "chat.typing", "is_typing": True})
    event = await cb.receive_json_from(timeout=10)
    assert event["type"] == "chat.typing"
    assert event["user_id"] == str(a.id)
    assert event["is_typing"] is True

    await ca.send_json_to({"type": "chat.typing", "is_typing": False})
    event = await cb.receive_json_from(timeout=10)
    assert event["type"] == "chat.typing"
    assert event["is_typing"] is False

    @sync_to_async
    def _counts():
        return Message.objects.filter(conversation_id=conv_id).count(), WalletTransaction.objects.count()

    msg_count, after_txns = await _counts()
    assert msg_count == 0
    assert after_txns == txn_count  # typing never creates ledger entries

    await ca.disconnect()
    await cb.disconnect()


@override_settings(CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}})
@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_websocket_typing_disconnect_sends_stop():
    from asgiref.sync import sync_to_async

    a, b = await sync_to_async(matched_pair)()

    @sync_to_async
    def _setup():
        conv = Conversation.objects.create(type="direct")
        ConversationMember.objects.create(conversation=conv, user=a)
        ConversationMember.objects.create(conversation=conv, user=b)
        return conv.id

    conv_id = await _setup()

    ca = await _ws_connect(a, conv_id)
    cb = await _ws_connect(b, conv_id)

    await ca.send_json_to({"type": "chat.typing", "is_typing": True})
    await cb.receive_json_from(timeout=10)  # typing start

    await ca.disconnect()
    event = await cb.receive_json_from(timeout=10)
    assert event["type"] == "chat.typing"
    assert event["user_id"] == str(a.id)
    assert event["is_typing"] is False

    await cb.disconnect()
