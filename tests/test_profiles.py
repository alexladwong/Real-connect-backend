"""Profile, interests and photo tests."""
import io

import pytest
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User
from apps.interests.models import Interest
from apps.profiles.models import Profile, ProfilePhoto, ProfilePreference

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def authed_client(email="p@example.com"):
    User.objects.create_user(email=email, password=PASSWORD, status=AccountStatus.ACTIVE,
                             date_of_birth="1990-01-01", email_verified_at=timezone.now())
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json")
    assert resp.status_code == 200, resp.content
    return client


def png_bytes(size=(100, 100), exif=None):
    img = Image.new("RGB", size, color=(200, 30, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_profile_auto_created_on_retrieve():
    client = authed_client()
    resp = client.get("/api/v1/profiles/profile/")
    assert resp.status_code == 200, resp.content
    data = resp.json()["data"]["profile"]
    assert data["id"]
    user = User.objects.get(email="p@example.com")
    assert Profile.objects.filter(user=user).exists()


def test_profile_update_and_completion():
    client = authed_client()
    resp = client.patch("/api/v1/profiles/profile/", {
        "headline": "Hello there",
        "bio": "Nice to meet you",
        "relationship_intentions": ["serious"],
    }, format="json")
    assert resp.status_code == 200, resp.content
    profile = Profile.objects.get(user__email="p@example.com")
    assert profile.headline == "Hello there"
    assert profile.completion_percent > 0


def test_profile_rejects_invalid_intention():
    client = authed_client()
    resp = client.patch("/api/v1/profiles/profile/", {
        "relationship_intentions": ["bogus"],
    }, format="json")
    assert resp.status_code == 400


def test_interests_crud_listing():
    Interest.objects.create(name="Hiking", slug="hiking", category="hobby")
    client = APIClient()
    resp = client.get("/api/v1/interests/interests/")
    assert resp.status_code == 200
    payload = resp.json()
    items = payload["results"] if isinstance(payload, dict) else payload
    names = [i["name"] for i in items]
    assert "Hiking" in names


def test_photo_upload_and_primary():
    client = authed_client()
    resp = client.post("/api/v1/profiles/profile/photos/", {
        "image": (io.BytesIO(png_bytes()), "me.png"),
    }, format="multipart")
    assert resp.status_code == 201, resp.content
    photo = ProfilePhoto.objects.get()
    assert photo.is_primary is True

    # upload second, set primary
    client.post("/api/v1/profiles/profile/photos/", {
        "image": (io.BytesIO(png_bytes()), "me2.png"),
    }, format="multipart")
    photo2 = ProfilePhoto.objects.exclude(id=photo.id).get()
    resp = client.post(f"/api/v1/profiles/profile/photos/{photo2.id}/primary/")
    assert resp.status_code == 200
    photo2.refresh_from_db()
    assert photo2.is_primary is True
    photo.refresh_from_db()
    assert photo.is_primary is False


def test_photo_rejects_non_image():
    client = authed_client()
    resp = client.post("/api/v1/profiles/profile/photos/", {
        "image": (io.BytesIO(b"not an image"), "evil.png"),
    }, format="multipart")
    assert resp.status_code == 400


def test_photo_upload_via_image_url(monkeypatch):
    from django.core.files.uploadedfile import SimpleUploadedFile

    client = authed_client()
    monkeypatch.setattr(
        "apps.profiles.services.fetch_remote_photo",
        lambda url: SimpleUploadedFile("remote.png", png_bytes(), content_type="image/png"),
    )
    resp = client.post(
        "/api/v1/profiles/profile/photos/",
        {"image_url": "https://utfs.io/f/abc123"},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    assert ProfilePhoto.objects.count() == 1


def test_photo_image_url_rejects_non_allowlisted_host():
    client = authed_client()
    resp = client.post(
        "/api/v1/profiles/profile/photos/",
        {"image_url": "https://evil.example.com/x.png"},
        format="json",
    )
    assert resp.status_code == 400
    assert ProfilePhoto.objects.count() == 0


def test_photo_requires_exactly_one_source():
    client = authed_client()
    resp = client.post("/api/v1/profiles/profile/photos/", {}, format="json")
    assert resp.status_code == 400


def test_photo_delete():
    client = authed_client()
    client.post("/api/v1/profiles/profile/photos/", {
        "image": (io.BytesIO(png_bytes()), "me.png"),
    }, format="multipart")
    photo = ProfilePhoto.objects.get()
    resp = client.delete(f"/api/v1/profiles/profile/photos/{photo.id}/")
    assert resp.status_code == 200
    assert ProfilePhoto.objects.count() == 0


def test_preferences_roundtrip():
    client = authed_client()
    resp = client.patch("/api/v1/profiles/profile/preferences/", {
        "age_min": 25, "age_max": 40, "verified_only": True, "show_me": "matches",
    }, format="json")
    assert resp.status_code == 200, resp.content
    pref = ProfilePreference.objects.get()
    assert pref.age_min == 25 and pref.verified_only is True


def test_preferences_age_validation():
    client = authed_client()
    resp = client.patch("/api/v1/profiles/profile/preferences/", {
        "age_min": 50, "age_max": 30,
    }, format="json")
    assert resp.status_code == 400


def test_public_profile_respects_visibility():
    owner = authed_client("owner@example.com")
    owner.patch("/api/v1/profiles/profile/", {"headline": "Public profile"}, format="json")
    owner_id = User.objects.get(email="owner@example.com").id

    viewer = authed_client("viewer@example.com")
    resp = viewer.get(f"/api/v1/profiles/profile/public/{owner_id}/")
    assert resp.status_code == 200, resp.content
    data = resp.json()["data"]["profile"]
    assert "date_of_birth" not in data
    assert data["headline"] == "Public profile"

    # private profile hidden
    owner.patch("/api/v1/profiles/profile/", {"visibility": "private"}, format="json")
    resp = viewer.get(f"/api/v1/profiles/profile/public/{owner_id}/")
    assert resp.status_code == 404


def test_photo_upload_returns_card_and_profile_renditions():
    client = authed_client()
    resp = client.post(
        "/api/v1/profiles/profile/photos/",
        {"image": (io.BytesIO(png_bytes((1800, 1200))), "large.png")},
        format="multipart",
    )
    assert resp.status_code == 201, resp.content
    payload = resp.json()["data"]["photo"]
    assert payload["url"]
    assert payload["card_url"].endswith(".webp")
    assert payload["profile_url"].endswith(".webp")

    photo = ProfilePhoto.objects.get()
    with Image.open(photo.card_image) as card:
        assert max(card.size) <= 640
    with Image.open(photo.profile_image) as profile:
        assert max(profile.size) <= 1600


def test_unapproved_photo_rendition_urls_are_hidden():
    from apps.profiles.models import PhotoModerationStatus

    client = authed_client()
    resp = client.post(
        "/api/v1/profiles/profile/photos/",
        {"image": (io.BytesIO(png_bytes()), "pending.png")},
        format="multipart",
    )
    assert resp.status_code == 201
    photo = ProfilePhoto.objects.get()
    photo.moderation_status = PhotoModerationStatus.PENDING
    photo.save(update_fields=["moderation_status"])
    profile_resp = client.get("/api/v1/profiles/profile/")
    data = profile_resp.json()["data"]["profile"]["photos"][0]
    assert data["url"] is None
    assert data["card_url"] is None
    assert data["profile_url"] is None
