"""Phase 1/2 tests: health, registration, login, verification, reset, MFA."""
import pytest
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts import services
from apps.accounts.models import (
    AccountStatus,
    ConsentRecord,
    EmailVerification,
    MFADevice,
    User,
)

pytestmark = pytest.mark.django_db


def make_user(email="user@example.com", password="Str0ng!Passw0rd", **kwargs):
    return User.objects.create_user(email=email, password=password, **kwargs)


# --- health ---

def test_health_endpoint():
    client = Client()
    resp = client.get("/api/v1/health/health/")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


# --- registration ---

def test_register_creates_pending_user_and_sends_email():
    client = APIClient()
    resp = client.post("/api/v1/auth/register/", {
        "email": "New@Example.com",
        "password": "Str0ng!Passw0rd",
        "display_name": "New User",
        "date_of_birth": "1990-01-01",
        "consents": [
            {"purpose": "terms", "policy_version": "1.0", "granted": True},
            {"purpose": "adult", "policy_version": "1.0", "granted": True},
        ],
    }, format="json")
    assert resp.status_code == 201, resp.content
    user = User.objects.get(email="new@example.com")
    assert user.status == AccountStatus.PENDING_VERIFICATION
    assert user.email_verified_at is None
    assert user.is_adult_confirmed is True
    from apps.wallet.services import balance_for
    assert balance_for(user) == 100
    assert ConsentRecord.objects.filter(user=user, purpose="terms", granted=True).exists()
    # verification email queued (console backend stores in django.core.mail.outbox? no — celery eager off)
    from apps.accounts.models import EmailVerification
    assert EmailVerification.objects.filter(user=user, consumed_at__isnull=True).exists()


def test_register_rejects_duplicate_email():
    make_user()
    client = APIClient()
    resp = client.post("/api/v1/auth/register/", {
        "email": "user@example.com",
        "password": "Str0ng!Passw0rd",
    }, format="json")
    assert resp.status_code == 400


def test_register_rejects_minor():
    client = APIClient()
    resp = client.post("/api/v1/auth/register/", {
        "email": "kid@example.com",
        "password": "Str0ng!Passw0rd",
        "date_of_birth": "2020-01-01",
    }, format="json")
    assert resp.status_code == 400


def test_register_rejects_weak_password():
    client = APIClient()
    resp = client.post("/api/v1/auth/register/", {
        "email": "weak@example.com",
        "password": "short",
    }, format="json")
    assert resp.status_code == 400


# --- login ---

def test_login_success_and_me():
    user = make_user(status=AccountStatus.ACTIVE)
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {
        "email": "user@example.com",
        "password": "Str0ng!Passw0rd",
    }, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.json()["data"]["user"]["email"] == "user@example.com"
    assert user.sessions.filter(is_active=True).exists()

    me = client.get("/api/v1/auth/me/")
    assert me.status_code == 200
    assert me.json()["data"]["user"]["id"] == str(user.id)


def test_login_wrong_password():
    make_user(status=AccountStatus.ACTIVE)
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {
        "email": "user@example.com",
        "password": "wrong-password",
    }, format="json")
    assert resp.status_code == 401


def test_login_suspended_account_rejected():
    make_user(status=AccountStatus.SUSPENDED)
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {
        "email": "user@example.com",
        "password": "Str0ng!Passw0rd",
    }, format="json")
    assert resp.status_code == 403


def test_logout_revokes_session():
    user = make_user(status=AccountStatus.ACTIVE)
    client = APIClient()
    client.post("/api/v1/auth/login/", {
        "email": "user@example.com", "password": "Str0ng!Passw0rd",
    }, format="json")
    assert client.post("/api/v1/auth/logout/").status_code == 200
    assert not user.sessions.filter(is_active=True).exists()
    assert client.get("/api/v1/auth/me/").status_code in (401, 403)


# --- email verification ---

