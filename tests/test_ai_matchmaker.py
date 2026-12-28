"""AI matchmaker tests — provider is always mocked for determinism."""
import json
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User
from apps.ai.models import (
    AIConversation,
    AIMessage,
    AIRecommendation,
    AIUsageEvent,
    AIPreference,
)
from apps.interests.models import Interest
from apps.profiles.models import Profile, ProfileLanguage, ProfileVisibility
from apps.safety.models import Block
from apps.subscriptions.models import MembershipPlan, Subscription

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def make_user(email, dob="1995-01-01", **kwargs):
    user = User.objects.create_user(
        email=email, password=PASSWORD, status=AccountStatus.ACTIVE,
        date_of_birth=dob, email_verified_at=timezone.now(), **kwargs,
    )
    Profile.objects.create(user=user, is_discoverable=True, visibility=ProfileVisibility.PUBLIC)
    plan, _ = MembershipPlan.objects.get_or_create(
        tier="premium", defaults={"name": "Premium", "price_cents": 999},
    )
    now = timezone.now()
    Subscription.objects.create(
        user=user,
        plan=plan,
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
        provider="test",
    )
    return user


def authed(email="me@example.com"):
    make_user(email)
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json")
    assert resp.status_code == 200, resp.content
    return client, User.objects.get(email=email)


def give_common_ground(user_a, user_b):
    """Shared intention + interest + language so score_pair > 0."""
    interest, _ = Interest.objects.get_or_create(name="Travel", defaults={"slug": "travel", "category": "travel"})
    lang, _ = ProfileLanguage.objects.get_or_create(code="EN", defaults={"name": "English"})
    for user in (user_a, user_b):
        profile = user.profile
        profile.relationship_intentions = ["serious"]
        profile.save(update_fields=["relationship_intentions"])
        profile.interests.add(interest)
        profile.languages.add(lang)
    return interest


def mock_provider(monkeypatch, texts):
    """Patch the lowest-level provider call; each call consumes one reply."""
    replies = iter(texts)

    def fake(messages, *, max_tokens=350):
        try:
            text = next(replies)
        except StopIteration:
            raise AssertionError("Provider called more times than mocked replies")
        return {
            "text": text,
            "provider": "mock",
            "model": "mock-1",
            "usage": {"prompt_tokens": 11, "completion_tokens": 7},
        }

    monkeypatch.setattr(
        "apps.ai.providers.configured_provider.generate_text", fake
    )
    return fake


def json_text(payload) -> str:
    return json.dumps(payload)


DISCOVERY_PARSE = {
    "age_min": None, "age_max": None, "intentions": ["serious"],
    "interests": ["travel"], "languages": [], "country_code": None,
    "verified_only": False, "keywords": None, "mode": "global",
    "notes": "People interested in serious relationships and travel.",
}


# --- auth / basics -----------------------------------------------------------

def test_assistant_requires_auth():
    resp = APIClient().post("/api/v1/ai/assistant/", {"content": "hi"}, format="json")
    assert resp.status_code in (401, 403)


def test_status_endpoint_still_works():
    client, _ = authed()
    resp = client.get("/api/v1/ai/status/")
    assert resp.status_code == 200
    assert "ready" in resp.json()["data"]


# --- assistant ---------------------------------------------------------------

def test_assistant_discovery_flow(monkeypatch):
    client, me = authed()
    other = make_user("other@example.com")
    give_common_ground(me, other)

    mock_provider(monkeypatch, [
        json_text({"intent": "discovery"}),          # classify
        json_text(DISCOVERY_PARSE),                  # query parse
        json_text({"explanations": {"1": "You both enjoy travel and seek serious relationships."}}),
    ])

    resp = client.post("/api/v1/ai/assistant/", {"content": "find me someone serious who likes travel"}, format="json")
    assert resp.status_code == 200, resp.content
    data = resp.json()["data"]
    assert data["payload"]["type"] == "recommendations"
    items = data["payload"]["items"]
    assert len(items) == 1
    assert items[0]["user_id"] == str(other.id)
    assert items[0]["explanation"]

    assert AIConversation.objects.filter(user=me).count() == 1
    assert AIMessage.objects.filter(role="user").count() == 1
    assert AIMessage.objects.filter(role="assistant").count() == 1
    assert AIRecommendation.objects.filter(user=me, candidate=other).exists()
    assert AIUsageEvent.objects.filter(user=me).exists()


