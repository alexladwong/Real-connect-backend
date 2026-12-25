"""Discovery and matchmaking tests."""
from datetime import date

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User
from apps.accounts.services import register_user
from apps.matchmaking.models import Match, MatchStatus, Swipe
from apps.profiles.models import Profile, ProfileVisibility
from apps.safety.models import Block

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def make_user(email, dob="1995-01-01", **kwargs):
    user = User.objects.create_user(
        email=email, password=PASSWORD, status=AccountStatus.ACTIVE,
        date_of_birth=dob, email_verified_at=timezone.now(), **kwargs,
    )
    # Shared intentions + lifestyle keep pairwise compatibility above the
    # discovery visibility threshold (MIN_VISIBLE_SCORE = 0.30).
    Profile.objects.create(
        user=user, is_discoverable=True, visibility=ProfileVisibility.PUBLIC,
        relationship_intentions=["serious"], lifestyle={"outdoor": True},
    )
    return user


def authed(email="me@example.com"):
    make_user(email)
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json")
    assert resp.status_code == 200, resp.content
    return client, User.objects.get(email=email)


def test_registration_creates_a_discoverable_profile():
    user = register_user(
        email="new-registration@example.com",
        password=PASSWORD,
        display_name="New Registration",
        date_of_birth=date(1995, 1, 1),
    )
    profile = Profile.objects.get(user=user)
    assert profile.is_discoverable is True
    assert profile.visibility == ProfileVisibility.PUBLIC


def test_discovery_feed_excludes_self_and_lists_others():
    client, me = authed()
    other = make_user("other@example.com")
    resp = client.get("/api/v1/discovery/feed/?mode=global")
    assert resp.status_code == 200, resp.content
    ids = [r["user_id"] for r in resp.json()["data"]["results"]]
    assert str(other.id) in ids
    assert str(me.id) not in ids


def test_discovery_includes_eligible_legacy_user_without_profile():
    client, me = authed()
    other = User.objects.create_user(
        email="legacy-no-profile@example.com",
        password=PASSWORD,
        status=AccountStatus.ACTIVE,
        date_of_birth="1995-01-01",
        email_verified_at=timezone.now(),
    )
    assert not Profile.objects.filter(user=other).exists()

    resp = client.get("/api/v1/discovery/feed/?mode=global")
    assert resp.status_code == 200, resp.content
    ids = [r["user_id"] for r in resp.json()["data"]["results"]]
    assert str(other.id) in ids
    assert Profile.objects.filter(user=other).exists()


def test_discovery_keeps_new_members_with_no_match_signals_visible():
    client, me = authed()
    other = User.objects.create_user(
        email="new-member@example.com",
        password=PASSWORD,
        status=AccountStatus.ACTIVE,
        date_of_birth="1998-01-01",
        email_verified_at=timezone.now(),
    )
    Profile.objects.create(user=other)

    resp = client.get("/api/v1/discovery/feed/?mode=global")
    assert resp.status_code == 200, resp.content
    ids = [r["user_id"] for r in resp.json()["data"]["results"]]
    assert str(other.id) in ids
    item = next(r for r in resp.json()["data"]["results"] if r["user_id"] == str(other.id))
    assert item["compatibility"]["score"] == 0


def test_discovery_excludes_swiped():
    client, me = authed()
    other = make_user("o@example.com")
    client.post("/api/v1/passes/", {"user_id": str(other.id)}, format="json")
    resp = client.get("/api/v1/discovery/feed/?mode=global")
    ids = [r["user_id"] for r in resp.json()["data"]["results"]]
    assert str(other.id) not in ids


def test_discovery_excludes_blocked():
    client, me = authed()
    other = make_user("b@example.com")
    Block.objects.create(blocker=other, blocked=me)  # other blocked me
    resp = client.get("/api/v1/discovery/feed/?mode=global")
    ids = [r["user_id"] for r in resp.json()["data"]["results"]]
    assert str(other.id) not in ids


def test_discovery_excludes_invisible():
    client, me = authed()
    other = make_user("i@example.com")
    other.profile.is_discoverable = False
    other.profile.save()
    resp = client.get("/api/v1/discovery/feed/?mode=global")
    ids = [r["user_id"] for r in resp.json()["data"]["results"]]
    assert str(other.id) not in ids