def test_verify_email_activates_user():
    user = make_user(status=AccountStatus.PENDING_VERIFICATION,
                     email_verified_at=None, is_adult_confirmed=True)
    token = services._issue_token(EmailVerification, user, services.EMAIL_VERIFICATION_TTL)
    client = APIClient()
    resp = client.post("/api/v1/auth/email/verify/", {"token": token}, format="json")
    assert resp.status_code == 200, resp.content
    user.refresh_from_db()
    assert user.status == AccountStatus.ACTIVE
    assert user.email_verified_at is not None


def test_verify_email_rejects_reuse():
    user = make_user(status=AccountStatus.PENDING_VERIFICATION, is_adult_confirmed=True)
    token = services._issue_token(EmailVerification, user, services.EMAIL_VERIFICATION_TTL)
    client = APIClient()
    client.post("/api/v1/auth/email/verify/", {"token": token}, format="json")
    resp = client.post("/api/v1/auth/email/verify/", {"token": token}, format="json")
    assert resp.status_code == 400


# --- password reset ---

def test_password_reset_flow():
    user = make_user(status=AccountStatus.ACTIVE)
    client = APIClient()
    resp = client.post("/api/v1/auth/password/reset/", {"email": "user@example.com"}, format="json")
    assert resp.status_code == 200
    from apps.accounts.models import PasswordReset
    PasswordReset.objects.get(user=user)
    # recover raw token impossible (hashed); issue a fresh known token instead
    token = services._issue_token(PasswordReset, user, services.PASSWORD_RESET_TTL)
    resp = client.post("/api/v1/auth/password/reset/confirm/", {
        "token": token, "new_password": "N3w!Str0ngPass",
    }, format="json")
    assert resp.status_code == 200, resp.content
    user.refresh_from_db()
    assert user.check_password("N3w!Str0ngPass")


def test_password_reset_unknown_email_still_200():
    client = APIClient()
    resp = client.post("/api/v1/auth/password/reset/", {"email": "nobody@example.com"}, format="json")
    assert resp.status_code == 200


# --- MFA ---

def test_mfa_login_flow():
    import pyotp
    user = make_user(status=AccountStatus.ACTIVE)
    secret = pyotp.random_base32()
    MFADevice.objects.create(user=user, secret=secret, is_active=True)
    user.mfa_enabled = True
    user.save(update_fields=["mfa_enabled"])

    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {
        "email": "user@example.com", "password": "Str0ng!Passw0rd",
    }, format="json")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["mfa_required"] is True

    code = pyotp.TOTP(secret).now()
    resp = client.post("/api/v1/auth/mfa/verify/", {
        "mfa_token": data["mfa_token"], "code": code,
    }, format="json")
    assert resp.status_code == 200, resp.content
    assert client.get("/api/v1/auth/me/").status_code == 200


def test_mfa_wrong_code_rejected():
    import pyotp
    user = make_user(status=AccountStatus.ACTIVE, mfa_enabled=True)
    MFADevice.objects.create(user=user, secret=pyotp.random_base32(), is_active=True)
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {
        "email": "user@example.com", "password": "Str0ng!Passw0rd",
    }, format="json")
    data = resp.json()["data"]
    resp = client.post("/api/v1/auth/mfa/verify/", {
        "mfa_token": data["mfa_token"], "code": "000000",
    }, format="json")
    assert resp.status_code == 401


# --- sessions ---

def test_session_list_and_revoke():
    make_user(status=AccountStatus.ACTIVE)
    client = APIClient()
    client.post("/api/v1/auth/login/", {
        "email": "user@example.com", "password": "Str0ng!Passw0rd",
    }, format="json")
    resp = client.get("/api/v1/accounts/sessions/")
    assert resp.status_code == 200
    sessions = resp.json()["data"]["sessions"]
    assert len(sessions) == 1
    sid = sessions[0]["id"]
    resp = client.delete(f"/api/v1/accounts/sessions/{sid}/")
    assert resp.status_code == 200


def test_unauthenticated_me_rejected():
    client = APIClient()
    assert client.get("/api/v1/auth/me/").status_code in (401, 403)


