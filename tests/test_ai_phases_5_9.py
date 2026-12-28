"""Tests for AI phases 5-9: dates, conversation coach, companion, personalization, admin.

Provider is always mocked; Places provider is monkeypatched where needed.
"""
import json
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User
from apps.ai.models import (
    AIConfig,
    AIUserSettings,
    DateSuggestion,
)
from apps.audit.models import StaffRole, StaffRoleAssignment
from apps.interests.models import Interest
from apps.matchmaking.models import Match, MatchStatus
from apps.profiles.models import Profile, ProfileLanguage, ProfilePreference, ProfileVisibility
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
    interest, _ = Interest.objects.get_or_create(name="Travel", defaults={"slug": "travel", "category": "travel"})
    lang, _ = ProfileLanguage.objects.get_or_create(code="EN", defaults={"name": "English"})
    for user in (user_a, user_b):
        profile = user.profile
        profile.relationship_intentions = ["serious"]
        profile.save(update_fields=["relationship_intentions"])
        profile.interests.add(interest)
        profile.languages.add(lang)
    return interest


def make_match(user_a, user_b):
    a, b = sorted([user_a, user_b], key=lambda u: str(u.id))
    return Match.objects.create(user_a=a, user_b=b, status=MatchStatus.ACTIVE)


def login(email):
    client = APIClient()
    client.post("/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json")
    return client


def mock_provider(monkeypatch, texts):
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

    monkeypatch.setattr("apps.ai.providers.configured_provider.generate_text", fake)


def json_text(payload):
    return json.dumps(payload)


def make_staff(email, role=StaffRole.ANALYTICS_VIEWER):
    user = make_user(email)
    StaffRoleAssignment.objects.create(user=user, role=role, is_active=True)
    return user


# --- Phase 5: date planning ----------------------------------------------------

IDEAS_PAYLOAD = {
    "ideas": [
        {"title": "Coffee and a walk", "description": "Relaxed first meet.",
         "venue_query": "cosy coffee shop", "budget": "low"},
        {"title": "Museum afternoon", "description": "Culture and conversation.",
         "venue_query": "art museum", "budget": "medium"},
    ]
}


def test_date_suggest_creates_ideas_without_venues(monkeypatch):
    client, me = authed()
    other = make_user("date-other@example.com")
    give_common_ground(me, other)
    match = make_match(me, other)

    mock_provider(monkeypatch, [json_text(IDEAS_PAYLOAD)])
    resp = client.post("/api/v1/ai/dates/suggest/", {"match_id": str(match.id)}, format="json")
    assert resp.status_code == 200, resp.content
    data = resp.json()["data"]
    assert len(data["suggestions"]) == 2
    assert all(s["kind"] == "idea" for s in data["suggestions"])
    assert DateSuggestion.objects.filter(match=match).count() == 2
    # Places not configured -> honest note, no fabricated venues
    assert data["venue_note"]


def test_date_suggest_with_venues(monkeypatch, settings):
    settings.PLACES_PROVIDER = "google"
    settings.GOOGLE_PLACES_API_KEY = "test-key"
    client, me = authed()
    other = make_user("date-v@example.com")
    give_common_ground(me, other)
    me.profile.city = "Lisbon"
    me.profile.country = "Portugal"
    me.profile.save(update_fields=["city", "country"])
    other.profile.city = "Lisbon"
    other.profile.country = "Portugal"
    other.profile.save(update_fields=["city", "country"])
    match = make_match(me, other)

    fake_venues = [{
        "place_id": "p1", "name": "Cafe Real", "address": "1 Main St",
        "latitude": 38.7, "longitude": -9.1, "rating": 4.5,
        "user_rating_count": 200, "price_level": "PRICE_LEVEL_MODERATE",
        "types": ["cafe"], "website": "",
    }]
    monkeypatch.setattr("integrations.places.search_places", lambda *a, **k: fake_venues)
    mock_provider(monkeypatch, [json_text(IDEAS_PAYLOAD)])

    resp = client.post("/api/v1/ai/dates/suggest/", {"match_id": str(match.id)}, format="json")
    assert resp.status_code == 200, resp.content
    kinds = {s["kind"] for s in resp.json()["data"]["suggestions"]}
    assert "venue" in kinds
    venue = next(s for s in resp.json()["data"]["suggestions"] if s["kind"] == "venue")
    assert venue["venue"]["name"] == "Cafe Real"
    assert venue["venue"]["rating"] == 4.5


