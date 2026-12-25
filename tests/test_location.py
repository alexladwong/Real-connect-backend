"""Location intelligence tests."""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User
from apps.location.models import LocationDetectionEvent, LocationPreference, TravelMode, UserLocation

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def authed_client(email="loc@example.com"):
    User.objects.create_user(email=email, password=PASSWORD, status=AccountStatus.ACTIVE,
                             date_of_birth="1990-01-01")
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json")
    assert resp.status_code == 200, resp.content
    return client, User.objects.get(email=email)


@pytest.fixture
def fake_geocode(monkeypatch):
    from integrations import geocoding

    class R:
        country = "Uganda"
        country_code = "UG"
        region = "Central"
        city = "Kampala"
        district = ""
        timezone = "Africa/Kampala"
        display_name = "Kampala"

    monkeypatch.setattr(geocoding, "reverse_geocode", lambda lat, lng: R())


def grant_consent(client):
    resp = client.post("/api/v1/location/consent/", {"policy_version": "1.0"}, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()["data"]["consent_reference"]


def test_resolve_requires_consent():
    client, _ = authed_client()
    resp = client.post("/api/v1/location/resolve/", {
        "latitude": 0.3476, "longitude": 32.5825,
        "accuracy_meters": 30, "source": "device_gps",
        "consent_reference": "00000000-0000-0000-0000-000000000000",
    }, format="json")
    assert resp.status_code == 400


def test_resolve_with_consent(fake_geocode):
    client, user = authed_client()
    ref = grant_consent(client)
    resp = client.post("/api/v1/location/resolve/", {
        "latitude": 0.3476, "longitude": 32.5825,
        "accuracy_meters": 30, "source": "device_gps",
        "consent_reference": ref,
    }, format="json")
    assert resp.status_code == 200, resp.content
    loc = UserLocation.objects.get(user=user)
    assert loc.source == "device_gps"
    assert loc.country_code == "UG"
    assert loc.city == "Kampala"
    # exact coords stored server-side only
    assert LocationDetectionEvent.objects.filter(user=user, outcome="resolved").exists()

    current = client.get("/api/v1/location/current/")
    data = current.json()["data"]["location"]
    assert "latitude" not in data and "longitude" not in data
    assert data["city"] == "Kampala"
    assert data["source"] == "device_gps"


def test_resolve_rejects_bad_coords(fake_geocode):
    client, _ = authed_client()
    ref = grant_consent(client)
    resp = client.post("/api/v1/location/resolve/", {
        "latitude": 999, "longitude": 32.5,
        "accuracy_meters": 30, "source": "device_gps",
        "consent_reference": ref,
    }, format="json")
    assert resp.status_code == 400


def test_resolve_rejects_ip_source(fake_geocode):
    client, _ = authed_client()
    ref = grant_consent(client)
    resp = client.post("/api/v1/location/resolve/", {
        "latitude": 0.3, "longitude": 32.5,
        "source": "ip", "consent_reference": ref,
    }, format="json")
    assert resp.status_code == 400


def test_resolve_rate_limit(fake_geocode):
    client, _ = authed_client()
    ref = grant_consent(client)
    payload = {
        "latitude": 0.3476, "longitude": 32.5825,
        "source": "device_gps", "consent_reference": ref,
    }
    assert client.post("/api/v1/location/resolve/", payload, format="json").status_code == 200
    resp = client.post("/api/v1/location/resolve/", payload, format="json")
    assert resp.status_code == 400  # too soon


def test_manual_location(fake_geocode):
    client, user = authed_client()
    resp = client.post("/api/v1/location/manual/", {
        "latitude": 51.5, "longitude": -0.12, "label": "London",
    }, format="json")
    assert resp.status_code == 200
    loc = UserLocation.objects.get(user=user)
    assert loc.source == "manual"
    assert loc.city == "Kampala"  # fake geocode returns Kampala regardless


def test_preferences_and_travel_mode(fake_geocode):
    client, user = authed_client()
    # Travel mode requires the elite-tier travel_discovery entitlement.
    resp = client.post("/api/v1/location/travel-mode/", {
        "latitude": 40.7, "longitude": -74.0, "label": "NYC",
    }, format="json")
    assert resp.status_code == 403

    from apps.subscriptions.models import MembershipPlan
    from apps.subscriptions.services import activate_subscription
    activate_subscription(user=user, plan=MembershipPlan.objects.get(tier="elite"), provider="test")

    resp = client.patch("/api/v1/location/preferences/", {
        "mode": "nearby", "discovery_radius_km": 50,
    }, format="json")
    assert resp.status_code == 200
    pref = LocationPreference.objects.get(user=user)
    assert pref.mode == "nearby" and pref.discovery_radius_km == 50

    resp = client.post("/api/v1/location/travel-mode/", {
        "latitude": 40.7, "longitude": -74.0, "label": "NYC",
    }, format="json")
    assert resp.status_code == 201
    assert TravelMode.objects.filter(user=user, is_active=True).exists()
    resp = client.delete("/api/v1/location/travel-mode/")
    assert resp.status_code == 200
    assert not TravelMode.objects.filter(user=user, is_active=True).exists()


def test_consent_revocation_clears_location(fake_geocode):
    client, user = authed_client()
    ref = grant_consent(client)
    client.post("/api/v1/location/resolve/", {
        "latitude": 0.3, "longitude": 32.5, "source": "device_gps",
        "consent_reference": ref,
    }, format="json")
    resp = client.delete("/api/v1/location/consent/")
    assert resp.status_code == 200
    loc = UserLocation.objects.get(user=user)
    assert loc.source == "unresolved"
    assert loc.point is None
    # old consent can no longer be used
    resp = client.post("/api/v1/location/resolve/", {
        "latitude": 0.3, "longitude": 32.5, "source": "device_gps",
        "consent_reference": ref,
    }, format="json")
    assert resp.status_code == 400