def test_like_creates_no_match_until_mutual():
    client_a, a = authed("a@example.com")
    b = make_user("b@example.com")
    client_b = APIClient()
    client_b.post("/api/v1/auth/login/", {"email": "b@example.com", "password": PASSWORD}, format="json")

    resp = client_a.post("/api/v1/likes/", {"user_id": str(b.id)}, format="json")
    assert resp.status_code == 201
    assert "match" not in resp.json()["data"] or resp.json()["data"]["match"] is None
    assert not Match.objects.exists()

    resp = client_b.post("/api/v1/likes/", {"user_id": str(a.id)}, format="json")
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert data["match"] is not None
    assert Match.objects.filter(status=MatchStatus.ACTIVE).count() == 1


def test_likes_list_shows_sent_likes_and_match_state():
    client_a, a = authed("la@example.com")
    b = make_user("lb@example.com")
    c = make_user("lc@example.com")

    client_a.post("/api/v1/likes/", {"user_id": str(b.id)}, format="json")
    client_a.post("/api/v1/likes/", {"user_id": str(c.id)}, format="json")

    resp = client_a.get("/api/v1/likes/")
    assert resp.status_code == 200, resp.content
    likes = resp.json()["data"]["likes"]
    assert len(likes) == 2
    assert all(item["matched"] is False for item in likes)
    assert {item["user_id"] for item in likes} == {str(b.id), str(c.id)}
    assert all(item["profile"] for item in likes)

    # Mutual like flips matched to True for both directions' lists
    client_b = APIClient()
    client_b.post("/api/v1/auth/login/", {"email": "lb@example.com", "password": PASSWORD}, format="json")
    client_b.post("/api/v1/likes/", {"user_id": str(a.id)}, format="json")

    likes = client_a.get("/api/v1/likes/").json()["data"]["likes"]
    by_user = {item["user_id"]: item for item in likes}
    assert by_user[str(b.id)]["matched"] is True
    assert by_user[str(c.id)]["matched"] is False


def test_duplicate_like_idempotent():
    client_a, a = authed("a2@example.com")
    b = make_user("b2@example.com")
    client_a.post("/api/v1/likes/", {"user_id": str(b.id)}, format="json")
    r2 = client_a.post("/api/v1/likes/", {"user_id": str(b.id)}, format="json")
    assert Swipe.objects.filter(from_user=a, to_user=b).count() == 1
    assert r2.json()["data"]["duplicate"] is True


def test_self_like_rejected():
    client, me = authed()
    resp = client.post("/api/v1/likes/", {"user_id": str(me.id)}, format="json")
    assert resp.status_code == 400


def test_blocked_like_rejected():
    client_a, a = authed("ba@example.com")
    b = make_user("bb@example.com")
    Block.objects.create(blocker=b, blocked=a)
    resp = client_a.post("/api/v1/likes/", {"user_id": str(b.id)}, format="json")
    assert resp.status_code == 400


def test_match_list_and_unmatch():
    client_a, a = authed("ma@example.com")
    b = make_user("mb@example.com")
    client_b = APIClient()
    client_b.post("/api/v1/auth/login/", {"email": "mb@example.com", "password": PASSWORD}, format="json")
    client_a.post("/api/v1/likes/", {"user_id": str(b.id)}, format="json")
    resp = client_b.post("/api/v1/likes/", {"user_id": str(a.id)}, format="json")
    match_id = resp.json()["data"]["match"]["id"]

    resp = client_a.get("/api/v1/matches/")
    assert resp.status_code == 200
    assert len(resp.json()["data"]["matches"]) == 1

    resp = client_a.post(f"/api/v1/matches/{match_id}/unmatch/")
    assert resp.status_code == 200
    match = Match.objects.get(id=match_id)
    assert match.status == MatchStatus.UNMATCHED


def test_unmatch_other_users_match_rejected():
    client_a, a = authed("xa@example.com")
    b = make_user("xb@example.com")
    client_b = APIClient()
    client_b.post("/api/v1/auth/login/", {"email": "xb@example.com", "password": PASSWORD}, format="json")
    client_a.post("/api/v1/likes/", {"user_id": str(b.id)}, format="json")
    resp = client_b.post("/api/v1/likes/", {"user_id": str(a.id)}, format="json")
    match_id = resp.json()["data"]["match"]["id"]

    outsider = authed("xo@example.com")[0]
    resp = outsider.post(f"/api/v1/matches/{match_id}/unmatch/")
    assert resp.status_code == 400