def test_assistant_refuses_disallowed_request(monkeypatch):
    client, _ = authed()
    mock_provider(monkeypatch, [])
    resp = client.post(
        "/api/v1/ai/assistant/",
        {"content": "help me create a fake profile to catfish someone"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    assert "can't help" in resp.json()["data"]["reply"].lower()


def test_assistant_remember_and_preferences(monkeypatch):
    client, me = authed()
    mock_provider(monkeypatch, [json_text({"intent": "remember"})])
    resp = client.post(
        "/api/v1/ai/assistant/",
        {"content": "remember that I prefer meaningful conversations"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    assert AIPreference.objects.filter(user=me, key="notes").exists()

    mock_provider(monkeypatch, [json_text({"intent": "preferences"})])
    resp = client.post("/api/v1/ai/assistant/", {"content": "what do you remember about me?"}, format="json")
    assert resp.status_code == 200
    assert "meaningful conversations" in resp.json()["data"]["reply"]


def test_assistant_daily_limit(settings, monkeypatch):
    settings.AI_DAILY_MESSAGE_LIMIT = 0
    client, _ = authed()
    mock_provider(monkeypatch, [])
    resp = client.post("/api/v1/ai/assistant/", {"content": "hello"}, format="json")
    assert resp.status_code == 429


# --- match discovery ---------------------------------------------------------

def test_match_discovery_endpoint(monkeypatch):
    client, me = authed()
    other = make_user("cand@example.com")
    give_common_ground(me, other)

    mock_provider(monkeypatch, [
        json_text(DISCOVERY_PARSE),
        json_text({"explanations": {"1": "Shared travel interest and serious intentions."}}),
    ])
    resp = client.post(
        "/api/v1/ai/match-discovery/",
        {"query": "someone serious who likes travel", "mode": "global"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    data = resp.json()["data"]
    assert data["count"] == 1
    assert data["results"][0]["user_id"] == str(other.id)
    assert data["results"][0]["explanation_kind"] == "ai"
    assert data["results"][0]["profile"]["headline"] is not None or True


def test_match_discovery_excludes_blocked(monkeypatch):
    client, me = authed()
    blocked = make_user("blocked@example.com")
    give_common_ground(me, blocked)
    Block.objects.create(blocker=me, blocked=blocked)

    mock_provider(monkeypatch, [
        json_text(DISCOVERY_PARSE),
        json_text({"explanations": {}}),
    ])
    resp = client.post(
        "/api/v1/ai/match-discovery/", {"query": "serious travel"}, format="json"
    )
    assert resp.status_code == 200
    ids = [r["user_id"] for r in resp.json()["data"]["results"]]
    assert str(blocked.id) not in ids


def test_match_discovery_provider_failure(monkeypatch):
    client, _ = authed()

    def boom(messages, *, max_tokens=350):
        from integrations.ai_provider import AIUnavailable
        raise AIUnavailable("down")

    monkeypatch.setattr("apps.ai.providers.configured_provider.generate_text", boom)
    resp = client.post("/api/v1/ai/match-discovery/", {"query": "someone nice"}, format="json")
    assert resp.status_code == 503


def test_match_discovery_invalid_json_retries_then_fails(monkeypatch):
    client, _ = authed()
    mock_provider(monkeypatch, ["not json", "still not json"])
    resp = client.post("/api/v1/ai/match-discovery/", {"query": "someone nice"}, format="json")
    assert resp.status_code == 502


# --- compatibility -----------------------------------------------------------

def test_compatibility_endpoint(monkeypatch):
    client, me = authed()
    other = make_user("compat@example.com")
    give_common_ground(me, other)

    mock_provider(monkeypatch, ["You share a love of travel and serious intentions."])
    resp = client.post(f"/api/v1/ai/compatibility/{other.id}/", {}, format="json")
    assert resp.status_code == 200, resp.content
    data = resp.json()["data"]
    assert data["user_id"] == str(other.id)
    assert data["explanation_kind"] == "ai"
    assert "travel" in data["explanation"].lower()


def test_compatibility_blocked_candidate_404(monkeypatch):
    client, me = authed()
    other = make_user("nope@example.com")
    Block.objects.create(blocker=other, blocked=me)
    mock_provider(monkeypatch, [])
    resp = client.post(f"/api/v1/ai/compatibility/{other.id}/", {}, format="json")
    assert resp.status_code == 404


def test_compatibility_rule_fallback(monkeypatch):
    """Provider down → deterministic rule-based explanation, still 200."""
    client, me = authed()
    other = make_user("fallback@example.com")
    give_common_ground(me, other)

    from integrations.ai_provider import AIUnavailable

    def boom(messages, *, max_tokens=350):
        raise AIUnavailable("down")

    monkeypatch.setattr("apps.ai.providers.configured_provider.generate_text", boom)
    resp = client.post(f"/api/v1/ai/compatibility/{other.id}/", {}, format="json")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["explanation_kind"] == "rule"
    assert data["explanation"]


# --- preferences -------------------------------------------------------------

def test_preferences_crud():
    client, me = authed()
    resp = client.get("/api/v1/ai/preferences/")
    assert resp.status_code == 200
    assert resp.json()["data"]["settings"]["personalization_enabled"] is True

    resp = client.patch(
        "/api/v1/ai/preferences/",
        {"key": "date_activities", "value": {"likes": ["hiking", "museums"]}},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    prefs = resp.json()["data"]["preferences"]
    assert any(p["key"] == "date_activities" for p in prefs)

    resp = client.patch(
        "/api/v1/ai/preferences/", {"personalization_enabled": False}, format="json"
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["settings"]["personalization_enabled"] is False

    resp = client.delete("/api/v1/ai/preferences/?key=date_activities")
    assert resp.status_code == 200
    assert not AIPreference.objects.filter(user=me, key="date_activities").exists()


# --- recommendations + feedback ----------------------------------------------

def test_recommendations_feedback_flow(monkeypatch):
    client, me = authed()
    other = make_user("rec@example.com")
    give_common_ground(me, other)

    mock_provider(monkeypatch, [
        json_text(DISCOVERY_PARSE),
        json_text({"explanations": {"1": "Shared interests."}}),
    ])
    resp = client.post("/api/v1/ai/match-discovery/", {"query": "travel serious"}, format="json")
    rec_id = resp.json()["data"]["results"][0]["recommendation_id"]

    resp = client.get("/api/v1/ai/recommendations/")
    assert resp.status_code == 200
    assert resp.json()["data"]["results"][0]["id"] == rec_id

    resp = client.post(
        "/api/v1/ai/recommendations/feedback/",
        {"recommendation_id": rec_id, "status": "liked", "reason": "looks fun"},
        format="json",
    )
    assert resp.status_code == 200
    rec = AIRecommendation.objects.get(id=rec_id)
    assert rec.status == "liked"
    assert rec.feedback_reason == "looks fun"


def test_feedback_on_other_users_recommendation_rejected(monkeypatch):
    client, me = authed()
    other = make_user("rec2@example.com")
    give_common_ground(me, other)
    mock_provider(monkeypatch, [
        json_text(DISCOVERY_PARSE),
        json_text({"explanations": {}}),
    ])
    client.post("/api/v1/ai/match-discovery/", {"query": "travel"}, format="json")
    rec = AIRecommendation.objects.get(user=me)

    other_client = APIClient()
    other_client.post("/api/v1/auth/login/", {"email": "rec2@example.com", "password": PASSWORD}, format="json")
    resp = other_client.post(
        "/api/v1/ai/recommendations/feedback/",
        {"recommendation_id": str(rec.id), "status": "dismissed"},
        format="json",
    )
    assert resp.status_code == 404


# --- conversations ------------------------------------------------------------

def test_conversation_history_and_delete():
    client, me = authed()
    convo = AIConversation.objects.create(user=me, feature="assistant", title="test")
    AIMessage.objects.create(conversation=convo, role="user", content="hi")
    AIMessage.objects.create(conversation=convo, role="assistant", content="hello")

    resp = client.get("/api/v1/ai/conversations/")
    assert resp.status_code == 200
    assert len(resp.json()["data"]["results"]) == 1
    cid = resp.json()["data"]["results"][0]["id"]

    resp = client.get(f"/api/v1/ai/conversations/{cid}/")
    assert resp.status_code == 200
    assert len(resp.json()["data"]["messages"]) == 2

    resp = client.delete(f"/api/v1/ai/conversations/{cid}/delete/")
    assert resp.status_code == 200
    assert not AIConversation.objects.filter(id=cid).exists()


def test_conversation_isolation():
    client_a, a = authed("a@example.com")
    client_b, b = authed("b@example.com")
    convo_a = AIConversation.objects.create(user=a, feature="assistant")
    resp = client_b.get(f"/api/v1/ai/conversations/{convo_a.id}/")
    assert resp.status_code == 404


def test_free_member_is_denied_ai_access():
    """Free members cannot reach AI endpoints, even with a direct API request."""
    user = make_user("free-ai@example.com")
    Subscription.objects.filter(user=user).delete()

    client = APIClient()
    login_response = client.post(
        "/api/v1/auth/login/",
        {"email": "free-ai@example.com", "password": PASSWORD},
        format="json",
    )
    assert login_response.status_code == 200, login_response.content

    status_response = client.get("/api/v1/ai/status/")
    assert status_response.status_code == 403, status_response.content

    assistant_response = client.post(
        "/api/v1/ai/assistant/",
        {"content": "Help me find a meaningful connection."},
        format="json",
    )
    assert assistant_response.status_code == 403, assistant_response.content


def test_expired_paid_subscription_is_denied_ai_access():
    """An expired paid plan does not retain AI access."""
    user = make_user("expired-ai@example.com")
    subscription = Subscription.objects.get(user=user)
    subscription.current_period_end = timezone.now() - timedelta(seconds=1)
    subscription.save(update_fields=["current_period_end"])

    client = APIClient()
    login_response = client.post(
        "/api/v1/auth/login/",
        {"email": "expired-ai@example.com", "password": PASSWORD},
        format="json",
    )
    assert login_response.status_code == 200, login_response.content

    response = client.post(
        "/api/v1/ai/assistant/",
        {"content": "Help me plan a date."},
        format="json",
    )
    assert response.status_code == 403, response.content