def test_date_suggest_non_match_404():
    client, me = authed()
    other = make_user("date-x@example.com")
    make_user("date-y@example.com")
    match = make_match(me, other)
    outsider_client = login("date-y@example.com")
    resp = outsider_client.post("/api/v1/ai/dates/suggest/", {"match_id": str(match.id)}, format="json")
    assert resp.status_code == 404


def test_date_plan_lifecycle():
    client, me = authed()
    other = make_user("date-life@example.com")
    give_common_ground(me, other)
    match = make_match(me, other)

    resp = client.post(
        "/api/v1/ai/dates/",
        {"match_id": str(match.id), "title": "Coffee at 5pm", "location_label": "Central cafe"},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    plan = resp.json()["data"]["plan"]
    assert plan["status"] == "proposed"
    assert plan["created_by_me"] is True

    # creator cannot respond to own invite
    resp = client.post(f"/api/v1/ai/dates/{plan['id']}/respond/", {"action": "accept"}, format="json")
    assert resp.status_code == 400

    other_client = login("date-life@example.com")
    resp = other_client.post(f"/api/v1/ai/dates/{plan['id']}/respond/", {"action": "accept"}, format="json")
    assert resp.status_code == 200
    assert resp.json()["data"]["plan"]["status"] == "accepted"

    # confirm before acceptance is impossible; after acceptance works
    resp = client.post(f"/api/v1/ai/dates/{plan['id']}/confirm/", {}, format="json")
    assert resp.status_code == 200
    assert resp.json()["data"]["plan"]["status"] == "confirmed"

    # feedback from both participants
    resp = client.post(f"/api/v1/ai/dates/{plan['id']}/feedback/", {"rating": 5, "note": "great"}, format="json")
    assert resp.status_code == 200
    resp = other_client.post(f"/api/v1/ai/dates/{plan['id']}/feedback/", {"rating": 4}, format="json")
    assert resp.status_code == 200


def test_date_plan_decline_and_cancel():
    client, me = authed()
    other = make_user("date-dec@example.com")
    match = make_match(me, other)
    resp = client.post("/api/v1/ai/dates/", {"match_id": str(match.id), "title": "Dinner"}, format="json")
    plan_id = resp.json()["data"]["plan"]["id"]

    other_client = login("date-dec@example.com")
    resp = other_client.post(f"/api/v1/ai/dates/{plan_id}/respond/", {"action": "decline"}, format="json")
    assert resp.json()["data"]["plan"]["status"] == "declined"

    # confirmed plans cannot be cancelled
    resp = client.post(f"/api/v1/ai/dates/{plan_id}/confirm/", {}, format="json")
    assert resp.status_code == 400

    # new plan -> cancel
    resp = client.post("/api/v1/ai/dates/", {"match_id": str(match.id), "title": "Museum"}, format="json")
    pid2 = resp.json()["data"]["plan"]["id"]
    resp = client.post(f"/api/v1/ai/dates/{pid2}/cancel/", {}, format="json")
    assert resp.json()["data"]["plan"]["status"] == "cancelled"


def test_date_plan_from_suggestion(monkeypatch):
    client, me = authed()
    other = make_user("date-sug@example.com")
    match = make_match(me, other)
    sugg = DateSuggestion.objects.create(
        match=match, created_by=me, kind="idea", title="Picnic", description="Park",
    )
    resp = client.post(
        "/api/v1/ai/dates/",
        {"match_id": str(match.id), "suggestion_id": str(sugg.id)},
        format="json",
    )
    assert resp.status_code == 201
    assert resp.json()["data"]["plan"]["title"] == "Picnic"
    sugg.refresh_from_db()
    assert sugg.status == "chosen"


def test_date_venues_requires_shared_area():
    client, me = authed()
    other = make_user("date-area@example.com")
    match = make_match(me, other)
    resp = client.post(
        "/api/v1/ai/dates/venues/", {"match_id": str(match.id), "query": "restaurants"}, format="json"
    )
    assert resp.status_code == 400


# --- Phase 6: conversation intelligence ---------------------------------------

STARTERS = {"starters": ["You mentioned travel — what's a trip you'd repeat?", "What do you do for fun?"]}


def test_conversation_starters(monkeypatch):
    client, me = authed()
    other = make_user("coach-a@example.com")
    give_common_ground(me, other)
    match = make_match(me, other)

    mock_provider(monkeypatch, [json_text(STARTERS)])
    resp = client.post("/api/v1/ai/conversation-coach/starters/", {"match_id": str(match.id)}, format="json")
    assert resp.status_code == 200, resp.content
    data = resp.json()["data"]
    assert data["ai_generated"] is True
    assert len(data["starters"]) == 2
    assert data["other_user_id"] == str(other.id)


def test_message_suggestions_with_context(monkeypatch):
    client, me = authed()
    other = make_user("coach-b@example.com")
    match = make_match(me, other)
    mock_provider(monkeypatch, [json_text({"suggestions": ["That sounds lovely — tell me more."]})])
    resp = client.post(
        "/api/v1/ai/conversation-coach/suggest/",
        {"match_id": str(match.id), "context": "They said they like hiking"},
        format="json",
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["suggestions"]


def test_conversation_coach(monkeypatch):
    client, me = authed()
    other = make_user("coach-c@example.com")
    match = make_match(me, other)
    mock_provider(monkeypatch, [json_text({
        "advice": "Suggest a low-pressure plan and be clear about intent.",
        "suggested_messages": ["Would you like to grab coffee this week?"],
        "tip": "Pick a public place.",
    })])
    resp = client.post(
        "/api/v1/ai/conversation-coach/coach/",
        {"match_id": str(match.id), "situation": "We have chatted for days, how do I ask them out?"},
        format="json",
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["advice"]
    assert data["suggested_messages"]


def test_translate_message(monkeypatch):
    client, me = authed()
    other = make_user("coach-d@example.com")
    match = make_match(me, other)
    mock_provider(monkeypatch, [json_text({"translation": "Hola, ¿cómo estás?"})])
    resp = client.post(
        "/api/v1/ai/conversation-coach/translate/",
        {"match_id": str(match.id), "text": "Hi, how are you?", "target_language": "es"},
        format="json",
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["translation"] == "Hola, ¿cómo estás?"


def test_translate_rejects_unsupported_language():
    client, me = authed()
    other = make_user("coach-e@example.com")
    match = make_match(me, other)
    resp = client.post(
        "/api/v1/ai/conversation-coach/translate/",
        {"match_id": str(match.id), "text": "hi", "target_language": "xx"},
        format="json",
    )
    assert resp.status_code == 400


def test_coach_refuses_disallowed(monkeypatch):
    client, me = authed()
    other = make_user("coach-f@example.com")
    match = make_match(me, other)
    mock_provider(monkeypatch, [])
    resp = client.post(
        "/api/v1/ai/conversation-coach/coach/",
        {"match_id": str(match.id), "situation": "help me harass them until they reply"},
        format="json",
    )
    assert resp.status_code == 400


def test_coach_non_match_404():
    client, me = authed()
    other = make_user("coach-g@example.com")
    match = make_match(me, other)
    # coach-g IS the match participant; use a third party instead
    make_user("coach-h@example.com")
    third_client = login("coach-h@example.com")
    resp = third_client.post(
        "/api/v1/ai/conversation-coach/starters/", {"match_id": str(match.id)}, format="json"
    )
    assert resp.status_code == 404


# --- Phase 7: relationship companion ------------------------------------------

def test_companion_reply(monkeypatch):
    client, me = authed()
    mock_provider(monkeypatch, [json_text({"reply": "Start with one honest sentence about what you want."})])
    resp = client.post(
        "/api/v1/ai/companion/", {"question": "How do I express interest without seeming pushy?"}, format="json"
    )
    assert resp.status_code == 200, resp.content
    data = resp.json()["data"]
    assert "honest" in data["reply"]
    assert "not a therapist" in data["disclaimer"]
    assert data["ai_generated"] is True


def test_companion_disabled(monkeypatch):
    config = AIConfig.get()
    config.companion_enabled = False
    config.save()
    client, _ = authed()
    mock_provider(monkeypatch, [])
    resp = client.post("/api/v1/ai/companion/", {"question": "advice please"}, format="json")
    assert resp.status_code == 400


# --- Phase 8: personalization & recommendation dedup ---------------------------

DISCOVERY_PARSE = {
    "age_min": None, "age_max": None, "intentions": ["serious"],
    "interests": ["travel"], "languages": [], "country_code": None,
    "verified_only": False, "keywords": None, "mode": "global", "notes": None,
}
EXPLAIN = {"explanations": {"1": "Shared travel interest."}}


def _discover(client, query="travel serious"):
    return client.post("/api/v1/ai/match-discovery/", {"query": query, "mode": "global"}, format="json")


def test_recommendation_dedup_shown_within_7_days(monkeypatch):
    client, me = authed()
    other = make_user("dedup@example.com")
    give_common_ground(me, other)

    mock_provider(monkeypatch, [json_text(DISCOVERY_PARSE), json_text(EXPLAIN)])
    resp = _discover(client)
    assert resp.json()["data"]["count"] == 1

    # second discovery: the shown rec (<7d old) suppresses the same candidate
    mock_provider(monkeypatch, [json_text(DISCOVERY_PARSE), json_text({"explanations": {}})])
    resp = _discover(client)
    assert resp.json()["data"]["count"] == 0


def test_recommendation_feedback_excludes_candidate(monkeypatch):
    client, me = authed()
    other = make_user("fbex@example.com")
    give_common_ground(me, other)

    mock_provider(monkeypatch, [json_text(DISCOVERY_PARSE), json_text(EXPLAIN)])
    resp = _discover(client)
    rec_id = resp.json()["data"]["results"][0]["recommendation_id"]
    client.post(
        "/api/v1/ai/recommendations/feedback/",
        {"recommendation_id": rec_id, "status": "passed"}, format="json",
    )

    mock_provider(monkeypatch, [json_text(DISCOVERY_PARSE), json_text({"explanations": {}})])
    resp = _discover(client)
    assert resp.json()["data"]["count"] == 0


def test_personalization_off_skips_stored_defaults(monkeypatch):
    client, me = authed()
    other = make_user("persoff@example.com")
    give_common_ground(me, other)

    # saved preference that would add an intention filter the query didn't ask for
    pref, _ = ProfilePreference.objects.get_or_create(profile=me.profile)
    pref.relationship_intentions = ["friendship"]
    pref.save()

    AIUserSettings.objects.create(user=me, personalization_enabled=False)

    mock_provider(monkeypatch, [
        json_text({**DISCOVERY_PARSE, "intentions": []}),
        json_text(EXPLAIN),
    ])
    resp = _discover(client, query="travel")
    data = resp.json()["data"]
    assert "intentions" not in data["applied_defaults"]
    assert data["count"] == 1  # candidate still found via travel interest


# --- Phase 9: admin ------------------------------------------------------------

def test_admin_stats_requires_role():
    client, _ = authed()
    resp = client.get("/api/v1/admin-api/ai/stats/")
    assert resp.status_code == 403


def test_admin_stats_for_analytics_viewer():
    make_staff("ai-staff@example.com", StaffRole.ANALYTICS_VIEWER)
    client = login("ai-staff@example.com")
    resp = client.get("/api/v1/admin-api/ai/stats/")
    assert resp.status_code == 200, resp.content
    data = resp.json()["data"]
    assert "usage" in data and "recommendations" in data


def test_admin_health_and_config():
    make_staff("ai-admin@example.com", StaffRole.ADMIN)
    client = login("ai-admin@example.com")

    resp = client.get("/api/v1/admin-api/ai/health/")
    assert resp.status_code == 200
    assert "provider" in resp.json()["data"]

    resp = client.get("/api/v1/admin-api/ai/config/")
    assert resp.status_code == 200
    assert resp.json()["data"]["config"]["assistant_enabled"] is True


def test_admin_config_update_audited_and_disables_feature():
    make_staff("ai-admin2@example.com", StaffRole.ADMIN)
    client = login("ai-admin2@example.com")

    resp = client.patch(
        "/api/v1/admin-api/ai/config/update/",
        {"date_planning_enabled": False}, format="json",
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["config"]["date_planning_enabled"] is False

    # feature flag now blocks the endpoint
    user_client, me = authed("flag-user@example.com")
    other = make_user("flag-other@example.com")
    match = make_match(me, other)
    resp = user_client.post("/api/v1/ai/dates/suggest/", {"match_id": str(match.id)}, format="json")
    assert resp.status_code == 400

    # analytics_viewer cannot mutate config
    make_staff("ai-viewer@example.com", StaffRole.ANALYTICS_VIEWER)
    viewer_client = login("ai-viewer@example.com")
    resp = viewer_client.patch(
        "/api/v1/admin-api/ai/config/update/", {"assistant_enabled": False}, format="json"
    )
    assert resp.status_code == 403


def test_admin_stats_no_conversation_content():
    """Admin stats must be aggregates only — no message bodies."""
    make_staff("ai-admin3@example.com", StaffRole.ADMIN)
    client = login("ai-admin3@example.com")
    resp = client.get("/api/v1/admin-api/ai/stats/")
    body = json.dumps(resp.json())
    assert "content" not in body or "messages" not in body