def test_passkey_options_endpoints():
    make_user(status=AccountStatus.ACTIVE)
    client = APIClient()
    client.post("/api/v1/auth/login/", {
        "email": "user@example.com", "password": "Str0ng!Passw0rd",
    }, format="json")
    resp = client.post("/api/v1/auth/passkeys/register/options/", {}, format="json")
    assert resp.status_code == 200, resp.content
    anon = APIClient()
    resp = anon.post("/api/v1/auth/passkeys/authenticate/options/", {}, format="json")
    assert resp.status_code == 200, resp.content


def test_passkey_register_requires_auth():
    client = APIClient()
    resp = client.post("/api/v1/auth/passkeys/register/options/", {}, format="json")
    assert resp.status_code in (401, 403)


# --- Google Sign-In configuration ---

def test_google_auth_config_exposes_public_client_id(settings):
    settings.GOOGLE_CLIENT_ID = "public-client-id.apps.googleusercontent.com"
    response = APIClient().get("/api/v1/auth/google/config/")
    assert response.status_code == 200
    assert response.json()["data"] == {
        "enabled": True,
        "client_id": "public-client-id.apps.googleusercontent.com",
    }
    assert response["Cache-Control"] == "no-store"


def test_google_auth_config_reports_disabled_without_client_id(settings):
    settings.GOOGLE_CLIENT_ID = ""
    response = APIClient().get("/api/v1/auth/google/config/")
    assert response.status_code == 200
    assert response.json()["data"] == {"enabled": False, "client_id": None}


# --- Google Sign-In ---

GOOGLE_CLAIMS = {
    "aud": "test-google-client-id",
    "iss": "https://accounts.google.com",
    "email": "google.user@example.com",
    "email_verified": "true",
    "name": "Google User",
}


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


def _mock_google(monkeypatch, claims=None, status_code=200):
    import httpx

    def fake_get(url, params=None, timeout=None):
        assert "tokeninfo" in url
        return _FakeResponse(claims if claims is not None else GOOGLE_CLAIMS, status_code)

    monkeypatch.setattr(httpx, "get", fake_get)


@pytest.mark.django_db
def test_google_login_registers_new_user(settings, monkeypatch):
    settings.GOOGLE_CLIENT_ID = "test-google-client-id"
    _mock_google(monkeypatch)
    client = APIClient()
    resp = client.post("/api/v1/auth/google/", {"credential": "fake.jwt.token"})
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["user"]["email"] == "google.user@example.com"
    user = User.objects.get(email="google.user@example.com")
    assert user.email_verified_at is not None
    assert not user.has_usable_password()


@pytest.mark.django_db
def test_google_login_existing_user(settings, monkeypatch):
    settings.GOOGLE_CLIENT_ID = "test-google-client-id"
    make_user(email="google.user@example.com")
    _mock_google(monkeypatch)
    client = APIClient()
    resp = client.post("/api/v1/auth/google/", {"credential": "fake.jwt.token"})
    assert resp.status_code == 200
    assert User.objects.filter(email="google.user@example.com").count() == 1


@pytest.mark.django_db
def test_google_login_rejects_wrong_audience(settings, monkeypatch):
    settings.GOOGLE_CLIENT_ID = "test-google-client-id"
    _mock_google(monkeypatch, claims={**GOOGLE_CLAIMS, "aud": "someone-else"})
    client = APIClient()
    resp = client.post("/api/v1/auth/google/", {"credential": "fake.jwt.token"})
    assert resp.status_code == 400
    assert not User.objects.filter(email="google.user@example.com").exists()


@pytest.mark.django_db
def test_google_login_rejects_unverified_email(settings, monkeypatch):
    settings.GOOGLE_CLIENT_ID = "test-google-client-id"
    _mock_google(monkeypatch, claims={**GOOGLE_CLAIMS, "email_verified": "false"})
    client = APIClient()
    resp = client.post("/api/v1/auth/google/", {"credential": "fake.jwt.token"})
    assert resp.status_code == 400


@pytest.mark.django_db
def test_google_login_disabled_without_client_id(settings):
    settings.GOOGLE_CLIENT_ID = ""
    client = APIClient()
    resp = client.post("/api/v1/auth/google/", {"credential": "fake.jwt.token"})
    assert resp.status_code == 400


# --- MFA enrollment security ---

def test_mfa_setup_requires_authentication():
    client = APIClient()
    resp = client.post("/api/v1/auth/mfa/setup/", {}, format="json")
    assert resp.status_code in (401, 403)


def test_mfa_setup_returns_qr_no_store_and_no_secret_leak():
    user = make_user(status=AccountStatus.ACTIVE)
    client = APIClient()
    client.force_authenticate(user=user)
    resp = client.post("/api/v1/auth/mfa/setup/", {}, format="json")
    assert resp.status_code == 200, resp.content
    data = resp.json()["data"]
    assert data["secret"]
    assert data["otpauth_uri"].startswith("otpauth://totp/")
    assert data["qr_code"].startswith("data:image/svg+xml")
    assert resp["Cache-Control"] == "no-store"

    # The TOTP secret must never leak through the profile endpoint.
    me = client.get("/api/v1/auth/me/").json()["data"]["user"]
    for leaked in ("secret", "otpauth_uri", "qr_code"):
        assert leaked not in me


def test_mfa_setup_rejected_when_mfa_already_enabled():
    user = make_user(status=AccountStatus.ACTIVE, mfa_enabled=True)
    client = APIClient()
    client.force_authenticate(user=user)
    resp = client.post("/api/v1/auth/mfa/setup/", {}, format="json")
    assert resp.status_code == 400


def test_staff_mfa_setup_rejects_invalid_token():
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/mfa/staff-setup/", {"mfa_token": "forged-token"}, format="json",
    )
    assert resp.status_code == 401


def test_staff_mfa_setup_rejects_expired_token(settings, monkeypatch):
    settings.REQUIRE_MFA_FOR_STAFF = True
    monkeypatch.setattr(services, "MFA_PENDING_TTL_SECONDS", -1)
    user = make_user(status=AccountStatus.ACTIVE, is_staff_user=True)
    token = services.sign_mfa_token(user)
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/mfa/staff-setup/", {"mfa_token": token}, format="json",
    )
    assert resp.status_code == 401


def test_staff_mfa_setup_rejects_non_staff(settings):
    settings.REQUIRE_MFA_FOR_STAFF = True
    user = make_user(status=AccountStatus.ACTIVE)
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/mfa/staff-setup/",
        {"mfa_token": services.sign_mfa_token(user)}, format="json",
    )
    assert resp.status_code == 401


def test_staff_mfa_setup_rejects_already_enrolled(settings):
    settings.REQUIRE_MFA_FOR_STAFF = True
    user = make_user(status=AccountStatus.ACTIVE, is_staff_user=True, mfa_enabled=True)
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/mfa/staff-setup/",
        {"mfa_token": services.sign_mfa_token(user)}, format="json",
    )
    assert resp.status_code == 401


def test_staff_mfa_setup_issues_fresh_qr_each_call(settings):
    import pyotp

    settings.REQUIRE_MFA_FOR_STAFF = True
    user = make_user(status=AccountStatus.ACTIVE, is_staff_user=True)
    client = APIClient()
    token = services.sign_mfa_token(user)

    resp1 = client.post("/api/v1/auth/mfa/staff-setup/", {"mfa_token": token}, format="json")
    assert resp1.status_code == 200, resp1.content
    d1 = resp1.json()["data"]
    assert d1["qr_code"].startswith("data:image/svg+xml")
    assert resp1["Cache-Control"] == "no-store"

    resp2 = client.post("/api/v1/auth/mfa/staff-setup/", {"mfa_token": token}, format="json")
    d2 = resp2.json()["data"]
    # Re-enrollment rotates the secret: the first QR is invalidated.
    assert d2["secret"] != d1["secret"]

    # The rotated secret is the one that enables MFA.
    device = user.mfa_devices.get(name="Authenticator")
    assert device.secret == d2["secret"]
    code = pyotp.TOTP(device.secret).now()
    resp3 = client.post(
        "/api/v1/auth/mfa/staff-enable/", {"mfa_token": token, "code": code}, format="json",
    )
    assert resp3.status_code == 200, resp3.content
    assert resp3.json()["data"]["user"]["mfa_enabled"] is True
